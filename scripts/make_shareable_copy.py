# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Make a clean copy of this project to share, with nothing personal in it.

    uv run scripts/make_shareable_copy.py DEST

Copies the files git tracks at the last commit (HEAD) into the new folder
DEST, without the git history, and leaves out ROADMAP.md and
docs/improvement-plan.md (the owner's own plans). Uncommitted changes are
not copied: commit first.

Before writing anything it checks every file and refuses to make the copy
if it finds:
  - anything from profile/ (your settings, resumes and answers)
  - a .env file, or another answer file outside profile.example/
  - a PDF other than the example resumes in profile.example/resumes/
  - your name, email or phone, read now from profile/personal_info.yaml,
    from git (commit authors, your git settings) and from the GitHub
    address of this repository
  - something that looks like a key, token or password
  - a full path into a home folder (/Users/name/..., /home/name/..., C:\\Users\\name\\...)

It only creates files: it does not create a repository or upload anything.
Uses only Python's standard library.
"""

import argparse
import io
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
LEFT_OUT = {"ROADMAP.md", "docs/improvement-plan.md"}
EXAMPLE_PREFIX = "profile.example/"
ANSWER_FILES = {"personal_info.yaml", "screening_answers.yaml", "learned_answers.yaml"}
PERSONAL_KEYS = ("first_name", "last_name", "legal_first_name", "legal_last_name", "preferred_name",
                 "email", "phone", "linkedin_url", "github_url", "portfolio_url", "website_url")

KEY_PATTERNS = [
    ("an API key (sk-...)", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("a GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{20,}")),
    ("an AWS key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("a Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("a Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("a private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("a password in a database address", re.compile(r"postgres(?:ql)?://[^:\s/@]+:(?!pass@|auto_apply@|postgres@|PASSWORD@)[^@\s/]{6,}@")),
    ("a secret value", re.compile(
        r"(?i)\b(?:api[_-]?key|secret|token|password)\b[\"']?\s*[:=]\s*[\"']?(?=[A-Za-z0-9_\-+/]*\d)"
        r"(?=[A-Za-z0-9_\-+/]*[A-Za-z])[A-Za-z0-9_\-+/]{24,}")),
]
HOME_PATH = re.compile(r"(?:/Users/|/home/)(?!runner/|you/|name/|USER/|<)[A-Za-z0-9._-]+/|[A-Za-z]:\\\\?Users\\\\?(?!name\\)[A-Za-z0-9._-]+")


class Refused(Exception):
    pass


def _git(*args) -> str:
    result = subprocess.run(["git", *args], cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            universal_newlines=True)
    return result.stdout if result.returncode == 0 else ""


def _yaml_values(path: Path, keys) -> list:
    """The values of simple 'key: value' lines (no YAML library needed)."""
    if not path.exists():
        return []
    found = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"\s*([a-z_]+)\s*:\s*(.*?)\s*(?:#.*)?$", line)
        if m and m.group(1) in keys and m.group(2) not in ("", "null", "~"):
            found.append(m.group(2).strip("\"'"))
    return found


def owner_terms(root: Path = ROOT) -> list:
    """Words that identify the owner, found now: never stored in this file."""
    terms = set()
    profile = Path(os.environ.get("AUTO_APPLY_PROFILE") or root / "profile")
    terms.update(_yaml_values(profile / "personal_info.yaml", PERSONAL_KEYS))
    authors = _git("log", "--format=%an%n%ae").splitlines()
    for key in ("user.name", "user.email"):
        authors.append(_git("config", key).strip())
    remote = _git("remote", "get-url", "origin").strip()
    m = re.search(r"[:/]([^/:]+)/[^/]+?(?:\.git)?$", remote)
    if m:
        terms.add(m.group(1))
    for value in authors:
        value = value.strip()
        if not value:
            continue
        terms.add(value)
        if "@" in value:
            local = value.split("@")[0].split("+")[-1]
            if len(local) >= 4:
                terms.add(local)
        else:
            terms.update(part for part in re.split(r"\s+", value) if len(part) >= 4)
    home = str(Path.home())
    if len(home) > 1:
        terms.add(home)
    # Generic words that would match everywhere are not identifying.
    return sorted(t for t in terms if len(t) >= 4 and t.lower() not in {"claude", "github", "noreply", "users"})


def _phone_pattern(term: str):
    digits = re.sub(r"\D", "", term)
    if len(digits) < 7 or not re.fullmatch(r"[\d\s()+.-]+", term):
        return None
    return re.compile(r"\D?".join(digits[-10:]))


def check_files(files: dict, terms: list) -> list:
    """Every reason not to share these files: [(path, reason), ...]."""
    found = []
    patterns = []
    for term in terms:
        phone = _phone_pattern(term)
        patterns.append((term, phone or re.compile(re.escape(term), re.IGNORECASE)))
    for path, data in sorted(files.items()):
        p = PurePosixPath(path)
        name = p.name
        in_example = path.startswith(EXAMPLE_PREFIX)
        if path.startswith("profile/") or path == "profile":
            found.append((path, "is in profile/, your own settings and resumes"))
        if (name == ".env" or name.startswith(".env.")) and name != ".env.example":
            found.append((path, "is a .env file (keys and passwords)"))
        if name in ANSWER_FILES and not in_example:
            found.append((path, "is a personal answer file"))
        if name.lower().endswith(".pdf") and not (in_example and path.count("/") == 2 and "/resumes/" in path):
            found.append((path, "is a PDF outside profile.example/resumes/"))
        text = data.decode("utf-8", errors="replace")
        for label, pattern in KEY_PATTERNS:
            if pattern.search(text):
                found.append((path, f"contains what looks like {label}"))
        m = HOME_PATH.search(text)
        if m:
            found.append((path, f"contains a home-folder path ({m.group(0)[:20]}...)"))
        for term, pattern in patterns:
            if pattern.search(text):
                found.append((path, "contains your name, email, phone or account (not shown here)"))
                break
    return found


def tracked_files() -> dict:
    """The files git tracks at HEAD: {path: bytes}."""
    result = subprocess.run(["git", "archive", "--format=tar", "HEAD"], cwd=str(ROOT), stdout=subprocess.PIPE)
    if result.returncode != 0:
        raise Refused("git could not read the last commit. Is this a git checkout with at least one commit?")
    files = {}
    with tarfile.open(fileobj=io.BytesIO(result.stdout)) as tar:
        for member in tar.getmembers():
            if member.isfile():
                files[member.name] = (tar.extractfile(member).read(), member.mode)
    return files


def make_copy(dest: Path) -> int:
    dest = dest.expanduser().resolve()
    if dest.exists() and any(dest.iterdir()):
        raise Refused(f"{dest} is not empty. Give a new folder.")
    if ROOT == dest or ROOT in dest.parents:
        raise Refused("Give a folder outside this project.")
    files = {p: v for p, v in tracked_files().items() if p not in LEFT_OUT}
    problems = check_files({p: data for p, (data, _) in files.items()}, owner_terms())
    if problems:
        lines = "\n".join(f"  - {path}: {reason}" for path, reason in problems)
        raise Refused(f"Not copied. These files must not be shared:\n{lines}\n"
                      "Fix them (or stop tracking them with git rm --cached), commit, and run this again.")
    if _git("status", "--porcelain", "--untracked-files=no").strip():
        print("Note: you have uncommitted changes; they are not in the copy (it is made from the last commit).")
    for path, (data, mode) in files.items():
        target = dest / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        if mode & 0o111:
            target.chmod(0o755)
    return len(files)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Make a clean copy of this project to share.")
    parser.add_argument("dest", type=Path, help="a new, empty folder")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):   # never crash on a character the console cannot show
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    try:
        count = make_copy(args.dest)
    except Refused as e:
        print(e, file=sys.stderr)
        return 1
    print(f"Copied {count} files to {args.dest.expanduser().resolve()} (no history, nothing personal found).")
    print("Left out: " + ", ".join(sorted(LEFT_OUT)) + ".")
    print("Nothing was uploaded. To share it, make a new repository from that folder yourself.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
