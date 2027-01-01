#!/usr/bin/env python3
"""Detect sensitive identifiers in text and PDFs.

Two severities:

- BLOCK: an SSN written as ddd-dd-dddd, a payment-card number (Luhn-valid, 15-16 digits).
  `vault_sync.commit` refuses a vault commit that contains one.
- REPORT: a labelled passport number, a labelled bank account number in a text that also has a routing
  number (the pair is what lets someone draw a check or ACH debit), an SSN written without dashes next
  to an SSN label. `scan_file` returns them, and a commit lets them through.

Not flagged: an account or routing number alone, and an international account number (IBAN). People give those
out to get paid.

Findings never carry the value: only the kind, the line and a masked hint (last 4).
"""
import re
import shutil
import subprocess
from pathlib import Path

# Well-known fake SSNs used in docs and tests, and SSA-invalid areas (000, 666, 9xx) or groups/serials of zeros.
FAKE_SSNS = {"123-45-6789", "078-05-1120", "219-09-9999"}
SSN = re.compile(r"(?<![\d-])(\d{3})-(\d{2})-(\d{4})(?![\d-])")
SSN_LABELLED = re.compile(r"(?i)\b(?:ssn|social security(?: number| no\.?)?)\b\W{0,5}(\d{9})(?!\d)")
# Grouped as printed on a card (4-4-4-4 or Amex 4-6-5), or bare digits next to a card word: a bare
# 16-digit run alone is too often a post or object id (one ID in ten passes Luhn by chance).
CARD = re.compile(r"(?<![\d-])(\d{4}([ -])\d{4}\2\d{4}\2\d{4}|\d{4}([ -])\d{6}\3\d{5})(?![\d-])")
CARD_LABELLED = re.compile(r"(?i)\b(?:card|visa|mastercard|amex|cc)\b[^\d\n]{0,20}(\d{15,16})(?!\d)")
LABELLED = [
    ("account-number", re.compile(r"(?i)\baccount (?:no\.?|number|#)\s*[:#]?\s*(\d{8,17})(?!\d)")),
    ("routing-number", re.compile(r"(?i)\brouting (?:no\.?|number|#)\s*[:#]?\s*(\d{9})(?!\d)")),
    ("passport-number", re.compile(r"(?i)\bpassport (?:no\.?|number|#)\s*[:#]?\s*([A-Z0-9]{6,9})\b")),
]
BLOCK_KINDS = {"ssn", "card-number"}


def _real_ssn(a, g, s):
    if f"{a}-{g}-{s}" in FAKE_SSNS:
        return False
    return not (a in ("000", "666") or a[0] == "9" or g == "00" or s == "0000")


def _luhn(digits):
    total, odd = 0, True
    for ch in reversed(digits):
        d = int(ch)
        if not odd:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
        odd = not odd
    return total % 10 == 0


def _mask(value):
    v = re.sub(r"[ -]", "", value)
    return f"…{v[-4:]}"


def scan_text(text):
    """[(kind, line_no, masked)] for every identifier found, BLOCK kinds included."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        for m in SSN.finditer(line):
            if _real_ssn(*m.groups()):
                out.append(("ssn", n, _mask(m.group(0))))
        for m in SSN_LABELLED.finditer(line):
            out.append(("ssn-undashed", n, _mask(m.group(1))))
        for m in [*CARD.finditer(line), *CARD_LABELLED.finditer(line)]:
            d = re.sub(r"[ -]", "", m.group(1))
            if len(d) in (15, 16) and d[0] in "3456" and _luhn(d) and len(set(d)) > 2:
                out.append(("card-number", n, _mask(d)))
        for kind, rx in LABELLED:
            for m in rx.finditer(line):
                out.append((kind, n, _mask(m.group(1))))
    # An account number counts only next to a routing number; a routing number alone is public.
    has_routing = any(k == "routing-number" for k, _, _ in out)
    return [f for f in out if f[0] != "routing-number" and (f[0] != "account-number" or has_routing)]


def pdf_text(path):
    """Text of a PDF via pdftotext, or None when the tool is missing or the PDF has no text layer."""
    tool = shutil.which("pdftotext")
    if not tool:
        return None
    r = subprocess.run([tool, "-q", str(path), "-"], capture_output=True, text=True, errors="ignore")
    return r.stdout if r.returncode == 0 and r.stdout.strip() else None


TEXT_SUFFIXES = {".md", ".txt", ".toml", ".yaml", ".yml", ".json", ".csv", ".tsv", ".html", ".py", ".sql"}


def scan_file(path):
    """(findings, note). note is 'no-text' for a PDF without a text layer or tool, 'skipped' for other binaries."""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".pdf":
        text = pdf_text(p)
        return (scan_text(text), None) if text is not None else ([], "no-text")
    if suffix in TEXT_SUFFIXES or not suffix:
        try:
            return scan_text(p.read_text(errors="ignore")), None
        except (OSError, UnicodeDecodeError):
            return [], "skipped"
    return [], "skipped"


def blocking(findings):
    return [f for f in findings if f[0] in BLOCK_KINDS]
