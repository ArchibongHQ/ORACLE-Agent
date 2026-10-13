"""Render every tracked Markdown file to standalone HTML, DOCX, and PDF.

Usage (PowerShell, from repo root):
    python tools/render_md.py --all
    python tools/render_md.py --all --format html,docx,pdf
    python tools/render_md.py docs/PIPELINE_MAP.md
    python tools/render_md.py docs --format docx
    python tools/render_md.py --all --check   # exit 1 if outputs are stale

Reads tracked ``*.md`` files (``git ls-files``) and writes one file per
source under ``<out>/<format>/`` mirroring the source tree, plus an
``index.html`` table of contents (with a client-side search box) per format
directory. The default base is ``.tmp/rendered`` so HTML lands in
``.tmp/rendered/html/`` — the disposable processing area per CLAUDE.md.

Scope: every tracked ``*.md`` EXCEPT machine folders
(``node_modules/``, ``.git/``, ``.tmp/``, ``__pycache__``, ``.venv``).
``archive/`` IS included and badged "Archived" because rendering is
read-only and never edits the source.

Broken local images/links are warnings, never fatal: one bad image must
not block the other hundred pages.
"""

import argparse
import html
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT_BASE = REPO_ROOT / ".tmp" / "rendered"

EXCLUDE_DIRS = {"node_modules", ".git", ".tmp", "__pycache__", ".venv"}
FORMATS = ("html", "docx", "pdf")

# A local link/image target is "external" when it is a URL, anchor, or
# absolute path — only relative filesystem targets are checked on disk.
_EXTERNAL_RE = re.compile(r"^(?:[a-zA-Z][a-zA-Z0-9+.-]*:|#|/)")
_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+[^)]*)?\)")
_TABLE_SEP_RE = re.compile(r"^\s*\|?[\s|:\-]+\|?[\s|:\-]*$")
_FENCE_RE = re.compile(r"^(```|~~~)")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_LIST_RE = re.compile(r"^(\s*)([*\-+]|\d+[.)])\s+(.*)$")
# Inline spans: image, link, code, bold, italic — in that priority order.
_INLINE_RE = re.compile(
    r"!\[(?P<img_alt>[^\]]*)\]\((?P<img_src>[^)\s]+)(?:\s+[^)]*)?\)"
    r"|\[(?P<link_text>[^\]]+)\]\((?P<link_href>[^)\s]+)(?:\s+[^)]*)?\)"
    r"|`(?P<code>[^`]+)`"
    r"|\*\*(?P<bold>.+?)\*\*|__(?P<bold_u>.+?)__"
    r"|\*(?P<italic>[^*]+)\*|_(?P<italic_u>[^_]+)_"
)

