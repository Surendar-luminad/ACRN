# ACRN — Legal Document Auto-Classification Pipeline (POC)

Validates, ingests, preprocesses, and classifies legal documents (PDF / DOCX /
HTML) against the Case Allocation Guide 4.9 taxonomy using a Mistral model
cascade (cheap model → rule-based verify → expensive model → LLM verifier).

Pipeline: `main.py` → `validate.py` → `ingest.py` → `preprocess.py` →
`classify.py` (+ `cache.py`, `taxonomy.py`, `verify.py`, `audit.py`,
`version.py`). See `ARCHITECTURE.md` and `WORKFLOW.md` for diagrams.

## Quickstart

```bash
pip install -r requirements.txt
# set MISTRAL_API_KEY in .env (see .env.example)

# Classify a folder of PDFs, 4 workers, per-file outputs + cache
python main.py /path/to/input --recursive --concurrency 4 --output-dir out
```

Key flags: `--concurrency` (default 4), `--max-cost-usd`,
`--max-escalation-rate` (graceful mid-batch halt, exit code 3),
`--audit-sample-rate` (human spot-check queue), `--fast-only`,
`--skip-classification`, `--stop-words` (A/B testing only).

## Web UI (Flask)

```bash
python app.py            # http://127.0.0.1:5000
ACRN_DEBUG=1 python app.py   # debug mode
```

Serves `acrn-classifier.html` (drag-in a folder of PDF/DOCX/HTML files) and
runs the **real pipeline server-side** for each file:

- `POST /api/classify` — validate → ingest (incl. mixed-content OCR routing)
  → preprocess → classify (Mistral cascade + rule-based verify + LLM
  verifier), with the shared `web_cache.db` content-hash cache. Files are sent
  as base64 JSON (max 100 MB per upload) and deleted after processing.
- `GET /api/taxonomy` — the canonical taxonomy prompt, shown in the UI's
  Taxonomy drawer (display-only; the backend always uses `taxonomy.py`).

The browser never calls an LLM provider directly — the original placeholder
taxonomy/Anthropic path was removed. See `app.py` for the endpoints.

## Third-Party Data Handling (read before production use)

> **Open item — must be confirmed with Mistral's terms before production.**
> This project does not, and cannot, resolve the legal/data-processing
> questions below in code.

### What leaves the local environment

| Data | Destination | Endpoint / feature |
|---|---|---|
| Full document text (preprocessed markdown) | Mistral API | `chat.complete` (classification, escalation, LLM verification) |
| Full PDF bytes (base64) — **including scanned pages only** | Mistral API | `ocr.process` (`mistral-ocr-latest`) |
| Extracted text for scanned pages | Mistral API | `ocr.process` response handling |
| Taxonomy prompt + system prompt | Mistral API | sent as system message with every call |

Nothing else is transmitted: file names, local paths, and SQLite cache data
stay local. The local SQLite cache stores preprocessed text hashes (SHA-256)
and classification results — not raw document text.

### Prompt caching / server-side retention

- All classification calls pass `prompt_cache_key`, which enables Mistral
  **prompt caching**. Cached prefixes (the system prompt + taxonomy, and for
  the verifier, the classification result JSON) are **retained server-side**
  per Mistral's caching TTL and retention policy.
- This means document-derived content (the document text itself and its
  classification) may reside on Mistral infrastructure after a call completes.
  Confirm current cache TTL, keying, and deletion options in Mistral's
  documentation/terms before running on non-public data.

### Regulated categories — BAA/DPA review required

- The sample workload includes documents allocatable to **HEALTH**
  (healthcare/medicine) and financial categories (banking, securities,
  consumer credit). These can contain regulated personal information
  (health data, financial PII).
- Before running on regulated categories in production, obtain a data
  processing agreement / BAA-equivalent from Mistral covering: data residency,
  sub-processors, retention/deletion, breach notification, and prompt-cache
  content retention. **Confirm directly with Mistral's terms — this is an
  open item, not something this repo resolves.**
- Until then, restrict this pipeline to data you are authorized to send to a
  third-party LLM/OCR provider (e.g., published court opinions).

### Operational mitigations already in the code

- `--skip-classification` / `--dry-run`: process locally without sending text.
- `--disable-ocr` (in `ingest.py`): never send PDF bytes to Mistral OCR.
- `--fast-only`: limits calls to the cheap model; no escalation.
- Content-hash cache (`cache.py`) serves repeat documents with zero API calls.
