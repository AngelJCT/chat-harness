"""A local library: files on this machine as sources (T21, plan 2026-11-08 step 6, DECISIONS D30).

Files under the roots listed in `[web] local_roots` are read, cut into passages by the same `chunk` a web page
goes through, and kept in a full-text index in its own SQLite file in the harness's data directory. The index
can be rebuilt from the files at any time, so it is not part of the store and has no migrations: a format
change is a rebuild. Nothing is indexed during a turn; `python -m chat_harness library index` does it.

A turn's lookup asks the index for the passages that contain any of the message's content words (the words
memory retrieval and web selection use) and returns them as sources, one per file, in rank order. They join
the turn's web sources in one selection and one block. A file's stored snapshot is the passages the lookup
returned from it, not the whole file; the file's size and sha256 on the evidence row name the rest.

What is read: `.md`, `.txt`, `.html`, `.htm` and `.pdf`, up to `local_max_file_bytes`. What is refused, and
named by the index command: a path that resolves outside its root (a symlink out of it included), a hidden
file or directory, any other suffix, a file over the size bound, and a file that cannot be read.

A source is named `library:<root folder name>/<path under the root>`: the root's own location on this machine
is in no request and no stored row. Library text goes to a local binding only; the controller enforces that
(`Controller._library_for`), not this module.

PDF text comes from `pypdf`, page by page, each under a "Page N" heading. Extraction loses layout: tables and
equations can come out scrambled or out of order, and a scanned PDF yields no text at all.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator, Sequence

from chat_harness.memory import match_query, phrase_words
from chat_harness.search.extract import Block, Page, extract, kept_lines
from chat_harness.search.fetch import Body
from chat_harness.search.passages import SCHEME, FileInfo, Passage, Source, chunk
from chat_harness.search.pdf import PdfRefused, read_pdf

SUFFIXES = frozenset({".md", ".txt", ".html", ".htm", ".pdf"})
INDEX_FILE = "library-index.db"
FORMAT = "3"  # v2 predates bounded PDF extraction; explicit indexing must re-read those files
MAX_TEXT_CHARS = 1_000_000
_HEADING = re.compile(r"(#{1,6})\s+(.*?)\s*#*\s*$")
_PARAGRAPH = re.compile(r"\n\s*\n")
_MD_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}(?=[^`]*$)|~{3,})")

_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE files (
    id INTEGER PRIMARY KEY,
    url TEXT NOT NULL UNIQUE,
    root_id BLOB NOT NULL,
    bytes INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    title TEXT,
    indexed_at TEXT NOT NULL,
    passage_count INTEGER NOT NULL
);
CREATE VIRTUAL TABLE passages USING fts5(
    text, file_id UNINDEXED, ordinal UNINDEXED, tokenize = 'unicode61 remove_diacritics 2'
);
"""


def default_index_path() -> Path:
    """Beside the default store, outside the repository (as `storage.store.default_db_path` places it)."""
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / "chat-harness" / INDEX_FILE


@dataclass(frozen=True)
class Refused:
    path: str  # as found under its root
    reason: str


@dataclass(frozen=True)
class Hits:
    """One lookup's result: a source per file, best first, each with its matching passages in file order."""

    sources: tuple[Source, ...]
    built_at: str | None  # when the index was last built (UTC)

    @property
    def passages(self) -> int:
        return sum(len(s.passages) for s in self.sources)


@dataclass(frozen=True)
class Report:
    """What one `index` run did."""

    read: int  # files read and indexed in this run
    kept: int  # files unchanged since the last run (same size and modification time)
    removed: int  # files in the index that are no longer under a root
    passages: int  # passages in the index afterwards
    refused: tuple[Refused, ...]
    built_at: str


def _utc(stamp: float) -> str:
    return dt.datetime.fromtimestamp(stamp, dt.timezone.utc).isoformat(timespec="seconds")