ORACLE_DOCS_CSS = """
:root { --ink:#1a1a1a; --muted:#5b5b5b; --line:#e2e2e2; --bg:#ffffff;
  --soft:#f6f6f4; --accent:#0b5fff; --code-bg:#f4f4f2; }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--ink);
  font:16px/1.6 -apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif; }
.wrap { max-width:900px; margin:0 auto; padding:32px 24px 64px; }
.doc-header { border-bottom:2px solid var(--ink); padding-bottom:12px;
  margin-bottom:24px; }
.doc-kicker { font-size:12px; letter-spacing:.08em; text-transform:uppercase;
  color:var(--muted); margin:0 0 4px; }
.doc-title { font-size:30px; line-height:1.25; margin:0 0 8px; }
.doc-meta { font-size:13px; color:var(--muted); margin:0; }
.badge { display:inline-block; font-size:12px; font-weight:600;
  border:1px solid var(--line); border-radius:999px; padding:1px 10px;
  margin-left:8px; vertical-align:middle; }
.badge.archived { background:#fff7e6; border-color:#e0b400; color:#7a5b00; }
.search { width:100%; font-size:15px; padding:10px 14px; margin:0 0 6px;
  border:1px solid var(--line); border-radius:8px; }
.search-count { font-size:13px; color:var(--muted); margin:0 0 14px; }
.toc { background:var(--soft); border:1px solid var(--line); border-radius:8px;
  padding:12px 20px; margin:0 0 28px; font-size:14px; }
.toc .toc-title { font-weight:700; margin:0 0 6px; }
.toc ul { margin:6px 0; padding-left:22px; }
h1 { font-size:28px; line-height:1.3; margin:1.4em 0 .6em; }
h2 { font-size:23px; margin:1.4em 0 .5em; border-bottom:1px solid var(--line);
  padding-bottom:6px; }
h3 { font-size:18px; margin:1.3em 0 .5em; }
p { margin:.8em 0; }
a { color:var(--accent); }
table { border-collapse:collapse; width:100%; margin:1em 0; font-size:14px;
  display:block; overflow-x:auto; }
th, td { border:1px solid var(--line); padding:8px 10px; text-align:left;
  vertical-align:top; }
th { background:var(--soft); }
pre { background:var(--code-bg); border:1px solid var(--line);
  border-radius:8px; padding:14px 16px; overflow-x:auto; font-size:13.5px; }
code { font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
  font-size:.88em; }
p code, li code, td code { background:var(--code-bg); padding:1px 6px;
  border-radius:4px; }
blockquote { border-left:3px solid var(--line); margin:1em 0; padding:2px 0 2px 16px;
  color:var(--muted); }
img { max-width:100%; height:auto; }
.doc-footer { margin-top:48px; padding-top:12px; border-top:1px solid var(--line);
  font-size:12px; color:var(--muted); }
.index-table { font-size:14px; }
.index-table td:first-child { white-space:nowrap; }
.warn { background:#fff7e6; border:1px solid #e0b400; border-radius:8px;
  padding:12px 16px; font-size:14px; }
"""

INDEX_SEARCH_JS = """
<script>
(function () {
  var q = document.getElementById('q');
  var rows = Array.prototype.slice.call(document.querySelectorAll('tbody tr'));
  var n = document.getElementById('count');
  q.addEventListener('input', function () {
    var s = q.value.toLowerCase(); var v = 0;
    for (var i = 0; i < rows.length; i++) {
      var hit = rows[i].textContent.toLowerCase().indexOf(s) !== -1;
      rows[i].style.display = hit ? '' : 'none';
      if (hit) v++;
    }
    n.textContent = v + ' of ' + rows.length + ' shown';
  });
})();
</script>
"""

RENDERER_VERSION = "render_md-2"


def _git_hash():
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=REPO_ROOT, capture_output=True, text=True, timeout=15,
        )
        if out.returncode == 0:
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "unknown"


def _tracked_md_files():
    """All tracked *.md files minus machine folders. Falls back to a walk."""
    try:
        out = subprocess.run(
            ["git", "ls-files", "*.md"],
            cwd=REPO_ROOT, capture_output=True, text=True, timeout=30,
        )
        if out.returncode == 0 and out.stdout.strip():
            files = []
            for line in out.stdout.splitlines():
                p = (REPO_ROOT / line.strip()).resolve()
                try:
                    rel = p.relative_to(REPO_ROOT)
                except ValueError:
                    continue
                if any(part in EXCLUDE_DIRS for part in rel.parts):
                    continue
                if p.is_file():
                    files.append(p)
            if files:
                return sorted(files)
    except (OSError, subprocess.SubprocessError):
        pass
    return sorted(
        p for p in REPO_ROOT.rglob("*.md")
        if not any(part in EXCLUDE_DIRS for part in p.relative_to(REPO_ROOT).parts)
        and p.is_file()
    )


def _resolve_inputs(positionals):
    """Expand CLI file/dir args to an md file list. Returns (files, errors)."""
    files, errors = [], []
    for raw in positionals:
        p = Path(raw)
        if not p.is_absolute():
            p = (REPO_ROOT / p).resolve()
        if p.is_file():
            if p.suffix.lower() == ".md":
                files.append(p)
            else:
                errors.append(f"{raw}: not a .md file")
        elif p.is_dir():
            found = sorted(
                f for f in p.rglob("*.md")
                if not any(part in EXCLUDE_DIRS for part in f.relative_to(REPO_ROOT).parts)
                and f.is_file()
            )
            if not found:
                errors.append(f"{raw}: no .md files found")
            files.extend(found)
        else:
            errors.append(f"{raw}: no such file or directory")
    # De-duplicate, keep order.
    seen, uniq = set(), []
    for f in files:
        if f not in seen:
            seen.add(f)
            uniq.append(f)
    return uniq, errors


