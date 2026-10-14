"""Tests for tools/render_md.py — HTML renderer for all Markdown files.

Run: python -m pytest tools/test_render_md.py -q
No network.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import render_md  # noqa: E402


def _write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_renders_headings_table_and_code(tmp_path):
    src = _write(tmp_path, "doc.md",
                 "# Hello World\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n"
                 "```python\nprint(1)\n```\n")
    out = tmp_path / "out"
    r = render_md.render_one(src, out, "abc1234", "2026-10-13 00:00")
    assert not r.get("error"), r
    page = (out / "doc.html").read_text(encoding="utf-8")
    assert "Hello World" in page
    assert "<table>" in page
    assert "print" in page and "codehilite" in page
    assert "ORACLE docs" in page


def test_empty_file_does_not_crash(tmp_path):
    src = _write(tmp_path, "empty.md", "")
    out = tmp_path / "out"
    r = render_md.render_one(src, out, "abc1234", "2026-10-13 00:00")
    assert not r.get("error"), r
    assert (out / "empty.html").exists()


def test_missing_local_image_is_warning_not_failure(tmp_path):
    src = _write(tmp_path, "img.md", "# T\n\n![alt](nope.png)\n")
    out = tmp_path / "out"
    r = render_md.render_one(src, out, "abc1234", "2026-10-13 00:00")
    assert not r.get("error"), r
    assert any("nope.png" in w for w in r["warnings"])


def test_external_links_are_not_flagged(tmp_path):
    src = _write(tmp_path, "ext.md", "# T\n\n[web](https://example.com/x)\n")
    out = tmp_path / "out"
    r = render_md.render_one(src, out, "abc1234", "2026-10-13 00:00")
    assert not r.get("error"), r
    assert r["warnings"] == []


def test_link_pattern_inside_code_is_not_flagged(tmp_path):
    src = _write(tmp_path, "code.md",
                 "# T\n\nUse `[a](b)` and " + r"`\.[05]`" + " here.\n")
    out = tmp_path / "out"
    r = render_md.render_one(src, out, "abc1234", "2026-10-13 00:00")
    assert not r.get("error"), r
    assert r["warnings"] == []


def test_index_links_to_every_page(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    results = [
        {"src": "a.md", "out": "a.html", "title": "A", "warnings": []},
        {"src": "sub/b.md", "out": "sub/b.html", "title": "B", "warnings": []},
    ]
    render_md._render_index(results, out, "abc1234", "2026-10-13 00:00", [], "html")
    index = (out / "index.html").read_text(encoding="utf-8")
    assert "a.html" in index and "sub/b.html" in index
    assert "2 documents" in index


def test_index_has_search_box(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    render_md._render_index([], out, "abc1234", "2026-10-13 00:00", [], "html")
    index = (out / "index.html").read_text(encoding="utf-8")
    assert 'id="q"' in index and "getElementById" in index


def test_docx_renders_headings_table_and_code(tmp_path):
    from docx import Document

    src = _write(tmp_path, "doc.md",
                 "# Hello World\n\n- one\n- two\n\n"
                 "| a | b |\n|---|---|\n| 1 | 2 |\n\n"
                 "```python\nprint(1)\n```\n")
    out = tmp_path / "out"
    r = render_md.render_one_docx(src, out, "abc1234", "2026-10-13 00:00")
    assert not r.get("error"), r
    got = Document(str(out / "doc.docx"))
    texts = [p.text for p in got.paragraphs]
    assert any("Hello World" in t for t in texts)
    assert any("print(1)" in t for t in texts)
    assert len(got.tables) == 1


def test_pdf_renders_to_valid_pdf(tmp_path):
    from playwright.sync_api import sync_playwright

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            browser.close()
    except Exception:  # noqa: BLE001 — CI without browsers skips, never fails
        import pytest

        pytest.skip("chromium not installed")
    src = _write(tmp_path, "doc.md", "# Hello World\n\nSome text.\n")
    out = tmp_path / "out"
    r = render_md.render_one_pdf(src, out, "abc1234", "2026-10-13 00:00")
    assert not r.get("error"), r
    raw = (out / "doc.pdf").read_bytes()
    assert raw.startswith(b"%PDF")


def test_check_reports_stale_then_fresh(tmp_path):
    # Render WITHOUT --no-index so the index.html the default --check also
    # verifies actually gets written; mixing --no-index render with a plain
    # --check correctly reports index.html stale (tool honesty, not a bug).
    src = _write(tmp_path, "doc.md", "# T\n\ntext\n")
    out = tmp_path / "out"
    assert render_md.main([str(src), "--out", str(out), "--check"]) == 1
    assert render_md.main([str(src), "--out", str(out)]) == 0
    assert render_md.main([str(src), "--out", str(out), "--check"]) == 0


def test_parse_formats_rejects_unknown():
    import pytest

    assert render_md._parse_formats("all") == ["html", "docx", "pdf"]
    assert render_md._parse_formats("docx,pdf") == ["docx", "pdf"]
    with pytest.raises(ValueError):
        render_md._parse_formats("xlsx")
