"""Shared question-to-answer matching for ATS form filling.

Provides:
  - QUESTION_PATTERNS: compiled regex list loaded from config/question_patterns.yaml
  - OPTION_EQUIVALENCES: spelling variation maps for fuzzy option matching
  - match_question(): regex match a label to an answer key
  - fuzzy_match_option(): 4-tier option matching (exact, substring, equivalence, LLM)
"""

import re
from pathlib import Path

import yaml

_CONFIG_PATH = Path(__file__).resolve().parent.parent.parent / "config" / "question_patterns.yaml"

# Load and compile at import time
with open(_CONFIG_PATH, encoding="utf-8") as _f:
    _data = yaml.safe_load(_f)

QUESTION_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(pat, re.IGNORECASE), key)
    for pat, key in _data["patterns"]
]

OPTION_EQUIVALENCES: dict[str, list[str]] = _data.get("option_equivalences", {})


def match_question(label_text: str, answers: dict | None = None) -> tuple[str | None, str | None]:
    """Match a question label to an answer key via regex.

    Args:
        label_text: The visible question/label text from the form.
        answers: Optional dict of answer keys → values. If provided and the
                 matched key exists, returns (key, answer). Otherwise (key, None).

    Returns:
        (key, answer) if matched, or (None, None) if no pattern matches.
    """
    text = label_text.strip().lower()
    for pattern, key in QUESTION_PATTERNS:
        if pattern.search(text):
            if answers is not None:
                answer = answers.get(key)
                if answer is not None and str(answer).strip():
                    return key, str(answer).strip()
                return key, None
            return key, None
    return None, None


def fuzzy_match_option(
    answer: str,
    option_texts: list[str],
    question: str = "",
    llm_picker=None,
) -> tuple[str | None, bool]:
    """Match an answer to a form option using 4 tiers.

    Tiers:
      1. Exact match (case-insensitive)
      2. Substring match (>50% overlap)
      3. Equivalence map (word-boundary match)
      4. LLM pick (optional, if llm_picker callable provided)

    Args:
        answer: The desired answer text.
        option_texts: Available form options.
        question: Original question (for LLM context).
        llm_picker: Optional callable(question, options) -> str | None.

    Returns:
        (matched_option_text, used_llm) or (None, False).
    """
    answer_lower = answer.strip().lower()

    # Tier 1: Exact match
    for opt in option_texts:
        if answer_lower == opt.strip().lower():
            return opt, False

    # Tier 2: Substring match (require >50% overlap)
    for opt in option_texts:
        opt_lower = opt.strip().lower()
        shorter = min(len(answer_lower), len(opt_lower))
        longer = max(len(answer_lower), len(opt_lower))
        if shorter > 0 and (answer_lower in opt_lower or opt_lower in answer_lower):
            if shorter / longer > 0.5:
                return opt, False

    # Tier 3: Equivalence map
    answer_canonical = None
    for canonical, variants in OPTION_EQUIVALENCES.items():
        if answer_lower == canonical or answer_lower in [v.lower() for v in variants]:
            answer_canonical = canonical
            break

    if answer_canonical:
        variant_set = {v.lower() for v in OPTION_EQUIVALENCES[answer_canonical]}
        variant_set.add(answer_canonical)
        for opt in option_texts:
            opt_lower = opt.strip().lower()
            for v in variant_set:
                if re.search(r"\b" + re.escape(v) + r"\b", opt_lower):
                    return opt, False

    # Tier 4: LLM pick
    if question and option_texts and llm_picker:
        picked = llm_picker(question, option_texts)
        if picked:
            return picked, True

    return None, False
