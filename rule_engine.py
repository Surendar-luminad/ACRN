"""
Maps extracted facts to allocation codes using deterministic rules from the Case Allocation Guide 4.9.
"""
from typing import Dict, List, Set


def apply_rules(facts: Dict[str, List[str]]) -> Set[str]:
    """Applies deterministic rules to map facts → codes."""
    codes = set()
    
    # Rule 1: Statutes → Codes
    statutes = {s.lower() for s in facts.get("statutes", [])}
    if "fcra" in statutes:
        codes.update(["BF", "BUY", "BANKD", "COMP", "BSI"])
    if "fdcpa" in statutes:
        codes.update(["BF", "BANKD", "COMP"])
    if "ucc" in statutes:
        codes.update(["BUY", "BANKD", "COMP"])
    if "11 u.s.c." in statutes or "bankruptcy code" in statutes:
        codes.update(["BCY", "TLHN"])
    if "lanham act" in statutes:
        codes.update(["COS", "BTR"])
    if "no surprises act" in statutes or "idr" in statutes:
        codes.update(["Health", "ILRL"])
    if "fmla" in statutes or "erisa" in statutes:
        codes.update(["FMLG", "Health"])
    
    # Rule 2: Claims → Codes
    claims = {c.lower() for c in facts.get("claims", [])}
    if "identity theft" in claims:
        codes.update(["CPTR", "TRA"])
    if "fraudulent transactions" in claims:
        codes.update(["TRA"])
    if "breach of fiduciary duty" in claims:
        codes.update(["COS", "BTR"])
    if "negligence" in claims:
        codes.add("AVI")
    if "personal injury" in claims:
        codes.add("AVI")
    if "opioid marketing" in claims:
        codes.add("Life Sciences")
    if "franchise dispute" in claims or "franchise termination" in claims:
        codes.update(["FRAN", "BTR"])
    
    # Rule 3: Key Facts → Codes
    key_facts = {kf.lower() for kf in facts.get("key_facts", [])}
    if "aviation" in key_facts:
        codes.add("AVI")
    if "opioid marketing" in key_facts:
        codes.add("Life Sciences")
    if "franchise agreement" in key_facts:
        codes.update(["FRAN", "BTR"])
    if "bankruptcy" in key_facts:
        codes.update(["BCY", "TLHN"])
    if "credit reporting" in key_facts:
        codes.update(["BANKD", "COMP", "BSI"])
    
    # Rule 4: Parties → Codes
    parties = {p.lower() for p in facts.get("parties", [])}
    if "bank" in parties or "credit union" in parties:
        codes.update(["BANKD", "COMP"])
    if "pharma" in parties or "pharmaceutical" in parties:
        codes.add("Life Sciences")
    if "airline" in parties:
        codes.add("AVI")
    if "franchise" in parties:
        codes.update(["FRAN", "BTR"])
    
    # Rule 5: Tax-credit fact patterns → codes
    if "false tax claims" in key_facts:
        codes.add("FED")
    if "sick and family leave credits" in key_facts or "employee retention credits" in key_facts:
        codes.update(["FMLG", "Health"])
    
    return codes


def allocate_codes(facts: Dict[str, List[str]]) -> List[str]:
    """Allocates codes from extracted facts."""
    codes = apply_rules(facts)
    return sorted(codes)