def name_of(root: Path, path: Path, *, root_name: str | None = None) -> str:
    """`library:<root folder name>/<path under the root>`, using the configured name even for a symlink."""
    return f"{SCHEME}{root_name or root.name}/{path.relative_to(root).as_posix()}"


def _root_id(root: Path) -> bytes:
    """Identify the resolved folder without storing its absolute path."""
    return hashlib.sha256(os.fsencode(os.path.realpath(root))).digest()


def files_under(root: Path) -> Iterator[Path | Refused]:
    """Every file under the root that may be read, in a stable order, and a `Refused` for each that may not.
    Hidden files and directories are skipped without a note (`.git`, `.DS_Store`): they are not candidates."""
    resolved_root = root.resolve()
    for folder, folders, names in os.walk(root, followlinks=False):
        folders[:] = sorted(f for f in folders if not f.startswith("."))
        for name in sorted(names):
            if name.startswith("."):
                continue
            path = Path(folder) / name
            shown = path.relative_to(root).as_posix()
            if path.suffix.lower() not in SUFFIXES:
                yield Refused(shown, f"files ending in {path.suffix or '(nothing)'} are not read")
                continue
            try:
                resolved = path.resolve()
                inside = resolved.is_relative_to(resolved_root)
            except OSError as exc:
                yield Refused(shown, f"cannot be resolved: {exc.strerror or exc}")
                continue
            if not inside:
                yield Refused(shown, "resolves outside its root")
                continue
            if any(part.startswith(".") for part in resolved.relative_to(resolved_root).parts):
                yield Refused(shown, "resolves to a hidden file or directory")
                continue
            if not path.is_file():
                yield Refused(shown, "is not a regular file")
                continue
            yield path


def _text_page(url: str, text: str, fallback: str) -> Page:
    blocks = tuple(Block(" ".join(p.split())) for p in _PARAGRAPH.split(text) if p.strip())
    return Page(url, fallback, blocks, None, None, False)


def _markdown_page(url: str, text: str, fallback: str, keep_code: bool = False) -> Page:
    """Headings from `#` lines outside code fences; everything else is paragraphs split at blank lines. Markup
    inside a paragraph is left as written: it is text the model can read. With `keep_code` (T35), a fenced
    block is one kept block: its fence lines and its lines as written. A fence left open runs to the end."""
    blocks: list[Block] = []
    paragraph: list[str] = []
    fence: tuple[str, int] | None = None
    code: list[str] | None = None  # the open fenced block's lines, when they are kept

    def keep() -> None:
        lines = kept_lines(code or [])
        if lines:
            blocks.append(Block("\n".join(lines), kept=True))

    def flush() -> None:
        if paragraph:
            blocks.append(Block(" ".join(" ".join(paragraph).split())))
            paragraph.clear()

    for line in text.splitlines():
        if fence is not None:
            fence_char, fence_len = fence
            if re.fullmatch(rf" {{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*", line.rstrip()):
                fence = None
                if code is not None:
                    code.append(line)
                    keep()
                    code = None
                continue
            if code is not None:
                code.append(line)
                continue
        else:
            opened = _MD_FENCE_OPEN.match(line)
            if opened:  # "```x``` y" is prose (T46); closing fence must match char and length (T62)
                run = opened.group(1)
                fence = (run[0], len(run))
                if keep_code:
                    flush()
                    code = [line]
                continue
        heading = None if fence is not None else _HEADING.fullmatch(line.strip())
        if heading and heading.group(2):
            flush()
            blocks.append(Block(heading.group(2), len(heading.group(1))))
        elif line.strip():
            paragraph.append(line.strip())
        else:
            flush()
    flush()
    if code is not None:
        keep()
    title = next((b.text for b in blocks if b.heading == 1), None) or fallback
    return Page(url, title, tuple(blocks), None, None, False)


