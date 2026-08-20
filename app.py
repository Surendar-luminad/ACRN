from __future__ import annotations

import base64
import gc
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, redirect, request, send_file

BASE_DIR = Path(__file__).resolve().parent 

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from validate import validate
from ingest import ingest
from preprocess import preprocess
from classify import classify, ClassificationResult
from cache import ClassificationCache
from taxonomy import TAXONOMY_PROMPT, ALLOCATION_CATEGORIES, EXCLUSION_LIST

load_dotenv()

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024  # 100 MB per upload

# Shared content-hash cache (WAL mode, thread-safe for the dev server threads).
CACHE_DB = BASE_DIR / "web_cache.db"
_cache = ClassificationCache(CACHE_DB)

SUPPORTED_EXTENSIONS = {"pdf", "docx", "html", "htm"}

# Same preprocessing defaults as main.py (stop-word stripping stays OFF).
_PREPROCESS_KWARGS = dict(
    normalize_ws=True,
    remove_page_numbers=True,
    remove_boilerplate=True,
    deduplicate_lines=True,
)


def _safe_unlink(path: str) -> None:
    """Delete a temp file, retrying on Windows handle-lock races.

    PyMuPDF/Mistral SDK components may hold a file handle open for a few
    milliseconds after the pipeline returns; on Windows an immediate unlink
    raises PermissionError and would turn a successful response into a 500.
    """
    for attempt in range(5):
        try:
            os.unlink(path)
            return
        except PermissionError:
            if attempt < 4:
                gc.collect()
                time.sleep(0.05 * (attempt + 1))
                continue
            raise


@app.route("/")
def index():
    return send_file(BASE_DIR / "index.html")


@app.route("/dashboard")
@app.route("/workspace")
def view():
    # Single-file UI: the /dashboard and /workspace screens are tabs inside
    # index.html. Redirect to the fragment so the right tab is active.
    name = request.path.lstrip("/")
    return redirect(f"/#{name}")


@app.route("/<path:path>")
def serve_static(path):
    target_path = (BASE_DIR / path).resolve()
    if not str(target_path).startswith(str(BASE_DIR.resolve())):
        return jsonify(error="Access denied"), 403
    if not target_path.exists() or not target_path.is_file():
        return jsonify(error="File not found"), 404
    return send_file(target_path)


@app.route("/api/taxonomy")
def api_taxonomy():
    return jsonify(
        prompt=TAXONOMY_PROMPT,
        stats={
            "categories": len(ALLOCATION_CATEGORIES),
            "codes": sum(len(c) for c in ALLOCATION_CATEGORIES.values()),
            "exclusion_items": len(EXCLUSION_LIST),
            "prompt_chars": len(TAXONOMY_PROMPT),
        },
    )


@app.route("/api/dashboard")
def api_dashboard():
    """Aggregate statistics over the classification cache for the dashboard tab."""
    try:
        return jsonify(_cache.stats())
    except Exception as e:
        return jsonify(error=f"Dashboard stats unavailable: {type(e).__name__}: {e}"), 500


@app.route("/api/classify", methods=["POST"])
def api_classify():
    payload = request.get_json(silent=True)
    if not payload:
        return jsonify(error="Request body must be JSON."), 400

    filename = payload.get("filename") or "document"
    ext = (payload.get("ext") or Path(filename).suffix.lstrip(".")).lower()
    if ext not in SUPPORTED_EXTENSIONS:
        return jsonify(error=f"Unsupported file type: {ext}"), 400

    b64 = payload.get("base64")
    if not b64:
        return jsonify(error="Missing 'base64' field."), 400
    try:
        raw = base64.b64decode(b64, validate=False)
    except Exception as e:
        return jsonify(error=f"Invalid base64 payload: {type(e).__name__}"), 400
    if not raw:
        return jsonify(error="Uploaded file is empty (0 bytes)."), 400

    tmp = tempfile.NamedTemporaryFile(
        delete=False, suffix="." + ("htm" if ext == "htm" else ext)
    )
    try:
        tmp.write(raw)
        tmp.close()

        # ---- Stage 1: validate ----
        validation = validate(tmp.name)
        if not validation.is_valid:
            return jsonify(
                error=validation.recommended_action(),
                validate=validation.to_dict(),
            ), 422

        # ---- Stage 2: ingest (text layer, mixed-content OCR, etc.) ----
        try:
            ingest_result = ingest(
                tmp.name,
                is_pdf_text_searchable=(
                    validation.is_pdf_text_searchable
                    if validation.file_type == "pdf" else None
                ),
                has_mixed_content=validation.has_mixed_content,
                low_text_pages=validation.low_text_pages,
                high_text_pages=validation.high_text_pages,
            )
        except Exception as e:
            return jsonify(error=f"Ingestion failed: {type(e).__name__}: {e}"), 500

        # ---- Stage 3: preprocess ----
        text_to_classify = preprocess(ingest_result.markdown, **_PREPROCESS_KWARGS)

        # ---- Stage 4: classify (with content-hash cache) ----
        cached = False
        classify_result = None
        try:
            cached_result = _cache.get(text_to_classify)
            if cached_result:
                classify_result = ClassificationResult(**cached_result)
                cached = True
            else:
                fast_only = bool(payload.get("fast_only", False))
                classify_result = classify(
                    text_to_classify,
                    cache_key=payload.get("cache_key") or "legal-classifier-v1",
                    fast_only=fast_only,
                )
                if not classify_result.error:
                    _cache.set(text_to_classify, classify_result.to_dict())
        except Exception as e:
            return jsonify(error=f"Classification failed: {type(e).__name__}: {e}"), 500

        record = {
            "source_name": filename,
            "processed_at_utc": datetime.now(timezone.utc).isoformat(),
            "cached": cached,
            "validate": validation.to_dict(),
            "ingest": ingest_result.to_dict(),
            "classify": classify_result.to_dict(),
        }
        return jsonify(record)
    finally:
        _safe_unlink(tmp.name)


@app.route("/api/cache/clear", methods=["POST", "DELETE"])
def api_cache_clear():
    """Delete all entries from the web classification cache."""
    deleted = _cache.clear()
    return jsonify({"deleted": deleted, "status": "cache cleared"})


if __name__ == "__main__":
    if not os.getenv("MISTRAL_API_KEY"):
        print("[WARN] MISTRAL_API_KEY is not set. Classification will fail "
              "until it is added to .env", file=sys.stderr)
    debug = os.getenv("ACRN_DEBUG") == "1"
    print(f"ACRN web UI: http://127.0.0.1:5000  (cache: {CACHE_DB})")
    app.run(host="127.0.0.1", port=5000, debug=debug, threaded=True)
