from __future__ import annotations

import re

# Negation terms are deliberately EXCLUDED from the stop-word list. Removing
# them would invert legal meaning ("defendant is not liable" -> "liable").
_NEGATION_TERMS = {
    "not", "no", "nor", "never", "none", "neither", "without",
    "cannot", "can't", "won't", "isn't", "wasn't", "doesn't",
}

_STOP_WORDS: set[str] = {
    "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for",
    "of", "with", "by", "from", "as", "is", "was", "be", "been", "are",
    "were", "has", "have", "had", "do", "does", "did", "will", "would",
    "can", "could", "shall", "should", "may", "might", "must", "it", "its",
    "this", "that", "these", "those", "so", "if",
    "then", "than", "too", "very", "just", "about", "above", "after",
    "again", "all", "also", "any", "because", "before", "between", "both",
    "each", "few", "more", "most", "other", "some", "such", "only", "own",
    "same", "into", "over", "under", "up", "out", "off", "down", "here",
    "there", "when", "where", "why", "how", "which", "who", "whom", "what",
    "upon", "within", "through", "during", "before", "after",
    "while", "until", "against", "between", "among", "across", "along",
    "every", "either", "whether", "though", "although",
    "per", "via", "versus",
} - _NEGATION_TERMS

_PAGE_NUMBER_RE = re.compile(
    r'(?m)^\s*\d+\s*$'                     # lone page number: "42"
    r'|^\s*-\s*\d+\s*-\s*$'                # "- 5 -"
    r'|^\s*Page\s+\d+\s+of\s+\d+\s*$'      # "Page 1 of 10"
    r'|^\s*\[\d+\]\s*$',                    # "[42]"
)

_REPEATED_NEWLINES = re.compile(r'\n{3,}')
_MULTI_SPACE = re.compile(r'[ \t]{2,}')
_LEGAL_BOILERPLATE = re.compile(
    r'(?m)^\s*'
    r'(Docket\s+(No\.?|Number):?\s*\S+|'
    r'Case\s+(No\.?|Number):?\s*\S+|'
    r'Civil\s+Action\s+(No\.?|Number):?\s*\S+|'
    r'Filed\s+[A-Z][a-z]+ \d+,?\s+\d{4}|'
    r'Entered\s+[A-Z][a-z]+ \d+,?\s+\d{4}|'
    r'NOT\s+FOR\s+PUBLICATION|'
    r'FOR\s+PUBLICATION|'
    r'APPEAL\s+FROM|'
    r'Argued\s+[A-Z][a-z]+ \d+,?\s+\d{4}|'
    r'Decided\s+[A-Z][a-z]+ \d+,?\s+\d{4})'
    r'\s*$',
    re.IGNORECASE,
)


def strip_stop_words(text: str) -> str:
    lines = text.split("\n")
    cleaned: list[str] = []
    for line in lines:
        if not line.strip():
            cleaned.append(line)
            continue
        tokens = line.split()
        filtered = [t for t in tokens if t.lower().strip(".,;:!?\"'()[]{}") not in _STOP_WORDS]
        cleaned.append(" ".join(filtered))
    return "\n".join(cleaned)


# Config flag: stop-word stripping is OFF by default.
# Bag-of-words-era technique; can degrade LLM classification and the negation
# terms removed from _STOP_WORDS made it a correctness risk. Kept for A/B
# testing only.
STRIP_STOP_WORDS = False


def normalize_whitespace(text: str) -> str:
    text = _MULTI_SPACE.sub(" ", text)
    text = _REPEATED_NEWLINES.sub("\n\n", text)
    return text.strip()


def strip_page_numbers(text: str) -> str:
    return _PAGE_NUMBER_RE.sub("", text)


def strip_legal_boilerplate(text: str) -> str:
    return _LEGAL_BOILERPLATE.sub("", text)


def preprocess(
    text: str,
    remove_stop_words: bool | None = None,
    normalize_ws: bool = True,
    remove_page_numbers: bool = True,
    remove_boilerplate: bool = True,
    deduplicate_lines: bool = True,
) -> str:
    if not text:
        return ""

    # Default is controlled by the STRIP_STOP_WORDS config flag (off).
    if remove_stop_words is None:
        remove_stop_words = STRIP_STOP_WORDS

    if remove_page_numbers:
        text = strip_page_numbers(text)
    if remove_boilerplate:
        text = strip_legal_boilerplate(text)
    if normalize_ws:
        text = normalize_whitespace(text)
    if remove_stop_words:
        text = strip_stop_words(text)
    if normalize_ws:
        text = normalize_whitespace(text)
    if deduplicate_lines:
        text = _deduplicate_lines(text)

    return text


def _deduplicate_lines(text: str) -> str:
    seen: set[str] = set()
    lines = text.split("\n")
    result: list[str] = []
    for line in lines:
        stripped = line.strip().lower()
        if stripped and stripped not in seen:
            seen.add(stripped)
            result.append(line)
        elif not stripped:
            result.append(line)
    return "\n".join(result)
