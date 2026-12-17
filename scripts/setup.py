# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Set up auto-apply on this computer. Safe to run again at any time.

    uv run scripts/setup.py
    uv run scripts/setup.py --db local           use a Postgres already on this computer
    uv run scripts/setup.py --database-url URL   use this database

What it does, skipping every step that is already done:
  1. checks for uv (Python packages), Node.js and npm (dashboard)
  2. installs the Python packages into .venv
  3. picks a database: Docker (starts the one in docker-compose.yml), or a
     Postgres already running on this computer
  4. creates .env and web/.env.local if they do not exist (it never
     overwrites a file you have filled in)
  5. creates profile/ from profile.example/ if it does not exist
  6. creates the database tables
  7. installs the dashboard's packages

It never asks for or prints your DeepSeek key: you type it into .env yourself.

Uses only Python's standard library, so it runs before anything is installed.
The "script" block at the top tells `uv run` to start it with a bare Python,
without installing the project first, so the checks below come first.
"""

import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
ENV_EXAMPLE = ROOT / ".env.example"
WEB_ENV_FILE = ROOT / "web" / ".env.local"
PROFILE = ROOT / "profile"
PROFILE_EXAMPLE = ROOT / "profile.example"

DOCKER_URL = "postgresql://auto_apply:auto_apply@127.0.0.1:5433/auto_apply"
LOCAL_URL_TEMPLATE = "postgresql://{user}@localhost:5432/auto_apply"
PLACEHOLDER_URL = "postgresql://user:pass@localhost:5432/auto_apply"
MIN_NODE = 20


class SetupError(Exception):
    pass


def say(text: str = "") -> None:
    print(text, flush=True)


def safe_console() -> None:
    """Never crash on a character the console cannot show (Windows)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


def step(text: str) -> None:
    say(f"\n== {text}")


def program(name: str) -> str:
    """The full path of a program, e.g. npm -> C:\\...\\npm.cmd on Windows."""
    found = shutil.which(name)
    if not found:
        raise SetupError(f"'{name}' was not found. Install it, open a new terminal, and run setup again.")
    return found


def run(cmd, cwd=None, quiet=False) -> None:
    shown = " ".join(str(c) for c in cmd)
    say(f"   $ {shown}")
    try:
        result = subprocess.run(
            [program(str(cmd[0]))] + [str(c) for c in cmd[1:]], cwd=str(cwd or ROOT),
            stdout=subprocess.PIPE if quiet else None, stderr=subprocess.STDOUT if quiet else None,
            universal_newlines=True, encoding="utf-8", errors="replace",
        )
    except OSError as e:
        raise SetupError(f"Could not start {cmd[0]}: {e}")
    if result.returncode != 0:
        if quiet and result.stdout:
            say(result.stdout[-3000:])
        raise SetupError(f"This command failed: {shown}")


def venv_python() -> Path:
    if os.name == "nt":
        return ROOT / ".venv" / "Scripts" / "python.exe"
    return ROOT / ".venv" / "bin" / "python"


