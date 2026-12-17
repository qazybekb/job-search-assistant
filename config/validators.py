"""Pydantic models for config validation.

Validates the shared YAML configs (config/skills.yaml) at load time. On
error: logs warnings with field-level detail but returns the raw dict (never
crashes the pipeline). The profile has its own checker: config/profile.py.
"""

import logging
import re
from pathlib import Path

from pydantic import BaseModel, field_validator

logger = logging.getLogger(__name__)


# -- Skills -----

class SkillEntry(BaseModel):
    aliases: list[str]

    @field_validator("aliases")
    @classmethod
    def aliases_compile(cls, v: list[str]) -> list[str]:
        for pattern in v:
            try:
                re.compile(pattern, re.IGNORECASE)
            except re.error as e:
                raise ValueError(f"invalid regex alias '{pattern}': {e}")
        return v

class SkillsConfig(BaseModel):
    skills: dict[str, SkillEntry]


# -- Public API -----

_VALIDATORS: dict[str, type[BaseModel]] = {
    "skills": SkillsConfig,
}


def validate_config(name: str, data: dict) -> dict:
    """Validate a single config dict. Returns data unchanged; logs warnings."""
    model_cls = _VALIDATORS.get(name)
    if not model_cls:
        return data
    try:
        model_cls.model_validate(data)
        logger.debug("Config '%s' validated OK", name)
    except Exception as e:
        logger.warning("Config '%s' validation warnings:\n%s", name, e)
    return data


def validate_all_configs() -> None:
    """Load and validate all YAML configs. Logs warnings but never raises."""
    import yaml

    config_dir = Path(__file__).parent
    files = {
        "skills": "skills.yaml",
    }
    for name, filename in files.items():
        path = config_dir / filename
        if not path.exists():
            logger.warning("Config file missing: %s", path)
            continue
        try:
            with open(path, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            validate_config(name, data)
        except Exception as e:
            logger.warning("Failed to load/validate %s: %s", filename, e)
