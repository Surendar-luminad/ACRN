"""
Confidence audit queue — observability only.

A configurable fraction of "high confidence, verifier passed" classifications
is written to an append-only JSONL file so humans can spot-check whether
high-confidence results are actually correct over time. This is the data
collection hook for a future calibration study; it never changes the
escalation/verification decision logic.
"""

from __future__ import annotations

import json
import random
import threading
from datetime import datetime, timezone
from pathlib import Path


class AuditQueue:
    """Append-only JSONL queue of sampled classifications for human review."""

    def __init__(self, path: str | Path):
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._count = 0

    def should_sample(self, sample_rate: float, rng: random.Random | None = None) -> bool:
        """Return True if this result should be pushed to the audit queue."""
        if sample_rate <= 0.0:
            return False
        rng = rng or random
        return rng.random() < sample_rate

    def push(self, record: dict) -> None:
        """Append one audit record. Thread-safe."""
        record = dict(record)
        record.setdefault(
            "audited_at_utc", datetime.now(timezone.utc).isoformat()
        )
        line = json.dumps(record, ensure_ascii=False)
        with self._lock:
            with open(self._path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
            self._count += 1

    @property
    def count(self) -> int:
        return self._count

    @property
    def path(self) -> Path:
        return self._path


def eligible_for_audit(classify_result) -> bool:
    """High-confidence, verifier-passed, non-error results are audit targets."""
    if classify_result is None or classify_result.error:
        return False
    if classify_result.flagged_for_review:
        return False
    return classify_result.confidence == "high"