def read(path: Path, url: str, *, max_bytes: int, keep_code: bool = False) -> Page | str:
    """The file as a page, or why it cannot be read. `keep_code`: T35."""
    try:
        size = path.stat().st_size
        if size > max_bytes:
            return f"is {size} bytes, over local_max_file_bytes ({max_bytes})"
        suffix, fallback = path.suffix.lower(), path.stem
        if suffix == ".pdf":
            return read_pdf(url, path, fallback)
        data = path.read_bytes()
    except PdfRefused as exc:
        return str(exc)
    except OSError as exc:
        return f"cannot be read: {exc.strerror or exc}"
    except Exception as exc:  # pypdf raises its own errors for a damaged or encrypted file
        return f"cannot be read as a PDF: {type(exc).__name__}: {exc}"
    return _page(url, suffix, data, fallback, keep_code)


def _page(url: str, suffix: str, data: bytes, fallback: str, keep_code: bool = False) -> Page | str:
    if suffix in (".html", ".htm"):
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        page = extract(Body(url, "text/html", None, data, False, now, now, None, None), keep_code=keep_code)
        if sum(len(b.text) for b in page.blocks) > MAX_TEXT_CHARS:
            return f"extracted text is over {MAX_TEXT_CHARS:,} characters"
        return page if page.title else Page(url, fallback, page.blocks, page.published, page.modified, False)
    text = data.decode("utf-8", errors="replace")
    if len(text) > MAX_TEXT_CHARS:
        return f"text is over {MAX_TEXT_CHARS:,} characters"
    return _markdown_page(url, text, fallback, keep_code) if suffix == ".md" else _text_page(url, text, fallback)


def read_data(name: str, data: bytes, url: str, *, max_bytes: int, keep_code: bool = False) -> Page | str:
    """A file's bytes as a page, by the suffix of its name, or why they cannot be read (T27). The same
    readers and the same bound as `read`."""
    suffix, fallback = Path(name).suffix.lower(), Path(name).stem
    if suffix not in SUFFIXES:
        return f"files ending in {suffix or '(nothing)'} are not read (only {', '.join(sorted(SUFFIXES))})"
    if len(data) > max_bytes:
        return f"is {len(data)} bytes, over local_max_file_bytes ({max_bytes})"
    if suffix == ".pdf":
        try:
            return read_pdf(url, data, fallback)
        except PdfRefused as exc:
            return str(exc)
        except Exception as exc:  # pypdf raises its own errors for a damaged or encrypted file
            return f"cannot be read as a PDF: {type(exc).__name__}: {exc}"
    return _page(url, suffix, data, fallback, keep_code)


