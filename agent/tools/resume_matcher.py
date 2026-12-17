"""Resume-JD semantic similarity using BAAI/bge-large-en-v1.5.

Lazy-loads the base model, pre-computes embeddings for all resume PDFs
(cached for the process lifetime).

If the model fails to download/load, all scoring functions degrade gracefully
to 0.0 so the pipeline continues (policy routes to review_queue).
"""

from __future__ import annotations

import logging

import numpy as np
import torch

from agent.tools.resume_loader import load_all_variants
from config.profile import on_reset

logger = logging.getLogger(__name__)

_BASE_MODEL = "BAAI/bge-large-en-v1.5"

# Module-level cache (same pattern as resume_loader._resume_cache)
_model = None
_tokenizer = None
_model_failed = False
_variant_embeddings: dict[str, np.ndarray] = {}


@on_reset
def _clear_embeddings() -> None:
    _variant_embeddings.clear()


def _get_model():
    """Lazy-load the base bi-encoder model."""
    global _model, _tokenizer, _model_failed
    if _model_failed:
        return None, None
    if _model is None:
        try:
            from transformers import AutoModel, AutoTokenizer

            _tokenizer = AutoTokenizer.from_pretrained(_BASE_MODEL)
            _model = AutoModel.from_pretrained(_BASE_MODEL)
            _model.eval()
        except Exception as e:
            logger.error("Failed to load resume matcher model: %s", e)
            _model_failed = True
            return None, None
    return _model, _tokenizer


def _encode(text: str) -> np.ndarray | None:
    """Encode text into a normalized embedding vector. Returns None if model unavailable."""
    model, tokenizer = _get_model()
    if model is None or tokenizer is None:
        return None
    # Truncate to model max length (512 tokens for bge-large)
    inputs = tokenizer(text, return_tensors="pt", truncation=True, max_length=512, padding=True)
    with torch.no_grad():
        outputs = model(**inputs)
    # CLS token embedding
    emb = outputs.last_hidden_state[:, 0, :].squeeze().numpy()
    # L2 normalize
    norm = np.linalg.norm(emb)
    if norm > 0:
        emb = emb / norm
    return emb


def _get_variant_embeddings() -> dict[str, np.ndarray]:
    """Pre-compute and cache embeddings for all resume variant PDFs."""
    global _variant_embeddings
    if _variant_embeddings:
        return _variant_embeddings

    variants = load_all_variants()
    for name, text in variants.items():
        if text:
            emb = _encode(text)
            if emb is not None:
                _variant_embeddings[name] = emb
    return _variant_embeddings


def _cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Cosine similarity between two normalized vectors."""
    return float(np.dot(a, b))


def jd_resume_match(description: str, variant: str) -> float:
    """Return cosine similarity [0, 1] between a JD and a resume variant.

    Args:
        description: Full job description text.
        variant: Resume name from the profile.

    Returns:
        Cosine similarity score, or 0.0 if the variant has no embedding or model unavailable.
    """
    embeddings = _get_variant_embeddings()
    resume_emb = embeddings.get(variant)
    if resume_emb is None:
        return 0.0

    jd_emb = _encode(description)
    if jd_emb is None:
        return 0.0
    return _cosine_similarity(jd_emb, resume_emb)


def jd_resume_match_all(description: str) -> dict[str, float]:
    """Score all resume variants against a job description.

    Useful for variant override — pick the highest-similarity variant.

    Returns:
        Dict mapping variant name to cosine similarity score.
    """
    embeddings = _get_variant_embeddings()
    if not embeddings:
        return {}

    jd_emb = _encode(description)
    if jd_emb is None:
        return {}
    return {name: _cosine_similarity(jd_emb, emb) for name, emb in embeddings.items()}
