from __future__ import annotations
import argparse
import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

import validate as validate_module
from validate import validate
from ingest import ingest
import ingest as ingest_module
from classify import classify
import classify as classify_module
from cache import ClassificationCache
from preprocess import preprocess
from audit import AuditQueue, eligible_for_audit

# Rough Mistral list prices per 1M tokens (input, output) — used ONLY for
# mid-run spend tracking. Update if pricing changes; the estimate is labeled
# as such in the batch summary.
_MODEL_COST_PER_M = {
    "mistral-small-latest": (0.10, 0.30),
    "mistral-large-latest": (2.00, 6.00),
}
_DEFAULT_COST_PER_M = (0.50, 1.50)

# PyMuPDF/pymupdf4llm's underlying MuPDF C library is not safely thread-
# parallel — running validate()/ingest() for multiple files concurrently
# (this script's --concurrency worker threads) has been observed to corrupt
# internal state and crash with errors like "'NoneType' object has no
# attribute 'tables'", even though each thread opens its own fitz.Document.
# Serialize just the PDF-library-touching stage; the LLM classification
# calls (the actually slow, network-bound part) still run concurrently.
_PDF_LOCK = threading.Lock()


def _estimate_classification_cost_usd(classify_result) -> float:
    """Estimate USD cost of one classification from its token usage."""
    if classify_result is None or getattr(classify_result, "error", None):
        return 0.0
    in_rate, out_rate = _MODEL_COST_PER_M.get(
        getattr(classify_result, "model", ""), _DEFAULT_COST_PER_M
    )
    billable = getattr(classify_result, "billable_input_tokens", 0) or 0
    completion = getattr(classify_result, "completion_tokens", 0) or 0
    return (billable * in_rate + completion * out_rate) / 1_000_000


class BudgetBreaker:
    """
    Mid-batch spend guard. Accumulates estimated classification cost and
    escalation rate; once a limit is exceeded, no new classifications start.
    In-flight work is allowed to finish (graceful halt).
    """

    def __init__(self, max_cost_usd: float | None, max_escalation_rate: float | None):
        self._lock = threading.Lock()
        self.max_cost_usd = max_cost_usd
        self.max_escalation_rate = max_escalation_rate
        self.total_cost_usd = 0.0
        self.processed = 0
        self.escalated = 0
        self.halted = False
        self.reason: str | None = None

    def check(self) -> bool:
        """True if another classification may start."""
        with self._lock:
            if self.halted:
                return False
            if self.max_cost_usd is not None and self.total_cost_usd >= self.max_cost_usd:
                self.halted = True
                self.reason = (
                    f"Estimated classification cost ${self.total_cost_usd:.4f} "
                    f"reached --max-cost-usd ${self.max_cost_usd:.4f}"
                )
                return False
            if (
                self.max_escalation_rate is not None
                and self.processed >= 1
                and (self.escalated / self.processed) >= self.max_escalation_rate
            ):
                self.halted = True
                self.reason = (
                    f"Escalation rate {self.escalated}/{self.processed} "
                    f"({100 * self.escalated / self.processed:.0f}%) reached "
                    f"--max-escalation-rate {self.max_escalation_rate:.2f}"
                )
                return False
            return True

    def record(self, cost_usd: float, escalated: bool) -> None:
        with self._lock:
            self.total_cost_usd += cost_usd
            self.processed += 1
            if escalated:
                self.escalated += 1

# Default preprocessing flags — can be overridden via CLI in the future.
# remove_stop_words is intentionally NOT set here: it defaults off via
# preprocess.STRIP_STOP_WORDS (negation-term stripping was a correctness bug).
_PREPROCESS_ENABLED = True
_PREPROCESS_KWARGS = dict(
    normalize_ws=True,
    remove_page_numbers=True,
    remove_boilerplate=True,
    deduplicate_lines=True,
)

load_dotenv()

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".html", ".htm"}


