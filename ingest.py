"""
Document ingestion v3 - pymupdf4llm primary, Mistral OCR fallback.

RATIONALE:
- Most legal PDFs (court opinions, arbitration orders, filings) have a native
  text layer. pymupdf4llm extracts that layer to clean markdown in ~1 sec/doc,
  free, no neural models loaded, no memory issues.
- The small fraction of genuinely scanned PDFs (fax images, photocopies)
  falls through to Mistral OCR API at $2/1000 pages.
- No local OCR (Docling/RapidOCR/Tesseract) — those are the source of the
  std::bad_alloc crashes and add heavy dependencies.

Cost model:
- Text-based PDFs (95%+ of the workload): free
- Scanned PDFs (< 5%): $0.002 per page via Mistral OCR
- For 1,000 documents averaging 15 pages each with 5% scanned:
  ~750 scan-pages billed = $1.50 total OCR cost

Single entry point: `ingest(file_path) -> IngestResult`
"""

from __future__ import annotations

import base64
import io
import os
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from dotenv import load_dotenv
from mistralai.client import Mistral

# Single source of truth for the scanned-text threshold (see validate.py).
# ingest.py must NOT redefine this magic number — divergent copies caused
# inconsistent scanned-vs-text routing between Stage 1 and Stage 2.
from validate import MIN_CHARS_PER_PAGE

load_dotenv()

# Result type

@dataclass
class IngestResult:
    source_path: str
    file_type: str
    markdown: str
    page_count: int | None = None
    extraction_method: str = ""      # pymupdf4llm | mistral-ocr | pypdf | bs4-markdownify | mixed
    ocr_used: bool = False
    ocr_pages_billed: int = 0        # for Mistral OCR cost tracking
    # Page-level provenance for mixed documents: which pages went through OCR
    # vs. native text extraction (1-based).
    ocr_pages: list[int] = field(default_factory=list)
    text_pages: list[int] = field(default_factory=list)
    latency_seconds: float = 0.0
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


# Primary path: pymupdf4llm (text-layer extraction to markdown)

def _ingest_pdf_pymupdf4llm(file_path: str) -> tuple[str, int]:
    """
    Extract text-layer content from a PDF as markdown using pymupdf4llm.

    Returns (markdown, page_count). If the PDF has no text layer, markdown
    will be empty or near-empty — caller must detect and fall through to OCR.
    """
    import pymupdf4llm
    import fitz  # PyMuPDF

    markdown = pymupdf4llm.to_markdown(file_path)

    # Get page count separately (pymupdf4llm doesn't return it)
    doc = fitz.open(file_path)
    page_count = doc.page_count
    doc.close()

    return markdown, page_count


# Fallback path: Mistral OCR API (for scanned PDFs only)

def _ingest_pdf_mistral_ocr(file_path: str, api_key: str) -> tuple[str, int, int]:
    """
    Send a PDF to Mistral OCR API. Returns (markdown, page_count, pages_billed).

    Uses the ocr.process endpoint with base64-encoded PDF content.
    Endpoint: https://api.mistral.ai/v1/ocr

    Cost: $2 per 1,000 pages standard, $1 per 1,000 pages via Batch API.
    """
    with open(file_path, "rb") as f:
        pdf_bytes = f.read()

    pdf_b64 = base64.b64encode(pdf_bytes).decode("utf-8")

    client = Mistral(api_key=api_key)

    # Mistral OCR SDK signature has evolved. Try current pattern:
    response = client.ocr.process(
        model="mistral-ocr-latest",
        document={
            "type": "document_url",
            "document_url": f"data:application/pdf;base64,{pdf_b64}",
        },
        include_image_base64=False,
    )

    # Response.pages is a list of OCRPageObject with .markdown attribute
    pages_md = []
    for i, page in enumerate(response.pages, 1):
        pages_md.append(f"## Page {i}\n\n{page.markdown}")

    markdown = "\n\n".join(pages_md)
    page_count = len(response.pages)

    # Usage info for cost tracking
    pages_billed = getattr(response.usage_info, "pages_processed", page_count) \
        if hasattr(response, "usage_info") else page_count

    return markdown, page_count, pages_billed


