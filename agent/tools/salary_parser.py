"""Standardized salary string parser.

Handles formats:
  - "$100,000 - $150,000 USD"
  - "EUR 70,000 - 100,000"
  - "£80,000 - £120,000"
  - "$100,000+"
  - Empty / unparseable strings
"""

from __future__ import annotations

import re

# Currency symbol → ISO code mapping
_CURRENCY_SYMBOLS = {
    "$": "USD",
    "£": "GBP",
    "€": "EUR",
}

# Ordered regex patterns (most specific first)
_PATTERNS = [
    # Range with currency symbol: "$100,000 - $150,000" or "$100k - $150k"
    re.compile(
        r"(?P<sym>[£€$])\s*(?P<min>[\d,]+(?:\.\d+)?)\s*[kK]?\s*[-–—to]+\s*"
        r"[£€$]?\s*(?P<max>[\d,]+(?:\.\d+)?)\s*[kK]?\s*(?P<code>[A-Z]{3})?",
    ),
    # Currency-code-first range: "EUR 70,000 - 100,000"
    re.compile(
        r"(?P<code>USD|EUR|GBP|CAD|AUD|CHF|JPY|INR|SGD|AED)\s*"
        r"(?P<min>[\d,]+(?:\.\d+)?)\s*[kK]?\s*[-–—to]+\s*"
        r"(?P<max>[\d,]+(?:\.\d+)?)\s*[kK]?",
        re.IGNORECASE,
    ),
    # Single value with optional "+": "$100,000+" or "EUR 80,000"
    re.compile(
        r"(?P<sym>[£€$])\s*(?P<min>[\d,]+(?:\.\d+)?)\s*[kK]?\s*\+?\s*(?P<code>[A-Z]{3})?",
    ),
    # Code-first single value: "USD 100,000"
    re.compile(
        r"(?P<code>USD|EUR|GBP|CAD|AUD|CHF|JPY|INR|SGD|AED)\s*"
        r"(?P<min>[\d,]+(?:\.\d+)?)\s*[kK]?\s*\+?",
        re.IGNORECASE,
    ),
]


def _parse_number(raw: str) -> float | None:
    """Convert a numeric string like '100,000' or '100' to a float."""
    cleaned = raw.replace(",", "").strip()
    if not cleaned:
        return None
    try:
        val = float(cleaned)
        # Handle "k" suffix: if value < 1000, it was likely written as "100k"
        if val < 1000:
            val *= 1000
        return val
    except ValueError:
        return None


def parse_salary(raw: str) -> tuple[float | None, float | None, str]:
    """Parse a salary string into (min, max, currency_code).

    Returns (None, None, "") for empty or unparseable strings.
    """
    if not raw or not raw.strip():
        return (None, None, "")

    text = raw.strip()

    for pattern in _PATTERNS:
        m = pattern.search(text)
        if not m:
            continue

        groups = m.groupdict()

        # Resolve currency
        currency = ""
        if groups.get("code"):
            currency = groups["code"].upper()
        elif groups.get("sym"):
            currency = _CURRENCY_SYMBOLS.get(groups["sym"], "")

        min_val = _parse_number(groups.get("min", ""))
        max_val = _parse_number(groups.get("max", "")) if "max" in groups else None

        if min_val is not None:
            return (min_val, max_val, currency)

    return (None, None, "")


def format_salary(
    min_val: float | None, max_val: float | None, currency: str
) -> str:
    """Format parsed salary components back into a human-readable string."""
    if min_val is None:
        return ""

    sym_map = {"USD": "$", "GBP": "£", "EUR": "€"}
    sym = sym_map.get(currency, f"{currency} " if currency else "$")

    def _fmt(v: float) -> str:
        if v >= 1000:
            return f"{v:,.0f}"
        return f"{v:,.2f}"

    if max_val is not None:
        return f"{sym}{_fmt(min_val)} - {sym}{_fmt(max_val)}"
    return f"{sym}{_fmt(min_val)}"
