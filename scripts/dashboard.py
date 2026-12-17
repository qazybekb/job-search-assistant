# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Open the dashboard on this computer.

    uv run scripts/dashboard.py              http://localhost:3000
    uv run scripts/dashboard.py --port 3100  another port

It listens on localhost only, so other computers on your network cannot
reach it. Sign-in is skipped there (LOCAL_NO_LOGIN=1 in web/.env.local).
Stop it with Ctrl+C.
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Open the dashboard on this computer.")
    parser.add_argument("--port", type=int, default=3000)
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):   # never crash on a character the console cannot show
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass

    npx = shutil.which("npx")
    if not npx:
        print("Node.js is not installed (https://nodejs.org), or not on PATH.", file=sys.stderr)
        return 1
    if not (WEB / "node_modules").exists() or not (WEB / ".env.local").exists():
        print("The dashboard is not set up yet. Run: uv run scripts/setup.py", file=sys.stderr)
        return 1

    env = dict(os.environ, NEXT_TELEMETRY_DISABLED="1")
    # Resume links fall back to the PDFs in your profile folder.
    env.setdefault("RESUMES_DIR", str(_profile_dir() / "resumes"))
    print(f"Dashboard: http://localhost:{args.port}   (Ctrl+C to stop)", flush=True)
    try:
        return subprocess.call([npx, "next", "dev", "-H", "localhost", "-p", str(args.port)], cwd=str(WEB), env=env)
    except KeyboardInterrupt:
        return 0


def _profile_dir() -> Path:
    raw = os.environ.get("AUTO_APPLY_PROFILE", "").strip()
    return Path(raw).expanduser().resolve() if raw else ROOT / "profile"


if __name__ == "__main__":
    sys.exit(main())