def _ingest_pdf_pages_mistral_ocr(
    file_path: str, pages_1based: list[int], api_key: str
) -> tuple[dict[int, str], int]:
    """
    OCR a SUBSET of pages (mixed-document path). Extracts the requested pages
    into a temp PDF, sends to Mistral OCR, returns {page_1based: markdown}.

    Returns (pages_md, pages_billed).
    """
    import fitz  # PyMuPDF

    src = fitz.open(file_path)
    tmp = fitz.open()
    for p in pages_1based:
        tmp.insert_pdf(src, from_page=p - 1, to_page=p - 1)
    src.close()

    buf = io.BytesIO()
    tmp.save(buf)
    tmp.close()
    pdf_b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

    client = Mistral(api_key=api_key)
    response = client.ocr.process(
        model="mistral-ocr-latest",
        document={
            "type": "document_url",
            "document_url": f"data:application/pdf;base64,{pdf_b64}",
        },
        include_image_base64=False,
    )

    pages_md: dict[int, str] = {}
    for page_no, ocr_page in zip(pages_1based, response.pages):
        pages_md[page_no] = ocr_page.markdown

    pages_billed = getattr(response.usage_info, "pages_processed", len(pages_1based)) \
        if hasattr(response, "usage_info") else len(pages_1based)

    return pages_md, pages_billed


def _ingest_pdf_mixed(
    file_path: str,
    low_text_pages: list[int],
    high_text_pages: list[int],
    api_key: str,
) -> tuple[str, int, int, list[str]]:
    """
    Mixed-document extraction: native text for the text pages, Mistral OCR for
    the scanned pages, merged back into a single markdown in page order.

    Returns (markdown, page_count, pages_billed, warnings).
    """
    import pymupdf4llm
    import fitz  # PyMuPDF

    warnings: list[str] = []

    # Native text layer per page (page_chunks keyed by 1-based page number).
    # pymupdf4llm's chunk metadata key is "page_number" (1-based), not "page" —
    # using the wrong key made every chunk collapse onto a single dict entry
    # keyed None, silently discarding all per-page text in mixed documents.
    #
    # pymupdf4llm's page_chunks extraction has also been observed to be
    # FLAKY ACROSS RUNS on the exact same file — sometimes returning full
    # per-page text, sometimes returning near-empty chunks for pages that a
    # raw fitz.get_text() call finds plenty of content on. This is not the
    # same bug as the metadata-key issue above; it recurred even after that
    # fix. So every page listed in high_text_pages gets its chunk length
    # cross-checked against raw fitz text, with a fallback to that raw text
    # whenever the chunk looks suspiciously empty — don't trust pymupdf4llm's
    # per-page output blindly.
    chunks = pymupdf4llm.to_markdown(file_path, page_chunks=True)
    chunk_by_page: dict[int, str] = {}
    for c in chunks:
        meta_page = c.get("metadata", {}).get("page_number", 0)
        chunk_by_page[meta_page] = c.get("text", "")

    doc = fitz.open(file_path)
    page_count = doc.page_count

    high_text_set = set(high_text_pages)
    MIN_CHUNK_CHARS = 50  # below this, treat the pymupdf4llm chunk as unreliable
    for page_no in high_text_set:
        chunk_text = chunk_by_page.get(page_no, "")
        if len(chunk_text.strip()) < MIN_CHUNK_CHARS:
            raw_text = doc[page_no - 1].get_text().strip()
            if len(raw_text) >= MIN_CHUNK_CHARS:
                chunk_by_page[page_no] = raw_text
                warnings.append(
                    f"pymupdf4llm returned a near-empty chunk for page {page_no} "
                    "despite validate.py finding a real text layer there; "
                    "used raw fitz text for that page instead."
                )

    doc.close()

    # OCR only the low-text pages.
    ocr_pages_md: dict[int, str] = {}
    pages_billed = 0
    if low_text_pages:
        try:
            ocr_pages_md, pages_billed = _ingest_pdf_pages_mistral_ocr(
                file_path, low_text_pages, api_key
            )
        except Exception as e:
            warnings.append(
                f"Mistral OCR failed for mixed-content pages {low_text_pages}: "
                f"{type(e).__name__}: {e}. Those pages will use the (possibly "
                "empty) text layer."
            )

    # Merge in page order. Unify on "## Page N" headers for both sources.
    sections: list[str] = []
    for page_no in range(1, page_count + 1):
        if page_no in ocr_pages_md:
            sections.append(f"## Page {page_no}\n\n{ocr_pages_md[page_no].strip()}")
        else:
            text = chunk_by_page.get(page_no, chunk_by_page.get(page_no - 1, ""))
            sections.append(f"## Page {page_no}\n\n{text.strip()}")

    return "\n\n".join(sections), page_count, pages_billed, warnings