def _extract_title(text, fallback):
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("# "):
            return s[2:].strip() or fallback
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("#"):
            return s.lstrip("#").strip() or fallback
    return fallback


def _local_ref_warnings(text, src_path):
    """Relative link/image targets with no file on disk. External/anchor skipped."""
    # Code spans and fences are documentation, not links: a pattern like
    # `[a](b)` inside backticks must never warn.
    stripped = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    stripped = re.sub(r"`[^`\n]+`", "", stripped)
    warnings = []
    for m in _LINK_RE.finditer(stripped):
        target = m.group(1).strip().strip("<>").strip()
        if not target or _EXTERNAL_RE.match(target):
            continue
        target = target.split("#")[0].strip()
        if not target:
            continue
        if not (src_path.parent / target).exists():
            warnings.append(f"{src_path.name}: missing local target '{target}'")
    return warnings


def _load_doc(src_path):
    """Read one md file. Returns dict with rel/text/title/warnings or error."""
    try:
        rel = src_path.resolve().relative_to(REPO_ROOT)
    except ValueError:
        rel = Path(src_path.name)
    rel_posix = rel.as_posix()
    try:
        text = src_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        return {"src": rel_posix, "error": f"unreadable: {e}"}
    warnings = _local_ref_warnings(text, src_path)
    title = _extract_title(text, src_path.stem.replace("_", " ").replace("-", " "))
    return {"src": rel_posix, "rel": rel, "text": text,
            "title": title, "warnings": warnings}


def _markdown_to_body(text):
    import markdown

    md = markdown.Markdown(
        extensions=["extra", "toc", "codehilite", "sane_lists"],
        extension_configs={
            "toc": {"permalink": False},
            "codehilite": {"guess_lang": False, "noclasses": True},
        },
        output_format="html",
    )
    body = md.convert(text)
    toc = md.toc if getattr(md, "toc", "").strip() else ""
    return body, toc


def _render_page(src_path, rel_posix, title, body, toc_html, git_hash, built_at):
    archived = rel_posix.startswith("archive/")
    badge = ' <span class="badge archived">Archived</span>' if archived else ""
    toc_block = (
        f'<nav class="toc"><p class="toc-title">Contents</p>{toc_html}</nav>'
        if toc_html and len(toc_html) > 50
        else ""
    )
    if not body.strip():
        body = "<p><em>This document is empty.</em></p>"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="ORACLE {html.escape(RENDERER_VERSION)}">
