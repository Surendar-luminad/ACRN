# ACRN — Workflow Diagram

## High-Level Pipeline

```
┌─────────────┐    ┌─────────────┐    ┌─────────────┐    ┌─────────────┐    ┌─────────────┐
│   Input     │───▶│  Validate   │───▶│   Ingest    │───▶│ Classify    │───▶│   Output    │
│  (PDF/DOCX  │    │  (Stage 1)  │    │  (Stage 2)  │    │ (Stage 3)   │    │  (.json +   │
│   /HTML)    │    │             │    │             │    │             │    │   .md)      │
└─────────────┘    └─────────────┘    └─────────────┘    └─────────────┘    └─────────────┘
```

## Detailed Pipeline Flow

```
START
  │
  ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│  CLI: main.py                                                                    │
│  - Parse args (paths, --recursive, --limit, --output, --output-dir, etc.)       │
│  - Expand file paths (glob for .pdf, .docx, .html, .htm)                         │
│  - Initialize cache (SQLite, optional)                                           │
└──────────────────────────────────────────────────────────────────────────────────┘
  │
  ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│  FOR EACH FILE:                                                                  │
└──────────────────────────────────────────────────────────────────────────────────┘
  │
  ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│  STAGE 1: VALIDATE (validate.py)                                                 │
│                                                                                  │
│  ┌─────────────┐                                                                 │
│  │ File exists? │─── NO ──▶ SKIP (error: "File does not exist")                 │
│  └──────┬──────┘                                                                 │
│         │ YES                                                                     │
│  ┌──────────────┐                                                                │
│  │ File empty?  │─── YES ──▶ SKIP (error: "File is empty")                      │
│  └──────┬───────┘                                                                │
│         │ NO                                                                      │
│         ▼                                                                         │
│  ┌─────────────────────────────────────────────────────────────┐                 │
│  │ Route by extension:                                         │                 │
│  │                                                             │                 │
│  │ .pdf ──────────────────────────────────────────────────┐   │                 │
│  │   ├─ Open with PyMuPDF (fitz)                          │   │                 │
│  │   ├─ Check: corrupted? ──▶ SKIP                        │   │                 │
│  │   ├─ Check: password-protected? ──▶ SKIP               │   │                 │
│  │   ├─ Check: zero pages? ──▶ SKIP                       │   │                 │
│  │   ├─ Sample first 10 pages, count text chars           │   │                 │
│  │   └─ is_pdf_text_searchable = (avg_chars >= 200/page)  │   │                 │
│  │                                                             │                 │
│  │ .docx ─────────────────────────────────────────────────┐   │                 │
│  │   ├─ Open with python-docx                             │   │                 │
│  │   ├─ Check: corrupted? ──▶ SKIP                        │   │                 │
│  │   └─ Check: empty paragraphs? ──▶ SKIP                 │   │                 │
│  │                                                             │                 │
│  │ .html/.htm ────────────────────────────────────────────┐   │                 │
│  │   ├─ Read file                                         │   │                 │
│  │   ├─ Check: empty? ──▶ SKIP                           │   │                 │
│  │   └─ Parse with BeautifulSoup, check text length      │   │                 │
│  └─────────────────────────────────────────────────────────────┘                 │
│         │                                                                         │
│         ▼                                                                         │
│  ValidationResult: is_valid, is_pdf_text_searchable, page_count, errors         │
└──────────────────────────────────────────────────────────────────────────────────┘
  │
  │ is_valid = False ──▶ SKIP FILE (print warning, continue to next)
  │
  │ is_valid = True
  ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│  STAGE 2: INGEST (ingest.py)                                                     │
│                                                                                  │
│  ┌─────────────────────────────────────────────────────────────┐                 │
│  │ Route by file type:                                         │                 │
│  │                                                             │                 │
│  │ HTML ──────────────────────────────────────────────────┐   │                 │
│  │   ├─ Read file                                         │   │                 │
│  │   ├─ Parse with BeautifulSoup                         │   │                 │
│  │   ├─ Remove <script>, <style>, <meta>, etc.           │   │                 │
│  │   └─ Convert to Markdown via markdownify              │   │                 │
│  │                                                             │                 │
│  │ DOCX ─────────────────────────────────────────────────┐   │                 │
│  │   ├─ Open with python-docx                            │   │                 │
│  │   └─ Extract paragraph text, join with newlines       │   │                 │
│  │                                                             │                 │
│  │ PDF (primary path — pymupdf4llm):  ───────────────────┐   │                 │
│  │   ├─ Try: pymupdf4llm.to_markdown()                  │   │                 │
│  │   ├─ Fallback: pypdf (if pymupdf4llm fails)          │   │                 │
│  │   │                                                   │   │                 │
│  │   ├─ _looks_scanned(markdown, page_count)?            │   │                 │
│  │   │   (avg_chars/page < 200)                          │   │                 │
│  │   │                                                   │   │                 │
│  │   │  NO ──▶ Return pymupdf4llm result (FREE)         │   │                 │
│  │   │                                                   │   │                 │
│  │   │  YES ──▶ Fall through to OCR:                    │   │                 │
│  │   │     ├─ Check MISTRAL_API_KEY exists               │   │                 │
│  │   │     ├─ Encode PDF as base64                       │   │                 │
│  │   │     ├─ Call Mistral OCR API                       │   │                 │
│  │   │     └─ Return OCR markdown ($0.002/page)         │   │                 │
│  │   └───────────────────────────────────────────────────┘   │                 │
│  └─────────────────────────────────────────────────────────────┘                 │
│         │                                                                         │
│         ▼                                                                         │
│  IngestResult: source_path, file_type, markdown, page_count,                    │
│                extraction_method, ocr_used, ocr_pages_billed, latency           │
└──────────────────────────────────────────────────────────────────────────────────┘
  │
  ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│  STAGE 3: PREPROCESS (preprocess.py)                                             │
│                                                                                  │
│  ┌─────────────────────────────────────────────────────────────┐                 │
│  │ Text cleaning pipeline:                                     │                 │
│  │                                                             │                 │
│  │ 1. Remove page numbers                                     │                 │
│  │    - "42", "- 5 -", "Page 1 of 10", "[42]"                 │                 │
│  │                                                             │                 │
│  │ 2. Remove legal boilerplate                                 │                 │
│  │    - Docket numbers, case numbers, filing dates            │                 │
│  │    - "NOT FOR PUBLICATION", "APPEAL FROM", etc.            │                 │
│  │                                                             │                 │
│  │ 3. Normalize whitespace                                    │                 │
│  │    - Collapse multiple spaces/tabs to single space         │                 │
│  │    - Collapse 3+ newlines to double newline                │                 │
│  │                                                             │                 │
│  │ 4. Remove stop words                                       │                 │
│  │    - "a", "an", "the", "and", "or", "in", "on", etc.      │                 │
│  │    - Keeps words that are part of proper nouns/codes       │                 │
│  │                                                             │                 │
│  │ 5. Deduplicate lines                                        │                 │
│  │    - Remove exact duplicate lines (preserving order)       │                 │
│  └─────────────────────────────────────────────────────────────┘                 │
│         │                                                                         │
│         ▼                                                                         │
│  Cleaned text for classification                                                 │
└──────────────────────────────────────────────────────────────────────────────────┘
  │
  ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│  STAGE 4: CLASSIFY (classify.py + cache.py + taxonomy.py + verify.py)           │
│                                                                                  │
│  ┌─────────────────────────────────────────────────────────────┐                 │
│  │ A. Cache Check                                              │                 │
│  │                                                             │                 │
│  │   Compute SHA-256 hash of preprocessed text                │                 │
│  │   Query SQLite cache database                              │                 │
│  │                                                             │                 │
│  │   Cache HIT ──▶ Return cached ClassificationResult (FREE) │                 │
│  │                                                             │                 │
│  │   Cache MISS ──▶ Continue to classification               │                 │
│  └─────────────────────────────────────────────────────────────┘                 │
│         │                                                                         │
│         ▼                                                                         │
│  ┌─────────────────────────────────────────────────────────────┐                 │
│  │ B. Fast Classification (cheap model)                        │                 │
│  │                                                             │                 │
│  │   Model: mistral-small-latest                               │                 │
│  │                                                             │                 │
│  │   System prompt = CLASSIFIER_SYSTEM_PROMPT + TAXONOMY       │                 │
│  │     (includes allocation categories, exclusion list,        │                 │
│  │      acts & allocations table, classification tips)         │                 │
│  │                                                             │                 │
│  │   User message = "## LEGAL DOCUMENT TO CLASSIFY\n\n{doc}"  │                 │
│  │                                                             │                 │
│  │   Response format: JSON                                     │                 │
│  │     {                                                       │                 │
│  │       "allocated_codes": ["CODE1", "CODE2"],               │                 │
│  │       "allocated_categories": ["Cat1", "Cat2"],            │                 │
│  │       "exclusion_triggered": false,                         │                 │
│  │       "exclusion_reasons": [],                              │                 │
│  │       "reasoning": "...",                                   │                 │
│  │       "confidence": "high|medium|low"                       │                 │
│  │     }                                                       │                 │
│  │                                                             │                 │
│  │   Cache key for prompt caching: "legal-classifier-v1"      │                 │
│  │   (stable system prompt = ~90% token cache hit)            │                 │
│  └─────────────────────────────────────────────────────────────┘                 │
│         │                                                                         │
│         ▼                                                                         │
│  ┌─────────────────────────────────────────────────────────────┐                 │
│  │ C. Rule-Based Verify (verify.py — NO API cost)              │                 │
│  │                                                             │                 │
│  │   Checks:                                                   │                 │
│  │   1. All allocated_codes exist in taxonomy                 │                 │
│  │   2. If exclusion_triggered, codes should be empty          │                 │
│  │      (unless non-excludable code "X" is present)           │                 │
│  │                                                             │                 │
│  │   Pass (no issues) AND confidence = "high" or "medium"     │                 │
│  │     ──▶ RETURN result (done)                                │                 │
│  │                                                             │                 │
│  │   Fail OR confidence != "high"                              │                 │
│  │     ──▶ Continue to escalation                              │                 │
│  └─────────────────────────────────────────────────────────────┘                 │
│         │                                                                         │
│         ▼                                                                         │
│  ┌─────────────────────────────────────────────────────────────┐                 │
│  │ D. Escalation (expensive model — if --fast-only, SKIP)     │                 │
│  │                                                             │                 │
│  │   Model: mistral-large-latest                               │                 │
│  │                                                             │                 │
│  │   Same prompt as fast path, but with tool definition:      │                 │
│  │     - lookup_code_definition: look up a taxonomy code      │                 │
│  │                                                             │                 │
│  │   LLM can call tool to look up code definitions            │                 │
│  │   during classification if uncertain                       │                 │
│  │                                                             │                 │
│  │   Response: JSON ClassificationResult                       │                 │
│  └─────────────────────────────────────────────────────────────┘                 │
│         │                                                                         │
│         ▼                                                                         │
│  ┌─────────────────────────────────────────────────────────────┐                 │
│  │ E. LLM Verifier (cheap model — sanity check)                │                 │
│  │                                                             │                 │
│  │   Model: mistral-small-latest                               │                 │
│  │                                                             │                 │
│  │   Checks:                                                   │                 │
│  │   1. Reasoning logically supports allocated codes          │                 │
│  │   2. Exclusion handling is consistent                       │                 │
│  │   3. Confidence level is appropriate                        │                 │
│  │   4. No contradictions in classification                   │                 │
│  │                                                             │                 │
│  │   Response: { approved, retry_requested, notes }            │                 │
│  │                                                             │                 │
│  │   approved=true ──▶ RETURN escalate_result                  │                 │
│  │                                                             │                 │
│  │   retry_requested=true ──▶ RE-CLASSIFY (max 1 retry)      │                 │
│  │     └─ If retry fails verification ──▶ flag for review     │                 │
│  │                                                             │                 │
│  │   approved=false ──▶ flag for human review                  │                 │
│  └─────────────────────────────────────────────────────────────┘                 │
│         │                                                                         │
│         ▼                                                                         │
│  ClassificationResult: codes, categories, exclusion, confidence,                 │
│                        reasoning, model, tokens, latency                         │
└──────────────────────────────────────────────────────────────────────────────────┘
  │
  ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│  STAGE 5: OUTPUT                                                                 │
│                                                                                  │
│  ┌─────────────────────────────────────────────────────────────┐                 │
│  │ Per-file outputs (if --output-dir specified):               │                 │
│  │                                                             │                 │
│  │   {filename}.json  — Full metadata + classification        │                 │
│  │   {filename}.md    — Extracted markdown text               │                 │
│  └─────────────────────────────────────────────────────────────┘                 │
│         │                                                                         │
│         ▼                                                                         │
│  ┌─────────────────────────────────────────────────────────────┐                 │
│  │ Cache store (if caching enabled):                           │                 │
│  │                                                             │                 │
│  │   content_hash → ClassificationResult (JSON)               │                 │
│  │   Stored in SQLite database                                │                 │
│  └─────────────────────────────────────────────────────────────┘                 │
│         │                                                                         │
│         ▼                                                                         │
│  ┌─────────────────────────────────────────────────────────────┐                 │
│  │ Combined output (if --output specified):                    │                 │
│  │                                                             │                 │
│  │   {                                                         │                 │
│  │     "summary": { batch stats, token usage, costs },        │                 │
│  │     "results": [ ... per-file records ... ]                 │                 │
│  │   }                                                         │                 │
│  └─────────────────────────────────────────────────────────────┘                 │
│         │                                                                         │
│         ▼                                                                         │
│  ┌─────────────────────────────────────────────────────────────┐                 │
│  │ Console output:                                             │                 │
│  │                                                             │                 │
│  │   Per-file:                                                 │                 │
│  │     - Validation status                                     │                 │
│  │     - Ingestion method + markdown length                    │                 │
│  │     - Classification codes + confidence                     │                 │
│  │     - Token usage (prompt, cached, billable, completion)    │                 │
│  │     - Cache hit rate                                        │                 │
│  │                                                             │                 │
│  │   Batch summary:                                            │                 │
│  │     - Total files / processed / skipped / failed            │                 │
│  │     - Cache hits / fast-only / escalated / retries / flagged│                 │
│  │     - Total token usage + cache hit rate                    │                 │
│  │     - Mistral OCR cost estimate                             │                 │
│  └─────────────────────────────────────────────────────────────┘                 │
└──────────────────────────────────────────────────────────────────────────────────┘
  │
  ▼
END
```

