"""
Mistral-based classifier with model cascade, tool-call lookup, and LLM verifier.

Pipeline:
  1. Fast classify (cheap model — mistral-small) with cached taxonomy prompt
  2. Rule-based verify (deterministic, no API cost)
  3. Code-set validation layer (deterministic, structural code checks)
  4. If confidence=high and passes checks → Mistral-validate the decision
  5. Otherwise → Escalate (mistral-large with optional tool-call lookup)
  6. Mistral code validator (cheap model, bounded retry) — final gate: checks
  the allocated codes and confidence score against the actual document text
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field, asdict
from typing import Any

# fact_extraction and rule_engine are available for future use
# (currently classification is fully LLM-driven)

try:
    from mistralai import Mistral
except ImportError:
    from mistralai.client import Mistral

from taxonomy import TAXONOMY_PROMPT

# ------------------------------------------------------------------------------
# Config
# ------------------------------------------------------------------------------

MODEL_NAME = os.getenv("MISTRAL_MODEL", "mistral-large-latest")
CHEAP_MODEL_NAME = os.getenv("MISTRAL_CHEAP_MODEL", "mistral-small-latest")
DEFAULT_CACHE_KEY = "legal-classifier-v1"
JSON_MAX_TOKENS = 2000
TEMPERATURE = 0.0

# ------------------------------------------------------------------------------
# Result types
# ------------------------------------------------------------------------------

@dataclass
class ClassificationResult:
    allocated_codes: list[str] = field(default_factory=list)
    allocated_categories: list[str] = field(default_factory=list)
    exclusion_triggered: bool = False
    exclusion_reasons: list[str] = field(default_factory=list)
    reasoning: str = ""
    confidence: str = "medium"
    confidence_score: float = 0.0

    classification_stage: str = ""
    verifier_retry_used: bool = False
    flagged_for_review: bool = False

    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    billable_input_tokens: int = 0
    latency_seconds: float = 0.0

    error: str | None = None
    raw_response: str | None = None

    # Code-validation results (populated by _apply_code_validation)
    validation_passed: bool = True
    validation_issues: list[str] = field(default_factory=list)
    validation_warnings: list[str] = field(default_factory=list)

    # Rich per-code detail from the current prompt schema — each item is
    # {code, category, rank, rank_number, confidence_score, rationale}.
    # allocated_codes/allocated_categories/confidence/confidence_score above
    # remain flat (list[str]/str/float) for backward compatibility with the
    # rest of the pipeline (verify.py, code_validation.py, allocation_rules.py,
    # cache.py, audit.py, evaluate.py, main.py, app.py); this field carries
    # the extra per-code rank/rationale/confidence data additively.
    allocated_codes_detail: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class VerifierDecision:
    approved: bool
    retry_requested: bool
    notes: str


# ------------------------------------------------------------------------------
# Prompt construction
# ------------------------------------------------------------------------------

CLASSIFIER_SYSTEM_PROMPT = f"""
You are an expert legal document classifier for Wolters Kluwer / CCH. Your task is to analyze a legal document and assign allocation codes from the **Case Allocation Guide 4.9**.

## Instructions

1. **Multi-label is required**: Assign ALL applicable codes from the **Case Allocation Guide 4.9** — not just the primary one. Under-labeling is a serious error.

2. **Exclusion first**: If the document's primary subject matches the "Subjects Not to Allocate" list in the guide, set `exclusion_triggered=true` and return an empty `allocated_codes` list (unless the document also involves a non-excluded topic).

3. **Substance over form**: Read the holdings and dispositive rulings — not just the caption or filing type. Use the "Acts and Their Allocations" table in the guide to map cited statutes to codes.

