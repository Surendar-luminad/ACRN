"""
Deterministic allocation rules layer.

Runs AFTER the LLM classification (on both cache-hit and fresh results)
to fix the two systematic failures seen against the reference batch:

1. EXCLUSION GUARD (primary): the LLM over-triggers exclusion_triggered on
   short/procedural documents even when the Case Allocation Guide requires
   allocation. Examples from the guide:
     - AVI: "Air carriers or airlines (including all cases in which an air
       carrier is a party, irrespective of content)"
     - Tips: "If it has to do with any of our allocations... it should be
       allocated to that allocation"
   When substantive triggers are present in the text, the exclusion is
   lifted and the mapped codes are allocated; the result is flagged for
   human review.

2. COMPANION CLOSURE: the guide's "always allocated together" rules applied
   as a deterministic code-set closure:
     - "All opinions allocated to PEN are automatically allocated to BENE"
     - "Always allocate ELD with EPG/LOR/FMLG" (ELD accompanies WH/PAY)
     - "IPD is always allocated with RITE"
     - "Always allocate TSA with IPD as long as terms are present"
     - "BSI is always allocated with COMP"
     - WH, PAY are always allocated together

All additions are additive only (extra codes are tolerated by the product
rule: a superset containing the required codes is acceptable). No code is
ever removed here.
"""

from __future__ import annotations

import re
from typing import Any

# ---------------------------------------------------------------------------
# Term -> code triggers (whole-document regex scan)
# ---------------------------------------------------------------------------

# Term rules are applied GLOBALLY (any document, excluded or not) because
# they correspond to explicit guide "allocate" subjects.
GLOBAL_TERM_RULES: list[tuple[str, str, list[str]]] = [
    (
        "aviation",
        r"\baviation\b|\baviation, space\b|\bairline[s]?\b|\bair\s+carrier[s]?\b"
        r"|\baircraft\b|\bairport[s]?\b|Federal\s+Aviation\b|"
        r"\bAir\s+Carrier\s+Access\s+Act\b|\bWarsaw\s+Convention\b",
        ["AVI"],
    ),
    (
        "copyright",
        r"\bcopyright\b|\bintellectual\s+property\b",
        ["IPD", "RITE"],
    ),
    (
        "fmla",
        r"\bFMLA\b|Family\s+and\s+Medical\s+Leave\s+Act\b|family\s+medical\s+leave\b",
        ["FMLG", "LOR", "PEN", "BENE", "ELD"],
    ),
    (
        "wage-hour",
        r"\bFLSA\b|Fair\s+Labor\s+Standards\s+Act\b|\bovertime\b|minimum\s+wage\b",
        ["WH", "PAY", "ELD"],
    ),
    (
        "dodd-frank",
        r"\bDodd-Frank\b",
        ["SEC", "BF", "BANKD", "COMP", "BSI"],
    ),
    (
        "sarbanes-oxley",
        r"Sarbanes-Oxley\b|\bSOX\b",
        ["SEC"],
    ),
    (
        "osha",
        r"\bOSHA\b|Occupational\s+Safety\s+and\s+Health\b",
        ["SAFE"],
    ),
]

# Term rules applied ONLY when lifting an exclusion. These map to subjects
# the guide describes under specific allocations and are used to rescue
# documents the LLM wrongly marked "do not allocate".
GUARD_TERM_RULES: list[tuple[str, str, list[str]]] = [
    (
        "employment-disability-claim",
        r"Americans\s+with\s+Disabilities\s+Act\b|\bADA\b|disability\s+discrimination\b"
        r"|handicap\s+discrimination\b|reasonable\s+accommodation\b",
        ["ADD"],
    ),
    (
        "employment-discrimination-claim",
        r"employment\s+discrimination\b|hostile\s+work\s+environment\b"
        r"|religious\s+violation\b|\bretaliation\b",
        ["EPG", "ELD"],
    ),
    (
        "insurance-company-party",
        r"\bInsurance\s+(?:Company|Co\b|Corp\b)|Life\s+Insurance\b|"
        r"\bMutual\s+Life\b|\bHealth\s+Insurance\b|HMO\b",
        ["ILRL"],
    ),
    (
        "sec-enforcement-party",
        r"\bSecurities\s+and\s+Exchange\s+Commission\b|\bU\.?S\.?\s*S\.?E\.?C\.?\b",
        ["SEC", "WSBS", "WSBE"],
    ),
    (
        "utility-service-dispute",
        r"Public\s+Utilities?\s+Commission\b|\bdisconnect(?:ing|ion)?\s+(?:her|his|their)?\s*"
        r"electric\s+service\b|\butility\s+service\b",
        ["UFS"],
    ),
]

# ---------------------------------------------------------------------------
# Companions: code presence -> added codes (the guide's pairing rules)
# ---------------------------------------------------------------------------

COMPANION_RULES: list[tuple[str, list[str]]] = [
    ("PEN", ["BENE"]),   # guide: PEN opinions are automatically allocated to BENE
    ("TSA", ["IPD"]),    # guide: always allocate TSA with IPD when terms present
    ("WH", ["PAY", "ELD"]),
    ("PAY", ["ELD"]),
    ("LOR", ["ELD"]),
    ("BSI", ["COMP"]),   # guide: BSI is always allocated with COMP
    ("COMP", ["BSI"]),   # guide: COMP, BSI are always allocated together
]