def _expand_paths(paths: list[str], recursive: bool) -> list[Path]:
    found: set[Path] = set()

    for raw in paths:
        p = Path(raw).expanduser().resolve()

        if not p.exists():
            print(f"[WARN] Path does not exist, skipping: {p}", file=sys.stderr)
            continue

        if p.is_file():
            if p.suffix.lower() in SUPPORTED_EXTENSIONS:
                found.add(p)
            else:
                print(f"[WARN] Unsupported file type, skipping: {p}", file=sys.stderr)
            continue

        if p.is_dir():
            iterator = p.rglob("*") if recursive else p.glob("*")
            for entry in iterator:
                if entry.is_file() and entry.suffix.lower() in SUPPORTED_EXTENSIONS:
                    found.add(entry)

    return sorted(found)


_UNSAFE_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _sanitize_filename(name: str) -> str:
    cleaned = _UNSAFE_FILENAME_CHARS.sub("_", name)
    cleaned = cleaned.rstrip(". ")
    return cleaned or "unnamed"


def _resolve_output_paths(output_dir: Path, source: Path,
                          used_names: set[str]) -> tuple[Path, Path]:
    stem = _sanitize_filename(source.stem)
    candidate = stem
    counter = 1
    while candidate in used_names:
        counter += 1
        candidate = f"{stem}__{counter}"
    used_names.add(candidate)

    return output_dir / f"{candidate}.json", output_dir / f"{candidate}.md"


def _build_result_record(file_path: Path,
                         validation, ingest_result, classify_result,
                         ingest_error: str | None = None) -> dict:
    record = {
        "source_file": str(file_path),
        "source_name": file_path.name,
        "processed_at_utc": datetime.now(timezone.utc).isoformat(),
        "validate": validation.to_dict(),
        "ingest": ingest_result.to_dict() if ingest_result else None,
        "classify": classify_result.to_dict() if classify_result else None,
    }
    if ingest_error:
        # Distinguishes "ingestion crashed" (e.g. transient OCR API failure)
        # from "ingestion succeeded but classification wasn't run" — both
        # otherwise show up as ingest: null with no explanation.
        record["ingest_error"] = ingest_error
    return record


def _save_per_file_output(json_path: Path, md_path: Path, record: dict) -> None:
    ingest_data = record.get("ingest") or {}
    markdown_text = ingest_data.get("markdown", "")

    md_path.write_text(markdown_text or "", encoding="utf-8")

    slim = json.loads(json.dumps(record))
    if slim.get("ingest") and "markdown" in slim["ingest"]:
        md = slim["ingest"]["markdown"]
        slim["ingest"]["markdown_preview"] = md[:500] + ("..." if len(md) > 500 else "")
        slim["ingest"]["markdown_length"] = len(md)
        slim["ingest"]["markdown_file"] = md_path.name
        del slim["ingest"]["markdown"]
    if slim.get("classify") and "raw_response" in slim["classify"]:
        del slim["classify"]["raw_response"]

    json_path.write_text(json.dumps(slim, indent=2), encoding="utf-8")