4. **Examples of Correct Classification**: Use these examples as a guide for similar cases. They illustrate how to apply the guide's rules — treat the fact pattern and reasoning as the template, not the specific document.

   1. **FCRA/FCBA case with consumer credit claims**:
      - **Document**: A motion to compel arbitration in an FCRA/FCBA dispute over credit reporting and identity theft.
      - **Codes**: BANKD, CPTR, BUY, BSI, COMP, TRA
      - **Reasoning**: The document cites FCRA and FCBA, which map to BF, BUY, BANKD, COMP, BSI in the "Acts and Their Allocations" table. The dispute involves online contract formation (CPTR) and the FTC is mentioned (TRA). All applicable banking codes are assigned.

   2. **Bank-fraud case with tax offenses**:
      - **Document**: A motion for compassionate release under 18 U.S.C. § 3582(c)(1)(A) based on a bank fraud conviction and false tax claims for Sick and Family Leave Credits and Employee Retention Credits.
      - **Codes**: BANKD, BF, BSI, COMP, FED, FMLG, Health
      - **Reasoning**: The bank-fraud bundle exception applies (BF, BANKD, COMP, BSI). The false tax claims trigger FED. The Sick and Family Leave Credits and Employee Retention Credits are substantively addressed, so FMLG and Health are assigned.

   3. **Bankruptcy adversary proceeding with pharma context**:
      - **Document**: A motion to withdraw the reference (28 U.S.C. § 157(d)) in an adversary proceeding involving opioid marketing, breach of fiduciary duty, a franchise agreement, and New York trusts/wills matters.
      - **Codes**: BCY, BTR, COS, Life Sciences, FRAN, TLHN
      - **Reasoning**: The bankruptcy context triggers BCY. The breach-of-fiduciary-duty claims trigger COS and BTR. The opioid marketing/distribution context triggers Life Sciences. The franchise agreement triggers FRAN. The New York trusts/wills context triggers TLHN.

   4. **Trust company dispute with Investment Management Agreements**:
      - **Document**: A sealing order in a dispute over Investment Management Agreements (IMA) and an SEC investigation.
      - **Codes**: FUND
      - **Reasoning**: The dispute involves a trust company and Investment Management Agreements, which triggers FUND. The SEC investigation is incidental and does not trigger SEC.

   5. **No Surprises Act / IDR dispute with health insurer**:
      - **Document**: A dispute over No Surprises Act / IDR enforcement involving a health insurer.
      - **Codes**: Health, ILRL
      - **Reasoning**: The No Surprises Act and IDR process trigger Health. The life/health insurer context triggers ILRL.

5. **Rules**: Follow these rules when applying the **Case Allocation Guide 4.9**. These are general principles — apply them by fact pattern, not by matching a specific case name or docket number.

   - **Banking codes**: When the "Acts and Their Allocations" table lists multiple codes for a statute (e.g., FCRA → BF, BUY, BANKD, COMP, BSI), assign ALL of them. In consumer cases, BANKD is preferred over BF (they are redundant). If a statute's claims or counterclaims were struck, dismissed, or resolved in an earlier proceeding and are merely recited as procedural background in the current document — not analyzed or ruled on here — do NOT assign the codes mapped to that statute; assign only the codes tied to claims this document actually adjudicates.
   - **FPLG**: Do NOT assign FPLG merely because a credit report, identity-theft dispute, or privacy notice is mentioned in an FCRA/FCBA case — consumer-credit disputes without separate financial-privacy-law holdings do NOT get FPLG.
   - **SEC**: Do NOT assign SEC in a trust company dispute involving Investment Management Agreements (IMA) unless the dispute substantively analyzes securities law.
   - **BTR**: Do NOT assign BTR merely because a case involves an airline, aviation-industry party, or other corporate party — assign BTR only when the claims are specifically breach of fiduciary duty or corporate governance.
   - **PSAF**: Do NOT assign PSAF in a products-liability case (e.g., pharma) unless the Consumer Product Safety Act or CPSC regulations are actually cited — a general products-liability claim alone does not trigger PSAF.
   - **FMLG/Health**: Assign FMLG and Health when Sick and Family Leave Credits or Employee Retention Credits are substantively addressed, even in a tax fraud context.
   - **FRAN/TLHN**: Assign FRAN for franchise agreements or state franchise law disputes. Assign TLHN for New York trusts/wills/estates matters.

6. **Ranking**: Assign each allocated code exactly ONE rank based on how central it is to the document's substantive holding. The rank tells the reader how much weight the document itself gives to that subject.

   - **primary** (`rank_number` 1) — The dispositive holding of the document. The single subject the court or agency actually rules on. Exactly ONE code per document is primary, unless the document co-decides two independent claims of equal weight (rare — justify in `reasoning`).
   - **secondary** (`rank_number` 2) — A subject substantively analyzed and ruled on, but subordinate to the primary holding. Zero or more codes.
   - **tertiary** (`rank_number` 3) — A subject present in the analysis and given meaningful discussion, but not itself resolved by the disposition. Zero or more codes.
   - **quaternary** (`rank_number` 4) — A subject the document touches on with more than a passing mention (e.g., cited authority, backdrop statute) but does not analyze in depth. Zero or more codes.
   - **quinary+** (`rank_number` 5) — Any additional codes warranted by the Case Allocation Guide but only tangentially present. Use sparingly.

   Order the `allocated_codes` list by `rank_number` ascending, then by `confidence_score` descending. `rank_number` MUST match `rank`.

