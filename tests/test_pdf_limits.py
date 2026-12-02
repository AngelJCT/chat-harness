"""T52: synthetic PDF extraction and persistence; no personal documents."""

import io
import sqlite3
from contextlib import closing

import pypdf
import pytest
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
)
from support import adapter_for, fake_llama_server, make_binding, transport
from test_attachment import NOTES, upload
from test_library import pdf_bytes
from test_web_api import ALLOWANCES, LOCAL, serving
from web_support import web

from chat_harness.attachment import AttachmentRefused, read_attachment
from chat_harness.config import load_config
from chat_harness.controller import Controller
from chat_harness.evaluation.run import _generate
from chat_harness.providers import make_adapter
from chat_harness.search import pdf
from chat_harness.search.library import FORMAT, Library, read, read_data
from chat_harness.storage.store import ConversationStore

pytestmark = pytest.mark.anyio


def document(*texts, compressed=False, form=False):
    """Real PDF objects, streams, page tree and cross references, all synthetic."""
    writer = pypdf.PdfWriter()
    for text in texts:
        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes(text)))
        page = writer.add_page(reader.pages[0])
        if form:
            nested = DecodedStreamObject()
            nested.set_data(page.get_contents().get_data())
            nested.update(
                {
                    NameObject("/Type"): NameObject("/XObject"),
                    NameObject("/Subtype"): NameObject("/Form"),
                    NameObject("/BBox"): ArrayObject([NumberObject(v) for v in (0, 0, 612, 792)]),
                    NameObject("/Resources"): page["/Resources"],
                }
            )
            if compressed:
                nested = nested.flate_encode()
            contents = DecodedStreamObject()
            contents.set_data(b"/Nested Do")
            page[NameObject("/Contents")] = writer._add_object(contents)
            page[NameObject("/Resources")] = DictionaryObject(
                {NameObject("/XObject"): DictionaryObject({NameObject("/Nested"): writer._add_object(nested)})}
            )
        elif compressed:
            page.compress_content_streams()
    writer.compress_identical_objects(remove_unreferenced=True)
    with io.BytesIO() as out:
        writer.write(out)
        return out.getvalue()


def extract(data):
    return read_data("synthetic.pdf", data, "attached:synthetic.pdf", max_bytes=4 * 1024 * 1024)


def test_pdf_page_bound_is_checked_before_any_text_is_extracted(monkeypatch):
    data = document(*(["Synthetic text."] * (pdf.MAX_PAGES + 1)))

    def no_extract(*args, **kwargs):
        pytest.fail("An over-page-limit PDF must be refused before text extraction")

    monkeypatch.setattr(pypdf.PageObject, "extract_text", no_extract)
    assert extract(data) == "has 201 pages, over the PDF page limit (200)"


def test_pdf_at_page_bound_retains_the_last_page():
    data = document(*(["First marker."] * (pdf.MAX_PAGES - 1)), "Final marker.")
    page = extract(data)
    assert not isinstance(page, str), page
    assert [b.text for b in page.blocks[-2:]] == ["Page 200", "Final marker."]


def test_real_pdf_over_text_bound_is_refused_entirely():
    data = document("x" * (pdf.MAX_CHARACTERS + 1))
    assert "extracted-text limit (1,000,000 characters)" in extract(data)
    with pytest.raises(AttachmentRefused, match="nothing was attached"):
        read_attachment("synthetic.pdf", data, passage_words=60, max_bytes=len(data))


@pytest.mark.parametrize("form", [False, True])
def test_text_limit_accumulates_across_pages_and_nested_forms(monkeypatch, form):
    data = document("Alpha marker.", "Omega marker.", form=form)
    whole = extract(data)
    assert not isinstance(whole, str), whole
    assert "Alpha marker." in repr(whole) and "Omega marker." in repr(whole)
    # Two valid pages individually fit, but not together. No truncated Page escapes.
    monkeypatch.setattr(pdf, "MAX_CHARACTERS", 20)
    refused = extract(data)
    assert isinstance(refused, str) and (
        "extracted-text limit" in refused or "cannot be read completely" in refused
    )


def test_text_at_bound_is_not_truncated(monkeypatch):
    monkeypatch.setattr(pdf, "MAX_CHARACTERS", len("Boundary marker."))
    page = extract(document("Boundary marker."))
    assert not isinstance(page, str), page
    assert page.blocks[-1].text == "Boundary marker."
    assert isinstance(extract(document("Boundary marker.X")), str)


@pytest.mark.parametrize("form", [False, True])
def test_compressed_stream_limit_cannot_silently_skip_a_nested_form(monkeypatch, form):
    data = document("x" * 8192, compressed=True, form=form)
    assert len(data) < 2048  # small on disk, much larger decoded
    monkeypatch.setattr(pdf, "MAX_STREAM_BYTES", 2048)
    refused = extract(data)
    assert isinstance(refused, str), "A decoding limit must not yield partial evidence"
    assert "LimitReachedError" in refused or "cannot be read completely" in refused


def test_decoded_content_budget_accumulates_across_pages(monkeypatch):
    data = document("a" * 200, "b" * 200, compressed=True)
    monkeypatch.setattr(pdf, "MAX_CONTENT_BYTES", 350)
    assert "decoded page-content limit (350 bytes)" in extract(data)