<title>{html.escape(title)}</title>
<style>{ORACLE_DOCS_CSS}</style>
</head>
<body>
<div class="wrap">
<header class="doc-header">
<p class="doc-kicker">ORACLE docs{badge}</p>
<h1 class="doc-title">{html.escape(title)}</h1>
<p class="doc-meta">Source: <code>{html.escape(rel_posix)}</code> &middot;
Built {html.escape(built_at)} UTC &middot; git {html.escape(git_hash)}</p>
</header>
{toc_block}
<main>
{body}
</main>
<footer class="doc-footer">Rendered by <code>tools/render_md.py</code>
({html.escape(RENDERER_VERSION)}) from <code>{html.escape(rel_posix)}</code>.</footer>
</div>
</body>
</html>
"""


def render_one(src_path, out_root, git_hash, built_at):
    """Render one md file to HTML. Returns dict with out path, title, warnings, error."""
    doc = _load_doc(src_path)
    if doc.get("error"):
        return doc
    try:
        body, toc_html = _markdown_to_body(doc["text"])
    except Exception as e:  # noqa: BLE001 — one bad doc never blocks the batch
        return {"src": doc["src"], "error": f"markdown convert failed: {e}"}
    page = _render_page(src_path, doc["src"], doc["title"], body, toc_html,
                        git_hash, built_at)
    out_path = Path(out_root) / doc["rel"].with_suffix(".html")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(page, encoding="utf-8")
    return {"src": doc["src"], "out": out_path.relative_to(out_root).as_posix(),
            "title": doc["title"], "warnings": doc["warnings"]}


# ---------------------------------------------------------------- DOCX ----

def _split_cells(row):
    row = row.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|"):
        row = row[:-1]
    return [c.strip() for c in row.split("|")]


def _parse_blocks(text):
    """Yield (kind, payload) blocks: heading/para/li/code/table/quote/hr/image."""
    lines = text.splitlines()
    i, n = 0, len(lines)
    para = []

    def flush():
        if para:
            yield ("para", " ".join(para).strip())
            para.clear()

    while i < n:
        line = lines[i]
        m = _FENCE_RE.match(line)
        if m:
            yield from flush()
            fence, code = m.group(1), []
            i += 1
            while i < n and not lines[i].startswith(fence):
                code.append(lines[i])
                i += 1
            i += 1  # skip closing fence (or EOF)
            yield ("code", "\n".join(code))
            continue
        m = _HEADING_RE.match(line.strip())
        if m:
            yield from flush()
            yield ("heading", (len(m.group(1)), m.group(2).strip()))
            i += 1
            continue
        m = _LIST_RE.match(line)
        if m:
            yield from flush()
            indent = len(m.group(1).replace("\t", "    "))
            ordered = m.group(2)[0].isdigit()
            yield ("li", (ordered, indent, m.group(3).strip()))
            i += 1
            continue
        s = line.strip()
        if not s:
            yield from flush()
            i += 1
            continue
        if re.match(r"^(\*{3,}|-{3,}|_{3,})\s*$", s):
            yield from flush()
            yield ("hr", None)
            i += 1
            continue
        if s.startswith(">"):
            yield from flush()
            quote = []
            while i < n and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip()[1:].strip())
                i += 1
            yield ("quote", " ".join(quote))
            continue
        if "|" in line and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1]):
            yield from flush()
            header = _split_cells(line)
            i += 2
            rows = []
            while i < n and "|" in lines[i] and lines[i].strip():
                rows.append(_split_cells(lines[i]))
                i += 1
            width = max([len(header)] + [len(r) for r in rows])
            pad = lambda r: (r + [""] * width)[:width]  # noqa: E731
            yield ("table", (pad(header), [pad(r) for r in rows]))
            continue
        if re.match(r"^!\[[^\]]*\]\([^)\s]+\)\s*$", s):
            yield from flush()
            mi = re.match(r"^!\[([^\]]*)\]\(([^)\s]+)\)\s*$", s)
            yield ("image", (mi.group(1), mi.group(2)))
            i += 1
            continue
        para.append(s)
        i += 1
    yield from flush()


def _iter_inline(s):
    """Yield (kind, value) spans from markdown inline syntax."""
    pos = 0
    for m in _INLINE_RE.finditer(s):
        if m.start() > pos:
            yield ("text", s[pos:m.start()])
        if m.group("img_alt") is not None:
            yield ("image", (m.group("img_alt"), m.group("img_src")))
        elif m.group("link_text") is not None:
            yield ("link", (m.group("link_text"), m.group("link_href")))
        elif m.group("code") is not None:
            yield ("code", m.group("code"))
        elif m.group("bold") is not None:
            yield ("bold", m.group("bold"))
        elif m.group("bold_u") is not None:
            yield ("bold", m.group("bold_u"))
        elif m.group("italic") is not None:
            yield ("italic", m.group("italic"))
        else:
            yield ("italic", m.group("italic_u"))
        pos = m.end()
    if pos < len(s):
        yield ("text", s[pos:])


def _docx_style(doc, name, fallback):
    try:
        doc.styles[name]
        return name
    except KeyError:
        return fallback


def _docx_add_hyperlink(paragraph, text, url):
    """python-docx has no native hyperlink API — this is the standard oxml recipe."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    part = paragraph.part
    r_id = part.relate_to(url,
                           "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
                           is_external=True)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "0B5FFF")
    rPr.append(color)
    u = OxmlElement("w:u")
    u.set(qn("w:val"), "single")
    rPr.append(u)
    run.append(rPr)
    t = OxmlElement("w:t")
    t.set(qn("xml:space"), "preserve")
    t.text = text
    run.append(t)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)


