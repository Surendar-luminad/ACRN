"""
Auto-generator for taxonomy.py from the Case Allocation Guide 4.9.htm.

Usage:
    python build_taxonomy.py

Output: taxonomy.py (overwritten) with full guide data.
"""

import re
import json
from pathlib import Path
from typing import Dict, List, Set, Tuple, Optional

GUIDE = Path(__file__).parent / "Case Allocation Guide 4.9.htm"
OUTPUT = Path(__file__).parent / "taxonomy.py"

# ------------------------------------------------------------------------------
# PARAGRAPH EXTRACTION
# ------------------------------------------------------------------------------
def extract_paragraphs(html: str) -> List[str]:
    """Extract paragraphs from HTML, clean text."""
    paras = re.findall(r'<p[^>]*>(.*?)</p>', html, re.S)
    clean = []
    for p in paras:
        t = re.sub(r'<[^>]+>', ' ', p)
        t = t.replace('&nbsp;', ' ').replace('&#160;', ' ')
        t = t.replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
        t = t.replace('&#39;', "'").replace('&quot;', '"')
        t = re.sub(r'[ \t\xa0]+', ' ', t).strip()
        if t:
            clean.append(t)
    return clean

# ------------------------------------------------------------------------------
# SEGMENTATION
# ------------------------------------------------------------------------------
def segment_paragraphs(paras: List[str]) -> Dict[str, List[str]]:
    """Split paragraphs into logical sections."""
    # Section A: exclusions (91..119)
    a_start = next(i for i, t in enumerate(paras) if t == "Criminal")  # 91
    a_end = next(i for i, t in enumerate(paras) if t == "Back to top" and i > a_start)  # 120
    section_a = paras[a_start:a_end]
    
    # Section B: tips (121..134)
    b_start = next(i for i, t in enumerate(paras) if t.startswith(paras[121][:2]))  # 121
    b_end = next(i for i, t in enumerate(paras) if t == "Back to top" and i > b_start)  # 135
    section_b = paras[b_start:b_end]
    
    # Body: categories 1-18 (136..2857)
    body_start = next(i for i, t in enumerate(paras) if t.startswith("AVI �"))  # 136
    body_end = next(i for i, t in enumerate(paras) if t == "Back to top" and i > 2800)  # 2857
    body = paras[body_start:body_end]
    
    # Acts table (2404..2856)
    acts_start = next(i for i, t in enumerate(paras) if t.startswith("1933"))  # 2404
    print(f"acts_start: {acts_start}, para: {repr(paras[acts_start])}")
    acts_end = next(i for i, t in enumerate(paras) if t == "Back to top" and i > acts_start)  # 2857, but acts end at 2856
    acts = paras[acts_start:acts_end]
    
    # STX-SUPR body (2868..2920)
    stx_start = next(i for i, t in enumerate(paras) if t.startswith("NOTE: THIS ALLOCATION IS FOR RIVERWOODS"))  # 2868
    stx_end = next(i for i, t in enumerate(paras) if t == "Back to top" and i > stx_start)  # 2920
    stx_body = paras[stx_start:stx_end]
    
    return {
        "section_a": section_a,
        "section_b": section_b,
        "body": body,
        "acts": acts,
        "stx_body": stx_body,
    }

# ------------------------------------------------------------------------------
# TOC PARSING (for category structure)
# ------------------------------------------------------------------------------
def parse_toc(paras: List[str]) -> Dict[str, Dict[str, str]]:
    """Parse TOC (paras 5-90) to get category → {code: description}."""
    toc_start = next(i for i, t in enumerate(paras) if t.startswith("1. "))  # 5
    toc_end = next(i for i, t in enumerate(paras) if t.startswith("20. "))  # 89
    toc = paras[toc_start:toc_end + 1]  # 5..89
    
    categories = {}
    current_category = None
    for para in toc:
        # Numbered category header
        if re.match(r'^\d+\.\s*(.+)$', para):
            current_category = re.sub(r'^\d+\.\s*', '', para)
            categories[current_category] = {}
            print(f"Category: {current_category}")
        # Code line: starts with bullet, then code
        elif para.startswith(paras[121][:2]) and " � " in para:
            print(f"Code line: {para}")
            parts = para.split(" � ", 1)
            if len(parts) == 2:
                bullet_part, desc = parts
                code = bullet_part[2:].strip()  # "� AVI" → "AVI"
                if code in {"Health", "Life Sciences"}:
                    # Special: code is the first word, but description may start with "(includes..."
                    # "� Health (includes former ACA..." → code="Health", desc="Health (includes..."
                    code = code.split()[0]  # "Health" or "Life"
                    if code == "Life":
                        code = "Life Sciences"
                        desc = para[2:].strip()
                    else:
                        desc = para[2:].strip()
                else:
                    desc = desc.strip()
                categories[current_category][code] = desc
    
    # Add STX-SUPR (TOC item 20)
    categories["STX-SUPR - Supreme Court with State Tax Issues (Riverwoods Office Use Only)"] = {
        "STX-SUPR": "Supreme Court with State Tax Issues"
    }
    return categories

