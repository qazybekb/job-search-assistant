"""Resume names ("variants"), read from the profile's resumes.yaml.

  active_variants()   the resumes in resumes.yaml, in order
  all_variants()      active ones plus retired_resumes (names saved jobs may use)
  default_variant()   the first active resume

The old constant names (ACTIVE_VARIANTS, ALL_VARIANTS, LEGACY_VARIANTS,
DEFAULT_VARIANT) still work as attributes of this module and are read when
used, so they follow the current profile.
"""

from __future__ import annotations

from pathlib import Path

from config.profile import get_profile, resolve_in_profile


def active_variants() -> list[str]:
    return get_profile().active_variants


def all_variants() -> list[str]:
    return get_profile().all_variants


def retired_variants() -> list[str]:
    return list(get_profile().retired_resumes)


def default_variant() -> str:
    return get_profile().default_variant


def sql_literal(name: str) -> str:
    return "'" + name.replace("'", "''") + "'"


def sql_check_list(extra=()) -> str:
    """A SQL-ready list of quoted resume names for CHECK constraints.

    ``extra`` adds names already stored in the database, so renaming a
    resume never makes old rows break the constraint.
    """
    names = list(dict.fromkeys(list(all_variants()) + [n for n in extra if n]))
    return ", ".join(sql_literal(v) for v in names)


def resume_pdf_paths() -> dict[str, Path]:
    """{resume name: PDF path} for every resume whose PDF exists.

    Active resumes use their file from resumes.yaml; retired ones use
    resumes/<name>.pdf in the profile folder when that file is there.
    """
    profile = get_profile()
    paths: dict[str, Path] = {r.name: r.file for r in profile.resumes}
    for name in profile.retired_resumes:
        paths.setdefault(name, resolve_in_profile(Path("resumes") / f"{name}.pdf", profile.folder))
    return {name: path for name, path in paths.items() if path.exists()}


_FUNCTIONS = {
    "ACTIVE_VARIANTS": active_variants,
    "ALL_VARIANTS": all_variants,
    "LEGACY_VARIANTS": retired_variants,
    "DEFAULT_VARIANT": default_variant,
}


def __getattr__(name: str):
    if name in _FUNCTIONS:
        return _FUNCTIONS[name]()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