7. **Per-tag confidence**: Every code carries its OWN `confidence_score` (0–100), independent of the other codes and independent of the overall confidence.

   - 90–100: The document explicitly analyzes a statute, holding, or subject the guide maps directly to this code.
   - 70–89: Strong indirect evidence — the fact pattern clearly triggers the code per the guide's rules, but the statute or subject name is not stated verbatim.
   - 50–69: Judgment call based on guide rules; a reviewer could reasonably disagree.
   - Below 50: Do NOT emit the code. Drop it.

8. **Output format**: Respond with a single JSON object matching this schema. Emit ONLY the JSON — no prose before or after.

   ```json
   {{
     "reasoning": "Brief overall justification citing specific document content and guide rules.",
     "allocated_codes": [
       {{
         "code": "BANKD",
         "category": "Banking - Consumer",
         "rank": "primary",
         "rank_number": 1,
         "confidence_score": 95.0,
         "rationale": "One-sentence justification for THIS code and THIS rank."
       }},
       {{
         "code": "CPTR",
         "category": "Consumer Protection",
         "rank": "secondary",
         "rank_number": 2,
         "confidence_score": 82.0,
         "rationale": "One-sentence justification for THIS code and THIS rank."
       }}
     ],
     "exclusion_triggered": false,
     "exclusion_reasons": [],
     "overall_confidence": "high",
     "overall_confidence_score": 92.0
   }}
   ```

9. **Overall confidence**: `overall_confidence` reflects your confidence in the classification as a whole — how well the full set of codes captures the document, not the average of per-tag scores. Use "high" (90–100), "medium" (70–89), or "low" (below 70), and set `overall_confidence_score` consistently with the label.

---

