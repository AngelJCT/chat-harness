"""Verify counting records (T13a, D15).

Each record is one run of T2n's two probes on a detecting binding's loaded
model or an MLX folder, keyed by the model identity, server build, template
and MLX counting files. It stores the outcome, each probe's native count
against what the server reported processing, the dispatch count, and the
time; no prompt text, since the probes are fixed.

Counts for an identity are exact only while its latest record says `exact`.
A contradiction during use marks that record `contradicted`, with the turn,
so the model needs verifying again. Records are not Phase 0A measurements
(D5): they qualify the counting path only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from chat_harness.domain import ChatRequest, ModelIdentity, new_id
from chat_harness.providers.llama_server import Probe
from chat_harness.storage.store import ConversationStore, _now

_MATCH = ("model_path = ? AND file_size IS ? AND file_mtime IS ? AND build IS ? AND template_sha256 IS ? "
          "AND tokenizer_sha256 IS ?")


@dataclass(frozen=True)
class VerificationRecord:
    id: str
    binding_name: str
    model_path: str
    model_file: str
    file_size: int | None
    file_mtime: str | None
    build: str | None
    template_sha256: str | None
    outcome: str  # 'exact', 'mismatch', or 'contradicted'
    dispatches: int
    verified_at: str
    contradicted_at: str | None
    contradicted_turn_id: str | None
    contradicted_attempt_id: str | None
    probes: tuple[Probe, ...]
    runtime: str | None = None

    @property
    def basis(self) -> str:
        """Why counts for this identity carry the label they do."""
        day = self.verified_at[:10]
        if self.outcome == "exact":
            return f"verified {day}"
        if self.outcome == "mismatch":
            return f"not verified: the check on {day} found a mismatch"
        return f"contradicted on {self.contradicted_at[:10]} (turn {self.contradicted_turn_id}); verify again"


def basis(record: VerificationRecord | None) -> tuple[bool, str]:
    """Whether counts are exact for the identity whose latest record this is, and the basis to show."""
    if record is None:
        return False, "not verified"
    return record.outcome == "exact", record.basis


class VerificationStore:
    def __init__(self, store: ConversationStore) -> None:
        self._store = store
        self._conn = store._conn

    def record(self, binding_name: str, identity: ModelIdentity, probes: Sequence[Probe],
               dispatches: int, *, runtime: str = "llama-server") -> VerificationRecord:
        """Store a completed run: exact when every probe matched, mismatch otherwise."""
        if not probes:
            raise ValueError("a verification needs its probes")
        outcome = "exact" if all(p.matches for p in probes) else "mismatch"
        record_id = new_id("verify")
        with self._store._tx() as tx:
            tx.execute(
                """INSERT INTO count_verifications (id, binding_name, model_path, model_file, file_size, file_mtime,
                                                   build, template_sha256, outcome, dispatches, verified_at,
                                                   runtime, tokenizer_sha256)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (record_id, binding_name, identity.model_path, identity.file_name, identity.file_size,
                 identity.file_mtime, identity.build, identity.template_sha256, outcome, dispatches, _now(),
                 runtime, identity.tokenizer_sha256),
            )
            tx.executemany(
                "INSERT INTO count_verification_probes (verification_id, seq, native_tokens, prompt_n, cache_n) "
                "VALUES (?, ?, ?, ?, ?)",
                [(record_id, n, p.native, p.prompt_n, p.cache_n) for n, p in enumerate(probes, 1)],
            )
        got = self.get(record_id)
        assert got is not None
        return got

    def latest(self, identity: ModelIdentity) -> VerificationRecord | None:
        row = self._conn.execute(
            f"SELECT id FROM count_verifications WHERE {_MATCH} ORDER BY verified_at DESC, rowid DESC LIMIT 1",
            identity.key,
        ).fetchone()
        return None if row is None else self.get(row["id"])

    def contradict(self, request: ChatRequest) -> VerificationRecord | None:
        """Mark the latest record for the model the request ran on contradicted, if it says exact."""
        identity = request.model_identity
        latest = None if identity is None else self.latest(identity)
        if latest is None or latest.outcome != "exact":
            return None
        return self.contradict_record(latest.id, request)

    def contradict_record(self, record_id: str, request: ChatRequest) -> VerificationRecord:
        """Demote the specific passing check used for admission, even if another process verified since."""
        with self._store._tx() as tx:
            tx.execute(
                "UPDATE count_verifications SET outcome = 'contradicted', contradicted_at = ?, "
                "contradicted_turn_id = ?, contradicted_attempt_id = ? WHERE id = ? AND outcome = 'exact'",
                (_now(), request.turn_id, request.attempt_id, record_id),
            )
        got = self.get(record_id)
        assert got is not None
        return got

    def get(self, record_id: str) -> VerificationRecord | None:
        row = self._conn.execute("SELECT * FROM count_verifications WHERE id = ?", (record_id,)).fetchone()
        if row is None:
            return None
        probes = self._conn.execute(
            "SELECT native_tokens, prompt_n, cache_n FROM count_verification_probes WHERE verification_id = ? "
            "ORDER BY seq", (record_id,)).fetchall()
        return VerificationRecord(**{k: row[k] for k in row.keys() if k != "tokenizer_sha256"},
                                  probes=tuple(Probe(p["native_tokens"], p["prompt_n"], p["cache_n"]) for p in probes))
