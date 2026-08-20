"""
Extracts structured facts from legal document text for deterministic code allocation.

Output schema:
{
  "statutes": ["FCRA", "FDCPA", "15 U.S.C. § 1681"],
  "parties": ["Primis Bank", "Manalis"],
  "claims": ["identity theft", "breach of contract"],
  "holdings": ["motion to compel arbitration granted"],
  "procedural_posture": "motion to dismiss",
  "key_facts": ["dispute over credit reporting", "fraudulent transactions"]
}
"""

import re
from typing import Dict, List, Optional


def extract_statutes(text: str) -> List[str]:
    """Extracts cited statutes from text (e.g., "FCRA", "15 U.S.C. § 1681")."""
    statute_patterns = [
        r"\bFCRA\b",
        r"\bFDCPA\b",
        r"\bUCC\b",
        r"\b15 U\.S\.C\. § [0-9]+",
        r"\b11 U\.S\.C\. § [0-9]+",
        r"\bLanham Act\b",
        r"\bBankruptcy Code\b",
        r"\bNo Surprises Act\b",
        r"\bIDR\b",
        r"\bFMLA\b",
        r"\bERISA\b"
    ]
    statutes = set()
    for pattern in statute_patterns:
        statutes.update(re.findall(pattern, text, re.IGNORECASE))
    return sorted(statutes)


def extract_parties(text: str) -> List[str]:
    """Extracts party names (e.g., "Primis Bank", "Manalis")."""
    # Common legal party types
    party_keywords = [
        r"\bBank\b",
        r"\bCredit Union\b",
        r"\bFranchise[ds]?\b",
        r"\bPharma(ceutical)?\b",
        r"\bAirline\b",
        r"\bInsurance\b",
        r"\bTrust\b",
        r"\bLLC\b",
        r"\bInc\.?\b",
        r"\bCorp\.?\b"
    ]
    parties = set()
    for pattern in party_keywords:
        parties.update(re.findall(pattern, text, re.IGNORECASE))
    
    # Extract named entities (simplified)
    named_entities = re.findall(r"\b([A-Z][a-z]+ [A-Z][a-z]+)\b", text)
    parties.update(named_entities)
    return sorted(parties)


def extract_claims(text: str) -> List[str]:
    """Extracts claims (e.g., "identity theft", "breach of fiduciary duty")."""
    claim_patterns = [
        r"\bidentity theft\b",
        r"\bfraud(ulent)? (transactions?|charges?)\b",
        r"\bcredit reporting\b",
        r"\bbreach of (contract|fiduciary duty)\b",
        r"\bnegligence\b",
        r"\bpersonal injury\b",
        r"\bopioid marketing\b",
        r"\bfranchise (dispute|termination)\b",
        r"\baviation (incident|accident)\b",
        r"\bmotion to compel arbitration\b"
    ]
    claims = set()
    for pattern in claim_patterns:
        claims.update(re.findall(pattern, text, re.IGNORECASE))
    return sorted(claims)


def extract_holdings(text: str) -> List[str]:
    """Extracts holdings (e.g., "motion to compel arbitration granted")."""
    holding_patterns = [
        r"\bmotion to (compel arbitration|dismiss|for summary judgment) (granted|denied)\b",
        r"\b(summary judgment|judgment on the pleadings) (granted|denied)\b",
        r"\b(plaintiff|defendant)['’]s motion (granted|denied)\b"
    ]
    holdings = set()
    for pattern in holding_patterns:
        holdings.update(re.findall(pattern, text, re.IGNORECASE))
    return sorted(holdings)


def extract_procedural_posture(text: str) -> Optional[str]:
    """Extracts procedural posture (e.g., "motion to dismiss")."""
    posture_patterns = [
        r"\bmotion to dismiss\b",
        r"\bmotion for summary judgment\b",
        r"\bsummary judgment\b",
        r"\bmotion to compel arbitration\b",
        r"\bbankruptcy proceedings?\b"
    ]
    for pattern in posture_patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return match.group(0)
    return None


def extract_sections(text: str) -> Dict[str, str]:
    """Splits document into sections (e.g., "Background", "Holdings")."""
    section_pattern = r"\b(Background|Holdings?|Claims?|Procedural History|Facts|Discussion|Analysis|Ruling|Opinion|Order)\b"
    sections = {}
    current_section = "Other"
    for line in text.split("\n"):
        match = re.search(section_pattern, line, re.IGNORECASE)
        if match:
            current_section = match.group(1).title()
        if current_section not in sections:
            sections[current_section] = ""
        sections[current_section] += line + "\n"
    return sections


def extract_key_facts(text: str) -> List[str]:
    """Extracts key facts with context (e.g., "aviation" only if primary subject)."""
    sections = extract_sections(text)
    facts = set()
    
    # High-weight sections (Holdings, Claims, Ruling)
    high_weight_sections = ["Holdings", "Claims", "Ruling", "Opinion", "Order"]
    
    # Fact patterns with context
    fact_patterns = [
        (r"\bdispute over (credit reporting|identity theft|fraudulent transactions)\b", ["Background", "Facts", "Holdings"]),
        (r"\b(in-flight|aviation) (injury|accident|incident)\b", high_weight_sections),
        (r"\b(opioid|pharmaceutical) marketing\b", high_weight_sections),
        (r"\bfranchise (agreement|termination|dispute)\b", high_weight_sections),
        (r"\b(bankruptcy|Chapter 11) filings?\b", high_weight_sections),
        (r"\b(No Surprises Act|IDR)\b", high_weight_sections),
        (r"\b(Sick and Family Leave Credits|Employee Retention Credits)\b", high_weight_sections),
        (r"\b(franchise agreement|franchise law)\b", high_weight_sections),
        (r"\b(New York trusts|wills|estates)\b", high_weight_sections)
    ]
    
    for pattern, allowed_sections in fact_patterns:
        for section_name, section_text in sections.items():
            if section_name in allowed_sections:
                matches = re.findall(pattern, section_text, re.IGNORECASE)
                for match in matches:
                    if isinstance(match, tuple):
                        facts.add(" ".join(match).strip())
                    else:
                        facts.add(match)
    
    return sorted(facts)


def extract_facts(text: str) -> Dict[str, List[str]]:
    """Extracts structured facts from document text."""
    return {
        "statutes": extract_statutes(text),
        "parties": extract_parties(text),
        "claims": extract_claims(text),
        "holdings": extract_holdings(text),
        "procedural_posture": extract_procedural_posture(text),
        "key_facts": extract_key_facts(text)
    }