def _ingest_pdf_fitz_text(file_path: str) -> tuple[str, int]:
    """
    Fallback: plain per-page text extraction via PyMuPDF (fitz), bypassing
    pymupdf4llm's markdown/layout heuristics entirely.

    pymupdf4llm occasionally misclassifies real body text as header/footer
    (or otherwise drops it) on documents where validate.py's raw per-page
    fitz.get_text() finds a substantial text layer. This gives ingest() a
    way to recover that text without escalating straight to Mistral OCR.
    """
    import fitz  # PyMuPDF

    doc = fitz.open(file_path)
    page_count = doc.page_count
    sections = []
    for i in range(page_count):
        text = doc[i].get_text().strip()
        if text:
            sections.append(f"## Page {i + 1}\n\n{text}")
    doc.close()
    return "\n\n".join(sections), page_count


# Fallback: pypdf (used only if pymupdf4llm is unavailable)

def _ingest_pdf_pypdf(file_path: str) -> tuple[str, int]:
    from pypdf import PdfReader

    reader = PdfReader(file_path)
    pages = []
    for i, page in enumerate(reader.pages, 1):
        text = page.extract_text() or ""
        if text.strip():
            pages.append(f"## Page {i}\n\n{text}")

    return "\n\n".join(pages), len(reader.pages)


# HTML fallback

def _ingest_html(file_path: str) -> tuple[str, None]:
    from bs4 import BeautifulSoup
    from markdownify import markdownify as md

    with open(file_path, "r", encoding="windows-1252", errors="ignore") as f:
        html = f.read()

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "meta", "link", "xml", "o:p"]):
        tag.decompose()

    markdown = md(str(soup), heading_style="ATX")
    lines = [ln.rstrip() for ln in markdown.split("\n")]
    cleaned = []
    prev_blank = False
    for ln in lines:
        if not ln.strip():
            if not prev_blank:
                cleaned.append("")
            prev_blank = True
        else:
            cleaned.append(ln)
            prev_blank = False

    return "\n".join(cleaned), None


# DOCX (uses pymupdf4llm too — it can handle docx)

def _ingest_docx(file_path: str) -> tuple[str, None]:
    """
    Simple DOCX extraction via python-docx. For richer layout you can swap
    in pymupdf4llm (which supports docx via LibreOffice conversion) or docling.
    """
    try:
        from docx import Document  # python-docx
    except ImportError:
        raise RuntimeError(
            "python-docx not installed. Run: pip install python-docx"
        )

    doc = Document(file_path)
    paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
    return "\n\n".join(paragraphs), None


# Auto-detection: is this a scanned PDF?
# Threshold lives in validate.py (MIN_CHARS_PER_PAGE) — imported at top.

def _looks_scanned(markdown: str, page_count: int | None) -> bool:
    if not page_count or page_count == 0:
        return len(markdown.strip()) < MIN_CHARS_PER_PAGE
    return len(markdown.strip()) / page_count < MIN_CHARS_PER_PAGE


# Main entry point