# ------------------------------------------------------------------------------
# BODY PARSING (categories 1-18)
# ------------------------------------------------------------------------------
def parse_body(body: List[str]) -> Tuple[Dict[str, Dict[str, str]], Dict[str, List[str]], Dict[str, str]]:
    """Parse body to get code descriptions, keywords, notes."""
    categories = {}
    code_keywords = {}
    code_notes = {}
    
    current_category = None
    current_code = None
    current_keywords = []
    current_note = ""
    
    # Code header regex: bullet + code + optional bullet + description
    code_re = re.compile(r'^�\s*([A-Z]{2,5}|Health|Life Sciences)\s*(?:�\s*)?(.*)$')
    
    for para in body:
        # Category header (numbered)
        if re.match(r'^\d+\.\s*(.+)$', para):
            current_category = re.sub(r'^\d+\.\s*', '', para)
            categories[current_category] = {}
            current_code = None
            current_keywords = []
            current_note = ""
        # Code header
        elif para.startswith("\ufffd ") and code_re.match(para):
            match = code_re.match(para)
            code = match.group(1)
            desc = match.group(2).strip()
            
            # Guard: if description is all-caps (allowing parentheses/punctuation) and not empty, it's likely a keyword bullet
            if desc and re.match(r'^[A-Z0-9 \-/.,;()&]+$', desc) and len(desc) > 2:
                # Keyword bullet, not code header
                if current_code:
                    current_keywords.append(para[2:].strip())
                continue
            
            # Save previous code
            if current_code:
                code_keywords[current_code] = current_keywords
                if current_note:
                    code_notes[current_code] = current_note
            
            # New code
            current_code = code
            current_keywords = []
            current_note = ""
            
            # Special: Health/Life Sciences descriptions include qualifiers
            if code in {"Health", "Life Sciences"}:
                desc = para[2:].strip()  # Keep full text
            
            categories[current_category][code] = desc
        # NOTE paragraph
        elif para.startswith("NOTE:") or para.startswith("NOTE: "):
            note = para[5:].strip()
            if current_code:
                current_note = note
            # else: category note (not captured)
        # Keyword bullet
        elif para.startswith(paras[121][:2]):
            if current_code:
                current_keywords.append(para[2:].strip())
        # Back to top (ignore)
        elif para == "Back to top":
            if current_code:
                code_keywords[current_code] = current_keywords
                if current_note:
                    code_notes[current_code] = current_note
            current_code = None
            current_keywords = []
            current_note = ""
    
    # Save last code
    if current_code:
        code_keywords[current_code] = current_keywords
        if current_note:
            code_notes[current_code] = current_note
    
    return categories, code_keywords, code_notes