def test_parser_work_bound_and_configuration_are_restored(monkeypatch):
    data = document("A bounded text stream.")
    original = pypdf.get_configuration()
    monkeypatch.setattr(pdf, "MAX_PARSE_OPERATIONS", 1)
    assert "LimitReachedError" in extract(data)
    assert pypdf.get_configuration() is original
    monkeypatch.setattr(pdf, "MAX_PARSE_OPERATIONS", 200_000)
    assert not isinstance(extract(data), str)
    assert pypdf.get_configuration() is original


@pytest.mark.parametrize("change", ["old_index", "replacement"])
def test_refused_pdf_cannot_keep_old_library_passages(tmp_path, monkeypatch, change):
    root = tmp_path / "library"
    root.mkdir()
    source = root / "synthetic.pdf"
    source.write_bytes(document("Zorvale marker.", "Second marker."))
    (root / "good.md").write_text("Unaffected manual text.")
    index = Library([root], tmp_path / "index.db", passage_words=60, max_file_bytes=1_000_000)
    assert index.index().read == 2
    assert index.lookup("Zorvale", 10).sources
    monkeypatch.setattr(pdf, "MAX_PAGES", 1)
    if change == "old_index":
        with closing(sqlite3.connect(index.index_path)) as db, db:
            db.execute("UPDATE meta SET value='2' WHERE key='format'")
        assert not index.lookup("Zorvale", 10).sources
    else:
        source.write_bytes(document("Zorvale replacement.", "Another page.", "Last page."))
    report = index.index()
    assert len(report.refused) == 1 and "page limit" in report.refused[0].reason
    assert not index.lookup("Zorvale", 10).sources
    assert index.lookup("Unaffected", 10).sources
    with closing(sqlite3.connect(index.index_path)) as db:
        assert db.execute("SELECT value FROM meta WHERE key='format'").fetchone()[0] == FORMAT
        assert db.execute("SELECT COUNT(*) FROM files WHERE url LIKE '%.pdf'").fetchone()[0] == 0


def test_path_and_upload_use_the_same_pdf_policy(tmp_path, monkeypatch):
    data = document("First.", "Second.")
    path = tmp_path / "synthetic.pdf"
    path.write_bytes(data)
    monkeypatch.setattr(pdf, "MAX_PAGES", 1)
    assert read(path, "library:test/synthetic.pdf", max_bytes=len(data)) == extract(data)


async def test_pdf_upload_refusal_preserves_pending_file_and_creates_no_attempt(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf, "MAX_PAGES", 1)
    async with serving(tmp_path, synthetic=True) as h:
        cid = await h.conversation()
        assert (await upload(h, cid, "notes.md", NOTES)).status_code == 200
        response = await upload(h, cid, "oversize.pdf", document("First.", "Second."))
        assert response.status_code == 422 and "page limit" in response.text
        view = (await h.client.get(f"/api/conversations/{cid}")).json()
        assert view["attachment"]["name"] == "notes.md" and view["turns"] == []
        assert h.store._conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 0
        assert h.store._conn.execute("SELECT COUNT(*) FROM evidence").fetchone()[0] == 0
        assert not h.searches.requests and not h.fetches.requests


async def test_valid_pdf_evidence_on_fixture_or_opt_in_local_binding(tmp_path, request):
    name = request.config.getoption("--binding")
    if name:
        binding = load_config(request.config.getoption("--harness-config")).binding(name)
        make = make_adapter
    else:
        binding = make_binding("local", execution=ALLOWANCES, **LOCAL)
        wire = transport(fake_llama_server(reply=lambda _: "The Zorvale ferry has 42 berths [S1]."))
        make = lambda b: adapter_for(b, wire)
    attachment = read_attachment(
        "ferry.pdf", document("The Zorvale ferry has 42 berths."), passage_words=60, max_bytes=1_000_000
    )
    pipeline, searches, fetches = web(enabled=False)
    with ConversationStore.open(tmp_path / "chat.db", synthetic=True) as store:
        controller = Controller(
            store,
            {binding.name: binding},
            default_binding=binding.name,
            make=make,
            web=pipeline,
            source_guards=True,
        )
        try:
            cid = store.create_conversation(memory_enabled=False, web_mode="off").id
            turn = await controller.new_turn(
                cid, "How many berths does the Zorvale ferry have?", binding.name, attachment=attachment
            )
            try:
                result, _ = await _generate(turn.dispatch())
                assert result.status == "completed" and "42" in result.text and "[S1]" in result.text
                stored = store.get_turn(turn.turn_id)
                assert stored.attempts == 1 and stored.attachment.whole
                sources = store.turn_sources(turn.turn_id)
                assert len(sources) == 1 and sources[0].alias == "S1"
                assert sources[0].passage.text == "Page 1\nThe Zorvale ferry has 42 berths."
                assert not searches.requests and not fetches.requests
            finally:
                controller.release(turn)
        finally:
            await controller.shutdown()


def test_pdf_wall_clock_deadline_aborts_extraction(monkeypatch):
    ticks = iter([0.0, 0.0, 20.0, 20.0, 20.0])
    monkeypatch.setattr(pdf.time, "monotonic", lambda: next(ticks, 20.0))
    raw = document("First page text", "Second page text")
    with pytest.raises(pdf.PdfRefused, match="time limit"):
        pdf.read_pdf("local://doc.pdf", raw, "doc.pdf")
