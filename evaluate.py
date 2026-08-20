"""
Evaluation harness for the ACRN legal document classification pipeline.

Usage:
  python evaluate.py <ground_truth_json> [--output <results_json>] [--no-cache]

The ground truth JSON should contain a list of records with:
  - source_name: filename (e.g., "2026-07-18-03-43-53-144-797136_127_1.pdf")
  - expected_codes: list of codes (e.g., ["Life Sciences", "PRL"])
  - expected_exclusion: bool (optional, default False)

Example ground truth record:
  {
    "source_name": "2026-07-18-03-43-53-144-797136_127_1.pdf",
    "expected_codes": ["Life Sciences", "PRL"],
    "expected_exclusion": false
  }

Output:
  - Console report: per-doc mismatches, summary stats
  - JSON results: detailed diffs, keyed to PIPELINE_VERSION
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Optional

from main import _expand_paths
from classify import classify
from version import PIPELINE_VERSION


def _load_ground_truth(path: str) -> list[dict[str, Any]]:
    """Load ground truth JSON file."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("Ground truth JSON must be a list of records")
    for record in data:
        if "source_name" not in record:
            raise ValueError("Each record must have 'source_name'")
        if "expected_codes" not in record and "expected_exclusion" not in record:
            raise ValueError("Each record must have 'expected_codes' or 'expected_exclusion'")
        record.setdefault("expected_exclusion", False)
        record.setdefault("expected_codes", [])
    return data


def _find_input_file(source_name: str, input_dir: Path) -> Optional[Path]:
    """Find the input file by name in the input directory."""
    for ext in (".pdf", ".docx", ".html", ".htm"):
        candidate = input_dir / source_name.replace(".pdf", ext)
        if candidate.exists():
            return candidate
    return None


def _compare_codes(expected: list[str], actual: list[str]) -> dict[str, Any]:
    """Compare expected vs actual codes."""
    expected_set = set(expected)
    actual_set = set(actual)
    return {
        "missing": sorted(expected_set - actual_set),
        "extra": sorted(actual_set - expected_set),
    }


def _evaluate_one(
    record: dict[str, Any],
    input_dir: Path,
    no_cache: bool,
) -> dict[str, Any]:
    """Evaluate one document against the pipeline."""
    input_file = _find_input_file(record["source_name"], input_dir)
    if not input_file:
        return {
            "source_name": record["source_name"],
            "error": f"Input file not found in {input_dir}",
        }

    print(f"Evaluating {record['source_name']}...")

    # Run the pipeline
    from ingest import ingest
    from preprocess import preprocess
    from validate import validate

    validation = validate(str(input_file))
    if not validation.is_valid:
        return {
            "source_name": record["source_name"],
            "error": f"Validation failed: {validation.errors}",
        }

    ingest_result = ingest(str(input_file))
    if not ingest_result:
        return {
            "source_name": record["source_name"],
            "error": "Ingestion failed",
        }

    text = ingest_result.markdown
    text = preprocess(text)

    result = classify(text, source_name=record["source_name"])
    if result.error:
        return {
            "source_name": record["source_name"],
            "error": f"Classification failed: {result.error}",
        }

    # Compare to ground truth
    expected_codes = record["expected_codes"]
    expected_exclusion = record["expected_exclusion"]
    actual_codes = result.allocated_codes
    actual_exclusion = result.exclusion_triggered


    code_diff = _compare_codes(expected_codes, actual_codes)
    exclusion_mismatch = expected_exclusion != actual_exclusion

    return {
        "source_name": record["source_name"],
        "pipeline_version": PIPELINE_VERSION,
        "expected_codes": expected_codes,
        "expected_exclusion": expected_exclusion,
        "actual_codes": actual_codes,
        "actual_exclusion": actual_exclusion,
        "code_diff": code_diff,
        "exclusion_mismatch": exclusion_mismatch,
        "confidence": result.confidence,
        "confidence_score": result.confidence_score,
        "classification_stage": result.classification_stage,
        "flagged_for_review": result.flagged_for_review,
        "validation_passed": result.validation_passed,
        "error": None,
    }


def _print_report(results: list[dict[str, Any]]) -> None:
    """Print console report."""
    total = len(results)
    errors = sum(1 for r in results if r.get("error"))
    mismatches = sum(
        1 for r in results
        if not r.get("error") and (r["code_diff"]["missing"] or r["code_diff"]["extra"] or r["exclusion_mismatch"])
    )
    exact_matches = total - errors - mismatches

    print(f"Evaluation Report (Pipeline: {PIPELINE_VERSION})")
    print("=" * 60)
    print(f"Total documents: {total}")
    print(f"Exact matches:   {exact_matches} ({100 * exact_matches / total:.1f}%)")
    print(f"Mismatches:      {mismatches}")
    print(f"Errors:          {errors}")
    print()

    for r in results:
        if r.get("error"):
            print(f"{r['source_name']}: ERROR - {r['error']}")
            continue
        diff = r["code_diff"]
        if diff["missing"] or diff["extra"] or r["exclusion_mismatch"]:
            print(f"{r['source_name']}: MISMATCH")
            if r["exclusion_mismatch"]:
                print(f"  Exclusion: expected={r['expected_exclusion']}, actual={r['actual_exclusion']}")
            if diff["missing"]:
                print(f"  Missing codes: {diff['missing']}")
            if diff["extra"]:
                print(f"  Extra codes:   {diff['extra']}")
            print(f"  Confidence:    {r['confidence']} ({r['confidence_score']:.0f}/100)")
            print(f"  Stage:         {r['classification_stage']}")
            if r["flagged_for_review"]:
                print("  FLAGGED FOR REVIEW")
        else:
            print(f"{r['source_name']}: EXACT MATCH")
            print(f"  Codes:         {r['actual_codes']}")
            print(f"  Confidence:    {r['confidence']} ({r['confidence_score']:.0f}/100)")


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate pipeline against ground truth")
    parser.add_argument("ground_truth", help="Path to ground truth JSON file")
    parser.add_argument("--input-dir", default="inputt", help="Directory containing input files")
    parser.add_argument("--output", help="Save evaluation results to this JSON file")
    parser.add_argument("--no-cache", action="store_true", help="Disable content-hash cache")
    args = parser.parse_args()

    ground_truth = _load_ground_truth(args.ground_truth)
    input_dir = Path(args.input_dir).expanduser().resolve()

    results = []
    for record in ground_truth:
        result = _evaluate_one(record, input_dir, args.no_cache)
        results.append(result)

    _print_report(results)

    if args.output:
        output_path = Path(args.output).expanduser().resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump({
                "pipeline_version": PIPELINE_VERSION,
                "results": results,
            }, f, indent=2)
        print(f"\nResults saved to: {output_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())