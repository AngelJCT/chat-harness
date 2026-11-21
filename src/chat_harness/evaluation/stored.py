"""A stored run's database, read through a private copy so the run itself is never changed.

Opening a store read-write upgrades its schema in place, copies it to a `.backup-v*.db` beside it, switches
it to write-ahead logging, tightens its permissions and marks orphaned attempts abandoned. A finished run is
a record, so the reporting commands read a copy instead: taken with SQLite's online backup from a read-only
connection that leaves nothing beside the file, opened (and upgraded, if it must be) in an owner-only
temporary folder, and deleted with that folder when the read ends, on error too.
"""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Iterator

from chat_harness.evaluation.sent import _read_only
from chat_harness.storage.migrations import StoreError
from chat_harness.storage.store import ConversationStore


@contextmanager
def read_copy(database: Path) -> Iterator[ConversationStore]:
    """A store opened on a private copy of `database`. Nothing is written beside `database`; the copy, and
    any upgrade backup made of it, go when the block ends. No upgrade notice is printed: that backup goes too."""
    folder = Path(tempfile.mkdtemp(prefix="chat-harness-run-"))  # created owner-only (0700)
    try:
        copy = folder / "run.db"
        try:
            with closing(sqlite3.connect(_read_only(database), uri=True)) as source, \
                    closing(sqlite3.connect(copy)) as target:
                source.backup(target)  # includes what is still in a write-ahead log beside it
        except sqlite3.Error as exc:
            raise StoreError(f"cannot read the run's database {database}: {exc}") from None
        with ConversationStore.open(copy) as store:
            yield store
    finally:
        shutil.rmtree(folder, ignore_errors=True)
