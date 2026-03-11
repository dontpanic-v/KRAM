"""Canonical law catalog -- the single source of truth for law identity.

Maps each PDF filename to a clean (law_name, law_code) pair.
The ingest pipeline uses this instead of flaky auto-detection.
"""

CATALOG = {
    "Civil_Code_of_Cambodia_JICA.pdf": {
        "law_name": "Civil Code of Cambodia",
        "law_code": "CC",
    },
    "Code_of_Civil_Procedure_of_Cambodia_JICA.pdf": {
        "law_name": "Code of Civil Procedure",
        "law_code": "CCP",
    },
    "Code_of_Criminal_Procedure_2007.pdf": {
        "law_name": "Code of Criminal Procedure",
        "law_code": "CCRP",
    },
    "Constitution_of_the_Kingdom_of_Cambodia_(1993_with_amendments).pdf": {
        "law_name": "Constitution of the Kingdom of Cambodia",
        "law_code": "CONST",
    },
    "Criminal_Code_(Penal Code)_2009.pdf": {
        "law_name": "Criminal Code",
        "law_code": "CRIM",
    },
    "Labour_Law_(1997_with_key_amendments).pdf": {
        "law_name": "Labour Law",
        "law_code": "LAB",
    },
    "Land_Law_(2001).pdf": {
        "law_name": "Land Law",
        "law_code": "LAND",
    },
    "Law_on_Investment_(2021_updated_version).pdf": {
        "law_name": "Law on Investment",
        "law_code": "INV",
    },
    "Law_on_Marriage_and_Family_(1989).pdf": {
        "law_name": "Law on Marriage and Family",
        "law_code": "MAR",
    },
    "Law_on_Taxation_(1997_with_amendments).pdf": {
        "law_name": "Law on Taxation",
        "law_code": "TAX",
    },
}

CANONICAL_NAMES = {v["law_code"]: v["law_name"] for v in CATALOG.values()}


def lookup_pdf(filename):
    """Return (law_name, law_code) for a PDF filename, or None."""
    entry = CATALOG.get(filename)
    if entry:
        return entry["law_name"], entry["law_code"]
    return None


def canonical_name(law_code, fallback=None):
    """The clean law name for a law_code."""
    return CANONICAL_NAMES.get(law_code, fallback if fallback is not None else law_code)
