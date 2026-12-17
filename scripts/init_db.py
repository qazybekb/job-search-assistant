"""Apply pending database migrations.

Usage:
    uv run scripts/init_db.py        (reads DATABASE_URL from the environment or .env)
"""

import sys
from pathlib import Path

from dotenv import load_dotenv

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from db.database import migrate  # noqa: E402

if __name__ == "__main__":
    load_dotenv(_REPO_ROOT / ".env")
    applied = migrate()
    print("Applied: " + ", ".join(applied) if applied else "Database is up to date.")