def ingest(
    file_path: str,
    force_ocr: bool = False,
    disable_ocr: bool = False,
    is_pdf_text_searchable: bool | None = None,
    has_mixed_content: bool = False,
    low_text_pages: list[int] | None = None,
    high_text_pages: list[int] | None = None,
    mistral_api_key: str | None = None,
) -> IngestResult:
    """
    Ingest one document. PDFs go through pymupdf4llm first; if the result
    looks like a scan (no text layer), fall through to Mistral OCR API.

    Args:
        file_path: Path to input file.
        force_ocr: Skip text-layer path and use Mistral OCR immediately.
        disable_ocr: Never call Mistral OCR (return whatever text-layer path gives).
        is_pdf_text_searchable: Authoritative scanned/text signal from Stage 1
            validation (validate.py). When provided, ingestion trusts it for
            routing instead of recomputing detection from scratch. `None` keeps
            the legacy self-detection via _looks_scanned().
        has_mixed_content: True when validation detected a text/scanned split
            within one document (see validate.py ValidationResult).
        low_text_pages: 1-based page numbers that need OCR (mixed path only).
        high_text_pages: 1-based page numbers with a native text layer.
        mistral_api_key: Override for MISTRAL_API_KEY env var.
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    ext = path.suffix.lower()
    if ext not in {".pdf", ".docx", ".html", ".htm"}:
        raise ValueError(f"Unsupported file extension: {ext}")

    file_type = "html" if ext in {".html", ".htm"} else ext.lstrip(".")
    warnings: list[str] = []
    started = time.time()

    # ----- HTML -----
    if file_type == "html":
        markdown, page_count = _ingest_html(str(path))
        return IngestResult(
            source_path=str(path), file_type="html", markdown=markdown,
            page_count=page_count, extraction_method="bs4-markdownify",
            latency_seconds=round(time.time() - started, 2), warnings=warnings,
        )

    # ----- DOCX -----
    if file_type == "docx":
        markdown, page_count = _ingest_docx(str(path))
        return IngestResult(
            source_path=str(path), file_type="docx", markdown=markdown,
            page_count=page_count, extraction_method="python-docx",
            latency_seconds=round(time.time() - started, 2), warnings=warnings,
        )

    # ----- PDF -----
    api_key = mistral_api_key or os.getenv("MISTRAL_API_KEY")

    # ---- Mixed content: per-page routing (text layer + OCR, merged) ----
    if (
        has_mixed_content
        and low_text_pages
        and not force_ocr
        and not disable_ocr
    ):
        if not api_key:
            raise RuntimeError(
                "Document has mixed text/scanned content but MISTRAL_API_KEY is "
                "not set. Provide the key to OCR the scanned pages, or pass "
                "disable_ocr=True to keep only the text-layer pages."
            )
        markdown, page_count, pages_billed, mixed_warnings = _ingest_pdf_mixed(
            str(path), low_text_pages, high_text_pages or [], api_key
        )
        warnings.extend(mixed_warnings)
        high = high_text_pages or [
            p for p in range(1, page_count + 1) if p not in low_text_pages
        ]
        return IngestResult(
            source_path=str(path), file_type="pdf", markdown=markdown,
            page_count=page_count, extraction_method="mixed",
            ocr_used=True, ocr_pages_billed=pages_billed,
            ocr_pages=list(low_text_pages), text_pages=list(high),
            latency_seconds=round(time.time() - started, 2),
            warnings=warnings,
        )

    # ---- Whole-document paths ----
    if not force_ocr:
        try:
            markdown, page_count = _ingest_pdf_pymupdf4llm(str(path))
        except ImportError:
            warnings.append("pymupdf4llm not installed; falling back to pypdf.")
            try:
                markdown, page_count = _ingest_pdf_pypdf(str(path))
            except Exception as e:
                warnings.append(f"pypdf also failed ({e}); trying Mistral OCR.")
                markdown, page_count = "", None
        except Exception as e:
            warnings.append(f"pymupdf4llm failed ({type(e).__name__}: {e}); "
                            "trying pypdf.")
            try:
                markdown, page_count = _ingest_pdf_pypdf(str(path))
            except Exception as e2:
                warnings.append(f"pypdf also failed ({e2}); trying Mistral OCR.")
                markdown, page_count = "", None

        # Routing decision. Prefer the Stage-1 validation signal when present;
        # _looks_scanned() remains only as a safety check for the case where
        # extraction unexpectedly comes back near-empty despite validation
        # saying the doc was text-searchable (a validate/ingest disagreement
        # that is itself worth surfacing as a warning).
        extraction_method = "pymupdf4llm"

        if is_pdf_text_searchable is None:
            looks_scanned = _looks_scanned(markdown, page_count)
        else:
            looks_scanned = not is_pdf_text_searchable
            if (
                is_pdf_text_searchable
                and _looks_scanned(markdown, page_count)
            ):
                # pymupdf4llm's markdown/layout heuristics dropped real content
                # that validate.py's raw per-page fitz.get_text() did find
                # (observed: it can misclassify body text as header/footer).
                # Recover via plain per-page text extraction before assuming
                # the doc is scanned and escalating to paid OCR.
                warnings.append(
                    "DISAGREEMENT: validation marked PDF as text-searchable but "
                    "pymupdf4llm markdown extraction produced scanned-level "
                    "content. Retrying with plain per-page text extraction."
                )
                try:
                    fallback_markdown, fallback_page_count = _ingest_pdf_fitz_text(str(path))
                except Exception as e:
                    fallback_markdown, fallback_page_count = "", page_count
                    warnings.append(
                        f"Plain-text fallback extraction failed: {type(e).__name__}: {e}"
                    )

                if not _looks_scanned(fallback_markdown, fallback_page_count):
                    markdown, page_count = fallback_markdown, fallback_page_count
                    extraction_method = "fitz-text"
                    looks_scanned = False
                else:
                    warnings.append(
                        "Plain-text fallback also produced little content; "
                        "falling through to Mistral OCR."
                    )
                    looks_scanned = True

        # If text-layer extraction produced good content, return it
        if not looks_scanned or disable_ocr:
            text_pages = list(high_text_pages) if high_text_pages else None
            return IngestResult(
                source_path=str(path), file_type="pdf", markdown=markdown,
                page_count=page_count, extraction_method=extraction_method,
                ocr_used=False,
                text_pages=text_pages or [],
                latency_seconds=round(time.time() - started, 2),
                warnings=warnings,
            )
        warnings.append(
            "Text-layer extraction produced little content; document appears "
            "to be scanned. Falling through to Mistral OCR."
        )

    # ----- PDF: Mistral OCR fallback (scanned docs only) -----
    if not api_key:
        raise RuntimeError(
            "Document appears to be scanned but MISTRAL_API_KEY is not set. "
            "Either provide the key to enable Mistral OCR, or pass "
            "disable_ocr=True to accept the incomplete text extraction."
        )

    try:
        markdown, page_count, pages_billed = _ingest_pdf_mistral_ocr(
            str(path), api_key=api_key
        )
        return IngestResult(
            source_path=str(path), file_type="pdf", markdown=markdown,
            page_count=page_count, extraction_method="mistral-ocr",
            ocr_used=True, ocr_pages_billed=pages_billed,
            ocr_pages=list(range(1, page_count + 1)),
            latency_seconds=round(time.time() - started, 2),
            warnings=warnings,
        )
    except Exception as e:
        raise RuntimeError(
            f"Mistral OCR failed after text-layer extraction produced no content. "
            f"Error: {type(e).__name__}: {e}"
        )


# CLI

if __name__ == "__main__":
    import argparse
    from dotenv import load_dotenv
    load_dotenv()

    parser = argparse.ArgumentParser()
    parser.add_argument("file")
    parser.add_argument("--force-ocr", action="store_true")
    parser.add_argument("--disable-ocr", action="store_true")
    args = parser.parse_args()

    result = ingest(
        args.file,
        force_ocr=args.force_ocr,
        disable_ocr=args.disable_ocr,
    )
    print(f"Source          : {result.source_path}")
    print(f"Type            : {result.file_type}")
    print(f"Method          : {result.extraction_method}")
    print(f"OCR used        : {result.ocr_used}")
    if result.ocr_used:
        cost = result.ocr_pages_billed * 0.002  # $2 per 1000 pages
        print(f"OCR pages billed: {result.ocr_pages_billed} "
              f"(est. cost: ${cost:.4f})")
    print(f"Page count      : {result.page_count}")
    print(f"Latency         : {result.latency_seconds}s")
    print(f"Markdown length : {len(result.markdown):,} chars")
    if result.warnings:
        print(f"Warnings        : {result.warnings}")
    print()
    print("---- First 800 chars ----")
    print(result.markdown[:800])
