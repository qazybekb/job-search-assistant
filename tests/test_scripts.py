"""scripts/setup.py is safe to run again; scripts/make_shareable_copy.py refuses
to copy anything personal. Fake keys are built from pieces so this file never
holds a real-looking one."""

import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load(name):
    spec = importlib.util.spec_from_file_location(f"_script_{name}", ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# -- setup ---------------------------------------------------------------------

@pytest.fixture
def setup_in(tmp_path, monkeypatch):
    setup = _load("setup")
    (tmp_path / "web").mkdir()
    shutil.copy(ROOT / ".env.example", tmp_path / ".env.example")
    shutil.copytree(ROOT / "profile.example", tmp_path / "profile.example")
    monkeypatch.setattr(setup, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(setup, "ENV_EXAMPLE", tmp_path / ".env.example")
    monkeypatch.setattr(setup, "WEB_ENV_FILE", tmp_path / "web" / ".env.local")
    monkeypatch.setattr(setup, "PROFILE", tmp_path / "profile")
    monkeypatch.setattr(setup, "PROFILE_EXAMPLE", tmp_path / "profile.example")
    return setup, tmp_path


def test_setup_creates_the_files_once_and_never_overwrites(setup_in):
    setup, root = setup_in
    url = "postgresql://me@localhost:5432/auto_apply"
    setup.write_env(url)
    setup.make_profile()
    env = (root / ".env").read_text(encoding="utf-8")
    assert f"DATABASE_URL={url}" in env and "DEEPSEEK_API_KEY=" in env
    web = (root / "web" / ".env.local").read_text(encoding="utf-8")
    assert "LOCAL_NO_LOGIN=1" in web and url in web
    assert (root / "profile" / "search.yaml").exists()

    # The person fills things in; running setup again changes nothing.
    fake_key = "sk-" + "0123456789abcdef" * 2
    (root / ".env").write_text(env.replace("DEEPSEEK_API_KEY=", "DEEPSEEK_API_KEY=" + fake_key), encoding="utf-8")
    (root / "profile" / "search.yaml").write_text("search_words: [Nurse]\nlocation: Berlin\n", encoding="utf-8")
    (root / "web" / ".env.local").write_text("DATABASE_URL=postgresql://other/db\nLOCAL_NO_LOGIN=1\n", encoding="utf-8")
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    setup.write_env("postgresql://different@localhost:5432/x")
    setup.make_profile()
    after = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert after == before


def test_setup_fills_only_a_placeholder_database_address(setup_in, capsys):
    setup, root = setup_in
    (root / ".env").write_text((root / ".env.example").read_text(encoding="utf-8") + "# my note\n", encoding="utf-8")
    setup.write_env("postgresql://me@localhost:5432/auto_apply")
    text = (root / ".env").read_text(encoding="utf-8")
    assert "DATABASE_URL=postgresql://me@localhost:5432/auto_apply" in text
    assert "# my note" in text
    out = capsys.readouterr().out
    assert "DEEPSEEK_API_KEY" in out and "sk-" not in out


def test_programs_are_found_by_full_path(monkeypatch):
    """On Windows npm is npm.cmd: run() must start the path `which` finds."""
    import types

    setup = _load("setup")
    started = []
    monkeypatch.setattr(setup.shutil, "which", lambda name: {"npm": r"C:\nodejs\npm.cmd"}.get(name))
    monkeypatch.setattr(setup.subprocess, "run",
                        lambda cmd, **kw: started.append(cmd) or types.SimpleNamespace(returncode=0, stdout=""))
    setup.run(["npm", "ci"], quiet=True)
    assert started == [[r"C:\nodejs\npm.cmd", "ci"]]
    for missing in ("uv", "docker"):
        with pytest.raises(setup.SetupError, match=f"'{missing}' was not found"):
            setup.run([missing, "--version"])
    assert setup.docker_ready() is False


def test_setup_stops_early_on_an_intel_mac(monkeypatch):
    setup = _load("setup")
    monkeypatch.setattr(setup.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(setup.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(setup, "_apple_silicon", lambda: False)
    with pytest.raises(setup.SetupError, match="Intel processor are not supported"):
        setup.check_platform()
    monkeypatch.setattr(setup, "_apple_silicon", lambda: True)
    with pytest.raises(setup.SetupError, match="Rosetta"):
        setup.check_platform()
    monkeypatch.setattr(setup.platform, "machine", lambda: "arm64")
    setup.check_platform()


def test_setup_inside_venv_on_windows_changes_nothing(monkeypatch):
    import types

    setup = _load("setup")
    monkeypatch.setattr(setup, "in_project_venv", lambda: True)
    monkeypatch.setattr(setup.os, "name", "nt")
    monkeypatch.setattr(setup.shutil, "which", lambda name: "uv.exe")
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return types.SimpleNamespace(returncode=returncode, stdout="")

    monkeypatch.setattr(setup.subprocess, "run", fake_run)
    returncode = 0
    setup.install_python()
    assert calls == [["uv.exe", "sync", "--frozen", "--check"]]     # checks only, never syncs
    returncode = 1
    with pytest.raises(setup.SetupError, match="uv run scripts/setup.py"):
        setup.install_python()


def test_scripts_run_on_old_python():
    """setup.py and make_shareable_copy.py must start on any Python 3 to explain
    what is missing, so they use no newer syntax."""
    import ast

    for name in ("setup", "make_shareable_copy", "dashboard", "_bootstrap"):
        tree = ast.parse((ROOT / "scripts" / f"{name}.py").read_text(encoding="utf-8"), feature_version=(3, 8))
        for node in ast.walk(tree):
            assert not isinstance(node, ast.Match), name


# -- clean copy ----------------------------------------------------------------

@pytest.fixture
def copy_tool():
    return _load("make_shareable_copy")


def _reasons(tool, files, terms=("Robin Placeholder", "robin@example.org")):
    return {path: reason for path, reason in tool.check_files(
        {p: (d.encode() if isinstance(d, str) else d) for p, d in files.items()}, list(terms))}


def test_clean_files_pass(copy_tool):
    files = {
        "README.md": "Run uv run scripts/setup.py. DATABASE_URL=postgresql://user:pass@localhost:5432/auto_apply",
        "profile.example/resumes/Data_Analyst.pdf": b"%PDF-1.4 fictional",
        "profile.example/personal_info.yaml": "first_name:\nemail:\n",
        "web/src/a.ts": "const secret = process.env.AUTH_SECRET ?? '';",
    }
    assert _reasons(copy_tool, files) == {}


@pytest.mark.parametrize("path,content,expected", [
    ("profile/search.yaml", "search_words: [x]", "profile/"),
    (".env", "X=1", ".env"),
    ("web/.env.local", "X=1", ".env"),
    ("config/screening_answers.yaml", "a: b", "answer file"),
    ("resumes/My_CV.pdf", b"%PDF-1.4", "PDF"),
    ("docs/notes.md", "key: sk-" + "A1b2C3d4E5f6G7h8I9j0K1", "key"),
    ("docs/notes.md", "token = ghp_" + "a" * 36, "GitHub token"),
    ("docs/notes.md", "-----BEGIN RSA " + "PRIVATE KEY-----", "private key"),
    ("docs/notes.md", "postgresql://admin:" + "hunter2secret" + "@db.example.com/x", "password"),
    ("docs/notes.md", "see /Users/" + "robin/Documents/x", "home-folder"),
    ("docs/notes.md", "C:\\Users\\" + "robin\\Documents", "home-folder"),
    ("docs/notes.md", "Made by Robin Placeholder", "your name"),
    ("docs/notes.md", "mail ROBIN@EXAMPLE.ORG", "your name"),
])
def test_each_kind_of_personal_file_is_refused(copy_tool, path, content, expected):
    reasons = _reasons(copy_tool, {path: content})
    assert path in reasons and expected in reasons[path], reasons


def test_phone_numbers_match_with_any_separators(copy_tool):
    reasons = _reasons(copy_tool, {"a.md": "call 555.010.4477"}, terms=["+1 (555) 010-4477"])
    assert "a.md" in reasons


def test_owner_terms_come_from_the_profile_and_git(copy_tool, tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    profile.mkdir()
    (profile / "personal_info.yaml").write_text("first_name: Robin\nlast_name: Placeholder\n"
                                                "email: robin@example.org\nphone:\n", encoding="utf-8")
    monkeypatch.setenv("AUTO_APPLY_PROFILE", str(profile))
    terms = copy_tool.owner_terms()
    assert {"Robin", "Placeholder", "robin@example.org"} <= set(terms)


def _git(repo, *args):
    subprocess.run(["git", "-c", "user.name=Sam Testperson", "-c", "user.email=sam@example.org",
                    "-c", "commit.gpgsign=false", *args], cwd=repo, check=True, capture_output=True)


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_copy_end_to_end(copy_tool, tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    (repo / "ROADMAP.md").write_text("my plans\n", encoding="utf-8")
    (repo / "run.sh").write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
    (repo / "run.sh").chmod(0o755)
    _git(repo, "init", "-q")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "first")
    monkeypatch.setattr(copy_tool, "ROOT", repo)
    monkeypatch.setenv("AUTO_APPLY_PROFILE", str(tmp_path / "no-profile"))

    dest = tmp_path / "out"
    assert copy_tool.main([str(dest)]) == 0
    assert sorted(p.name for p in dest.iterdir()) == ["README.md", "run.sh"]   # no .git, no ROADMAP
    if os.name != "nt":                   # Windows has no executable bit
        assert (dest / "run.sh").stat().st_mode & 0o111

    # A tracked profile file, or the author's name in a file, stops the copy.
    (repo / "profile").mkdir()
    (repo / "profile" / "search.yaml").write_text("x: 1\n", encoding="utf-8")
    (repo / "NOTES.md").write_text("by Sam Testperson\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "second")
    dest2 = tmp_path / "out2"
    assert copy_tool.main([str(dest2)]) == 1
    assert not dest2.exists()
    # It refuses a folder that is not empty.
    assert copy_tool.main([str(dest)]) == 1


def test_the_practice_run_shows_jobs_not_read_yet(capsys, monkeypatch):
    """Jobs a career page left for later are counted apart, not as passed or failed."""
    from agent.cost import BoardCount, Estimate

    monkeypatch.syspath_prepend(str(ROOT / "scripts"))      # search.py starts with "import _bootstrap"
    monkeypatch.chdir(ROOT)
    search = _load("search")
    search._print_estimate(Estimate(boards=[BoardCount("oracle/acme", 945, 100, left=755),
                                            BoardCount("greenhouse/beta", 12, 4)], to_model=104, sent=104, limit=300))
    out = capsys.readouterr().out
    assert "945 new jobs,   100 passed the free filters, 755 not read yet (next run)" in out
    assert "beta" in out and out.count("not read yet") == 1 and "FAILED" not in out
