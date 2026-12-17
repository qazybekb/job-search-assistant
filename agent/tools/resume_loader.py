import logging
import re

import pdfplumber

from config.profile import get_profile, on_reset

logger = logging.getLogger(__name__)

# Cached resume texts: {"Data_Analyst": "text...", ...}
_resume_cache: dict[str, str] = {}


@on_reset
def _clear_cache() -> None:
    _resume_cache.clear()


def load_resume_text(pdf_path: str) -> str:
    """Extract text from a resume PDF and strip contact PII."""
    with pdfplumber.open(pdf_path) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    return strip_contact_pii(text)


def strip_contact_pii(text: str) -> str:
    """Remove email, phone, and address from resume text before LLM calls."""
    text = re.sub(r"\S+@\S+\.\S+", "[EMAIL]", text)
    text = re.sub(
        r"\+?1?\s*\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}", "[PHONE]", text
    )
    return text


def get_variants_config() -> dict:
    """{resume name: {"pdf_path", "description", "target_roles"}} from the profile."""
    return {
        r.name: {
            "pdf_path": str(r.file),
            "description": r.description,
            "target_roles": list(r.target_roles),
        }
        for r in get_profile().resumes
    }


def get_variant_path(variant_name: str) -> str:
    """Return absolute path to a resume's PDF."""
    resume = get_profile().resume(variant_name)
    if resume is None:
        raise KeyError(variant_name)
    return str(resume.file)


def load_all_variants() -> dict[str, str]:
    """Pre-load all resume texts into a dict. Cached after first call."""
    if _resume_cache:
        return _resume_cache

    for r in get_profile().resumes:
        try:
            _resume_cache[r.name] = load_resume_text(str(r.file))
        except FileNotFoundError:
            logger.warning("Resume PDF not found for %s: %s", r.name, r.file)
            _resume_cache[r.name] = ""
    return _resume_cache
