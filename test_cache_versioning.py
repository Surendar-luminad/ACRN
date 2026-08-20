"""
Lightweight test: cache key must include the pipeline version.

Run: python test_cache_versioning.py
No API calls, no network. Exits non-zero on failure.
"""
import os
import sys
import tempfile

import cache as cache_mod
from cache import ClassificationCache
from version import PIPELINE_VERSION


def main() -> int:
    doc = "## LEGAL DOCUMENT\n\nSome stable document text for the test."
    result = {"allocated_codes": ["GC"], "confidence": "high"}

    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "test_cache.db")
        c = ClassificationCache(db)

        c.set(doc, result)

        # 1. Same version -> hit
        hit = c.get(doc)
        assert hit is not None, "expected cache hit with current PIPELINE_VERSION"
        assert hit["allocated_codes"] == ["GC"]

        # 2. Bump version -> must miss
        old_cache_version = cache_mod.PIPELINE_VERSION
        try:
            cache_mod.PIPELINE_VERSION = "acrn-test-bumped-version"
            miss = c.get(doc)
            assert miss is None, (
                "cache hit after PIPELINE_VERSION bump — stale result would be "
                "served silently; versioning is broken"
            )
        finally:
            cache_mod.PIPELINE_VERSION = old_cache_version

        # 3. Versioned keys differ
        h1 = c._hash(doc)
        old_cache_version = cache_mod.PIPELINE_VERSION
        try:
            cache_mod.PIPELINE_VERSION = "acrn-test-bumped-version"
            h2 = c._hash(doc)
        finally:
            cache_mod.PIPELINE_VERSION = old_cache_version
        assert h1 != h2, "hashes must differ across pipeline versions"

        c.close()

    print(f"OK — PIPELINE_VERSION={PIPELINE_VERSION!r} (first 40 chars: {PIPELINE_VERSION[:40]}...)")
    print("OK — cache misses after version bump; versioning works")
    return 0


if __name__ == "__main__":
    sys.exit(main())