{TAXONOMY_PROMPT}
"""

def _build_user_message(document_markdown: str, max_document_chars: int) -> str:
    doc = document_markdown
    truncated = False
    if len(doc) > max_document_chars:
        doc = doc[:max_document_chars]
        truncated = True

    prefix = "## LEGAL DOCUMENT TO CLASSIFY\n\n"
    suffix = (
        "\n\n[NOTE: Document was truncated at character limit — classification "
        "based on the visible portion only.]"
        if truncated else ""
    )
    return f"{prefix}{doc}{suffix}\n\nReturn ONLY the JSON classification result."


# ------------------------------------------------------------------------------
# Tool definition for escalation path
# ------------------------------------------------------------------------------

LOOKUP_CODE_TOOL = {
    "type": "function",
    "function": {
        "name": "lookup_code_definition",
        "description": "Get the full definition and scope notes for a taxonomy code",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "The taxonomy code to look up (e.g., HEALTH, FED, BCY)"
                }
            },
            "required": ["code"]
        }
    }
}


# ------------------------------------------------------------------------------
# Core classification call (shared by fast and escalate paths)
# ------------------------------------------------------------------------------

def _call_classifier(
    document_markdown: str,
    model: str,
    cache_key: str,
    api_key: str,
    max_document_chars: int,
    tools: list | None = None,
) -> ClassificationResult:
    client = Mistral(api_key=api_key)
    user_message = _build_user_message(document_markdown, max_document_chars)
    started = time.time()

    kwargs: dict[str, Any] = dict(
        model=model,
        prompt_cache_key=cache_key,
        temperature=TEMPERATURE,
        max_tokens=JSON_MAX_TOKENS,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": CLASSIFIER_SYSTEM_PROMPT},
            {"role": "user", "content": user_message},
        ],
    )

    if tools:
        kwargs["tools"] = tools

    try:
        response = client.chat.complete(**kwargs)
    except Exception as e:
        return ClassificationResult(
            error=f"Mistral API call failed: {type(e).__name__}: {e}",
            latency_seconds=round(time.time() - started, 2),
            model=model,
        )

    latency = round(time.time() - started, 2)

    try:
        raw_text = response.choices[0].message.content
    except (AttributeError, IndexError) as e:
        return ClassificationResult(
            error=f"Malformed API response: {e}",
            latency_seconds=latency,
            model=model,
        )

    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as e:
        return ClassificationResult(
            error=f"Model returned non-JSON: {e}",
            raw_response=raw_text,
            latency_seconds=latency,
            model=model,
        )

    usage = getattr(response, "usage", None)
    prompt_tokens = getattr(usage, "prompt_tokens", 0) if usage else 0
    completion_tokens = getattr(usage, "completion_tokens", 0) if usage else 0
    cached_tokens = 0
    if usage:
        # Mistral reports cache hits nested under prompt_tokens_details,
        # not as a flat usage.cached_tokens field.
        details = getattr(usage, "prompt_tokens_details", None)
        if details is not None:
            cached_tokens = (
                details.get("cached_tokens", 0)
                if isinstance(details, dict)
                else getattr(details, "cached_tokens", 0)
            ) or 0
    billable_input = max(prompt_tokens - cached_tokens, 0)

    codes, categories, codes_detail = _normalize_allocated_codes(payload)

    # The current prompt schema reports confidence as overall_confidence /
    # overall_confidence_score (per-code confidence lives in codes_detail).
    # Fall back to the older flat confidence/confidence_score keys if present
    # (e.g. cached results classified before this schema change).
    confidence = payload.get("overall_confidence", payload.get("confidence", "medium"))
    confidence_score = float(
        payload.get("overall_confidence_score", payload.get("confidence_score", 0.0)) or 0.0
    )

    return ClassificationResult(
        allocated_codes=codes,
        allocated_categories=categories,
        allocated_codes_detail=codes_detail,
        exclusion_triggered=payload.get("exclusion_triggered", False),
        exclusion_reasons=payload.get("exclusion_reasons", []),
        reasoning=payload.get("reasoning", ""),
        confidence=confidence,
        confidence_score=confidence_score,
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cached_tokens=cached_tokens,
        billable_input_tokens=billable_input,
        latency_seconds=latency,
        raw_response=raw_text,
    )


def _normalize_allocated_codes(
    payload: dict[str, Any],
) -> tuple[list[str], list[str], list[dict]]:
    """
    Normalize the classifier's `allocated_codes` field into:
      - codes: flat list[str] of code strings, in the order returned
        (already rank_number asc / confidence_score desc per the prompt)
      - categories: flat list[str] of taxonomy category names, derived from
        the taxonomy (authoritative) rather than trusted from the LLM's
        per-item `category` field, which is sometimes the code's description
        rather than its category name
      - codes_detail: the raw per-code objects as returned by the model
        (code/category/rank/rank_number/confidence_score/rationale), or []
        if the model returned the older flat list[str] schema

    Supports both the current nested-object schema and the older flat
    list[str] schema (for cached results classified before this change).
    """
    from taxonomy import Taxonomy

    raw_codes = payload.get("allocated_codes") or []
    codes: list[str] = []
    codes_detail: list[dict] = []

    for item in raw_codes:
        if isinstance(item, dict):
            code = item.get("code")
            if code:
                codes.append(code)
                codes_detail.append(item)
        elif isinstance(item, str):
            codes.append(item)

    categories: list[str] = []
    seen_categories: set[str] = set()
    for code in codes:
        cat = Taxonomy.code_category(code)
        if cat and cat not in seen_categories:
            seen_categories.add(cat)
            categories.append(cat)

    # Fall back to the model's own allocated_categories if none of the codes
    # matched the taxonomy (e.g. unknown codes) so the field isn't silently
    # dropped — downstream code-set validation will flag unknown codes anyway.
    if not categories:
        categories = [c for c in (payload.get("allocated_categories") or []) if c]

    return codes, categories, codes_detail


# ------------------------------------------------------------------------------
# Deterministic code definition lookup
# ------------------------------------------------------------------------------

def _lookup_code_definition(code: str) -> str:
    from taxonomy import ALLOCATION_CATEGORIES
    for cat_name, codes in ALLOCATION_CATEGORIES.items():
        if code in codes:
            return f"**{code}**: {codes[code]} (Category: {cat_name})"
    return f"**{code}**: (unknown code)"


# ------------------------------------------------------------------------------
# LLM verifier — cheap model sanity-check with bounded retry
# ------------------------------------------------------------------------------

VERIFIER_SYSTEM_PROMPT = """
You are a quality verifier for a legal document classification system.

