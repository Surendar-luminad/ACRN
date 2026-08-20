"""
Rule-based verifier for classification results.

Runs deterministic checks against a ClassificationResult — no API call.
Catches hallucinated codes, exclusion-list inconsistencies, and confidence
gating before deciding whether to escalate to the expensive model.

Single entry point: `verify(result, taxonomy) -> VerifyResult`
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class VerifyResult:
    passed: bool
    needs_escalation: bool
    issues: list[str] = field(default_factory=list)


def _act_keyword_hits(document_text: str, acts_allocations: dict) -> dict[str, set[str]]:
    """
    Scan document_text for verbatim act/statute/instrument names or their parenthetical
    abbreviations from ACTS_ALLOCATIONS (e.g. "Investment Management Agreement (IMA)").

    Returns {act_name: {code, ...}} for every act/instrument that appears in the text.
    Matches are whole-word, case-insensitive, support plurals, and allow 3+ char acronyms.
    """
    hits: dict[str, set[str]] = {}
    for act_name, info in acts_allocations.items():
        codes = info.get("codes", "")
        if not codes:
            continue

        raw_variants = [act_name]
        if "(" in act_name and ")" in act_name:
            paren = act_name[act_name.index("(") + 1: act_name.index(")")].strip()
            base = act_name[:act_name.index("(")].strip()
            raw_variants.extend([paren, base])

        variants = []
        for v in raw_variants:
            v = v.strip()
            if not v:
                continue
            variants.append(v)
            if not v.endswith("s"):
                variants.append(v + "s")

        matched = False
        for variant in variants:
            min_len = 3 if (variant.isupper() or variant.endswith("s") and len(variant) >= 4) else 4
            if len(variant) < min_len:
                continue
            pattern = r"\b" + re.escape(variant) + r"\b"
            if re.search(pattern, document_text, re.IGNORECASE):
                code_set = {c.strip() for c in codes.split(",") if c.strip()}
                hits[act_name] = code_set
                matched = True
                break

    return hits


def verify(
    result: dict,
    taxonomy: Any,
    document_text: str | None = None,
) -> VerifyResult:
    """
    Run deterministic rule-based checks against a ClassificationResult dict.

    Checks:
      1. All allocated_codes exist in the taxonomy.
      2. If exclusion_triggered, allocated_codes should be empty (or only
         non-excludable codes per taxonomy rules).
      3. Confidence must be "high" to skip escalation.
      4. (if document_text provided) Deterministic under-labeling check:
         if a known act/statute name appears verbatim in the document but
         its mapped code(s) are missing from allocated_codes, flag it.
         This does NOT rely on the classifier's self-reported confidence,
         which in practice is reported "high" almost unconditionally and
         therefore cannot be trusted as the sole escalation gate.

    Returns VerifyResult with passed (bool), needs_escalation (bool), and issues list.
    """
    issues: list[str] = []

    allocated_codes: list[str] = result.get("allocated_codes", [])
    exclusion_triggered: bool = result.get("exclusion_triggered", False)
    confidence: str = result.get("confidence", "medium")

    valid_codes = taxonomy.all_codes()
    bad_codes = [c for c in allocated_codes if c not in valid_codes]
    if bad_codes:
        issues.append(f"Unknown codes: {bad_codes}")

    if exclusion_triggered and allocated_codes:
        non_excludable = taxonomy.non_excludable_codes()
        if not any(c in non_excludable for c in allocated_codes):
            issues.append(
                "Exclusion triggered but codes still allocated "
                "without a non-excludable topic"
            )

    if exclusion_triggered and document_text:
        from taxonomy import ACTS_ALLOCATIONS

        # A document excluded as "procedural" that STILL cites a substantive
        # act/statute by name is a risk of over-exclusion: an order dismissing
        # or adjudicating a case on jurisdiction in a case whose base subject
        # has a clear mapped code should get that code, not be excluded.
        hits = _act_keyword_hits(document_text, ACTS_ALLOCATIONS)
        if hits:
            mapped = sorted({c for codes in hits.values() for c in codes})
            issues.append(
                f"Excluded, but substantive act(s)/statute(s) cited in the "
                f"document whose mapped code(s) are {mapped} — possible "
                f"over-exclusion; escalate for review"
            )

    if document_text and not exclusion_triggered:
        from taxonomy import ACTS_ALLOCATIONS

        allocated_set = set(allocated_codes)
        hits = _act_keyword_hits(document_text, ACTS_ALLOCATIONS)
        under_labeled = {
            act: sorted(codes - allocated_set)
            for act, codes in hits.items()
            if codes - allocated_set
        }
        if under_labeled:
            issues.append(
                f"Possible under-labeling — statute(s) cited in the document "
                f"whose mapped code(s) are missing from allocated_codes: {under_labeled}"
            )

    needs_escalation = bool(issues) or confidence != "high"
    return VerifyResult(passed=not bool(issues), needs_escalation=needs_escalation, issues=issues)