## Classification Model Cascade

```
                         ┌─────────────────────┐
                         │  Preprocessed Text   │
                         └──────────┬──────────┘
                                    │
                                    ▼
                    ┌───────────────────────────────┐
                    │  Fast Classify                │
                    │  (mistral-small-latest)       │
                    │  Cost: ~$0.001-0.003/doc      │
                    └───────────────┬───────────────┘
                                    │
                                    ▼
                    ┌───────────────────────────────┐
                    │  Rule-Based Verify            │
                    │  (NO API cost)                │
                    │  • Check codes exist          │
                    │  • Check exclusion rules      │
                    └───────────────┬───────────────┘
                                    │
                    ┌───────────────┴───────────────┐
                    │                               │
            ┌───────┴───────┐               ┌───────┴───────┐
            │   Pass AND    │               │  Fail OR      │
            │  confidence   │               │  confidence   │
            │  = high/med   │               │  != high      │
            └───────┬───────┘               └───────┬───────┘
                    │                               │
                    ▼                               ▼
            ┌───────────────┐           ┌───────────────────────┐
            │  RETURN       │           │  Escalate             │
            │  result       │           │  (mistral-large)      │
            │  (done)       │           │  Cost: ~$0.01-0.05    │
            └───────────────┘           │  + tool calls         │
                                        └───────────┬───────────┘
                                                    │
                                                    ▼
                                        ┌───────────────────────┐
                                        │  LLM Verifier         │
                                        │  (mistral-small)      │
                                        │  Sanity-check         │
                                        └───────────┬───────────┘
                                                    │
                                    ┌───────────────┴───────────────┐
                                    │                               │
                            ┌───────┴───────┐               ┌───────┴───────┐
                            │  approved     │               │  retry        │
                            │  = true       │               │  requested    │
                            └───────┬───────┘               └───────┬───────┘
                                    │                               │
                                    ▼                               ▼
                            ┌───────────────┐           ┌───────────────────┐
                            │  RETURN       │           │  Re-classify      │
                            │  result       │           │  (max 1 retry)    │
                            └───────────────┘           └─────────┬─────────┘
                                                                  │
                                                    ┌─────────────┴─────────────┐
                                                    │                           │
                                            ┌───────┴───────┐           ┌───────┴───────┐
                                            │  Retry passes │           │  Retry fails  │
                                            │  verification │           │  verification │
                                            └───────┬───────┘           └───────┬───────┘
                                                    │                           │
                                                    ▼                           ▼
                                            ┌───────────────┐           ┌───────────────┐
                                            │  RETURN       │           │  FLAG for     │
                                            │  result       │           │  human review │
                                            └───────────────┘           └───────────────┘
```