def _docx_add_runs(paragraph, s, src_dir):
    for kind, val in _iter_inline(s):
        if kind == "text":
            paragraph.add_run(val)
        elif kind == "bold":
            paragraph.add_run(val).bold = True
        elif kind == "italic":
            r = paragraph.add_run(val)
            r.italic = True
        elif kind == "code":
            r = paragraph.add_run(val)
            r.font.name = "Consolas"
        elif kind == "link":
            _docx_add_hyperlink(paragraph, val[0], val[1])
        elif kind == "image":
            paragraph.add_run(f"[image: {val[0] or val[1]}]").italic = True


def _docx_add_image(doc, src_dir, alt, target):
    from docx.shared import Inches

    if _EXTERNAL_RE.match(target):
        doc.add_paragraph(f"[image: {alt or target}]").italic = True
        return
    path = (src_dir / target.split("#")[0]).resolve()
    if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".gif", ".bmp"} or not path.is_file():
        p = doc.add_paragraph()
        p.add_run(f"[image: {alt or target} — not embedded]").italic = True
        return
    try:
        doc.add_picture(str(path), width=Inches(5.5))
    except Exception:  # noqa: BLE001 — one bad image never blocks the doc
        doc.add_paragraph(f"[image: {alt or target} — failed to embed]").italic = True


def render_one_docx(src_path, out_root, git_hash, built_at):
    """Render one md file to DOCX. Returns dict with out path, title, warnings, error."""
    try:
        from docx import Document
        from docx.shared import Pt
    except ImportError as e:
        return {"src": str(src_path), "error": f"python-docx not installed: {e}"}
    doc = _load_doc(src_path)
    if doc.get("error"):
        return doc
    try:
        document = Document()
        document.core_properties.title = doc["title"]
        document.core_properties.subject = f"ORACLE docs — {doc['src']}"
        archived = doc["src"].startswith("archive/")
        head = document.add_paragraph(doc["title"], style="Title")
        if archived:
            head.add_run(" [Archived]").italic = True
        meta = document.add_paragraph(
            f"Source: {doc['src']} · Built {built_at} UTC · git {git_hash}")
        for r in meta.runs:
            r.font.size = Pt(8)
            r.font.color.rgb = None
        for kind, val in _parse_blocks(doc["text"]):
            if kind == "heading":
                level, htext = val
                document.add_paragraph(htext,
                                       style=_docx_style(document, f"Heading {min(level, 3)}", "Normal"))
            elif kind == "para":
                p = document.add_paragraph()
                _docx_add_runs(p, val, src_path.parent)
            elif kind == "li":
                ordered, indent, litext = val
                base = "List Number" if ordered else "List Bullet"
                style = base if indent < 4 else _docx_style(document, base + " 2", base)
                p = document.add_paragraph(style=style)
                _docx_add_runs(p, litext, src_path.parent)
            elif kind == "code":
                p = document.add_paragraph()
                r = p.add_run(val if val else " ")
                r.font.name = "Consolas"
                r.font.size = Pt(9)
            elif kind == "table":
                header, rows = val
                t = document.add_table(rows=1 + len(rows), cols=len(header))
                t.style = _docx_style(document, "Table Grid", "Normal Table")
                for j, cell in enumerate(header):
                    p = t.rows[0].cells[j].paragraphs[0]
                    _docx_add_runs(p, cell, src_path.parent)
                    for r in p.runs:
                        r.bold = True
                for irow, row in enumerate(rows, 1):
                    for j, cell in enumerate(row):
                        _docx_add_runs(t.rows[irow].cells[j].paragraphs[0],
                                       cell, src_path.parent)
            elif kind == "quote":
                p = document.add_paragraph(style=_docx_style(document, "Quote", "Normal"))
                _docx_add_runs(p, val, src_path.parent)
            elif kind == "hr":
                document.add_paragraph()
            elif kind == "image":
                _docx_add_image(document, src_path.parent, val[0], val[1])
        if not doc["text"].strip():
            document.add_paragraph("This document is empty.").italic = True
        out_path = Path(out_root) / doc["rel"].with_suffix(".docx")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        document.save(str(out_path))
    except Exception as e:  # noqa: BLE001 — one bad doc never blocks the batch
        return {"src": doc["src"], "error": f"docx render failed: {e}"}
    return {"src": doc["src"], "out": out_path.relative_to(out_root).as_posix(),
            "title": doc["title"], "warnings": doc["warnings"]}


