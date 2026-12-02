"""T52: bounded, all-or-nothing PDF text extraction for local sources.

These are ingestion policy bounds, not measurements or an OS resource sandbox.
In particular pypdf can allocate/work before a text visitor is called. Its own
stream, page-tree and parsing limits bound those earlier stages separately.
"""

from __future__ import annotations

import io
import logging
import re
import threading
import time
from pathlib import Path

from chat_harness.search.extract import Block, Page

MAX_PAGES = 200
MAX_CHARACTERS = 1_000_000
MAX_STREAM_BYTES = 8 * 1024 * 1024
MAX_CONTENT_BYTES = 32 * 1024 * 1024
MAX_PARSE_OPERATIONS = 200_000
MAX_XFORM_INVOCATIONS = 200
MAX_SECONDS = 15.0
_PARAGRAPH = re.compile(r"\n\s*\n")


class PdfRefused(ValueError):
    """No partial extraction may leave this reader."""


class _Warnings(logging.Handler):
    """pypdf can catch a nested-form error and log a warning instead of raising.

    Extraction is synchronous. Observe only this thread's warnings, without
    changing logger levels or swallowing another request's diagnostics.
    """

    def __init__(self):
        super().__init__(logging.WARNING)
        self.reader_thread = threading.get_ident()
        self.seen = False

    def emit(self, record):
        if record.thread == self.reader_thread:
            self.seen = True


def read_pdf(url: str, path: Path | bytes, fallback: str) -> Page:
    import pypdf  # only library indexing and attached PDFs need the parser

    warnings = _Warnings()
    logger = logging.getLogger("pypdf")
    logger.addHandler(warnings)
    blocks: list[Block] = []
    characters = content_bytes = 0
    deadline = time.monotonic() + MAX_SECONDS

    def check_deadline() -> None:
        if time.monotonic() > deadline:
            raise PdfRefused(f"exceeded the PDF reading time limit ({MAX_SECONDS:g}s)")

    def visit(text, *_):
        nonlocal characters
        check_deadline()
        characters += len(text)
        if characters > MAX_CHARACTERS:
            raise PdfRefused(f"exceeds the PDF extracted-text limit ({MAX_CHARACTERS:,} characters)")

    try:
        # ContextVar-backed public API: concurrent readers and later extractions
        # retain their own configuration, including when this read fails.
        with (
            pypdf.apply_configuration(
                maximum_declared_stream_length=MAX_STREAM_BYTES,
                array_based_stream_maximum_output_length=MAX_STREAM_BYTES,
                zlib_maximum_output_length=MAX_STREAM_BYTES,
                lzw_maximum_output_length=MAX_STREAM_BYTES,
                run_length_maximum_output_length=MAX_STREAM_BYTES,
                brotli_maximum_output_length=MAX_STREAM_BYTES,
                stream_decoding_work_maximum_length=4 * MAX_STREAM_BYTES,
                stream_parsing_work_maximum_count=MAX_PARSE_OPERATIONS,
                page_tree_maximum_entries=2_000,
                page_tree_maximum_page_entries=20_000,
                xform_maximum_invocations_per_extraction=MAX_XFORM_INVOCATIONS,
            ),
            io.BytesIO(path) if isinstance(path, bytes) else path.open("rb") as stream,
        ):
            reader = pypdf.PdfReader(stream)
            pages = len(reader.pages)
            if pages > MAX_PAGES:
                raise PdfRefused(f"has {pages} pages, over the PDF page limit ({MAX_PAGES})")
            title = None
            if reader.metadata is not None and reader.metadata.title:
                raw_title = str(reader.metadata.title)
                visit(raw_title)
                title = " ".join(raw_title.split()) or None
            for number, page in enumerate(reader.pages, 1):
                check_deadline()
                content = page.get_contents()
                if content is not None:
                    content_bytes += len(content.get_data())
                    if content_bytes > MAX_CONTENT_BYTES:
                        raise PdfRefused(
                            f"exceeds the PDF decoded page-content limit ({MAX_CONTENT_BYTES:,} bytes)"
                        )
                text = page.extract_text(visitor_text=visit) or ""
                # Nested form errors (including the visitor's limit exception)
                # may be caught inside pypdf. Reject, never silently skip a form.
                if warnings.seen:
                    raise PdfRefused("cannot be read completely: the PDF parser reported a warning")
                if characters > MAX_CHARACTERS:
                    raise PdfRefused(f"exceeds the PDF extracted-text limit ({MAX_CHARACTERS:,} characters)")
                paragraphs = [" ".join(p.split()) for p in _PARAGRAPH.split(text) if p.strip()]
                if paragraphs:
                    blocks.append(Block(f"Page {number}", 2))
                    blocks.extend(Block(p) for p in paragraphs)
            if warnings.seen:
                raise PdfRefused("cannot be read completely: the PDF parser reported a warning")
        return Page(url, title or fallback, tuple(blocks), None, None, False)
    finally:
        logger.removeHandler(warnings)
        warnings.close()
