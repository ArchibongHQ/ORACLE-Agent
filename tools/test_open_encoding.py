"""Every text-mode file open under tools/ must name its encoding.

Windows Python defaults `open()` to the locale code page (cp1252), which crashes
on UTF-8 files such as top39_final (issue 11, 2026-11-23). This test walks
tools/**/*.py with `ast` and fails on any text-mode `open()`, `io.open()`,
`<path>.open()`, `.read_text()` or `.write_text()` call without `encoding=`.
Binary modes and non-file `.open()` receivers (gzip, webbrowser, zipfile, ...)
are skipped. No allow-list: fix the call instead.
"""
from __future__ import annotations

import ast
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
NON_FILE_RECEIVERS = {"gzip", "bz2", "lzma", "webbrowser", "zipfile", "tarfile", "Image", "urllib",
                      "request", "zf", "tf", "z", "zip", "tar", "archive", "shelve", "dbm", "os"}


def _const_str(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _kw(call, name):
    return next((k.value for k in call.keywords if k.arg == name), None)


def _missing_encoding(call: ast.Call) -> bool:
    """True when `call` is a text-mode file open without an encoding."""
    if any(k.arg is None for k in call.keywords):         # **kwargs: cannot tell
        return False
    f = call.func
    if _kw(call, "encoding") is not None:
        return False
    if isinstance(f, ast.Name) and f.id == "open" or (
            isinstance(f, ast.Attribute) and f.attr == "open" and isinstance(f.value, ast.Name) and f.value.id == "io"):
        if len(call.args) >= 4 or not call.args:            # encoding given positionally / not a file call
            return False
        mode = _kw(call, "mode") or (call.args[1] if len(call.args) > 1 else None)
    elif isinstance(f, ast.Attribute) and f.attr == "open":
        recv = f.value
        name = recv.id if isinstance(recv, ast.Name) else (recv.attr if isinstance(recv, ast.Attribute) else None)
        if name in NON_FILE_RECEIVERS or isinstance(recv, ast.Call) and isinstance(recv.func, ast.Attribute) \
                and recv.func.attr in {"urlopen", "ZipFile", "TarFile"}:
            return False
        if len(call.args) >= 3:
            return False
        mode = _kw(call, "mode") or (call.args[0] if call.args else None)
    elif isinstance(f, ast.Attribute) and f.attr == "read_text":
        return not call.args
    elif isinstance(f, ast.Attribute) and f.attr == "write_text":
        return len(call.args) < 2
    else:
        return False
    if mode is None:
        return True
    m = _const_str(mode)
    return m is not None and "b" not in m


def scan(root: Path = TOOLS) -> list[tuple[Path, ast.Call]]:
    out = []
    for p in sorted(root.rglob("*.py")):
        if "__pycache__" in p.parts:
            continue
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        except (SyntaxError, UnicodeDecodeError):
            continue
        out += [(p, n) for n in ast.walk(tree) if isinstance(n, ast.Call) and _missing_encoding(n)]
    return out


def test_every_text_open_names_its_encoding():
    bad = [f"{p.relative_to(TOOLS.parent)}:{c.lineno}" for p, c in scan()]
    assert not bad, f"{len(bad)} text-mode opens without encoding=:\n" + "\n".join(bad)


def test_checker_flags_and_skips_the_right_shapes():
    def flags(src):
        return [_missing_encoding(n) for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Call)
                and isinstance(n.func, (ast.Name, ast.Attribute)) and getattr(n.func, "attr", getattr(n.func, "id", "")) in
                {"open", "read_text", "write_text"}]
    assert flags("open(p)") == [True]
    assert flags("open(p, 'w')") == [True]
    assert flags("open(p, 'rb')") == [False]
    assert flags("open(p, encoding='utf-8')") == [False]
    assert flags("p.read_text()") == [True]
    assert flags("p.read_text('utf-8')") == [False]
    assert flags("p.write_text(s)") == [True]
    assert flags("p.write_text(s, encoding='utf-8')") == [False]
    assert flags("gzip.open(p, 'rt')") == [False]
    assert flags("webbrowser.open(u)") == [False]
    assert flags("p.open('a')") == [True]
    assert flags("p.open('ab')") == [False]


def test_engine_open_helper_round_trips_non_ascii(tmp_path):
    from tools.hfpts_selection_engine import _open
    f = tmp_path / "x.json"
    f.write_text('{"s": "Frank’s �"}', encoding="utf-8")
    with _open(f) as fh:
        assert "Frank’s �" in fh.read()
