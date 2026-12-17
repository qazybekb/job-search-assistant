"""Every text file is read and written as UTF-8.

Without an explicit encoding, Windows uses its own code page and garbles
names like "Ännchen" or "São Paulo". This test fails when a new read or
write in agent/, config/, db/ or scripts/ leaves the encoding out.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = ("agent", "config", "db", "scripts", "tests")
TEXT_METHODS = {"read_text", "write_text"}


def _mode(call: ast.Call, position: int):
    if len(call.args) > position and isinstance(call.args[position], ast.Constant):
        return call.args[position].value
    for kw in call.keywords:
        if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
            return kw.value.value
    return "r"


def _missing_encoding(tree: ast.AST):
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        keywords = {kw.arg for kw in node.keywords}
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in TEXT_METHODS:
            if "encoding" not in keywords:
                yield node.lineno, func.attr
        elif isinstance(func, ast.Name) and func.id == "open":
            if "b" not in str(_mode(node, 1)) and "encoding" not in keywords:
                yield node.lineno, "open"
        elif isinstance(func, ast.Attribute) and func.attr == "open" and not (
                isinstance(func.value, ast.Name) and func.value.id in {"tarfile", "os", "io", "pdfplumber"}):
            if "b" not in str(_mode(node, 0)) and "encoding" not in keywords:
                yield node.lineno, ".open"


def test_text_files_are_read_and_written_as_utf8():
    found = []
    for folder in FOLDERS:
        for path in sorted((ROOT / folder).rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            found += [f"{path.relative_to(ROOT)}:{line} {what}" for line, what in _missing_encoding(tree)]
    assert found == [], "Add encoding=\"utf-8\" to:\n" + "\n".join(found)


def test_the_check_finds_a_missing_encoding():
    code = "from pathlib import Path\nPath('a').read_text()\nopen('b')\nopen('c', 'rb')\nPath('d').open('w')\n"
    assert [what for _, what in _missing_encoding(ast.parse(code))] == ["read_text", "open", ".open"]


def test_printing_text_the_console_cannot_show_does_not_crash():
    import io
    import sys

    from config.logging_config import safe_console

    cp1252 = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    saved = sys.stdout
    sys.stdout = cp1252
    try:
        safe_console()
        print("Pflegefachkraft in Zürich, 東京, São Paulo")
        sys.stdout.flush()
    finally:
        sys.stdout = saved
    assert b"Z\xfcrich" in cp1252.buffer.getvalue()       # what the code page has is kept