# ----------------------------------------------------------------- PDF ----

def render_one_pdf(src_path, out_root, git_hash, built_at):
    """Render one md file to PDF via headless Chromium. Returns result dict."""
    doc = _load_doc(src_path)
    if doc.get("error"):
        return doc
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        return {"src": doc["src"], "error": f"playwright not installed: {e}"}
    try:
        body, toc_html = _markdown_to_body(doc["text"])
        page_html = _render_page(src_path, doc["src"], doc["title"], body,
                                 toc_html, git_hash, built_at)
        out_path = Path(out_root) / doc["rel"].with_suffix(".pdf")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False,
                                         encoding="utf-8") as f:
            f.write(page_html)
            tmp_html = Path(f.name)
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                page = browser.new_page()
                page.goto(tmp_html.as_uri(), wait_until="load")
                page.pdf(path=str(out_path), format="A4", print_background=True)
                browser.close()
        finally:
            tmp_html.unlink(missing_ok=True)
    except Exception as e:  # noqa: BLE001 — one bad doc never blocks the batch
        return {"src": doc["src"], "error": f"pdf render failed: {e}"}
    return {"src": doc["src"], "out": out_path.relative_to(out_root).as_posix(),
            "title": doc["title"], "warnings": doc["warnings"]}


RENDERERS = {"html": (render_one, "html"), "docx": (render_one_docx, "docx"),
             "pdf": (render_one_pdf, "pdf")}

# ---------------------------------------------------------------- index ----

def _render_index(results, out_root, git_hash, built_at, warnings_all, fmt):
    rows = []
    for i, r in enumerate(results, 1):
        if r.get("error"):
            rows.append(
                f"<tr><td>{i}</td><td>{html.escape(r['src'])}</td>"
                f"<td><em>failed: {html.escape(r['error'])}</em></td><td></td></tr>"
            )
        else:
            rows.append(
                f"<tr><td>{i}</td><td><code>{html.escape(r['src'])}</code></td>"
                f"<td>{html.escape(r['title'])}</td>"
                f"<td><a href=\"{html.escape(r['out'])}\">open</a></td></tr>"
            )
    warn_block = ""
    if warnings_all:
        items = "".join(f"<li>{html.escape(w)}</li>" for w in warnings_all[:200])
        extra = f"<li>... and {len(warnings_all) - 200} more</li>" if len(warnings_all) > 200 else ""
        warn_block = (f"<h2>Warnings ({len(warnings_all)})</h2>"
                      f"<div class=\"warn\"><ul>{items}{extra}</ul></div>")
    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ORACLE docs index ({html.escape(fmt)})</title>
<style>{ORACLE_DOCS_CSS}</style>
</head>
<body>
<div class="wrap">
<header class="doc-header">
<p class="doc-kicker">ORACLE docs &middot; {html.escape(fmt)}</p>
<h1 class="doc-title">Markdown index</h1>
<p class="doc-meta">{len(results)} documents &middot; Built {html.escape(built_at)} UTC
&middot; git {html.escape(git_hash)}</p>
</header>
<input id="q" class="search" type="search"
  placeholder="Filter by title or source path..." aria-label="Filter documents">