class Library:
    def __init__(self, roots: Sequence[Path | str], index_path: Path | str | None = None, *, passage_words: int,
                 max_file_bytes: int, file_code: str = "flat") -> None:
        self.roots = tuple(Path(r).expanduser() for r in roots)
        self.index_path = Path(index_path) if index_path is not None else default_index_path()
        self.passage_words = passage_words
        self.max_file_bytes = max_file_bytes
        self.file_code = file_code  # T35: "flat" or "kept"; the index records the one it was built in

    # --- the index ---------------------------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.index_path)
        conn.row_factory = sqlite3.Row
        return conn

    def built_at(self) -> str | None:
        """When the index was last built, or None when there is no usable index."""
        if not self.index_path.is_file():
            return None
        try:
            with closing(self._connect()) as conn:
                meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
        except sqlite3.Error:
            return None
        return meta.get("built_at") if meta.get("format") == FORMAT else None

    def _cut_at(self) -> int | None:
        """The passage size the index was built with; None when it does not say."""
        try:
            with closing(self._connect()) as conn:
                row = conn.execute("SELECT value FROM meta WHERE key = 'passage_words'").fetchone()
        except sqlite3.Error:
            return None
        return int(row[0]) if row is not None and str(row[0]).isdigit() else None

    def form(self) -> str | None:
        """How the index's files were read (T35): "flat" or "kept". An index from before T35 does not say, and
        is flat. None when there is no usable index."""
        if self.built_at() is None:
            return None
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = 'file_code'").fetchone()
        return "flat" if row is None else str(row[0])

    def index(self, *, progress: Callable[[str], None] = lambda line: None) -> Report:
        """Bring the index in line with the files under the roots. A file whose size and modification time are
        as indexed is kept as it is; a changed or new file is read again; a file that is gone is removed."""
        self.index_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fresh = (
            not self.index_path.exists()
            or self.built_at() is None
            or self._cut_at() != self.passage_words
            or self.form() != self.file_code
        )
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        read_count = kept = 0
        refused: list[Refused] = []
        seen: set[str] = set()
        tmp_path = self.index_path.parent / f".{self.index_path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
        fd = os.open(tmp_path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        os.close(fd)
        try:
            if not fresh:
                with closing(self._connect()) as src, closing(sqlite3.connect(tmp_path)) as dst:
                    src.backup(dst)
                os.chmod(tmp_path, 0o600)
            with closing(sqlite3.connect(tmp_path)) as conn:
                conn.row_factory = sqlite3.Row
                if fresh:
                    conn.executescript(_SCHEMA)
                for root in self.roots:
                    if not root.is_dir():
                        refused.append(Refused(str(root.name), "this root is not a folder"))
                        continue
                    resolved = root.resolve()
                    root_id = _root_id(resolved)
                    for found in files_under(resolved):
                        if isinstance(found, Refused):
                            refused.append(Refused(f"{root.name}/{found.path}", found.reason))
                            continue
                        url = name_of(resolved, found, root_name=root.name)
                        try:
                            stat = found.stat()
                        except OSError as exc:  # gone since the folder was listed
                            refused.append(Refused(url[len(SCHEME):], f"cannot be read: {exc.strerror or exc}"))
                            continue
                        row = conn.execute("SELECT id, root_id, bytes, mtime_ns FROM files WHERE url = ?", (url,)).fetchone()
                        if (row is not None and row["root_id"] == root_id
                                and (row["bytes"], row["mtime_ns"]) == (stat.st_size, stat.st_mtime_ns)):
                            kept += 1
                            seen.add(url)
                            continue
                        page = read(found, url, max_bytes=self.max_file_bytes, keep_code=self.file_code == "kept")
                        if isinstance(page, str):
                            refused.append(Refused(url[len(SCHEME):], page))
                            continue
                        source = chunk(page, self.passage_words, fetched_at=now)
                        if not source.passages:
                            refused.append(Refused(url[len(SCHEME):], "has no text that could be read"))
                            continue
                        try:
                            with found.open("rb") as stream:  # streamed: the file is not held in memory a second time
                                digest = hashlib.file_digest(stream, "sha256").hexdigest()
                        except OSError as exc:
                            refused.append(Refused(url[len(SCHEME):], f"cannot be read: {exc.strerror or exc}"))
                            continue
                        with conn:
                            if row is not None:
                                conn.execute("DELETE FROM passages WHERE file_id = ?", (row["id"],))
                                conn.execute("DELETE FROM files WHERE id = ?", (row["id"],))
                            file_id = conn.execute(
                                """INSERT INTO files (url, root_id, bytes, mtime_ns, sha256, title, indexed_at, passage_count)
                                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                                (url, root_id, stat.st_size, stat.st_mtime_ns, digest, page.title, now, len(source.passages)),
                            ).lastrowid
                            conn.executemany("INSERT INTO passages (text, file_id, ordinal) VALUES (?, ?, ?)",
                                             [(p.text, file_id, n) for n, p in enumerate(source.passages, 1)])
                        read_count += 1
                        seen.add(url)
                        progress(f"read {url[len(SCHEME):]}: {len(source.passages)} passages")
                gone = [r for r in conn.execute("SELECT id, url FROM files").fetchall() if r["url"] not in seen]
                with conn:
                    for row in gone:
                        conn.execute("DELETE FROM passages WHERE file_id = ?", (row["id"],))
                        conn.execute("DELETE FROM files WHERE id = ?", (row["id"],))
                    conn.executemany("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                                     [("format", FORMAT), ("built_at", now), ("passage_words", str(self.passage_words)),
                                      ("file_code", self.file_code)])
                total = conn.execute("SELECT COALESCE(SUM(passage_count), 0) FROM files").fetchone()[0]
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, self.index_path)
        except BaseException:
            try:
                tmp_path.unlink()
            except OSError:
                pass
            raise
        return Report(read_count, kept, len(gone), total, tuple(refused), now)

    def counts(self) -> tuple[int, int]:
        """Indexed (files, passages) eligible under the current roots, as in lookup."""
        if not self.roots or self.built_at() is None:
            return 0, 0
        configured = {root.name: _root_id(root) for root in self.roots}
        files = passages = 0
        with closing(self._connect()) as conn:
            for row in conn.execute("SELECT url, root_id, passage_count FROM files"):
                if row["root_id"] != configured.get(row["url"][len(SCHEME):].partition("/")[0]):
                    continue
                files += 1
                passages += row["passage_count"]
        return files, passages

    # --- a turn's lookup ---------------------------------------------------------------------------

    def _changed(self, url: str, size: int, mtime_ns: int) -> bool:
        """Whether the file on disk is no longer the one that was indexed (or is gone)."""
        root_name, _, relative = url[len(SCHEME):].partition("/")
        for root in self.roots:
            if root.name == root_name:
                try:
                    path = root / relative
                    if not path.resolve().is_relative_to(root.resolve()):
                        return True  # it now leads outside its root (a symlink put there since)
                    stat = path.stat()
                except OSError:
                    return True
                return (stat.st_size, stat.st_mtime_ns) != (size, mtime_ns)
        return True  # its root is no longer configured

    def lookup(self, text: str, limit: int, *, min_words: int = 1) -> Hits:
        """The passages that contain any of the message's content words, at most `limit`, as a source per
        file. With `min_words` (T33), a passage must hold that many distinct content words of the message, or
        all of them when the message has fewer. Read-only; sends nothing anywhere."""
        built = self.built_at()
        query = match_query(text)
        if built is None or query is None or limit < 1 or not self.roots:
            return Hits((), built)
        configured = {root.name: _root_id(root) for root in self.roots}
        words = phrase_words(text)
        need = min(min_words, len(words))
        by_file: dict[int, list[sqlite3.Row]] = {}
        kept = 0
        with closing(self._connect()) as conn:
            # FTS5's rank column streams matches in BM25 order. Count only passages eligible for this lookup.
            for row in conn.execute(
                """SELECT passages.text, passages.ordinal, f.id, f.url, f.root_id, f.title, f.bytes, f.mtime_ns,
                          f.sha256, f.indexed_at
                   FROM passages JOIN files f ON f.id = passages.file_id
                   WHERE passages MATCH ? ORDER BY passages.rank""", (query,),
            ):
                if row["root_id"] != configured.get(row["url"][len(SCHEME):].partition("/")[0]):
                    continue
                if need > 1 and len(words & phrase_words(row["text"])) < need:
                    continue  # T33: one shared word is weak evidence for a how-to request
                by_file.setdefault(row["id"], []).append(row)
                kept += 1
                if kept == limit:
                    break
        sources = []
        for found in by_file.values():
            first = found[0]
            changed = self._changed(first["url"], first["bytes"], first["mtime_ns"])
            modified = _utc(first["mtime_ns"] / 1e9)
            passages = tuple(
                Passage(r["url"], r["title"], r["text"], False, r["indexed_at"], None, modified, stale=changed)
                for r in sorted(found, key=lambda r: r["ordinal"])
            )
            sources.append(Source(first["url"], passages, file=FileInfo(first["bytes"], first["sha256"])))
        return Hits(tuple(sources), built)
