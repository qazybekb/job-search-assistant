"""Shared HTML-to-readable-text helper for job scrapers."""

import re
from html import unescape


def html_to_text(html: str | None) -> str:
    """Convert an HTML string (possibly double-escaped) into readable text.

    Some ATS APIs return content that is escaped more than once, so entities
    are unescaped twice before tags are turned into spaces, unescaped once
    more, then nbsp becomes a plain space and all whitespace is collapsed.
    """
    if not html:
        return ""
    text = unescape(unescape(html))
    text = re.sub(r"<[^>]+>", " ", text)
    text = unescape(text)
    text = text.replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()
