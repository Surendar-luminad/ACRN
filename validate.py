"""
Pre-flight file validation.

Detects file issues BEFORE the ingestion pipeline tries to extract content:
    - File does not exist / is empty
    - PDF is corrupted (cannot be opened)
    - PDF is password-protected or has permission restrictions
    - PDF has no pages
    - PDF is text-searchable vs. scanned (image-only)

Single entry point: `validate(file_path) -> ValidationResult`

Design principle: fail fast with a clear diagnostic. Never let a corrupted
file crash the downstream classifier.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, asdict
from pathlib import Path

# Result type

@dataclass
class ValidationResult:
    """
    Outcome of validating one file BEFORE ingestion.
    """
    source_path: str
    file_type: str                    # pdf | docx | html | unknown
    is_valid: bool                    # if False, do NOT attempt ingestion
    is_pdf_text_searchable: bool = False  # only meaningful when file_type == "pdf"
    is_password_protected: bool = False
    is_corrupted: bool = False
    is_empty: bool = False
    page_count: int | None = None
    text_layer_char_count: int = 0    # sum of chars extractable from text layer
    # Page-level scan detection (pdf only). Used by ingest.py to route only the
    # low-text pages through OCR for documents with mixed native/scanned content.
    page_char_counts: list[int] = field(default_factory=list)  # per 1-based page
    low_text_pages: list[int] = field(default_factory=list)   # pages needing OCR
    high_text_pages: list[int] = field(default_factory=list)  # pages with text layer
    sparse_text_pages: list[int] = field(default_factory=list)  # low-text, no images
    has_mixed_content: bool = False   # real text/scanned split within one document
    pages_sampled: int = 0            # how many pages were examined
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    def recommended_action(self) -> str:
        """
        Human-readable next step for the caller.
        """
        if not self.is_valid:
            if self.is_corrupted:
                return "SKIP — file is corrupted and cannot be processed."
            if self.is_password_protected:
                return "SKIP — file is password-protected. Ask client for password or unlocked version."
            if self.is_empty:
                return "SKIP — file is empty."
            return f"SKIP — validation failed: {self.errors}"

        if self.file_type == "pdf":
            if self.has_mixed_content:
                return (f"PROCESS — mixed content: text-layer for {len(self.high_text_pages)} "
                        f"pages, Mistral OCR for {len(self.low_text_pages)} scanned page(s) "
                        f"(pages {self.low_text_pages}).")
            if self.is_pdf_text_searchable:
                return "PROCESS — use pymupdf4llm for text-layer extraction."
            return "PROCESS — use Mistral OCR API for scanned PDF."

        return f"PROCESS — use native {self.file_type} extractor."


# Detection thresholds
# MIN_CHARS_PER_PAGE is the single source of truth for the "looks scanned"
# heuristic. ingest.py imports it from here rather than duplicating the magic
# number (divergent copies caused inconsistent text-vs-OCR routing).
MIN_CHARS_PER_PAGE = 200  # below this per-page average, we consider it scanned
MIN_CHARS_PER_PAGE_FOR_SEARCHABLE = MIN_CHARS_PER_PAGE  # backward-compat alias


# PDF validation

def _validate_pdf(file_path: str) -> ValidationResult:
    """
    Open the PDF with PyMuPDF and check for common failure modes.
    """
    result = ValidationResult(
        source_path=file_path,
        file_type="pdf",
        is_valid=False,  # will flip to True if all checks pass
    )

    try:
        import fitz  # PyMuPDF
    except ImportError as e:
        result.errors.append(f"PyMuPDF not installed: {e}")
        return result

    # ---- Try to open ----
    try:
        doc = fitz.open(file_path)
    except Exception as e:
        result.is_corrupted = True
        result.errors.append(f"Cannot open PDF: {type(e).__name__}: {e}")
        return result

    try:
        # ---- Password protection check ----
        if doc.is_encrypted:
            # Try empty password (some PDFs are "encrypted" but with no actual password)
            if not doc.authenticate(""):
                result.is_password_protected = True
                result.errors.append(
                    "PDF is password-protected. Provide password or an unlocked version."
                )
                return result

        # ---- Page count check ----
        page_count = doc.page_count
        result.page_count = page_count
        if page_count == 0:
            result.is_empty = True
            result.errors.append("PDF has zero pages.")
            return result

        # ---- Text layer check (per-page) ----
        # Record char counts per page so mixed documents (native text + scanned
        # exhibits) can be detected and routed per-page later. For very large
        # documents, sample the head and tail (exhibits are usually at the end)
        # instead of every page, for speed.
        MAX_SAMPLE_PAGES = 250
        if page_count <= MAX_SAMPLE_PAGES:
            pages_to_sample = list(range(page_count))
        else:
            half = MAX_SAMPLE_PAGES // 2
            pages_to_sample = list(range(half)) + list(range(page_count - half, page_count))
            result.warnings.append(
                f"PDF has {page_count} pages; sampling {len(pages_to_sample)} "
                "pages (head+tail) for scan detection."
            )

        page_char_counts: list[int] = []
        for i in pages_to_sample:
            try:
                page_text = doc[i].get_text()
                page_char_counts.append(len(page_text.strip()))
            except Exception as e:
                result.warnings.append(f"Failed to read page {i+1} text: {e}")
                page_char_counts.append(0)

        result.page_char_counts = page_char_counts
        result.pages_sampled = len(page_char_counts)
        result.text_layer_char_count = sum(page_char_counts)

        # Page-level text/scanned classification (1-based page numbers).
        # A low-text page only counts as "needs OCR" if it actually carries an
        # image — blank/banner/footer pages (e.g. "Return to Decision List")
        # have no image and OCR-ing them would waste money for nothing.
        low_pages: list[int] = []
        high_pages: list[int] = []
        sparse_pages: list[int] = []
        for k, c in enumerate(page_char_counts):
            page_no = pages_to_sample[k] + 1
            if c >= MIN_CHARS_PER_PAGE:
                high_pages.append(page_no)
            elif doc[page_no - 1].get_images(full=True):
                low_pages.append(page_no)
            else:
                sparse_pages.append(page_no)
        result.low_text_pages = low_pages
        result.high_text_pages = high_pages
        result.sparse_text_pages = sparse_pages

        if sparse_pages:
            result.warnings.append(
                f"Pages {sparse_pages} have very little text and no images — "
                "assumed blank or banner; not routed to OCR."
            )

        # Mixed content: a REAL split within one document (both groups
        # non-empty), not just a globally low-text file.
        result.has_mixed_content = bool(low_pages) and bool(high_pages)

        # Searchable decision is majority-based (per-page), replacing the old
        # document-wide average that misrouted mixed documents.
        result.is_pdf_text_searchable = len(high_pages) >= len(low_pages)

        if result.has_mixed_content:
            result.warnings.append(
                f"Mixed content detected: {len(high_pages)} text page(s), "
                f"{len(low_pages)} scanned/low-text page(s) {low_pages}."
            )

        # If all checks passed, the file is valid for downstream processing
        result.is_valid = True
        return result

    finally:
        doc.close()


# DOCX validation

def _validate_docx(file_path: str) -> ValidationResult:
    result = ValidationResult(
        source_path=file_path,
        file_type="docx",
        is_valid=False,
    )

    try:
        from docx import Document
    except ImportError as e:
        result.errors.append(f"python-docx not installed: {e}")
        return result

    try:
        doc = Document(file_path)
    except Exception as e:
        result.is_corrupted = True
        result.errors.append(f"Cannot open DOCX: {type(e).__name__}: {e}")
        return result

    # Basic sanity check: does the document have any body content?
    paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
    if not paragraphs:
        result.is_empty = True
        result.errors.append("DOCX has no readable paragraphs.")
        return result

    result.text_layer_char_count = sum(len(p) for p in paragraphs)
    result.is_valid = True
    return result


# HTML validation

def _validate_html(file_path: str) -> ValidationResult:
    result = ValidationResult(
        source_path=file_path,
        file_type="html",
        is_valid=False,
    )

    try:
        with open(file_path, "r", encoding="windows-1252", errors="ignore") as f:
            html = f.read()
    except Exception as e:
        result.errors.append(f"Cannot read HTML file: {e}")
        return result

    if not html.strip():
        result.is_empty = True
        result.errors.append("HTML file is empty.")
        return result

    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        text = soup.get_text().strip()
        if len(text) < 50:
            result.warnings.append(
                "HTML file appears to have very little text content."
            )
        result.text_layer_char_count = len(text)
    except Exception as e:
        result.warnings.append(f"HTML parse warning: {e}")

    result.is_valid = True
    return result


# Main entry point

def validate(file_path: str) -> ValidationResult:
    """
    Validate a file BEFORE attempting ingestion.

    Returns a ValidationResult that tells the caller whether to proceed,
    and if so, which extractor path to use.

    Never raises for common file issues — those are captured in the result.
    Only raises for programmer errors (e.g., invalid file path type).
    """
    path = Path(file_path)

    # ---- Basic existence + size checks ----
    if not path.exists():
        return ValidationResult(
            source_path=str(path),
            file_type="unknown",
            is_valid=False,
            errors=[f"File does not exist: {file_path}"],
        )

    if path.stat().st_size == 0:
        return ValidationResult(
            source_path=str(path),
            file_type="unknown",
            is_valid=False,
            is_empty=True,
            errors=["File is empty (zero bytes)."],
        )

    # ---- Route on extension ----
    ext = path.suffix.lower()
    if ext == ".pdf":
        return _validate_pdf(str(path))
    if ext == ".docx":
        return _validate_docx(str(path))
    if ext in {".html", ".htm"}:
        return _validate_html(str(path))

    return ValidationResult(
        source_path=str(path),
        file_type="unknown",
        is_valid=False,
        errors=[f"Unsupported file extension: {ext}"],
    )


# CLI

if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser(
        description="Pre-flight file validation for the classification pipeline."
    )
    parser.add_argument("files", nargs="+", help="One or more files to validate.")
    parser.add_argument("--json", action="store_true", help="JSON output.")
    args = parser.parse_args()

    for f in args.files:
        result = validate(f)
        if args.json:
            print(json.dumps(result.to_dict(), indent=2))
        else:
            print(f"\n{'=' * 60}")
            print(f"File          : {result.source_path}")
            print(f"Type          : {result.file_type}")
            print(f"Valid         : {result.is_valid}")
            print(f"Corrupted     : {result.is_corrupted}")
            print(f"Password-prot : {result.is_password_protected}")
            print(f"Empty         : {result.is_empty}")
            if result.file_type == "pdf":
                print(f"Pages         : {result.page_count}")
                print(f"Text layer    : {'YES (searchable)' if result.is_pdf_text_searchable else 'NO (scanned)'}")
                print(f"Mixed content : {result.has_mixed_content}")
                if result.has_mixed_content:
                    print(f"  low-text pgs : {result.low_text_pages}")
                    print(f"  text pgs     : {result.high_text_pages}")
                print(f"Text chars    : {result.text_layer_char_count:,}")
            if result.errors:
                print(f"Errors        : {result.errors}")
            if result.warnings:
                print(f"Warnings      : {result.warnings}")
            print(f"Action        : {result.recommended_action()}")