## Data Flow Diagram

```
┌─────────────────────────────────────────────────────────────────────────────────────┐
│                           ACRN Data Flow                                             │
│                                                                                     │
│  INPUT FILES                  PROCESSING                     OUTPUT FILES           │
│  ───────────                  ──────────                     ─────────────           │
│                                                                                     │
│  ┌──────────┐              ┌──────────────┐              ┌──────────────────┐       │
│  │ .pdf     │              │  validate.py │              │ {name}.json      │       │
│  │ .docx    │──── path ───▶│  Pre-flight  │              │ Metadata +       │       │
│  │ .html    │              │  checks      │              │ Results          │       │
│  └──────────┘              └──────┬───────┘              └──────────────────┘       │
│                                   │                                                  │
│                                   │ ValidationResult                                │
│                                   ▼                                                  │
│                            ┌──────────────┐              ┌──────────────────┐       │
│                            │  ingest.py   │              │ {name}.md        │       │
│                            │  Text        │── markdown ─▶│ Extracted        │       │
│                            │  extraction  │              │ text             │       │
│                            └──────┬───────┘              └──────────────────┘       │
│                                   │                                                  │
│                                   │ IngestResult                                    │
│                                   ▼                                                  │
│                            ┌──────────────┐                                         │
│                            │ preprocess.py│                                         │
│                            │ Text cleaning│                                         │
│                            └──────┬───────┘                                         │
│                                   │                                                  │
│                                   │ Cleaned text                                    │
│                                   ▼                                                  │
│                    ┌──────────────────────────────┐                                 │
│                    │  classify.py                  │                                 │
│                    │                               │    ┌──────────────────┐        │
│                    │  ┌──────────────────────┐    │    │ _batch_summary   │        │
│                    │  │ cache.py             │◀──┼───▶│ .json            │        │
│                    │  │ SHA-256 hash lookup  │    │    │ Aggregated stats │        │
│                    │  │ SQLite DB            │    │    └──────────────────┘        │
│                    │  └──────────────────────┘    │                                 │
│                    │                               │                                 │
│                    │  ┌──────────────────────┐    │                                 │
│                    │  │ taxonomy.py          │    │                                 │
│                    │  │ Allocation codes     │    │                                 │
│                    │  │ Exclusion list       │    │                                 │
│                    │  │ Acts & allocations   │    │                                 │
│                    │  └──────────────────────┘    │                                 │
│                    │                               │                                 │
│                    │  ┌──────────────────────┐    │                                 │
│                    │  │ verify.py            │    │                                 │
│                    │  │ Rule-based checks    │    │                                 │
│                    │  └──────────────────────┘    │                                 │
│                    └──────────────┬───────────────┘                                 │
│                                   │                                                  │
│                                   │ ClassificationResult                            │
│                                   ▼                                                  │
│                            ┌──────────────┐                                         │
│                            │  Output      │                                         │
│                            │  .json + .md │                                         │
│                            │  per file    │                                         │
│                            └──────────────┘                                         │
└─────────────────────────────────────────────────────────────────────────────────────┘
```