def read_env(path: Path) -> dict:
    values = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", line)
        if m and not line.lstrip().startswith("#"):
            values[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return values


# ---------------------------------------------------------------- 1. tools

def _apple_silicon() -> bool:
    try:
        out = subprocess.run(["sysctl", "-n", "hw.optional.arm64"], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, universal_newlines=True).stdout
    except OSError:
        return False
    return out.strip() == "1"


def check_platform() -> None:
    """Stop early, in plain words, where the packages cannot be installed."""
    if platform.system() == "Darwin" and platform.machine() == "x86_64":
        if _apple_silicon():
            raise SetupError(
                "This Mac has Apple silicon, but uv or Python here runs as Intel (Rosetta).\n"
                "   Install uv for Apple silicon (https://docs.astral.sh/uv/getting-started/installation/),\n"
                "   open a new terminal, and run setup again.")
        raise SetupError(
            "Macs with an Intel processor are not supported: PyTorch, which ranks the jobs, is no longer\n"
            "   published for them. Use a Mac with Apple silicon (M1 or later), Windows or Linux.")


def in_project_venv() -> bool:
    try:
        return Path(sys.prefix).resolve() == (ROOT / ".venv").resolve()
    except OSError:
        return False


def check_tools(skip_web: bool) -> None:
    step("Checking the tools this project needs")
    check_platform()
    problems = []
    if not shutil.which("uv"):
        problems.append(
            "uv is not installed. It installs the right Python and packages for you.\n"
            "      Install it from https://docs.astral.sh/uv/getting-started/installation/\n"
            "      (macOS/Linux: curl -LsSf https://astral.sh/uv/install.sh | sh ;\n"
            "       Windows: powershell -c \"irm https://astral.sh/uv/install.ps1 | iex\"),\n"
            "      then open a new terminal and run this command again."
        )
    else:
        say("   uv: found")
    if not skip_web:
        node = shutil.which("node")
        if not node or not shutil.which("npm"):
            problems.append(f"Node.js {MIN_NODE} or newer (with npm) is needed for the dashboard: "
                            "https://nodejs.org (choose the LTS version).")
        else:
            out = subprocess.run([node, "--version"], stdout=subprocess.PIPE, universal_newlines=True,
                                 encoding="utf-8", errors="replace").stdout
            m = re.match(r"v(\d+)", out.strip())
            if m and int(m.group(1)) < MIN_NODE:
                problems.append(f"Node.js {out.strip()} is too old; install {MIN_NODE} or newer from https://nodejs.org.")
            else:
                say(f"   Node.js: {out.strip()}")
    if problems:
        raise SetupError("Please install first:\n   - " + "\n   - ".join(problems))


# ---------------------------------------------------------------- 2. python packages

def install_python() -> None:
    step("Installing the Python packages into .venv (the first time takes a few minutes)")
    if in_project_venv() and os.name == "nt":
        # Windows cannot replace files of the Python that is running this.
        result = subprocess.run([program("uv"), "sync", "--frozen", "--check"], cwd=str(ROOT),
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if result.returncode != 0:
            raise SetupError("The packages need updating, which Windows cannot do from inside .venv.\n"
                             "   Run setup like this instead:  uv run scripts/setup.py")
        say("   Already up to date.")
        return
    run(["uv", "sync", "--frozen"])


# ---------------------------------------------------------------- 3. database

def docker_ready() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        result = subprocess.run([shutil.which("docker"), "info"], stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def can_connect(url: str, create: bool = False) -> str:
    """'' if the database answers, else the reason. With create=True, make the
    database first when the server answers but the database does not exist."""
    code = r"""
import sys, psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
url, create = sys.argv[1], sys.argv[2] == "1"
try:
    psycopg.connect(url, connect_timeout=5).close()
except psycopg.OperationalError as e:
    if not (create and "does not exist" in str(e)):
        print(str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__); sys.exit(1)
    info = conninfo_to_dict(url); name = info["dbname"]; info["dbname"] = "postgres"
    with psycopg.connect(make_conninfo(**info), autocommit=True, connect_timeout=5) as c:
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    print("created", file=sys.stderr)
"""
    result = subprocess.run([str(venv_python()), "-c", code, url, "1" if create else "0"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                            encoding="utf-8", errors="replace")
    if "created" in result.stderr:
        say("   Created the database.")
    return "" if result.returncode == 0 else (result.stdout.strip() or result.stderr.strip()[-300:])


def start_docker_db() -> str:
    say("   Starting the database in Docker (docker compose up -d db)...")
    run(["docker", "compose", "up", "-d", "db"])
    for _ in range(60):
        if not can_connect(DOCKER_URL):
            say("   The database is ready.")
            return DOCKER_URL
        time.sleep(2)
    raise SetupError("The Docker database did not start within 2 minutes. See: docker compose logs db")


def choose_database(args) -> str:
    step("Choosing the database")
    existing = read_env(ENV_FILE).get("DATABASE_URL", "")
    if args.database_url:
        url = args.database_url
        say("   Using the database given on the command line.")
    elif existing and existing != PLACEHOLDER_URL:
        url = existing
        say("   Using DATABASE_URL from your .env.")
        if url == DOCKER_URL and docker_ready() and can_connect(url) != "":
            return start_docker_db()   # the Docker database is stopped: start it
    elif args.db == "docker" or (args.db == "auto" and docker_ready()):
        if not docker_ready():
            raise SetupError("Docker is not running. Start Docker Desktop and run this again,\n"
                             "or use a Postgres on this computer:  uv run scripts/setup.py --db local")
        return start_docker_db()
    else:
        user = os.environ.get("USER") or os.environ.get("USERNAME") or "postgres"
        url = LOCAL_URL_TEMPLATE.format(user=user)
        say(f"   Docker is not running, so trying a Postgres on this computer (port 5432, user {user}).")
    problem = can_connect(url, create=True)
    if problem:
        raise SetupError(
            "Could not reach the database: " + problem + "\n"
            "   Choose one:\n"
            "   - Install and start Docker Desktop, then run:  uv run scripts/setup.py --db docker\n"
            "   - Install Postgres (https://www.postgresql.org/download/) and run:\n"
            "       uv run scripts/setup.py --database-url postgresql://USER:PASSWORD@localhost:5432/auto_apply"
        )
    say("   The database answers.")
    return url


# ---------------------------------------------------------------- 4. env files

def write_env(url: str) -> None:
    step("Settings files (.env and web/.env.local)")
    if not ENV_FILE.exists():
        text = ENV_EXAMPLE.read_text(encoding="utf-8").replace(PLACEHOLDER_URL, url)
        ENV_FILE.write_text(text, encoding="utf-8")
        say("   Created .env.")
    else:
        text = ENV_FILE.read_text(encoding="utf-8")
        current = read_env(ENV_FILE).get("DATABASE_URL", "")
        if not current or current == PLACEHOLDER_URL:
            if current:
                text = text.replace(PLACEHOLDER_URL, url)
            else:
                text = text.rstrip("\n") + f"\nDATABASE_URL={url}\n"
            ENV_FILE.write_text(text, encoding="utf-8")
            say("   Added DATABASE_URL to your .env (nothing else changed).")
        else:
            say("   .env already exists; left as it is.")
    if not read_env(ENV_FILE).get("DEEPSEEK_API_KEY"):
        say("   Still to do: open .env and put your own DeepSeek key after DEEPSEEK_API_KEY=\n"
            "   (get one at https://platform.deepseek.com). Never share .env with anyone.")

    if not WEB_ENV_FILE.exists():
        WEB_ENV_FILE.write_text(
            "# The dashboard's settings (git-ignored). LOCAL_NO_LOGIN=1 skips the password\n"
            "# only when you open it at http://localhost; any other address still needs it.\n"
            f"DATABASE_URL={read_env(ENV_FILE).get('DATABASE_URL', url)}\n"
            "LOCAL_NO_LOGIN=1\n",
            encoding="utf-8",
        )
        say("   Created web/.env.local.")
    else:
        say("   web/.env.local already exists; left as it is.")


# ---------------------------------------------------------------- 5. profile

def make_profile() -> None:
    step("Your profile (profile/)")
    if PROFILE.exists():
        say("   profile/ already exists; left as it is.")
        return
    shutil.copytree(str(PROFILE_EXAMPLE), str(PROFILE))
    say("   Created profile/ from the example of a made-up person (Jordan Example).\n"
        "   Replace it with your own: run /setup in Claude Code, or edit the files in profile/.")


# ---------------------------------------------------------------- 6/7.

def migrate() -> None:
    step("Creating the database tables")
    run([venv_python(), "scripts/init_db.py"])


def install_web() -> None:
    step("Installing the dashboard's packages (npm ci)")
    run(["npm", "ci", "--no-audit", "--no-fund"], cwd=ROOT / "web", quiet=True)
    say("   Done.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Set up auto-apply on this computer (safe to run again).")
    parser.add_argument("--db", choices=["auto", "docker", "local"], default="auto",
                        help="where the database runs (default: Docker if it is running, else this computer)")
    parser.add_argument("--database-url", help="use this Postgres database (it is created if missing)")
    parser.add_argument("--skip-web", action="store_true", help="do not install the dashboard's packages")
    args = parser.parse_args(argv)
    safe_console()
    # `uv run` points VIRTUAL_ENV at this script's own environment; the
    # project's .venv is meant, so do not pass it on to `uv sync`.
    os.environ.pop("VIRTUAL_ENV", None)
    if args.db == "local" and not args.database_url:
        user = os.environ.get("USER") or os.environ.get("USERNAME") or "postgres"
        args.database_url = LOCAL_URL_TEMPLATE.format(user=user)
    try:
        check_tools(args.skip_web)
        install_python()
        url = choose_database(args)
        write_env(url)
        make_profile()
        migrate()
        if not args.skip_web:
            install_web()
    except SetupError as e:
        say(f"\nSetup stopped: {e}")
        return 1
    except KeyboardInterrupt:
        say("\nSetup stopped. Run it again to continue; finished steps are skipped.")
        return 1

    say("\nSetup finished. Next:")
    say("  1. Put your own DeepSeek key in .env (DEEPSEEK_API_KEY=...). Never share .env or profile/.")
    say("  2. Describe yourself and your search: run /setup in Claude Code, or edit profile/.")
    say("  3. uv run scripts/check.py              checks everything")
    say("  4. uv run scripts/search.py --dry-run   counts jobs and estimates the cost (no model calls)")
    say("  5. uv run scripts/search.py             runs the search")
    say("  6. uv run scripts/dashboard.py          opens the results at http://localhost:3000")
    return 0


if __name__ == "__main__":
    sys.exit(main())
