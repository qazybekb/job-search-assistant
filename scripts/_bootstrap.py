"""Start a script with the project's own Python (.venv), on any system.

The commands in scripts/ are run as ``uv run scripts/<name>.py``, which uses
the project's .venv. If someone starts one with another Python, the script
runs itself again with the .venv's Python. Written for old Pythons too, so it
can explain what to do.
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def venv_python() -> Path:
    if os.name == "nt":
        return ROOT / ".venv" / "Scripts" / "python.exe"
    return ROOT / ".venv" / "bin" / "python"


def in_venv() -> bool:
    try:
        return Path(sys.prefix).resolve() == (ROOT / ".venv").resolve()
    except OSError:
        return False


def safe_console() -> None:
    """Never crash on a character the console cannot show (Windows)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


def ensure_venv() -> None:
    """Re-run the current script with .venv's Python if needed; set up imports."""
    safe_console()
    if not in_venv():
        python = venv_python()
        if not python.exists():
            print("The project is not set up yet. Run first:\n    uv run scripts/setup.py", file=sys.stderr)
            sys.exit(1)
        script = Path(sys.argv[0]).resolve()
        sys.exit(subprocess.call([str(python), str(script)] + sys.argv[1:]))
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)


def load_env() -> None:
    """Read .env (DATABASE_URL, DEEPSEEK_API_KEY, ...) without printing it."""
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