## Error Handling Flow

```
┌─────────────────────────────────────────────────────────────────────────────────────┐
│                           Error Handling                                             │
│                                                                                     │
│  VALIDATION ERRORS                                                                  │
│  ─────────────────                                                                  │
│  File not found ───────────────▶ SKIP (warning)                                    │
│  File empty ───────────────────▶ SKIP (warning)                                    │
│  PDF corrupted ────────────────▶ SKIP (error)                                      │
│  PDF password-protected ───────▶ SKIP (error)                                      │
│  PDF zero pages ───────────────▶ SKIP (error)                                      │
│  Unsupported extension ────────▶ SKIP (warning)                                    │
│                                                                                     │
│  INGESTION ERRORS                                                                   │
│  ────────────────                                                                   │
│  pymupdf4llm import error ─────▶ Fallback to pypdf                                 │
│  pymupdf4llm runtime error ────▶ Fallback to pypdf                                 │
│  pypdf import error ───────────▶ Try Mistral OCR                                   │
│  pypdf runtime error ──────────▶ Try Mistral OCR                                   │
│  Scanned PDF + no API key ─────▶ RuntimeError (abort)                              │
│  Mistral OCR failure ──────────▶ RuntimeError (abort)                              │
│                                                                                     │
│  CLASSIFICATION ERRORS                                                              │
│  ────────────────────                                                               │
│  MISTRAL_API_KEY not set ──────▶ Return error in ClassificationResult              │
│  API call failure ─────────────▶ Return error in ClassificationResult              │
│  Malformed API response ───────▶ Return error in ClassificationResult              │
│  Non-JSON response ────────────▶ Return error in ClassificationResult              │
│  Verifier API failure ─────────▶ approved=false (flagged for review)               │
│  Verifier parse error ─────────▶ approved=false (flagged for review)               │
│  Retry verification fails ─────▶ Flagged for human review                          │
│                                                                                     │
│  FLOW CONTROL                                                                       │
│  ────────────                                                                       │
│  is_valid=False ──▶ Skip file, continue to next                                    │
│  Ingest exception ──▶ Print error, continue to next                                │
│  Classification error ──▶ Record error, continue to next                           │
│  --fast-only flag ──▶ Skip escalation, flag if verification fails                  │
└─────────────────────────────────────────────────────────────────────────────────────┘
```