<p id="count" class="search-count">{len(results)} of {len(results)} shown</p>
<table class="index-table">
<thead><tr><th>#</th><th>Source</th><th>Title</th><th>File</th></tr></thead>
<tbody>
{"".join(rows)}
</tbody>
</table>
{warn_block}
<footer class="doc-footer">Rendered by <code>tools/render_md.py</code>
({html.escape(RENDERER_VERSION)}).</footer>
</div>
{INDEX_SEARCH_JS}
</body>
</html>
"""
    (Path(out_root) / "index.html").write_text(page, encoding="utf-8")


def _clean_out(out_root):
    for ext in (".html", ".docx", ".pdf"):
        for p in Path(out_root).rglob(f"*{ext}"):
            if p.name == "index.html":
                continue
            try:
                p.unlink()
            except OSError:
                pass


def _expected_out(src_path, out_dir, fmt):
    try:
        rel = src_path.resolve().relative_to(REPO_ROOT)
    except ValueError:
        rel = Path(src_path.name)
    suffix = {"html": ".html", "docx": ".docx", "pdf": ".pdf"}[fmt]
    return out_dir / rel.with_suffix(suffix)


def _parse_formats(raw):
    if raw.strip().lower() == "all":
        return list(FORMATS)
    fmts = [f.strip().lower() for f in raw.split(",") if f.strip()]
    unknown = [f for f in fmts if f not in FORMATS]
    if unknown or not fmts:
        raise ValueError(f"unknown format(s): {', '.join(unknown) or '(none)'} — "
                         f"choose from {', '.join(FORMATS)} or 'all'")
    return list(dict.fromkeys(fmts))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Render tracked Markdown files to HTML/DOCX/PDF.")
    ap.add_argument("paths", nargs="*", help="md files or directories to render")
    ap.add_argument("--all", action="store_true", help="render every tracked md file")
    ap.add_argument("--format", default="html",
                    help="csv of html,docx,pdf or 'all' (default: html)")
    ap.add_argument("--out", default=str(DEFAULT_OUT_BASE),
                    help="base output directory (default: .tmp/rendered)")
    ap.add_argument("--no-index", action="store_true", help="skip index.html")
    ap.add_argument("--check", action="store_true",
                    help="exit 1 if any output is missing or older than its source; writes nothing")
    args = ap.parse_args(argv)

    try:
        formats = _parse_formats(args.format)
    except ValueError as e:
        ap.error(str(e))

    if args.all:
        files = _tracked_md_files()
        resolve_errors = []
    elif args.paths:
        files, resolve_errors = _resolve_inputs(args.paths)
    else:
        ap.error("give file/dir paths or --all")

    out_base = Path(args.out)
    if not out_base.is_absolute():
        out_base = (REPO_ROOT / out_base).resolve()

    if args.check:
        stale = []
        for fmt in formats:
            out_dir = out_base / fmt
            for f in files:
                want = _expected_out(f, out_dir, fmt)
                if not want.is_file() or f.stat().st_mtime > want.stat().st_mtime:
                    stale.append(f"{fmt}/{want.relative_to(out_dir).as_posix()}")
            if not (out_dir / "index.html").is_file() and not args.no_index and files:
                stale.append(f"{fmt}/index.html")
        if stale:
            print(f"stale: {len(stale)} outputs need re-render (showing up to 20):")
            for s in stale[:20]:
                print(f"  {s}")
            return 1
        print(f"fresh: {len(files)} sources x {len(formats)} format(s), nothing to do")
        return 0 if not resolve_errors else 1

    if args.all:
        for fmt in formats:
            out_dir = out_base / fmt
            out_dir.mkdir(parents=True, exist_ok=True)
            _clean_out(out_dir)

    git_hash = _git_hash()
    built_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")

    total_ok, total_fail, total_warn = 0, 0, 0
    for fmt in formats:
        render_fn, _ext = RENDERERS[fmt]
        out_dir = out_base / fmt
        results, warnings_all = [], []
        for f in files:
            r = render_fn(f, out_dir, git_hash, built_at)
            results.append(r)
            warnings_all.extend(r.get("warnings", []))
        if not args.no_index:
            out_dir.mkdir(parents=True, exist_ok=True)
            _render_index(results, out_dir, git_hash, built_at, warnings_all, fmt)
        n_ok = sum(1 for r in results if not r.get("error"))
        total_ok += n_ok
        total_fail += len(results) - n_ok
        total_warn += len(warnings_all)
        print(f"[{fmt}] rendered {n_ok}/{len(results)} md -> {out_dir} "
              f"({len(results) - n_ok} failed, {len(warnings_all)} warnings)")
        for r in results:
            if r.get("error"):
                print(f"FAILED {r['src']}: {r['error']}")
    for e in resolve_errors:
        print(f"resolve: {e}")
    print(f"total: {total_ok} ok, {total_fail} failed, {total_warn} warnings")
    return 1 if (total_fail or resolve_errors) else 0


if __name__ == "__main__":
    sys.exit(main())