def _format_result(idx: int, total: int, file_path: Path,
                   validation, ingest_result, classify_result, cached: bool = False) -> str:
    lines = [
        f"\n{'=' * 70}",
        f"[{idx}/{total}] {file_path.name}",
        "=" * 70,
        "Validation:",
        f"  valid            : {validation.is_valid}",
    ]
    if validation.file_type == "pdf":
        lines.append(f"  text-searchable  : {validation.is_pdf_text_searchable}")
        lines.append(f"  pages            : {validation.page_count}")
    if validation.errors:
        lines.append(f"  errors           : {validation.errors}")
    if not validation.is_valid:
        lines.append(f"  ACTION           : {validation.recommended_action()}")
        return "\n".join(lines)

    if ingest_result is None:
        lines.append("\nIngestion: SKIPPED")
        return "\n".join(lines)

    lines.append("\nIngestion:")
    lines.append(f"  method           : {ingest_result.extraction_method}")
    lines.append(f"  markdown length  : {len(ingest_result.markdown):,} chars")
    lines.append(f"  OCR used         : {ingest_result.ocr_used}")
    lines.append(f"  latency          : {ingest_result.latency_seconds}s")

    if classify_result is None:
        lines.append("\nClassification: SKIPPED")
        return "\n".join(lines)

    lines.append("\nClassification:")
    if classify_result.error:
        lines.append(f"  ERROR            : {classify_result.error}")
        return "\n".join(lines)

    if cached:
        lines.append("  [CACHED]         : served from content-hash cache")

    lines.append(f"  stage            : {classify_result.classification_stage or 'fast'}")
    lines.append(f"  codes            : {classify_result.allocated_codes}")
    lines.append(f"  categories       : {classify_result.allocated_categories}")
    if classify_result.allocated_codes_detail:
        for item in classify_result.allocated_codes_detail:
            lines.append(
                f"    - {item.get('code', '?'):<8} "
                f"rank={item.get('rank', '?'):<10} "
                f"conf={item.get('confidence_score', '?')}  "
                f"{item.get('rationale', '')}"
            )
    lines.append(f"  exclusion        : {classify_result.exclusion_triggered}")
    lines.append(f"  confidence       : {classify_result.confidence} "
                 f"(score {classify_result.confidence_score:.0f}/100)")
    lines.append(f"  reasoning        : {classify_result.reasoning}")

    if classify_result.validation_issues or classify_result.validation_warnings:
        status = "FAIL" if not classify_result.validation_passed else "ok"
        lines.append(f"  code-validation  : {status}")
        for issue in classify_result.validation_issues:
            lines.append(f"    [issue] {issue}")
        for warning in classify_result.validation_warnings:
            lines.append(f"    [warn ] {warning}")

    if classify_result.verifier_retry_used:
        lines.append("  [retry]          : verifier requested 1 re-classification")
    if classify_result.flagged_for_review:
        lines.append("  [REVIEW]         : flagged for human review")

    lines.append("\nAPI usage:")
    lines.append(f"  prompt tokens    : {classify_result.prompt_tokens:,}")
    lines.append(f"  cached tokens    : {classify_result.cached_tokens:,}")
    lines.append(f"  billable input   : {classify_result.billable_input_tokens:,}")
    lines.append(f"  completion tokens: {classify_result.completion_tokens:,}")
    if classify_result.prompt_tokens > 0:
        pct = 100 * classify_result.cached_tokens / classify_result.prompt_tokens
        lines.append(f"  cache hit rate   : {pct:.1f}%")

    return "\n".join(lines)


def _batch_summary(records: list[dict]) -> dict:
    processed = [r for r in records
                 if r.get("classify") and not r["classify"].get("error")]
    skipped = [r for r in records if not r["validate"]["is_valid"]]
    failed = [r for r in records
              if r["validate"]["is_valid"]
              and (not r.get("classify") or r["classify"].get("error"))]

    # Confidence distribution (observability for a future calibration study)
    confidence_counts = {"high": 0, "medium": 0, "low": 0}
    for r in processed:
        conf = r["classify"].get("confidence", "medium")
        if conf not in confidence_counts:
            confidence_counts[conf] = 0
        confidence_counts[conf] += 1
    score_values = [
        r["classify"].get("confidence_score", 0.0) or 0.0 for r in processed
    ]
    avg_confidence_score = round(sum(score_values) / len(score_values), 1) if score_values else 0.0
    escalated = sum(1 for r in processed
                    if r["classify"].get("classification_stage") == "escalate")
    escalation_rate_pct = round(100 * escalated / len(processed), 2) if processed else 0.0

    total_prompt = sum(r["classify"].get("prompt_tokens", 0) for r in processed)
    total_cached = sum(r["classify"].get("cached_tokens", 0) for r in processed)
    total_billable = sum(r["classify"].get("billable_input_tokens", 0) for r in processed)
    total_completion = sum(r["classify"].get("completion_tokens", 0) for r in processed)
    total_ocr_pages = sum(
        r["ingest"].get("ocr_pages_billed", 0)
        for r in records if r.get("ingest")
    )

    from_cache = sum(1 for r in records if r.get("classify") and r["classify"].get("classified_from_cache"))
    escalated = sum(1 for r in records if r.get("classify") and r["classify"].get("classification_stage") == "escalate")
    fast_only = sum(1 for r in records if r.get("classify") and r["classify"].get("classification_stage") == "fast")
    flagged = sum(1 for r in records if r.get("classify") and r["classify"].get("flagged_for_review"))
    retried = sum(1 for r in records if r.get("classify") and r["classify"].get("verifier_retry_used"))
    validation_failed = sum(
        1 for r in processed
        if not r["classify"].get("validation_passed", True)
    )
    validation_warnings = sum(
        1 for r in processed
        if r["classify"].get("validation_warnings")
    )

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_files": len(records),
        "processed": len(processed),
        "skipped_invalid": len(skipped),
        "failed_during_process": len(failed),
        "confidence_distribution": confidence_counts,
        "avg_confidence_score": avg_confidence_score,
        "escalation_rate_pct": escalation_rate_pct,
        "pipeline_stats": {
            "from_cache": from_cache,
            "fast_only": fast_only,
            "escalated": escalated,
            "verifier_retries": retried,
            "flagged_for_review": flagged,
            "code_validation_failed": validation_failed,
            "code_validation_warnings": validation_warnings,
        },
        "tokens": {
            "prompt": total_prompt,
            "cached": total_cached,
            "billable_input": total_billable,
            "completion": total_completion,
            "cache_hit_rate_pct": round(100 * total_cached / total_prompt, 2)
            if total_prompt > 0 else 0,
        },
        "mistral_ocr": {
            "pages_billed": total_ocr_pages,
            "estimated_cost_usd": round(total_ocr_pages * 0.002, 4),
        },
    }
    return summary