## Cost & Performance Model

```
┌─────────────────────────────────────────────────────────────────────────────────────┐
│                           Cost Model                                                 │
│                                                                                     │
│  INGESTION                                                                          │
│  ─────────                                                                          │
│  Text-based PDF (95%+)  ─── pymupdf4llm  ─── FREE                                  │
│  Scanned PDF (<5%)      ─── Mistral OCR   ─── $0.002/page                          │
│  DOCX                   ─── python-docx   ─── FREE                                  │
│  HTML                   ─── BeautifulSoup ─── FREE                                  │
│                                                                                     │
│  Example: 1,000 docs × 15 pages × 5% scanned = ~750 OCR pages = $1.50              │
│                                                                                     │
│  CLASSIFICATION                                                                     │
│  ──────────────                                                                     │
│  Fast classify (mistral-small)  ─── ~$0.001-0.003/doc                              │
│  Escalation (mistral-large)     ─── ~$0.01-0.05/doc                                │
│  Verifier (mistral-small)       ─── ~$0.0005-0.001/doc                             │
│                                                                                     │
│  PROMPT CACHING (Mistral API)                                                        │
│  ────────────────────────────                                                        │
│  System prompt (taxonomy) is byte-for-byte stable across calls                     │
│  Cached tokens billed at 10% of standard price (~90% savings)                      │
│  Cache blocks: 64 tokens; prompts under 64 tokens = no cache hit                   │
│  Stable content at FRONT, changing content (doc) at END                            │
│                                                                                     │
│  CONTENT-HASH CACHE (SQLite)                                                         │
│  ──────────────────────────                                                          │
│  Same preprocessed text = same SHA-256 hash = instant cache hit                    │
│  Zero API cost for re-runs of identical documents                                  │
│                                                                                     │
│  PERFORMANCE                                                                        │
│  ───────────                                                                        │
│  Validation: <0.1s per file                                                         │
│  Ingestion: 1-5s per file (OCR: 10-30s)                                            │
│  Classification: 2-10s per file (fast path)                                        │
│  Escalation: 5-20s per file                                                        │
│  Total per file: 3-30s (fast) / 10-60s (escalated)                                │
└─────────────────────────────────────────────────────────────────────────────────────┘
```

## Module Dependency Graph

```
┌─────────────────────────────────────────────────────────────────────────────────────┐
│                           Module Dependencies                                        │
│                                                                                     │
│  main.py                                                                            │
│    ├── validate.py          (Stage 1: pre-flight checks)                           │
│    ├── ingest.py            (Stage 2: text extraction)                             │
│    ├── preprocess.py        (Stage 3: text cleaning)                               │
│    ├── classify.py          (Stage 3: LLM classification)                          │
│    │     ├── taxonomy.py    (Allocation codes, exclusion list, acts)               │
│    │     └── verify.py      (Rule-based verification)                              │
│    └── cache.py             (SQLite content-hash cache)                            │
│                                                                                     │
│  External Dependencies:                                                             │
│    - PyMuPDF (fitz)              — PDF validation + text extraction                │
│    - pymupdf4llm                 — PDF to markdown conversion                      │
│    - pypdf                       — PDF fallback extraction                         │
│    - python-docx                 — DOCX extraction                                 │
│    - BeautifulSoup + markdownify — HTML extraction                                 │
│    - Mistral AI SDK              — LLM + OCR API                                   │
│    - SQLite3                     — Cache storage (stdlib)                          │
└─────────────────────────────────────────────────────────────────────────────────────┘
```