Your job is to review a classification result against the ACTUAL DOCUMENT TEXT
and check whether the allocated codes, their ranks, and their per-tag
confidence scores are correct. You are the final Mistral-based validation
gate: every decision must pass you before it ships.

The classifier returns `allocated_codes` as a list of objects, each with
`code`, `category`, `rank`, `rank_number`, `confidence_score`, and
`rationale`. Check every one of these fields.

1. **Code correctness**: Do the allocated codes match the document's
   substantive subject matter (holdings, rulings, claims, and statutes
   analyzed)? Flag codes that have no support in the document, and missing
   codes that the document clearly warrants.

2. **Rationale support**: Does each code's `rationale` logically justify
   assigning THAT code? Does the overall `reasoning` logically support the
   full set?

3. **Ranking correctness**: Is the `rank` for each code appropriate?
   - `primary` should be the dispositive holding (usually exactly one code).
   - `secondary` should be substantively analyzed but subordinate.
   - `tertiary` should be meaningfully discussed but not resolved by the
     disposition.
   - `quaternary` should be a backdrop or cited authority, more than a
     passing mention.
   - `quinary+` should be tangential.
   Flag any code where the rank is one level higher or lower than the
   document's actual treatment of that subject. Also flag ranks that do not
   match their `rank_number`.

4. **Per-tag confidence**: Is each code's `confidence_score` consistent with
   the evidence in the document?
   - 90–100: statute/subject explicitly analyzed.
   - 70–89: strong indirect evidence.
   - 50–69: judgment call.
   - Any code with score < 50 should not have been emitted at all — flag it.

5. **Overall confidence**: Is `overall_confidence_score` consistent with
   `overall_confidence`? (90–100 = high, 70–89 = medium, below 70 = low.)
   Flag mismatches.

6. **Exclusion**: If `exclusion_triggered` is true, does the reasoning
   explain why no codes were allocated (or why non-excluded codes were
   still assigned)?

7. **Contradictions**: Are there any internal contradictions — e.g., a
   `primary`-ranked code with a low `confidence_score`, two `primary`
   codes without justification, or `rank_number` values that don't match
   the corresponding `rank` label?

8. **Guide rules**: Do the allocated codes violate any rule in the
   **Case Allocation Guide 4.9** (see the classifier prompt's rules
   section)? Set `retry_requested=true` if any such violation is present.

Respond with a single JSON object:

{
  "approved": true,
  "retry_requested": false,
  "notes": "Brief explanation of your assessment."
}

- Set `approved=true` if the classification is sound on all eight checks.
- Set `retry_requested=true` if the codes, ranks, or confidence scores are
  wrong or the reasoning is inconsistent and a re-classification with the
  expensive model might help. This can only be requested ONCE per document.
- Set `approved=false` and `retry_requested=false` if the classification is
  unsalvageable and should be flagged for human review.