# ------------------------------------------------------------------------------
# ACTS PARSING
# ------------------------------------------------------------------------------
def parse_acts(acts: List[str]) -> Dict[str, Dict[str, str]]:
    """Parse acts table into {act_name: {"codes": "code1, code2", "notes": "..."}}."""
    acts_alloc = {}
    current_act = None
    current_codes = []
    current_notes = []
    
    # Skip table headers
    acts = [p for p in acts if p not in {"Act Names", "Allocation", "Possible Allocation"}]
    
    for para in acts:
        # Act name: contains "Act" (case-sensitive) and not an allocation para
        if "Act" in para and not re.match(r'^[A-Z]{2,5}(?:,\s*[A-Z]{2,5})*$', para.split()[0]):
            # Save previous act
            if current_act:
                codes_str = ", ".join(current_codes)
                notes_str = "; ".join(current_notes)
                acts_alloc[current_act] = {
                    "codes": codes_str,
                    "notes": notes_str
                }
            
            # New act
            current_act = para.strip()
            current_codes = []
            current_notes = []
        else:
            # Allocation para: extract codes and qualifiers
            text = para.strip()
            if not text:
                continue
            
            # Special: *POSSIBLE ALLOCATIONS* marker
            if "*POSSIBLE ALLOCATIONS*" in text:
                current_notes.append(text)
                continue
            
            # Extract codes: split by comma, &, semicolon; then extract first all-caps token per chunk
            chunks = re.split(r'[,&;]', text)
            codes = []
            notes = []
            for chunk in chunks:
                chunk = chunk.strip()
                if not chunk:
                    continue
                # Match code: 2-5 uppercase letters, or "Health", "Life Sciences"
                m = re.match(r'^([A-Z]{2,5}|Health|Life Sciences)\b(.*)$', chunk)
                if m:
                    code = m.group(1)
                    remainder = m.group(2).strip()
                    codes.append(code)
                    if remainder:
                        notes.append(remainder)
                else:
                    # No code found in chunk → treat as note
                    notes.append(chunk)
            
            current_codes.extend(codes)
            if notes:
                current_notes.append(" ".join(notes))
    
    # Save last act
    if current_act:
        codes_str = ", ".join(current_codes)
        notes_str = "; ".join(current_notes)
        acts_alloc[current_act] = {
            "codes": codes_str,
            "notes": notes_str
        }
    
    return acts_alloc

# ------------------------------------------------------------------------------
# SECTION A (EXCLUSIONS)
# ------------------------------------------------------------------------------
def parse_section_a(section_a: List[str]) -> Tuple[List[str], Dict[str, str]]:
    """Parse section A into exclusion list and special rules."""
    exclusion_list = []
    exclusion_rules = {}
    
    # Group by category headers (Criminal, Family, Insurance)
    current_category = None
    for para in section_a:
        if para in {"Criminal", "Family", "Insurance"}:
            current_category = para
        elif para.startswith("� "):
            item = para[2:].strip()
            exclusion_list.append(f"{current_category} - {item}")
        elif para.startswith("Index transfer orders"):
            exclusion_list.append("Index transfer orders")
            exclusion_rules["Index transfer orders"] = "Allocate to X"
        elif para.startswith("Trusts and wills except for NY"):
            exclusion_list.append("Trusts and wills (except NY)")
            exclusion_rules["Trusts and wills"] = "Allocate to TLHN for NY; exclude otherwise"
        elif para.startswith("Workmens�/Workers� compensation"):
            exclusion_list.append("Workers' compensation")
        elif para.startswith("Zoning"):
            exclusion_list.append("Zoning")
    
    # Add special rules from section B tips (Divorce, Family law with tax)
    # We'll add these in parse_section_b
    return exclusion_list, exclusion_rules

