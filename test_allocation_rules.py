"""Idempotency + regression sanity checks for allocation_rules.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from allocation_rules import apply_deterministic_rules


def make_result(codes, excluded, reasons=None, text=None):
    return {
        "allocated_codes": list(codes),
        "allocated_categories": [],
        "exclusion_triggered": excluded,
        "exclusion_reasons": list(reasons or []),
        "flagged_for_review": False,
        "validation_warnings": [],
        "error": None,
    }


def test_idempotent():
    cases = [
        (["BCY"], True, ""),
        (["FUND"], False, ""),
        (["CAR"], False, "Federal Aviation Administration Authorization Act"),
        (["IPD"], False, "copyright act"),
        (["ADD", "ELD", "EPG", "FMLG"], False, "FMLA Family and Medical Leave"),
        (["ELD", "EPG", "TSA"], False, ""),
        (["ELD", "EPG", "LOR", "SEC"], False, "Dodd-Frank OSHA Sarbanes-Oxley"),
    ]
    for codes, excl, text in cases:
        r = make_result(codes, excl)
        apply_deterministic_rules(r, text)
        snapshot = dict(r)
        apply_deterministic_rules(r, text)
        assert r["allocated_codes"] == snapshot["allocated_codes"], codes
        assert r["exclusion_triggered"] == snapshot["exclusion_triggered"], codes
        assert r["allocated_categories"] == snapshot["allocated_categories"], codes


def test_exclusion_guard_keeps_true_exclusion():
    # Habeas corpus / immigration — no allocatable topic
    r = make_result([], True)
    apply_deterministic_rules(
        r,
        "Petition for Writ of Habeas Corpus dismissed as moot. "
        "28 U.S.C. 636(b)(1). ICE removal. Venezuela.",
    )
    assert r["exclusion_triggered"] is True
    assert r["allocated_codes"] == []


def test_exclusion_guard_lifts_on_aviation():
    r = make_result([], True)
    apply_deterministic_rules(
        r,
        "Stipulation and order of voluntary dismissal. "
        "Senior Aviation Counsel, Aviation, Space & Admiralty Litigation.",
    )
    assert r["exclusion_triggered"] is False
    assert "AVI" in r["allocated_codes"]
    assert r["flagged_for_review"] is True


def test_exclusion_guard_lifts_on_ada():
    r = make_result([], True)
    apply_deterministic_rules(
        r,
        "Employment discrimination, hostile work environment, "
        "Americans with Disabilities Act violation.",
    )
    assert r["exclusion_triggered"] is False
    assert "ADD" in r["allocated_codes"]


def test_exclusion_guard_lifts_on_insurance_party():
    r = make_result([], True)
    apply_deterministic_rules(
        r, "MASSACHUSETTS MUTUAL LIFE INSURANCE COMPANY, et al."
    )
    assert r["exclusion_triggered"] is False
    assert "ILRL" in r["allocated_codes"]


def test_companion_rules():
    r = make_result(["PEN", "TSA", "WH", "LOR", "BSI"], False)
    apply_deterministic_rules(r, "")
    out = set(r["allocated_codes"])
    # PEN -> BENE ; TSA -> IPD ; WH -> PAY+ELD ; LOR -> ELD ; BSI -> COMP
    assert {"BENE", "IPD", "PAY", "ELD", "COMP"} <= out
    assert "WH" in out and "LOR" in out and "TSA" in out and "PEN" in out


def test_faa_abbrev_not_aviation():
    r = make_result(["FUND"], False)
    apply_deterministic_rules(r, "Federal Arbitration Act (FAA), 9 U.S.C.")
    assert "AVI" not in r["allocated_codes"]


if __name__ == "__main__":
    import pytest

    sys.exit(pytest.main([__file__, "-v"]))