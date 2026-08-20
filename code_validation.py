"""
Deterministic code-set validation layer — runs AFTER the model allocates codes.

Validates the RELATIONSHIPS between the allocated codes themselves (pairing,
membership, exclusion, and category consistency), complementing verify.py's
text-aware under-labeling checks. No API call and no document text required —
pure structural validation of the code set, derived from the taxonomy and the
classification rules.

Severity model:
  - issues  : HARD — the code set is internally inconsistent (unknown codes,
              missing mandatory pairings, exclusion/codes contradiction).
              Escalation is required; if already escalated, human review.
  - warnings: SOFT — plausibly correct but worth surfacing to a human reviewer
              (missing advisory pairings, category-name mismatches).

Single entry point: `validate_codes(result, taxonomy) -> CodeValidationResult`
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class CodeValidationResult:
    passed: bool
    issues: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# Employment codes that mandate ELD (prompt rule 6: FLSA -> WH+PAY+ELD,
# FMLA -> FMLG+ELD, ADA(employment) -> ADD+ELD+EPG). SAFE/BENE/PEN/COBRA/LOR
# are intentionally NOT included — the taxonomy allocates them standalone.
ELD_EMPLOYMENT_CODES = frozenset({"WH", "PAY", "FMLG", "ADD", "EPG"})

# PSAF is only ever allocated paired with PRL in the taxonomy
# (Consumer Product Safety Act -> PRL, PSAF; NTMVSA -> PRL, PSAF).
PSAF_REQUIRES_PRL = frozenset({"PRL"})


def validate_codes(
    result: dict[str, Any],
    taxonomy: Any,
) -> CodeValidationResult:
    """
    Validate an allocated code set structurally against the taxonomy.

    Checks:
      1. Duplicate codes in the model output.
      2. Unknown codes (not in the taxonomy).
      3. Exclusion/codes contradiction (exclusion_triggered with codes).
      4. No codes and no exclusion (suspicious under-classification).
      5. Employment codes present without ELD.
      6. PSAF present without PRL.
      7. Advisory pairings (BCY+COS -> BTR, COS -> BTR, FUND -> SEC).
      8. allocated_categories missing the taxonomy's category names.

    Returns CodeValidationResult with passed (bool), issues (hard), and
    warnings (soft).
    """
    issues: list[str] = []
    warnings: list[str] = []

    codes: list[str] = result.get("allocated_codes") or []
    categories: list[str] = result.get("allocated_categories") or []
    exclusion_triggered: bool = result.get("exclusion_triggered", False)

    if not isinstance(codes, list) or not all(isinstance(c, str) for c in codes):
        issues.append("allocated_codes is not a list of strings")
        return CodeValidationResult(passed=False, issues=issues, warnings=warnings)

    valid_codes = taxonomy.all_codes()
    code_set = list(dict.fromkeys(codes))

    # 1. Duplicates
    duplicates = [c for c in code_set if codes.count(c) > 1]
    if duplicates:
        warnings.append(f"Duplicate codes in output: {duplicates}")

    # 2. Unknown codes
    unknown = [c for c in code_set if c not in valid_codes]
    if unknown:
        issues.append(f"Unknown codes (not in taxonomy): {unknown}")

    # 3. Exclusion/codes contradiction
    if exclusion_triggered and code_set:
        non_excludable = taxonomy.non_excludable_codes()
        if not any(c in non_excludable for c in code_set):
            issues.append(
                "Exclusion triggered but codes still allocated "
                "without a non-excludable topic"
            )

    # 4. Empty allocation without exclusion
    if not code_set and not exclusion_triggered:
        warnings.append(
            "No codes allocated and exclusion not triggered — "
            "check for under-classification"
        )

    # 5. Employment pairing — SOFT only. Reference results contain valid cases
    #    where employment-adjacent codes appear without ELD (e.g., FMLG alone
    #    in a tax-credit case, ADD alone); escalate/human-review on warning.
    missing_eld = [c for c in ELD_EMPLOYMENT_CODES if c in code_set and "ELD" not in code_set]
    if missing_eld:
        warnings.append(
            f"Employment code(s) {missing_eld} present without ELD — "
            f"verify no employment-law holdings are present (ELD normally "
            f"accompanies employment codes)"
        )

    # 6. PSAF pairing
    if "PSAF" in code_set and "PRL" not in code_set:
        issues.append(
            "PSAF allocated without PRL — PSAF only pairs with PRL in the "
            "taxonomy (Consumer Product Safety Act / NTMVSA)"
        )

    # 7. Advisory pairings
    if "BCY" in code_set and "COS" in code_set and "BTR" not in code_set:
        warnings.append(
            "BCY+COS without BTR — breach-of-fiduciary-duty claims in an "
            "adversary proceeding are both a corporate governance matter and "
            "a business tort (add BTR)"
        )
    if "COS" in code_set and "BTR" not in code_set:
        warnings.append(
            "COS without BTR — verify no breach-of-fiduciary-duty claim "
            "(would require BTR)"
        )
    if "FUND" in code_set and "SEC" not in code_set:
        warnings.append(
            "FUND without SEC — allowed for investment-management/IMA "
            "disputes; verify this is not a Trust-Company-only case"
        )

    # 8. Category consistency: every allocated code must have its taxonomy
    #    category name present in allocated_categories.
    expected_categories: dict[str, list[str]] = {}
    for code in code_set:
        if code in valid_codes:
            expected_categories.setdefault(taxonomy.code_category(code), []).append(code)
    provided_categories = set(categories) if categories else set()
    missing_categories = sorted(set(expected_categories) - provided_categories)
    if missing_categories:
        warnings.append(
            f"allocated_categories missing expected category name(s) for the "
            f"allocated codes: {missing_categories}"
        )

    return CodeValidationResult(
        passed=not bool(issues),
        issues=issues,
        warnings=warnings,
    )