# ------------------------------------------------------------------------------
# SECTION B (TIPS)
# ------------------------------------------------------------------------------
def parse_section_b(section_b: List[str]) -> Tuple[List[str], Dict[str, List[str]]]:
    """Parse section B into tips list and pairing rules."""
    tips = []
    pairing_rules = {}
    
    for para in section_b:
        if para.startswith("� "):
            tip = para[2:].strip()
            tips.append(tip)
            
            # Extract pairing rules
            if "always allocated together" in tip:
                if "PRL and PSAF" in tip:
                    pairing_rules.setdefault("PRL", []).append("PSAF")
                    pairing_rules.setdefault("PSAF", []).append("PRL")
            elif "always allocated with" in tip:
                if "ELD is always allocated with WH, PAY" in tip:
                    pairing_rules.setdefault("ELD", []).extend(["WH", "PAY"])
                    pairing_rules.setdefault("WH", []).append("ELD")
                    pairing_rules.setdefault("PAY", []).append("ELD")
                elif "ELD is always allocated with EPG, LOR, FMLG" in tip:
                    pairing_rules.setdefault("ELD", []).extend(["EPG", "LOR", "FMLG"])
                    pairing_rules.setdefault("EPG", []).append("ELD")
                    pairing_rules.setdefault("LOR", []).append("ELD")
                    pairing_rules.setdefault("FMLG", []).append("ELD")
                elif "BSI is always allocated with COMP" in tip:
                    pairing_rules.setdefault("BSI", []).append("COMP")
                    pairing_rules.setdefault("COMP", []).append("BSI")
                elif "IPD is always allocated with RITE" in tip:
                    pairing_rules.setdefault("IPD", []).append("RITE")
                    pairing_rules.setdefault("RITE", []).append("IPD")
                elif "IPD is always allocated with MARK" in tip:
                    pairing_rules.setdefault("IPD", []).append("MARK")
                    pairing_rules.setdefault("MARK", []).append("IPD")
                elif "COMP, BSI are always allocated with Buy and/or BF" in tip:
                    pairing_rules.setdefault("COMP", []).extend(["BUY", "BF"])
                    pairing_rules.setdefault("BSI", []).extend(["BUY", "BF"])
                    pairing_rules.setdefault("BUY", []).extend(["COMP", "BSI"])
                    pairing_rules.setdefault("BF", []).extend(["COMP", "BSI"])
                elif "BANKD is always allocated with BUY, BF, or CFPB" in tip:
                    pairing_rules.setdefault("BANKD", []).extend(["BUY", "BF", "CFPB"])
    
    # Add special rules
    tips.append("Divorce cases are excluded unless they mention tax or pensions.")
    tips.append("Family law cases involving tax claims WILL be allocated.")
    
    return tips, pairing_rules

# ------------------------------------------------------------------------------
# STX-SUPR PARSING
# ------------------------------------------------------------------------------
def parse_stx_body(stx_body: List[str]) -> Tuple[List[str], Dict[str, str]]:
    """Parse STX-SUPR body into state tax subjects and office use code."""
    state_tax_subjects = []
    office_code = {"STX-SUPR": "Supreme Court with State Tax Issues (Riverwoods Office Use Only)"}
    
    # Keywords start after the first bullet para
    keywords_start = next(i for i, t in enumerate(stx_body) if t.startswith(paras[121][:2]))
    for para in stx_body[keywords_start:]:
        if para.startswith("� "):
            subject = para[2:].strip()
            state_tax_subjects.append(subject)
    
    return state_tax_subjects, office_code

# ------------------------------------------------------------------------------
# CODE CONSISTENCY AUDIT
# ------------------------------------------------------------------------------
def audit_codes(categories: Dict[str, Dict[str, str]], acts_alloc: Dict[str, Dict[str, str]]) -> None:
    """Check that all codes in acts exist in categories."""
    cat_codes = set()
    for cat in categories.values():
        cat_codes.update(cat.keys())
    
    act_codes = set()
    for act in acts_alloc.values():
        codes = act["codes"].split(", ") if act["codes"] else []
        for code in codes:
            if code:
                act_codes.add(code)
    
    missing = act_codes - cat_codes
    if missing:
        print(f"WARNING: Codes referenced in acts but missing from categories: {sorted(missing)}")
        # Add missing codes to categories (derived)
        for code in missing:
            if code in {"BANKD", "BSI", "ELD"}:
                categories["Financial Services/Consumer Protection (Banking)"][code] = f"{code} (derived from Acts table)"
            elif code == "WSBP":
                categories["Washington Service Bureau"][code] = "Employee Retirement Income Security Act (ERISA) - derived code"
            elif code == "WSBS":
                categories["Washington Service Bureau"][code] = "SEC as party - derived code"
            else:
                # Add to a generic category?
                categories.setdefault("Miscellaneous", {})[code] = f"{code} (derived from Acts table)"