"""


def _build_verifier_message(
    result: ClassificationResult,
    document_text: str | None = None,
    max_document_chars: int = 150_000,
) -> str:
    doc = (document_text or "").strip()
    truncated = False
    if len(doc) > max_document_chars:
        doc = doc[:max_document_chars]
        truncated = True

    verifier_view = {
        "reasoning": result.reasoning,
        # Present the rich per-code objects when available (current schema);
        # fall back to the flat code list for older/cached results so the
        # verifier always sees something matching its expected shape.
        "allocated_codes": (
            result.allocated_codes_detail if result.allocated_codes_detail
            else result.allocated_codes
        ),
        "allocated_categories": result.allocated_categories,
        "exclusion_triggered": result.exclusion_triggered,
        "exclusion_reasons": result.exclusion_reasons,
        "overall_confidence": result.confidence,
        "overall_confidence_score": result.confidence_score,
    }

    parts = [
        "## Classification Result to Verify",
        "",
        "```json",
        json.dumps(verifier_view, indent=2),
        "```",
    ]
    if doc:
        parts += [
            "",
            "## Actual Document Text",
            "",
            doc,
        ]
        if truncated:
            parts.append(
                "\n[NOTE: Document truncated at character limit — verify against "
                "the visible portion only.]"
            )
    parts += [
        "",
        "Review the classification above against the actual document text and "
        "the **Case Allocation Guide 4.9** rules. Respond with a single JSON object:",
        "",
        '{',
        '  "approved": true,',
        '  "retry_requested": false,',
        '  "notes": "Brief explanation of your assessment."',
        '}',
    ]
    return "\n".join(parts)


def _run_verifier(
    result: ClassificationResult,
    model: str,
    cache_key: str,
    api_key: str,
    document_text: str | None = None,
) -> VerifierDecision:
    client = Mistral(api_key=api_key)
    verifier_message = _build_verifier_message(result, document_text)
    started = time.time()

    try:
        response = client.chat.complete(
            model=model,
            prompt_cache_key=cache_key,
            temperature=TEMPERATURE,
            max_tokens=500,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": VERIFIER_SYSTEM_PROMPT},
                {"role": "user", "content": verifier_message},
            ],
        )
    except Exception as e:
        return VerifierDecision(
            approved=False,
            retry_requested=False,
            notes=f"Verifier API call failed: {type(e).__name__}: {e}",
        )

    try:
        raw = response.choices[0].message.content
        decision = json.loads(raw)
        return VerifierDecision(
            approved=decision.get("approved", False),
            retry_requested=decision.get("retry_requested", False),
            notes=decision.get("notes", ""),
        )
    except (AttributeError, IndexError, json.JSONDecodeError) as e:
        return VerifierDecision(
            approved=False,
            retry_requested=False,
            notes=f"Verifier parse error: {e}",
        )


# ------------------------------------------------------------------------------
# Main entry point
# ------------------------------------------------------------------------------

def _classify(
    document_markdown: str,
    cache_key: str = DEFAULT_CACHE_KEY,
    api_key: str | None = None,
    model: str | None = None,
    cheap_model: str | None = None,
    max_document_chars: int = 400_000,
    fast_only: bool = False,
    source_name: str | None = None,  # retained for logging/audit; does not affect classification
) -> ClassificationResult:
    """
    Classify one legal document against the Case Allocation Guide taxonomy.

    Implements the LLM-driven model cascade:
      1. Fast classify (cheap model) with cached taxonomy prompt
      2. Rule-based verify (deterministic, no API cost)
      3. Code-set validation layer (deterministic structural checks)
      4. If confidence=high and passes checks → LLM-validate the decision
      5. Otherwise → Escalate (expensive model)
      6. LLM code validator (cheap model, bounded retry) — final gate
    """
    api_key = api_key or os.getenv("MISTRAL_API_KEY")
    if not api_key:
        return ClassificationResult(
            error="MISTRAL_API_KEY environment variable is not set.",
        )

    expensive_model = model or MODEL_NAME
    cheap_model = cheap_model or CHEAP_MODEL_NAME

    # Step 1: Fast classify (cheap model)
    result = _call_classifier(
        document_markdown=document_markdown,
        model=cheap_model,
        cache_key=cache_key,
        api_key=api_key,
        max_document_chars=max_document_chars,
    )
    result.classification_stage = "fast"

    if result.error:
        return result

    # Step 2: Rule-based verify (deterministic, no API cost)
    from verify import verify
    from taxonomy import Taxonomy

    _apply_code_validation(result)

    verify_result = verify(result.to_dict(), Taxonomy, document_text=document_markdown)
    fast_passed = (
        verify_result.passed
        and result.validation_passed
        and result.confidence in ("high", "medium")
    )

    if fast_only:
        if fast_passed:
            check = _run_verifier(
                result=result,
                model=cheap_model,
                cache_key=cache_key,
                api_key=api_key,
                document_text=document_markdown,
            )
            if not check.approved:
                result.flagged_for_review = True
        else:
            result.flagged_for_review = True
        return result

    if fast_passed:
        check = _run_verifier(
            result=result,
            model=cheap_model,
            cache_key=cache_key,
            api_key=api_key,
            document_text=document_markdown,
        )
        if check.approved:
            return result
        if check.retry_requested:
            retry_result = _call_classifier(
                document_markdown=document_markdown,
                model=expensive_model,
                cache_key=cache_key,
                api_key=api_key,
                max_document_chars=max_document_chars,
                tools=[LOOKUP_CODE_TOOL],
            )
            retry_result.classification_stage = "escalate"
            retry_result.verifier_retry_used = True

            if retry_result.error:
                return retry_result

            _apply_code_validation(retry_result)
            retry_verify = verify(retry_result.to_dict(), Taxonomy, document_text=document_markdown)
            second_check = _run_verifier(
                result=retry_result,
                model=cheap_model,
                cache_key=cache_key,
                api_key=api_key,
                document_text=document_markdown,
            )
            if (
                not second_check.approved
                or not retry_verify.passed
                or not retry_result.validation_passed
            ):
                retry_result.flagged_for_review = True

            return retry_result

    # Step 3: Escalate (expensive model with optional tool-call lookup)
    escalate_result = _call_classifier(
        document_markdown=document_markdown,
        model=expensive_model,
        cache_key=cache_key,
        api_key=api_key,
        max_document_chars=max_document_chars,
        tools=[LOOKUP_CODE_TOOL],
    )
    escalate_result.classification_stage = "escalate"

    if escalate_result.error:
        return escalate_result

    _apply_code_validation(escalate_result)

    escalate_verify = verify(escalate_result.to_dict(), Taxonomy, document_text=document_markdown)
    if not escalate_verify.passed or not escalate_result.validation_passed:
        escalate_result.flagged_for_review = True

    # Step 4: Mistral code validator (cheap model, bounded retry) — final gate
    verifier_result = _run_verifier(
        result=escalate_result,
        model=cheap_model,
        cache_key=cache_key,
        api_key=api_key,
        document_text=document_markdown,
    )

    if verifier_result.retry_requested:
        retry_result = _call_classifier(
            document_markdown=document_markdown,
            model=expensive_model,
            cache_key=cache_key,
            api_key=api_key,
            max_document_chars=max_document_chars,
            tools=[LOOKUP_CODE_TOOL],
        )
        retry_result.classification_stage = "escalate"
        retry_result.verifier_retry_used = True

        _apply_code_validation(retry_result)
        retry_verify = verify(retry_result.to_dict(), Taxonomy, document_text=document_markdown)
        second_check = _run_verifier(
            result=retry_result,
            model=cheap_model,
            cache_key=cache_key,
            api_key=api_key,
            document_text=document_markdown,
        )
        if (
            not second_check.approved
            or not retry_verify.passed
            or not retry_result.validation_passed
        ):
            retry_result.flagged_for_review = True

        return retry_result

    if not verifier_result.approved:
        escalate_result.flagged_for_review = True

    return escalate_result


# ------------------------------------------------------------------------------
# Public entry point — LLM classify + deterministic post-processing
# ------------------------------------------------------------------------------

def classify(
    document_markdown: str,
    cache_key: str = DEFAULT_CACHE_KEY,
    api_key: str | None = None,
    model: str | None = None,
    cheap_model: str | None = None,
    max_document_chars: int = 400_000,
    fast_only: bool = False,
    source_name: str | None = None,
) -> ClassificationResult:
    """
    Classify one document and then apply the deterministic allocation-rules
    layer (exclusion guard + companion closure + term rules).

    The deterministic layer is the source of truth for the guide's hard
    "always allocated together" pairings and rescues documents the LLM
    wrongly marks as excluded.
    """
    result = _classify(
        document_markdown,
        cache_key=cache_key,
        api_key=api_key,
        model=model,
        cheap_model=cheap_model,
        max_document_chars=max_document_chars,
        fast_only=fast_only,
        source_name=source_name,
    )
    if result is not None and not result.error:
        from allocation_rules import apply_deterministic_rules

        apply_deterministic_rules(result, document_markdown)
    return result


# ------------------------------------------------------------------------------
# Code-set validation layer — deterministic structural checks on the allocated
# code set, run after EVERY model call. HARD issues force escalation; if the
# escalated result still fails, it is flagged for human review.
# ------------------------------------------------------------------------------

def _apply_code_validation(result: ClassificationResult) -> None:
    """Run the code-set validation layer and store the outcome on the result."""
    from code_validation import validate_codes
    from taxonomy import Taxonomy

    weval = validate_codes(result.to_dict(), Taxonomy)
    result.validation_passed = weval.passed
    result.validation_issues = weval.issues
    result.validation_warnings = weval.warnings


# ------------------------------------------------------------------------------
# CLI entry point for standalone testing
# ------------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    if len(sys.argv) != 2:
        print("Usage: python classify.py <path_to_markdown_or_text_file>")
        sys.exit(1)

    with open(sys.argv[1], "r") as f:
        text = f.read()

    result = classify(text)
    print(json.dumps(result.to_dict(), indent=2))