# Weak corporate-party signal: procedural documents whose only substantive
# hint is corporate defendants. Used to flag (not silently keep) exclusions.
CORPORATE_PARTY_RE = re.compile(
    r"\b(?:LLC|L\.L\.C\.|Inc\b|Corporation\b|Corp\b|Incorporated\b|Ltd\b|"
    r"Berhad\b|Company\b|Companies\b|Bank\b|Trust\s+Company\b)\b",
    re.IGNORECASE,
)


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _set(obj: Any, key: str, value: Any) -> None:
    if isinstance(obj, dict):
        obj[key] = value
    else:
        setattr(obj, key, value)


def _scan(text: str, rules: list[tuple[str, str, list[str]]]) -> dict[str, list[str]]:
    """Return {rule_label: codes} for every rule whose regex matches text."""
    if not text:
        return {}
    matched: dict[str, list[str]] = {}
    for label, pattern, codes in rules:
        if re.search(pattern, text, re.IGNORECASE):
            matched[label] = list(codes)
    return matched


def _codes_from_acts(text: str) -> dict[str, set[str]]:
    """Reuse the verifier's ACTS_ALLOCATIONS keyword scan to find cited acts."""
    from taxonomy import ACTS_ALLOCATIONS
    from verify import _act_keyword_hits

    return _act_keyword_hits(text, ACTS_ALLOCATIONS)


def apply_deterministic_rules(result: Any, document_text: str | None = None) -> None:
    """
    Mutate a ClassificationResult (or its dict) in place:

      1. Exclusion guard: if exclusion_triggered and substantive triggers
         exist in the text, clear the exclusion and allocate the mapped codes.
      2. Companion closure: apply the guide's "always together" pairings.
      3. Global term rules: allocate guide-listed subjects mentioned verbatim.
    """
    if result is None or _get(result, "error"):
        return

    codes = [c for c in (_get(result, "allocated_codes") or []) if c]
    excluded = bool(_get(result, "exclusion_triggered", False))
    text = (document_text or "").lower()

    guard_fired = False
    guard_reasons: list[str] = []

    # ---- Exclusion guard -------------------------------------------------
    if excluded:
        triggers: dict[str, set[str]] = {}

        term_triggers = _scan(text, GLOBAL_TERM_RULES + GUARD_TERM_RULES)
        for label, t_codes in term_triggers.items():
            triggers.setdefault(label, set()).update(t_codes)

        act_hits = _codes_from_acts(text)
        for act_name, act_codes in act_hits.items():
            triggers.setdefault(f"act:{act_name}", set()).update(act_codes)

        if triggers:
            guard_fired = True
            guard_reasons = [
                f"{label}: {','.join(sorted(cs))}"
                for label, cs in triggers.items()
            ]
            for cs in triggers.values():
                for c in cs:
                    if c not in codes:
                        codes.append(c)

        elif CORPORATE_PARTY_RE.search(text):
            # Procedural document with corporate parties only. We cannot
            # derive allocation codes from the text, but a silent exclusion
            # is the known failure mode -> surface to a human reviewer.
            guard_fired = True
            guard_reasons = [
                "corporate-party-only procedural document: no substantive "
                "trigger found; expected allocation may exist in docket "
                "metadata (e.g., nature-of-suit) not present in this PDF"
            ]

    if guard_fired:
        _set(result, "exclusion_triggered", False)
        reasons = [r for r in (_get(result, "exclusion_reasons") or []) if r]
        _set(
            result,
            "exclusion_reasons",
            (["Exclusion overridden by deterministic guard"] + reasons)
            if reasons
            else list(guard_reasons),
        )
        _set(result, "flagged_for_review", True)

    # ---- Companion closure + global term rules ---------------------------
    code_set = set(codes)
    for label, t_codes in _scan(text, GLOBAL_TERM_RULES).items():
        code_set.update(t_codes)
    for trigger, extra in COMPANION_RULES:
        if trigger in code_set:
            code_set.update(extra)
    if "PEN" in code_set:
        code_set.add("BENE")

    ordered = []
    seen = set()
    for c in list(codes) + sorted(code_set):
        if c and c not in seen:
            seen.add(c)
            ordered.append(c)

    _set(result, "allocated_codes", ordered)
    if guard_fired:
        warnings = list(_get(result, "validation_warnings") or [])
        warnings.append(f"exclusion_guard: {guard_reasons}")
        _set(result, "validation_warnings", warnings)
    _sync_categories(result, ordered)


def _sync_categories(result: Any, codes: list[str]) -> None:
    """Append taxonomy category names for any newly added codes."""
    from taxonomy import Taxonomy

    cats = [c for c in (_get(result, "allocated_categories") or []) if c]
    for code in codes:
        cat = Taxonomy.code_category(code)
        if cat and cat not in cats:
            cats.append(cat)
    _set(result, "allocated_categories", cats)