def _print_batch_summary(summary: dict) -> None:
    print("\n" + "=" * 70)
    print("BATCH SUMMARY")
    print("=" * 70)
    print(f"Total files input     : {summary['total_files']}")
    print(f"Successfully processed: {summary['processed']}")
    print(f"Skipped (invalid)     : {summary['skipped_invalid']}")
    print(f"Failed during process : {summary['failed_during_process']}")
    print()
    ps = summary["pipeline_stats"]
    print(f"From cache            : {ps['from_cache']}")
    print(f"Fast classify only    : {ps['fast_only']}")
    print(f"Escalated             : {ps['escalated']}")
    print(f"Verifier retries      : {ps['verifier_retries']}")
    print(f"Flagged for review    : {ps['flagged_for_review']}")
    print(f"Code-validation fail  : {ps['code_validation_failed']}")
    print(f"Code-validation warns : {ps['code_validation_warnings']}")
    print()
    cd = summary.get("confidence_distribution", {})
    print(f"Confidence (high/med) : {cd.get('high', 0)} / {cd.get('medium', 0)}")
    print(f"Confidence (low)      : {cd.get('low', 0)}")
    print(f"Avg confidence score  : {summary.get('avg_confidence_score', 0.0)}")
    print(f"Escalation rate       : {summary.get('escalation_rate_pct', 0.0)}%")
    if "audit_sampled" in summary:
        print(f"Audit queue sampled   : {summary['audit_sampled']}")
    print()
    t = summary["tokens"]
    print(f"Total prompt tokens   : {t['prompt']:,}")
    print(f"Total cached tokens   : {t['cached']:,}")
    print(f"Total billable input  : {t['billable_input']:,}")
    print(f"Total completion      : {t['completion']:,}")
    print(f"Cache hit rate        : {t['cache_hit_rate_pct']}%")
    if summary["mistral_ocr"]["pages_billed"] > 0:
        m = summary["mistral_ocr"]
        print(f"Mistral OCR pages     : {m['pages_billed']} "
              f"(est ${m['estimated_cost_usd']})")
    if "estimated_classification_cost_usd" in summary:
        print(f"Est. classification $ : ${summary['estimated_classification_cost_usd']:.4f}")
        print(f"Est. total $          : ${summary['estimated_total_cost_usd']:.4f}")
    if summary.get("halted"):
        print(f"HALTED               : {summary.get('halt_reason')}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Legal document auto-classification POC v2 "
                    "(validate -> ingest -> classify with model cascade)."
    )
    parser.add_argument("paths", nargs="*", default=[],
                        help="Files or folders. Supported: .pdf, .docx, .html, .htm")
    parser.add_argument("--recursive", "-r", action="store_true",
                        help="Walk subfolders when a folder is given.")
    parser.add_argument("--limit", type=int, default=None,
                        help="Max number of files to process.")
    parser.add_argument("--output", "-o", default=None,
                        help="Save one combined JSON with all results here.")
    parser.add_argument("--output-dir", "-d", default=None,
                        help="Save one JSON + one MD file PER input file, "
                             "named after the source, in this folder.")
    parser.add_argument("--cache-key", default="legal-classifier-v1",
                        help="Prompt cache key (same across batch = more hits).")
    parser.add_argument("--cache-db", default=None,
                        help="Path to SQLite cache database for content-hash caching.")
    parser.add_argument("--no-cache", action="store_true",
                        help="Disable content-hash cache (still uses prompt caching).")
    parser.add_argument("--skip-classification", action="store_true",
                        help="Only validate and ingest; skip Mistral API.")
    parser.add_argument("--fast-only", action="store_true",
                        help="Skip escalation to expensive model. Only use cheap model.")
    parser.add_argument("--dry-run", action="store_true",
                        help="List files that would be processed; don't process.")
    parser.add_argument("--stop-words", action="store_true",
                        help="Enable stop-word stripping in preprocessing "
                             "(A/B testing only; defaults off).")
    parser.add_argument("--audit-sample-rate", type=float, default=0.0,
                        help="Fraction (0.0-1.0) of high-confidence, verifier-passed "
                             "results to write to the audit queue for human spot-checking. "
                             "Default 0.0 (off).")
    parser.add_argument("--audit-queue", default=None,
                        help="Path to audit queue JSONL file. Defaults to "
                             "<output-dir>/audit_queue.jsonl or ./audit_queue.jsonl.")
    parser.add_argument("--concurrency", type=int, default=4,
                        help="Worker threads for validate/ingest/classify "
                             "(respect Mistral rate limits; default 4).")
    parser.add_argument("--max-cost-usd", type=float, default=None,
                        help="Graceful halt once estimated classification spend "
                             "reaches this USD amount (in-flight docs finish; "
                             "exit code 3).")
    parser.add_argument("--max-escalation-rate", type=float, default=None,
                        help="Graceful halt once escalation rate (escalated/"
                             "processed, 0.0-1.0) reaches this value (in-flight "
                             "docs finish; exit code 3).")
    parser.add_argument("--show-taxonomy-stats", action="store_true",
                        help="Print taxonomy prompt size and exit.")
    args = parser.parse_args()

    if args.show_taxonomy_stats:
        from classify import CLASSIFIER_SYSTEM_PROMPT
        approx = len(CLASSIFIER_SYSTEM_PROMPT) // 4
        print(f"System prompt: {len(CLASSIFIER_SYSTEM_PROMPT):,} chars (~{approx:,} tokens)")
        return 0

    if not args.paths and not args.show_taxonomy_stats:
        parser.print_help()
        return 1

    files = _expand_paths(args.paths, recursive=args.recursive)
    if args.limit:
        files = files[: args.limit]

    if not files and not args.show_taxonomy_stats:
        print("No supported files found.", file=sys.stderr)
        return 1

    print(f"Found {len(files)} file(s) to process:")
    for f in files:
        print(f"  - {f}")

    if args.dry_run:
        print("\n[dry-run] Stopping. Remove --dry-run to actually process.")
        return 0

    output_dir: Path | None = None
    if args.output_dir:
        output_dir = Path(args.output_dir).expanduser().resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
        print(f"\nPer-file outputs will be written to: {output_dir}")

    # Initialize cache
    cache: ClassificationCache | None = None
    if not args.no_cache:
        cache_path = args.cache_db
        if not cache_path and output_dir:
            cache_path = str(output_dir / ".classification_cache.db")
        if cache_path:
            cache = ClassificationCache(cache_path)
            print(f"Content-hash cache: {cache_path}")

    # Initialize audit queue (observability; never changes decision logic)
    audit_queue: AuditQueue | None = None
    if args.audit_sample_rate > 0.0:
        audit_path = args.audit_queue
        if not audit_path:
            audit_path = str((output_dir or Path(".")) / "audit_queue.jsonl")
        audit_queue = AuditQueue(audit_path)
        print(f"Audit sampling: {args.audit_sample_rate:.0%} of high-confidence "
              f"results -> {audit_path}")

    used_names: set[str] = set()
    records: list[dict] = []

    preprocess_kwargs = dict(_PREPROCESS_KWARGS)
    if args.stop_words:
        preprocess_kwargs["remove_stop_words"] = True

    breaker = BudgetBreaker(
        max_cost_usd=args.max_cost_usd,
        max_escalation_rate=args.max_escalation_rate,
    )
    if args.max_cost_usd is not None or args.max_escalation_rate is not None:
        print(f"Cost circuit breaker: max_cost_usd={args.max_cost_usd}, "
              f"max_escalation_rate={args.max_escalation_rate}")

    def _process_file(file_path: Path, idx: int) -> dict | None:
        """
        One file through validate -> ingest -> preprocess -> classify.
        Returns the result record, or None if skipped (circuit breaker halt
        or invalid file). Runs in a worker thread.
        """
        if not breaker.check():
            print(f"[{idx}] HALTED — {breaker.reason}; skipping {file_path.name}",
                  file=sys.stderr)
            return None

        # validate() also opens the PDF via fitz — serialize it with ingest()
        # under the same PDF-library lock (see _PDF_LOCK comment above).
        with _PDF_LOCK:
            validation = validate(str(file_path))
        ingest_result = None
        classify_result = None
        ingest_error = None
        cached = False

        if validation.is_valid:
            # One retry — ingestion for mixed/scanned docs calls the Mistral
            # OCR API, which can fail transiently (rate limit, timeout), and
            # PyMuPDF/pymupdf4llm itself is not safely thread-parallel (see
            # _PDF_LOCK). Without the retry, a transient failure of either
            # kind silently produces an all-null record indistinguishable
            # from a real classification miss in the output JSON.
            for attempt in (1, 2):
                try:
                    with _PDF_LOCK:
                        ingest_result = ingest(
                            str(file_path),
                            is_pdf_text_searchable=(
                                validation.is_pdf_text_searchable
                                if validation.file_type == "pdf" else None
                            ),
                            has_mixed_content=validation.has_mixed_content,
                            low_text_pages=validation.low_text_pages,
                            high_text_pages=validation.high_text_pages,
                        )
                    ingest_error = None
                    break
                except Exception as e:
                    ingest_error = f"{type(e).__name__}: {e}"
                    print(f"[{idx}] Ingestion attempt {attempt} crashed on "
                          f"{file_path.name}: {ingest_error}", file=sys.stderr)
                    if attempt == 1:
                        time.sleep(2)

            if ingest_result and not args.skip_classification:
                text_to_classify = ingest_result.markdown
                if _PREPROCESS_ENABLED:
                    text_to_classify = preprocess(text_to_classify, **preprocess_kwargs)

                classify_result = None
                if cache:
                    cached_result = cache.get(text_to_classify)
                    if cached_result:
                        from classify import ClassificationResult
                        classify_result = ClassificationResult(**cached_result)
                        cached = True

                if not cached:
                    classify_result = classify(
                        text_to_classify, cache_key=args.cache_key,
                        fast_only=args.fast_only,
                    )

                # Deterministic post-processing — the source of truth for the
                # guide's hard pairing rules and the exclusion guard. Applied
                # to both cache-hit and fresh results so stored/restored
                # results always carry the corrected allocation.
                if classify_result is not None and not classify_result.error:
                    from allocation_rules import apply_deterministic_rules
                    apply_deterministic_rules(classify_result, text_to_classify)

        # Track spend + escalation for the circuit breaker
        if classify_result is not None and not classify_result.error:
            breaker.record(
                cost_usd=_estimate_classification_cost_usd(classify_result),
                escalated=classify_result.classification_stage == "escalate",
            )

        # Audit sampling: write document + classification for human spot-check.
        # Observability only — never affects escalation/verification decisions.
        if (
            audit_queue
            and classify_result
            and eligible_for_audit(classify_result)
            and audit_queue.should_sample(args.audit_sample_rate)
        ):
            audit_record = {
                "source_file": str(file_path),
                "source_name": file_path.name,
                "confidence": classify_result.confidence,
                "confidence_score": classify_result.confidence_score,
                "classification_stage": classify_result.classification_stage,
                "model": classify_result.model,
                "cached": cached,
                "allocated_codes": classify_result.allocated_codes,
                "allocated_categories": classify_result.allocated_categories,
                "exclusion_triggered": classify_result.exclusion_triggered,
                "exclusion_reasons": classify_result.exclusion_reasons,
                "reasoning": classify_result.reasoning,
                "document_markdown": (
                    ingest_result.markdown if ingest_result else ""
                ),
            }
            audit_queue.push(audit_record)

        # Cache the result if we classified and caching is enabled
        if cache and classify_result and not cached and not classify_result.error:
            text_for_cache = ingest_result.markdown
            if _PREPROCESS_ENABLED:
                text_for_cache = preprocess(text_for_cache, **preprocess_kwargs)
            cache.set(text_for_cache, classify_result.to_dict())

        # Build record
        record = _build_result_record(file_path, validation,
                                      ingest_result, classify_result,
                                      ingest_error=ingest_error)
        if cached and classify_result:
            record["classify"]["classified_from_cache"] = True
        return record

    concurrency = max(1, args.concurrency)
    completed = 0
    with ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="acrn") as pool:
        futures = {
            pool.submit(_process_file, f, i): (i, f)
            for i, f in enumerate(files, 1)
        }
        for future in as_completed(futures):
            idx, file_path = futures[future]
            completed += 1
            try:
                record = future.result()
            except Exception as e:
                print(f"[{idx}] Worker crashed on {file_path.name}: {e}",
                      file=sys.stderr)
                continue
            if record is None:
                continue

            records.append(record)
            classify_result_dict = record.get("classify")

            # Reconstruct dataclasses for the console report
            validation = validate_module.ValidationResult(**record.get("validate", {}))
            ingest_result = (
                ingest_module.IngestResult(**record["ingest"])
                if record.get("ingest") else None
            )
            classify_result = (
                classify_module.ClassificationResult(**{
                    k: v for k, v in classify_result_dict.items()
                    if k != "classified_from_cache"
                })
                if classify_result_dict else None
            )
            cached = bool(
                classify_result_dict and classify_result_dict.get("classified_from_cache")
            )
            print(_format_result(idx, len(files), file_path,
                                 validation, ingest_result, classify_result,
                                 cached=cached))

            # Save per-file output (main thread: unique names, no races)
            if output_dir is not None:
                json_path, md_path = _resolve_output_paths(
                    output_dir, file_path, used_names
                )
                try:
                    _save_per_file_output(json_path, md_path, record)
                    print(f"  saved -> {json_path.name} + {md_path.name}")
                except Exception as e:
                    print(f"  [ERROR] failed to save output for {file_path.name}: {e}",
                          file=sys.stderr)

        # In-flight futures already done by as_completed; if the breaker halted,
        # queued-but-unstarted tasks returned None via the check() above.

    # Batch summary
    summary = _batch_summary(records)
    summary["estimated_classification_cost_usd"] = round(
        breaker.total_cost_usd, 4
    )
    summary["estimated_total_cost_usd"] = round(
        breaker.total_cost_usd
        + summary.get("mistral_ocr", {}).get("estimated_cost_usd", 0.0),
        4,
    )
    if breaker.halted:
        summary["halted"] = True
        summary["halt_reason"] = breaker.reason
    if audit_queue:
        summary["audit_sampled"] = audit_queue.count
    _print_batch_summary(summary)

    if output_dir is not None:
        (output_dir / "_batch_summary.json").write_text(
            json.dumps(summary, indent=2), encoding="utf-8"
        )
        print(f"\nBatch summary saved to: {output_dir / '_batch_summary.json'}")

    if args.output:
        slim_records = []
        for r in records:
            r = json.loads(json.dumps(r))
            if r.get("ingest") and "markdown" in r["ingest"]:
                md = r["ingest"]["markdown"]
                r["ingest"]["markdown_preview"] = md[:500] + ("..." if len(md) > 500 else "")
                r["ingest"]["markdown_length"] = len(md)
                del r["ingest"]["markdown"]
            if r.get("classify") and "raw_response" in r["classify"]:
                del r["classify"]["raw_response"]
            slim_records.append(r)

        combined = {"summary": summary, "results": slim_records}
        out_path = Path(args.output).expanduser().resolve()
        if out_path.is_dir():
            out_path = out_path / "combined_results.json"

        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(combined, indent=2), encoding="utf-8")
        print(f"Combined results saved to: {out_path}")

    # Close cache
    if cache:
        cache.close()

    if breaker.halted:
        print(f"\n[STOP] Circuit breaker halted the batch: {breaker.reason}",
              file=sys.stderr)
        print(f"[STOP] Partial results written; {len(records)}/{len(files)} "
              f"files completed. Fix the trigger condition or raise the limit "
              f"and re-run.", file=sys.stderr)
        return 3

    return 0


if __name__ == "__main__":
    sys.exit(main())
