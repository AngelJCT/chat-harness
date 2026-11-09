"""Plan 2026-11-08 step 1.1: the D12 set is frozen, so rows measured on different days compare. A change to
evals/factual/questions.toml fails here; a new question goes into a new file (evals/factual/README.md)."""

import hashlib
from pathlib import Path

FROZEN = "9852050cc42172321f3651886f4a20caa78dbc5147381d27d6ebc1ffb0886c3f"
SET = Path(__file__).resolve().parents[1] / "evals" / "factual" / "questions.toml"


def test_the_d12_question_set_is_unchanged():
    assert hashlib.sha256(SET.read_bytes()).hexdigest() == FROZEN, (
        "evals/factual/questions.toml changed; it is frozen for comparability. Put new questions in a new file.")
