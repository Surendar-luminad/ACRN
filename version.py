"""
Pipeline version — used to namespace the content-hash classification cache.

The cache key is SHA-256(PIPELINE_VERSION + "|" + preprocessed_text). Any change
to the taxonomy, the classifier system prompt, or the preprocessing rules must
invalidate old cached classifications, otherwise stale results are served
silently. This module derives the version from the actual content so drift is
caught automatically, plus an explicit PREPROCESS_VERSION for the cleaning rules
in preprocess.py (which are not otherwise hashable at runtime).

MIGRATION NOTE (on deploy):
  - If taxonomy.py (ALLOCATION_CATEGORIES / EXCLUSION_LIST / ACTS_ALLOCATIONS /
    TIPS), classify.py's CLASSIFIER_SYSTEM_PROMPT / VERIFIER_SYSTEM_PROMPT, or
    preprocess.py's cleaning rules change:
      1. The taxonomy/prompt hash below will change automatically (bump
         PREPROCESS_VERSION manually if preprocess.py changed), and old cache
         entries will simply miss — no action strictly required.
      2. Alternatively, delete the SQLite cache table / database file to
         force a full re-classification:
             DELETE FROM cache;  -- in the cache DB (e.g. .classification_cache.db)
  - If you intentionally want old cached results to survive a prompt tweak
    (not recommended), keep PIPELINE_VERSION unchanged.
"""

from __future__ import annotations

import hashlib

from taxonomy import TAXONOMY_PROMPT

# Bump this whenever preprocess.py cleaning rules change (page-number regex,
# boilerplate patterns, whitespace rules, stop-word flag, dedup, etc.).
PREPROCESS_VERSION = "1"

# Optional explicit override for the taxonomy data (e.g. "4.9-subset-v1").
TAXONOMY_DATA_VERSION = "4.9-subset-v1"


def _content_hash() -> str:
    """Hash the classifier prompt content so prompt/taxonomy edits invalidate cache."""
    from classify import CLASSIFIER_SYSTEM_PROMPT, VERIFIER_SYSTEM_PROMPT

    raw = "\n|||\n".join(
        [TAXONOMY_PROMPT, CLASSIFIER_SYSTEM_PROMPT, VERIFIER_SYSTEM_PROMPT]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


PIPELINE_VERSION = (
    f"acrn-p{TAXONOMY_DATA_VERSION}-pre{PREPROCESS_VERSION}-{_content_hash()}"
)
