"""
Content-hash cache for classification results.

Stores SHA-256 hashes of extracted markdown → ClassificationResult mappings
in a local SQLite database. On re-run of the same document, the classification
is served from cache with zero API cost.

The hash is computed over PIPELINE_VERSION + "|" + markdown so that changes to
the taxonomy, the classifier prompts, or preprocessing rules invalidate stale
entries automatically (see version.py for the bump policy).

Schema:
    cache(
        content_hash TEXT PRIMARY KEY,
        result_json TEXT NOT NULL,
        classified_at TEXT NOT NULL
    )
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from version import PIPELINE_VERSION


@dataclass
class CacheEntry:
    content_hash: str
    result_json: str
    classified_at: str


class ClassificationCache:
    """SQLite-backed content-hash cache for classification results."""

    def __init__(self, db_path: str | Path):
        self._db_path = Path(db_path)
        self._local = threading.local()

    def _get_conn(self) -> sqlite3.Connection:
        if not hasattr(self._local, "conn") or self._local.conn is None:
            self._local.conn = sqlite3.connect(str(self._db_path), timeout=10)
            # WAL mode allows concurrent readers + a single writer across
            # threads (the pipeline runs a worker pool). busy_timeout makes
            # writers wait instead of failing immediately on lock contention.
            self._local.conn.execute("PRAGMA journal_mode=WAL")
            self._local.conn.execute("PRAGMA busy_timeout=5000")
            self._local.conn.execute("PRAGMA synchronous=NORMAL")
            self._local.conn.execute(
                "CREATE TABLE IF NOT EXISTS cache ("
                "  content_hash TEXT PRIMARY KEY,"
                "  result_json TEXT NOT NULL,"
                "  classified_at TEXT NOT NULL"
                ")"
            )
        return self._local.conn

    def _hash(self, markdown: str) -> str:
        return hashlib.sha256(
            f"{PIPELINE_VERSION}|{markdown}".encode("utf-8")
        ).hexdigest()

    def get(self, markdown: str) -> dict | None:
        content_hash = self._hash(markdown)
        conn = self._get_conn()
        row = conn.execute(
            "SELECT result_json FROM cache WHERE content_hash = ?",
            (content_hash,)
        ).fetchone()
        if row is None:
            return None
        return json.loads(row[0])

    def set(self, markdown: str, result: dict) -> None:
        content_hash = self._hash(markdown)
        conn = self._get_conn()
        # Retry on SQLite lock contention (worker pool writes concurrently).
        for attempt in range(3):
            try:
                conn.execute(
                    "INSERT OR REPLACE INTO cache "
                    "(content_hash, result_json, classified_at) VALUES (?, ?, ?)",
                    (content_hash, json.dumps(result),
                     datetime.now(timezone.utc).isoformat())
                )
                conn.commit()
                return
            except sqlite3.OperationalError as e:
                if "locked" in str(e).lower() and attempt < 2:
                    time.sleep(0.05 * (attempt + 1))
                    continue
                raise

    def clear(self) -> int:
        """Delete all cached entries. Returns the number of rows deleted."""
        conn = self._get_conn()
        cur = conn.execute("DELETE FROM cache")
        conn.commit()
        return cur.rowcount

    def stats(self, limit: int = 300) -> dict:
        """Aggregate statistics over cached classifications for the UI dashboard.

        Returns totals plus confidence / code distributions and recent results
        computed from the newest ``limit`` cached entries.
        """
        conn = self._get_conn()
        total = conn.execute("SELECT COUNT(*) FROM cache").fetchone()[0]
        rows = conn.execute(
            "SELECT result_json, classified_at FROM cache "
            "ORDER BY classified_at DESC LIMIT ?",
            (limit,),
        ).fetchall()

        confidence_counts = {"high": 0, "medium": 0, "low": 0}
        code_counts: dict[str, int] = {}
        category_counts: dict[str, int] = {}
        recent: list[dict] = []
        for result_json, classified_at in rows:
            try:
                result = json.loads(result_json)
            except (json.JSONDecodeError, TypeError):
                continue
            conf = result.get("confidence", "medium")
            if conf in confidence_counts:
                confidence_counts[conf] += 1
            for code in result.get("allocated_codes") or []:
                code_counts[code] = code_counts.get(code, 0) + 1
            for cat in result.get("allocated_categories") or []:
                category_counts[cat] = category_counts.get(cat, 0) + 1
            recent.append({
                "classified_at": classified_at,
                "confidence": conf,
                "confidence_score": result.get("confidence_score"),
                "allocated_codes": (result.get("allocated_codes") or [])[:3],
                "allocated_categories": (result.get("allocated_categories") or [])[:3],
                "exclusion_triggered": bool(result.get("exclusion_triggered")),
            })

        top_codes = sorted(code_counts.items(), key=lambda kv: kv[1], reverse=True)[:12]
        top_categories = sorted(
            category_counts.items(), key=lambda kv: kv[1], reverse=True
        )[:8]
        return {
            "cache_entries": total,
            "sampled": len(rows),
            "confidence_counts": confidence_counts,
            "top_codes": [{"code": c, "count": n} for c, n in top_codes],
            "top_categories": [{"category": c, "count": n} for c, n in top_categories],
            "recent": recent,
        }

    def close(self) -> None:
        if hasattr(self._local, "conn") and self._local.conn is not None:
            self._local.conn.close()
            self._local.conn = None