# ------------------------------------------------------------------------------
# TAXONOMY GENERATION
# ------------------------------------------------------------------------------
def generate_taxonomy() -> str:
    """Generate taxonomy.py content."""
    html = GUIDE.read_text(encoding="utf-8", errors="replace")
    paras = extract_paragraphs(html)
    segments = segment_paragraphs(paras)
    
    # Parse TOC for category structure
    toc_categories = parse_toc(paras)
    
    # Parse body for code details
    body_categories, code_keywords, code_notes = parse_body(segments["body"])
    
    # Merge TOC and body categories (TOC has descriptions, body may have more codes)
    categories = {}
    for cat_name, codes in toc_categories.items():
        categories[cat_name] = codes.copy()
    for cat_name, codes in body_categories.items():
        if cat_name not in categories:
            categories[cat_name] = {}
        categories[cat_name].update(codes)
    
    # Parse acts
    acts_alloc = parse_acts(segments["acts"])
    
    # Audit and add missing codes
    audit_codes(categories, acts_alloc)
    
    # Parse exclusions
    exclusion_list, exclusion_rules = parse_section_a(segments["section_a"])
    
    # Parse tips and pairing rules
    tips, pairing_rules = parse_section_b(segments["section_b"])
    
    # Parse STX-SUPR
    state_tax_subjects, office_code = parse_stx_body(segments["stx_body"])
    
    # State tax rule
    state_tax_rule = (
        "WE ARE NO LONGER ALLOCATING STATE TAX CASES UNLESS THEY INVOLVE OTHER ALLOCATIONS. "
        "IF THERE ARE NO OTHER ALLOCATIONS, ALLOCATE TO X."
    )
    
    # Generate Python file
    lines = []
    lines.append('"""')
    lines.append('Case Allocation Guide taxonomy (full).')
    lines.append('')
    lines.append('Auto-generated from Case Allocation Guide 4.9.htm by build_taxonomy.py.')
    lines.append('Do not edit manually — regenerate after guide updates.')
    lines.append('"""')
    lines.append('')
    lines.append('from __future__ import annotations')
    lines.append('')
    
    # ALLOCATION_CATEGORIES
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('# ALLOCATION CATEGORIES')
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('ALLOCATION_CATEGORIES: dict[str, dict[str, str]] = {')
    for cat_name, codes in categories.items():
        lines.append(f'    "{cat_name}": {{')
        for code, desc in codes.items():
            desc_repr = repr(desc) if desc else '""'
            lines.append(f'        "{code}": {desc_repr},')
        lines.append('    },')
    lines.append('}')
    lines.append('')
    
    # CODE_KEYWORDS
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('# CODE KEYWORDS (for rule-based verification)')
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('CODE_KEYWORDS: dict[str, list[str]] = {')
    for code, keywords in code_keywords.items():
        lines.append(f'    "{code}": {repr(keywords)},')
    lines.append('}')
    lines.append('')
    
    # CODE_NOTES
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('# CODE NOTES (from guide body)')
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('CODE_NOTES: dict[str, str] = {')
    for code, note in code_notes.items():
        lines.append(f'    "{code}": {repr(note)},')
    lines.append('}')
    lines.append('')
    
    # EXCLUSION_LIST
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('# EXCLUSION LIST — "Subjects Not to Allocate"')
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('EXCLUSION_LIST: list[str] = [')
    for item in exclusion_list:
        lines.append(f'    {repr(item)},')
    lines.append(']')
    lines.append('')
    
    # EXCLUSION_RULES
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('# EXCLUSION RULES (special handling)')
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('EXCLUSION_RULES: dict[str, str] = {')
    for item, rule in exclusion_rules.items():
        lines.append(f'    "{item}": {repr(rule)},')
    lines.append('}')
    lines.append('')
    
    # STATE_TAX_SUBJECTS
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('# STATE TAX SUBJECTS (for X allocation rule)')
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('STATE_TAX_SUBJECTS: list[str] = [')
    for subject in state_tax_subjects:
        lines.append(f'    {repr(subject)},')
    lines.append(']')
    lines.append('')
    
    # STATE_TAX_RULE
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('# STATE TAX RULE (from guide section 13)')
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('STATE_TAX_RULE: str = ' + repr(state_tax_rule))
    lines.append('')
    
    # ACTS_ALLOCATIONS
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('# ACTS AND THEIR ALLOCATIONS')
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('ACTS_ALLOCATIONS: dict[str, dict[str, str]] = {')
    for act_name, info in acts_alloc.items():
        lines.append(f'    {repr(act_name)}: {{')
        lines.append(f'        "codes": {repr(info["codes"])},')
        lines.append(f'        "notes": {repr(info["notes"])},')
        lines.append('    },')
    lines.append('}')
    lines.append('')
    
    # PAIRING_RULES
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('# PAIRING RULES ("always allocated with")')
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('PAIRING_RULES: dict[str, list[str]] = {')
    for code, partners in pairing_rules.items():
        lines.append(f'    "{code}": {repr(partners)},')
    lines.append('}')
    lines.append('')
    
    # TIPS
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('# TIPS AND SUGGESTIONS')
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('TIPS: list[str] = [')
    for tip in tips:
        lines.append(f'    {repr(tip)},')
    lines.append(']')
    lines.append('')
    
    # OFFICE_USE_CODES
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('# OFFICE USE CODES (not allocatable by classifier)')
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('OFFICE_USE_CODES: dict[str, str] = {')
    for code, desc in office_code.items():
        lines.append(f'    "{code}": {repr(desc)},')
    lines.append('}')
    lines.append('')
    
    # render_taxonomy_prompt
    lines.append('def render_taxonomy_prompt(include_keywords: bool = False) -> str:')
    lines.append('    """')
    lines.append('    Serialize the taxonomy to a single deterministic string for the LLM system prompt.')
    lines.append('    """')
    lines.append('    lines: list[str] = []')
    lines.append('    lines.append("# CASE ALLOCATION GUIDE - TAXONOMY")')
    lines.append('    lines.append("")')
    
    lines.append('    lines.append("## Allocation Categories")')
    lines.append('    lines.append("")')
    lines.append('    lines.append("Assign one or more of the following codes to each document. Multi-label assignment is expected.")')
    lines.append('    lines.append("")')
    for cat_name, codes in categories.items():
        lines.append(f'    lines.append("### {cat_name}")')
        for code, desc in codes.items():
            desc_text = f"{desc}" if desc else ""
            lines.append(f'    lines.append("- **{code}**: {desc_text}")')
        lines.append('    lines.append("")')
    
    lines.append('    lines.append("## Pairing Rules")')
    lines.append('    lines.append("")')
    lines.append('    lines.append("The following codes must always be allocated together:")')
    lines.append('    lines.append("")')
    for code, partners in pairing_rules.items():
        if partners:
            partners_str = ", ".join(partners)
            lines.append(f'    lines.append("- **{code}** must be allocated with: {partners_str}")')
    lines.append('    lines.append("")')
    
    lines.append('    lines.append("## Subjects Not to Allocate")')
    lines.append('    lines.append("")')
    lines.append('    lines.append("If the document\'s PRIMARY subject matches any of the following, set `exclusion_triggered` to true and do NOT assign allocation codes unless the document also involves a non-excluded substantive topic.")')
    lines.append('    lines.append("")')
    for item in exclusion_list:
        lines.append(f'    lines.append("- {item}")')
    lines.append('    lines.append("")')
    
    lines.append('    lines.append("## State Tax Rule")')
    lines.append('    lines.append("")')
    lines.append('    lines.append("' + state_tax_rule.replace('"', '\"') + '")')
    lines.append('    lines.append("")')
    
    lines.append('    lines.append("## Acts and Their Allocations")')
    lines.append('    lines.append("")')
    lines.append('    lines.append("When a document cites a specific act or statute, consult the mapping below for the appropriate allocation code(s). Notes indicate context-specific conditions.")')
    lines.append('    lines.append("")')
    for act_name, info in acts_alloc.items():
        codes_part = f" → {info['codes']}" if info["codes"] else ""
        notes_part = f" — {info['notes']}" if info["notes"] else ""
        lines.append(f'    lines.append("- **{act_name}**{codes_part}{notes_part}")')
    lines.append('    lines.append("")')
    
    lines.append('    lines.append("## Classification Tips")')
    lines.append('    lines.append("")')
    for i, tip in enumerate(tips, 1):
        lines.append(f'    lines.append(f"{i}. {tip}")')
    lines.append('    lines.append("")')
    
    if include_keywords:
        lines.append('    lines.append("## Code Keywords")')
        lines.append('    lines.append("")')
        lines.append('    lines.append("The following keywords strongly suggest the indicated allocation code:")')
        lines.append('    lines.append("")')
        for code, keywords in code_keywords.items():
            if keywords:
                lines.append(f'    lines.append("### {code}")')
                for kw in keywords:
                    lines.append(f'    lines.append("- {kw}")')
                lines.append('    lines.append("")')
    
    lines.append('    return "\\n".join(lines)')
    lines.append('')
    
    # TAXONOMY_PROMPT
    lines.append('# Convenience: the full serialized taxonomy string (immutable, safe to cache)')
    lines.append('TAXONOMY_PROMPT: str = render_taxonomy_prompt(include_keywords=False)')
    lines.append('')
    
    # Taxonomy class
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('# Taxonomy helper — used by verify.py for rule-based checks')
    lines.append('# ------------------------------------------------------------------------------')
    lines.append('')
    lines.append('class Taxonomy:')
    lines.append('    """Provides lookup helpers over the taxonomy data for rule-based verification."""')
    lines.append('')
    lines.append('    @staticmethod')
    lines.append('    def all_codes() -> set[str]:')
    lines.append('        """All allocation codes (excluding office-use codes)."""')
    lines.append('        codes: set[str] = set()')
    lines.append('        for cat in ALLOCATION_CATEGORIES.values():')
    lines.append('            codes.update(cat.keys())')
    lines.append('        return codes')
    lines.append('')
    lines.append('    @staticmethod')
    lines.append('    def non_excludable_codes() -> set[str]:')
    lines.append('        """Codes that can be allocated even when exclusion_triggered=True."""')
    lines.append('        return {"X"}')
    lines.append('')
    lines.append('    @staticmethod')
    lines.append('    def code_category(code: str) -> str | None:')
    lines.append('        """Return the category name for a code, or None if not found."""')
    lines.append('        for cat_name, codes in ALLOCATION_CATEGORIES.items():')
    lines.append('            if code in codes:')
    lines.append('                return cat_name')
    lines.append('        return None')
    lines.append('')
    lines.append('    @staticmethod')
    lines.append('    def code_keywords(code: str) -> list[str]:')
    lines.append('        """Return the keyword list for a code, or empty list if not found."""')
    lines.append('        return CODE_KEYWORDS.get(code, [])')
    lines.append('')
    lines.append('    @staticmethod')
    lines.append('    def pairing_partners(code: str) -> list[str]:')
    lines.append('        """Return the list of codes that must accompany this code ("always allocated with")."""')
    lines.append('        return PAIRING_RULES.get(code, [])')
    lines.append('')
    lines.append('    @staticmethod')
    lines.append('    def state_tax_subjects() -> list[str]:')
    lines.append('        """Return the list of state tax subject keywords (for X allocation rule)."""')
    lines.append('        return STATE_TAX_SUBJECTS')
    lines.append('')
    
    # Stats
    lines.append('if __name__ == "__main__":')
    lines.append('    prompt = render_taxonomy_prompt()')
    lines.append('    total_codes = sum(len(codes) for codes in ALLOCATION_CATEGORIES.values())')
    lines.append('    total_acts = len(ACTS_ALLOCATIONS)')
    lines.append('    total_exclusion = len(EXCLUSION_LIST)')
    lines.append('    total_keywords = sum(len(kws) for kws in CODE_KEYWORDS.values())')
    lines.append('    print(f"Taxonomy prompt length: {len(prompt)} chars")')
    lines.append('    print(f"Approx tokens (chars/4): {len(prompt) // 4}")')
    lines.append('    print(f"Categories: {len(ALLOCATION_CATEGORIES)}")')
    lines.append('    print(f"Allocation codes: {total_codes}")')
    lines.append('    print(f"Acts mapped: {total_acts}")')
    lines.append('    print(f"Exclusion items: {total_exclusion}")')
    lines.append('    print(f"Code keywords: {total_keywords}")')
    lines.append('    print()')
    lines.append('    print("First 500 chars:")')
    lines.append('    print(prompt[:500])')
    
    return "\n".join(lines)

# ------------------------------------------------------------------------------
# MAIN
# ------------------------------------------------------------------------------
if __name__ == "__main__":
    print("Generating taxonomy.py from Case Allocation Guide 4.9.htm...")
    content = generate_taxonomy()
    OUTPUT.write_text(content, encoding="utf-8")
    print(f"Wrote {len(content):,} chars to {OUTPUT}")
    print("Done.")