"""[2026-10-16 WS8] The data-consumption guard: nothing scraped goes unused.

Contract: ``contract/data_ledger.json`` — one entry per key the scraper can put
into a sidecar event::

    {"key": ..., "source_query": ..., "consumer": ..., "where": ..., "reason": ...}

``consumer`` is one of ``family:<name>`` | ``screen:<market>`` |
``context:<signal>`` | ``corners:<group>`` | ``analyst`` | ``settlement`` |
``report`` (a list is allowed when a datum reaches more than one consumer).
``where`` is ``"<file>::<function>"`` — the code that reads the datum.

The memory file ``oracle_sportybet_data_inventory`` drifted five times before
this test existed, so the key set is **scanned from the real source**, never
hand-maintained:

1. every ``stats["<key>"] = …`` / ``stats.setdefault("<key>", …)`` block key;
2. the output keys of the ``_parse_*`` function that feeds each block (the
   literal dict-literal keys and the literal ``NAME["<key>"] = …`` writes that
   the parser uses to build what it returns);
3. the event-level enrichment keys — every string key of the sidecar rows that
   carry the ``statscoverage`` marker.

A key the scan finds and the ledger does not have fails the test. A ledger
entry whose ``where`` function does not exist, or whose body never mentions the
key, fails too, as does a report-only entry with no ``reason``.

``where`` must be a CONSUMER, never the producer: a ``tools/scrape_fixtures.py``
location is rejected (a parser trivially "mentions" every key it writes), except
for a ``settlement`` / ``report`` entry that carries a ``reason``; a renderer
location (the HTML report) is accepted only for consumer ``report`` with a
``reason``; and an ``analyst`` entry must point into ``analyst.py``.

The scan is literal on purpose. A key built at runtime (an f-string over a
line table, a player-stat loop) is not attributable to a literal and is covered
by its block entry; that is a documented limit of the scan, not an allowlist
excuse — see ``SCAN_ALLOWLIST``.
"""
from __future__ import annotations

import ast
import copy
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRAPER = ROOT / "tools" / "scrape_fixtures.py"
LEDGER = ROOT / "contract" / "data_ledger.json"

#: Consumer vocabulary from the WS8 ledger contract.
CONSUMER_RE = re.compile(
    r"^(?:family:[A-Za-z0-9_.()\-+]+|screen:.+|context:[a-z0-9_]+|corners:.+|analyst|settlement|report)$"
)

#: The sidecar row that carries this marker is an enrichment row; its keys are
#: the event-level keys the stats scrape writes next to ``stats``.
EVENT_ROW_MARKER = "statscoverage"

#: Functions that write the leaf keys of the event-level ``xg.<side>`` block.
XG_BLOCK_PRODUCERS = ("_xg_for", "_xg_proxy_for")

#: Keys the scan attributes but that are genuinely unscannable/out of contract,
#: with the reason. Keep this list small: an entry here is a key that does NOT
#: need a ledger entry. Empty is the healthy state — the scan only reports
#: literal keys that the parser itself writes.
SCAN_ALLOWLIST: frozenset[str] = frozenset()


def _literal_str(node: ast.AST) -> str | None:
    """The value of a string constant node, else None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _dict_literal_keys(node: ast.Dict) -> set[str]:
    out = set()
    for k in node.keys:
        s = _literal_str(k) if k is not None else None
        if s:
            out.add(s)
    return out


def _parser_output_keys(fn: ast.FunctionDef) -> set[str]:
    """Literal string keys the parser writes into its output.

    Two literal output positions are collected: a dict-literal key and the
    slice of a subscript write (``out["matches"] = …``). Nested record shapes
    (a player row, a stadium block) are included on purpose — sportradar adding
    a field to one of them is exactly the drift this guard must catch.
    """
    keys: set[str] = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Dict):
            keys |= _dict_literal_keys(node)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):
                    s = _literal_str(target.slice)
                    if s:
                        keys.add(s)
        elif isinstance(node, ast.For) and isinstance(node.target, ast.Name):
            # ``for k in ("npxg", "ppda"): out[k] = …`` — a loop over a literal
            # tuple/list writes every literal in it (the xg advanced-metric keys
            # are written exactly this way and were invisible to the scan).
            if isinstance(node.iter, (ast.Tuple, ast.List)):
                lits = [_literal_str(e) for e in node.iter.elts]
                written = any(
                    isinstance(sub, ast.Assign)
                    and any(
                        isinstance(t, ast.Subscript)
                        and isinstance(t.slice, ast.Name)
                        and t.slice.id == node.target.id
                        for t in sub.targets
                    )
                    for sub in ast.walk(node)
                )
                if written:
                    # home/away/total are record structure, not data keys.
                    keys |= {x for x in lits if x and x not in {"home", "away", "total"}}
        elif (
            isinstance(node, ast.For)
            and isinstance(node.target, ast.Tuple)
            and isinstance(node.iter, (ast.Tuple, ast.List))
        ):
            # [audit 2026-10-18] ``for raw, out_key in (("shots_on_goal",
            # "shots_on_target_avg"), ...): out[out_key] = …`` — a tuple-unpacking
            # loop over literal tuples. Every target position whose name is the
            # slice of a subscript write in the loop contributes the literal at
            # that position of each row (adding ("big_chances", "big_chances_avg")
            # to the possessionValue pairs used to add 0 scanned keys).
            names = [e.id if isinstance(e, ast.Name) else None for e in node.target.elts]
            written_pos = {
                names.index(t.slice.id)
                for sub in ast.walk(node)
                if isinstance(sub, ast.Assign)
                for t in sub.targets
                if isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Name) and t.slice.id in names
            }
            for row in node.iter.elts:
                if not isinstance(row, (ast.Tuple, ast.List)) or len(row.elts) != len(names):
                    continue
                for i in written_pos:
                    x = _literal_str(row.elts[i])
                    if x and x not in {"home", "away", "total"}:
                        keys.add(x)
    return keys


def _stats_block_keys(tree: ast.Module) -> dict[str, str]:
    """``{"stats.<key>": "<line>"}`` for every block the scraper writes."""
    found: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if (
                    isinstance(target, ast.Subscript)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "stats"
                ):
                    s = _literal_str(target.slice)
                    if s:
                        found.setdefault(f"stats.{s}", f"stats[{s!r}] = (line {node.lineno})")
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "setdefault"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "stats"
            and node.args
        ):
            s = _literal_str(node.args[0])
            if s:
                found.setdefault(f"stats.{s}", f"stats.setdefault({s!r}, …) (line {node.lineno})")
    return found


def _event_row_keys(tree: ast.Module) -> dict[str, str]:
    """Event-level keys: every string key of a dict literal that carries the
    ``statscoverage`` marker (the enrichment row shape)."""
    found: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            keys = _dict_literal_keys(node)
            if EVENT_ROW_MARKER in keys:
                for k in sorted(keys):
                    found.setdefault(k, f"enrichment row key (line {node.lineno})")
    return found


def _assignments(fn: ast.FunctionDef) -> list[tuple[ast.AST, ast.AST]]:
    """Every ``(target, value)`` assignment pair in ``fn`` (plain and annotated)."""
    out: list[tuple[ast.AST, ast.AST]] = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                out.append((target, node.value))
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            out.append((node.target, node.value))
    return out


def _parser_names(value: ast.AST, funcs: set[str]) -> set[str]:
    """``_parse_*`` calls appearing anywhere inside an assignment value."""
    out = set()
    for node in ast.walk(value):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in funcs:
            out.add(node.func.id)
        # [2026-10-17] A parser passed as a callable — ``_safe(_parse_x, doc)`` —
        # is a producer too. The scan missed every ``_safe``-wrapped parser
        # (``_parse_league_baselines`` among them), so ``stats.league.btts_matches``
        # reached the sidecar with no ledger entry and no failing test.
        if isinstance(node, ast.Call):
            for arg in node.args:
                if isinstance(arg, ast.Name) and arg.id in funcs:
                    out.add(arg.id)
    return out


def _ordered_statements(body: list[ast.stmt]):
    """Every statement in ``body`` in depth-first source order.

    Source order (not a union over the function) is what makes the ``parsed``
    local resolvable: the scraper reassigns one local per parser, and each
    container write must see only the parser assigned just above it.
    """
    for stmt in body:
        yield stmt
        for field in ("body", "orelse", "finalbody"):
            sub = getattr(stmt, field, None)
            if isinstance(sub, list) and sub:
                yield from _ordered_statements(sub)
        for handler in getattr(stmt, "handlers", []) or []:
            yield from _ordered_statements(handler.body)


def _parser_links(tree: ast.Module) -> dict[str, set[str]]:
    """``{"stats.<key>": {parser function names}}``.

    The link is taken from the real plumbing in ``_fetch_fixture_detail``, which
    assigns through short-lived locals: ``parsed = _parse_disciplinary(doc, v)``
    then ``disciplinary[side] = parsed`` then ``stats["disciplinary"] = …``.
    The walk is in source order — the scraper reuses one ``parsed`` local for
    several parsers, so a flow-insensitive union would attribute every parser's
    keys to every block."""
    # Only the ``_parse_*`` producers: a helper inside an assignment value (the
    # elevation lookup's HTTP headers, say) writes nothing into the sidecar.
    funcs = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name.startswith("_parse_")}
    detail = next(
        (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_fetch_fixture_detail"),
        None,
    )
    if detail is None:  # pragma: no cover - the scraper lost its detail builder
        return {}
    var_parsers: dict[str, set[str]] = {}
    container_parsers: dict[str, set[str]] = {}
    stats_vars: list[tuple[str, str]] = []  # (stats key, source variable)
    for stmt in _ordered_statements(detail.body):
        if not isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            continue
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
        value = stmt.value
        found = _parser_names(value, funcs)
        if isinstance(value, ast.Name):
            found |= set(var_parsers.get(value.id, ()))
        for target in targets:
            if isinstance(target, ast.Name):
                if found:
                    var_parsers[target.id] = set(found)
                else:
                    var_parsers.pop(target.id, None)
            elif isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):
                container = target.value.id
                if (
                    container == "stats"
                    and isinstance(value, ast.Name)
                    and _literal_str(target.slice)
                ):
                    stats_vars.append((_literal_str(target.slice), value.id))
                elif found:
                    container_parsers.setdefault(container, set()).update(found)
                else:
                    container_parsers.setdefault(container, set())
    links: dict[str, set[str]] = {}
    for key, var in stats_vars:
        found = var_parsers.get(var, set()) | container_parsers.get(var, set())
        if found:
            links.setdefault(f"stats.{key}", set()).update(found)
    return links


def scan_scraped_keys() -> dict[str, str]:
    """``{key: where the scan found it}`` — the live key set of the scraper."""
    if _SCAN_CACHE is not None:
        return dict(_SCAN_CACHE)
    tree = ast.parse(SCRAPER.read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    out.update(_stats_block_keys(tree))
    out.update(_event_row_keys(tree))
    fn_by_name = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    for block, parsers in _parser_links(tree).items():
        for name in sorted(parsers):
            fn = fn_by_name.get(name)
            if fn is None:
                continue
            for leaf in sorted(_parser_output_keys(fn)):
                out.setdefault(
                    f"{block}.{leaf}",
                    f"output key of {name}() feeding {block} ({SCRAPER.name})",
                )
    # The event-level ``xg`` block is not a ``_parse_*`` output: it is built by
    # ``_xg_for`` (the understat/fbref table) and ``_xg_proxy_for`` (the fitted
    # goals proxy). Their keys are ledgered as ``xg.<side>.<key>`` (``<side>`` is
    # literal: one entry covers home and away).
    for name in XG_BLOCK_PRODUCERS:
        fn = fn_by_name.get(name)
        if fn is None:  # pragma: no cover - the scraper lost an xg producer
            continue
        for leaf in sorted(_parser_output_keys(fn) - {"home", "away"}):
            out.setdefault(f"xg.<side>.{leaf}", f"output key of {name}() feeding the event xg block ({SCRAPER.name})")
    result = {k: v for k, v in out.items() if k not in SCAN_ALLOWLIST}
    globals()["_SCAN_CACHE"] = result
    return dict(result)


_SCAN_CACHE: dict[str, str] | None = None


def load_ledger() -> list[dict]:
    return json.loads(LEDGER.read_text(encoding="utf-8"))


def _ledger_by_key(entries: list[dict]) -> dict[str, dict]:
    by_key: dict[str, dict] = {}
    for entry in entries:
        by_key.setdefault(entry["key"], entry)
    return by_key


def _consumers(entry: dict) -> list[str]:
    consumer = entry.get("consumer")
    return list(consumer) if isinstance(consumer, list) else [consumer]


def _token(code: str, word: str) -> bool:
    return bool(re.search(rf"(?<![A-Za-z0-9_]){re.escape(word)}(?![A-Za-z0-9_])", code, re.IGNORECASE))


#: A leaf this short is a common word in code (``n``, ``d``, ``id``, ``date``, ``cf``): the leaf alone is no evidence.
SHORT_LEAF = 4


def _mentions(code: str, key: str, file_code: str | None = None) -> bool:
    """True when the function's CODE names the datum. ``code`` is the function with comments
    and docstrings stripped (``code_of_source``): a docstring or a comment that talks about a
    key is not a reader of it.

    A leaf longer than ``SHORT_LEAF`` chars (``next_days``) is a whole-token match. A short
    leaf (``n``, ``cf``, ``date``, ``gf``, ``src``) needs more than the leaf: it must appear as
    a QUOTED literal in the function (``row.get("cf")``, so a local variable called ``n`` is
    not a reader of ``xg.<side>.n``) and the rest of the dotted key (the block: ``stats`` /
    ``xg`` / ``<side>`` are structure) must be named in the function or, when a helper reads
    the block (``recent_rows`` -> ``fam_recent``), in the same file's code. The whole dotted
    string appearing verbatim always counts."""
    if key in code:
        return True
    segs = [x for x in key.split(".") if x not in ("stats", "xg", "<side>")] or [key.split(".")[-1]]
    leaf = segs[-1]
    if len(leaf) > SHORT_LEAF:
        return _token(code, leaf)
    if not re.search(rf"""['"]{re.escape(leaf)}['"]""", code, re.IGNORECASE):
        return False
    scope = code if file_code is None else code + "\n" + file_code
    return all(_token(scope, x) for x in segs[:-1])


def code_of_source(src: str, name: str) -> str | None:
    """``name``'s code with comments (never in an AST) and docstrings (this function's and every
    nested one) removed, re-rendered by ``ast.unparse``; None when there is no such function."""
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return _unparse_without_docstrings(node)
    return None


def _unparse_without_docstrings(node: ast.AST) -> str:
    node = copy.deepcopy(node)
    for sub in ast.walk(node):
        if isinstance(sub, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            b = sub.body
            if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant) \
                    and isinstance(b[0].value.value, str):
                sub.body = b[1:] or [ast.Pass()]
    return ast.unparse(node)


_CODE_CACHE: dict = {}


def _file_code(path: Path) -> str:
    """The whole file's code, comments and docstrings stripped."""
    key = (path, "<module>")
    if key not in _CODE_CACHE:
        _CODE_CACHE[key] = _unparse_without_docstrings(ast.parse(path.read_text(encoding="utf-8")))
    return _CODE_CACHE[key]


def _function_code(path: Path, name: str) -> str | None:
    key = (path, name)
    if key not in _CODE_CACHE:
        if path not in _CODE_CACHE:
            _CODE_CACHE[path] = {n.name: n for n in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        node = _CODE_CACHE[path].get(name)
        _CODE_CACHE[key] = None if node is None else _unparse_without_docstrings(node)
    return _CODE_CACHE[key]


_FILE_TREES: dict = {}
_FILE_LINES: dict = {}


def _function_body(path: Path, name: str) -> str | None:
    tree = _FILE_TREES.get(path)
    if tree is None:
        lines = path.read_text(encoding="utf-8").splitlines()
        tree = ast.parse("\n".join(lines))
        _FILE_TREES[path] = tree
        _FILE_LINES[path] = lines
    lines = _FILE_LINES[path]
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            end = node.end_lineno or node.lineno
            return "\n".join(lines[node.lineno - 1: end])
    return None


def test_the_scan_finds_the_scrapers_key_set():
    """Guard the guard: a silent no-op scan must never look like success."""
    keys = scan_scraped_keys()
    assert len(keys) >= 30, f"scan collapsed to {len(keys)} keys: {sorted(keys)}"
    for expected in (
        "stats.form", "stats.standings", "stats.recentMatchDetails",
        "stats.scoringConceding", "stats.possessionValue", "stats.positionHistory",
        "odds", "stats", "statscoverage", "xg", "availability",
    ):
        assert expected in keys, f"{expected} missing from the scan"


def test_every_key_the_scraper_writes_has_a_ledger_entry():
    scanned = scan_scraped_keys()
    ledger = _ledger_by_key(load_ledger())
    missing = {k: v for k, v in scanned.items() if k not in ledger}
    assert not missing, "scraped keys with no contract/data_ledger.json entry: " + "; ".join(
        f"{k} ({v})" for k, v in sorted(missing.items())
    )


def test_ledger_entries_are_well_formed():
    entries = load_ledger()
    keys = [e.get("key") for e in entries]
    assert len(keys) == len(set(keys)), "duplicate key in the ledger"
    for entry in entries:
        key = entry.get("key")
        assert isinstance(key, str) and key.strip(), f"entry with no key: {entry}"
        assert entry.get("source_query"), f"{key}: missing source_query"
        consumers = [c for c in _consumers(entry) if c]
        assert consumers, f"{key}: missing consumer"
        for consumer in consumers:
            assert CONSUMER_RE.match(consumer), f"{key}: bad consumer {consumer!r}"
        assert entry.get("where"), f"{key}: missing where (the code that reads it)"


def test_each_where_function_exists_and_mentions_its_key():
    problems = []
    for entry in load_ledger():
        where = entry["where"]
        assert "::" in where, f"{entry['key']}: where must be '<file>::<function>', got {where!r}"
        rel, _, func = where.partition("::")
        path = ROOT / rel
        if not path.is_file():
            problems.append(f"{entry['key']}: file not found: {rel}")
            continue
        if Path(rel).name.startswith("test_"):
            problems.append(f"{entry['key']}: where points into a test file ({rel}); a test is not a consumer")
            continue
        code = _function_code(path, func)
        if code is None:
            problems.append(f"{entry['key']}: {rel} has no function {func}()")
            continue
        if where in WHOLE_PAYLOAD_RENDERERS and {c for c in _consumers(entry) if c} == {"report"}:
            continue  # embeds the full per-fixture payload verbatim (pinned below)
        if not _mentions(code, entry["key"], _file_code(path)):
            problems.append(f"{entry['key']}: {where} never names the key in code (docstrings/comments do not count)")
    assert not problems, "dangling ledger pointers:\n  " + "\n  ".join(problems)


#: Producer and renderer locations (WS8 hardening, 2026-10-17).
#: A report-only datum shown through the renderer's FULL per-fixture payload
#: embed is not named there by key; that function is accepted for consumer
#: ``report`` only, and the pin below proves it embeds the whole ``detail``.
PRODUCER_FILES = frozenset({"tools/scrape_fixtures.py"})
WHOLE_PAYLOAD_RENDERERS = frozenset({"packages/runtime/scripts/render_top39_html.py::render_raw_json"})


def test_the_whole_payload_renderer_embeds_the_full_detail():
    for where in WHOLE_PAYLOAD_RENDERERS:
        rel, _, func = where.partition("::")
        body = _function_body(ROOT / rel, func)
        assert body is not None and "slim = dict(detail)" in body and "json.dumps(slim" in body, where
RENDERER_FILES = frozenset({"packages/runtime/scripts/render_top39_html.py", "tools/oracle_engine/report.py"})


def ledger_where_problems(entries: list[dict]) -> list[str]:
    """Entries whose ``where`` is not a real consumer of their datum."""
    problems = []
    for entry in entries:
        rel = str(entry.get("where") or "").partition("::")[0]
        consumers = {c for c in _consumers(entry) if c}
        has_reason = bool((entry.get("reason") or "").strip())
        if rel in PRODUCER_FILES and not (consumers <= {"settlement", "report"} and has_reason):
            problems.append(f"{entry['key']}: where is the producer ({rel}), not a consumer")
        if rel in RENDERER_FILES and not (consumers == {"report"} and has_reason):
            problems.append(f"{entry['key']}: renderer location is only valid for consumer 'report' with a reason")
        if "analyst" in consumers and len(consumers) == 1 and rel != "tools/oracle_engine/analyst.py":
            problems.append(f"{entry['key']}: an analyst entry must point into tools/oracle_engine/analyst.py")
    return problems


def test_where_is_a_consumer_not_the_producer_or_renderer():
    problems = ledger_where_problems(load_ledger())
    assert not problems, "ledger entries pointing at a non-consumer:\n  " + "\n  ".join(problems)


def test_the_where_guard_rejects_producer_and_renderer_pointers():
    """Guard the guard: the exact defect the 2026-10-16 ledger had must fail."""
    bad = [
        {"key": "stats.venue.capacity", "consumer": "analyst", "where": "tools/scrape_fixtures.py::_parse_venue"},
        {"key": "stats.form.l", "consumer": "family:Table", "where": "tools/scrape_fixtures.py::_parse_form"},
        {"key": "stats.squadAverages", "consumer": "analyst",
         "where": "packages/runtime/scripts/render_top39_html.py::render_full_raw_stats"},
        {"key": "stats.goals", "consumer": "report",
         "where": "packages/runtime/scripts/render_top39_html.py::render_full_raw_stats"},
    ]
    # producer x2, analyst-outside-analyst.py x2, renderer misuse x2
    assert len(ledger_where_problems(bad)) == 6
    ok = [{"key": "stats.goals", "consumer": "report", "reason": "display only",
           "where": "packages/runtime/scripts/render_top39_html.py::render_full_raw_stats"},
          {"key": "stats.venue", "consumer": "analyst", "where": "tools/oracle_engine/analyst.py::soft_context"}]
    assert ledger_where_problems(ok) == []


def test_ledger_covers_the_scraper_side_additions():
    """WS6 keys the scraper adds for E2 / the new-manager signal are ledgered."""
    keys = {e["key"] for e in load_ledger()}
    for k in ("stats.seasonHalves", "stats.seasonHalves.goals_p1", "stats.seasonHalves.goals_p2",
              "stats.seasonHalves.matches", "stats.teamProfiles.manager_days", "stats.teamInfo.manager_days"):
        assert k in keys, k


def test_ledger_file_is_clean_utf8():
    raw = LEDGER.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert "â€" not in raw.decode("utf-8")


def test_a_report_only_entry_carries_a_reason():
    problems = []
    for entry in load_ledger():
        consumers = {c for c in _consumers(entry) if c}
        if consumers == {"report"} and not (entry.get("reason") or "").strip():
            problems.append(entry["key"])
    assert not problems, "report-only entries with no reason: " + ", ".join(problems)


def test_report_reasons_are_short_one_liners():
    for entry in load_ledger():
        reason = entry.get("reason")
        if reason is None:
            continue
        assert isinstance(reason, str) and reason.strip(), f"{entry['key']}: empty reason"
        assert "\n" not in reason, f"{entry['key']}: reason must be one line"


# --- [2026-10-17] guard-the-guard: the two holes that hid xg.* and btts_matches ----------------

_MUTANT_SCRAPER = '''
def _parse_thing(doc):
    out = {}
    out["known"] = 1
    for k in ("alpha", "beta"):
        out[k] = 2
    for side in ("home", "away"):
        out[side] = {}
    return out

def _xg_for(table, team, venue=None):
    out = {"xgf": 1.0}
    for adv_key in ("npxg", "brand_new_metric"):
        out[adv_key] = 1.0
    return out

def _fetch_fixture_detail(x):
    thing = _safe(_parse_thing, doc)
    stats["thing"] = thing
'''


def test_scan_sees_a_parser_passed_to_safe_and_loop_written_keys():
    """``_safe(_parse_x, doc)`` and ``for k in (...): out[k] = …`` were invisible
    to the scan, which is how ``stats.league.btts_matches`` and every
    ``xg.<side>.{npxg,npxga,ppda,oppda,deep,deep_allowed}`` key shipped with no
    ledger entry and no failing test."""
    tree = ast.parse(_MUTANT_SCRAPER)
    assert _parser_links(tree) == {"stats.thing": {"_parse_thing"}}
    fn = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    keys = _parser_output_keys(fn["_parse_thing"])
    assert {"known", "alpha", "beta"} <= keys and not ({"home", "away"} & keys)
    assert "brand_new_metric" in _parser_output_keys(fn["_xg_for"])


def test_scan_sees_tuple_unpacking_loop_writes(tmp_path, monkeypatch):
    """[audit 2026-10-18] ``for key, out_key in (("raw", "out"), ...): out[out_key] = …``
    was invisible: adding ``("big_chances", "big_chances_avg")`` to the
    ``_parse_possession_value`` pairs added 0 scanned keys. Mutation proof on a
    TEMP COPY of the real scraper (the real file is never edited)."""
    src = SCRAPER.read_text(encoding="utf-8")
    anchor = '("shots_on_goal", "shots_on_target_avg"),'
    assert src.count(anchor) == 1, "possessionValue pair table moved"
    mutant = tmp_path / "scrape_fixtures.py"
    mutant.write_text(src.replace(anchor, anchor + ' ("big_chances", "big_chances_avg"),'),
                      encoding="utf-8")
    real = scan_scraped_keys()
    assert "stats.possessionValue.shots_on_target_avg" in real   # existing pair, now scanned
    monkeypatch.setattr(sys.modules[__name__], "SCRAPER", mutant)
    monkeypatch.setattr(sys.modules[__name__], "_SCAN_CACHE", None)
    grown = scan_scraped_keys()
    monkeypatch.setattr(sys.modules[__name__], "_SCAN_CACHE", None)  # never leak the mutant scan
    assert set(grown) - set(real) == {"stats.possessionValue.big_chances_avg"}
    # Only the WRITTEN position counts: the raw source name is not a sidecar key.
    assert "stats.possessionValue.big_chances" not in grown


def test_a_new_xg_key_without_a_ledger_entry_fails():
    scanned = scan_scraped_keys()
    for key in ("xg.<side>.npxg", "xg.<side>.npxga", "xg.<side>.ppda", "xg.<side>.oppda",
                "xg.<side>.deep", "xg.<side>.deep_allowed", "stats.league.btts_matches"):
        assert key in scanned, f"{key} not found by the scan"
    ledger = _ledger_by_key(load_ledger())
    assert not [k for k in scanned if k.startswith("xg.") and k not in ledger]
    # Simulate Sportradar/Understat adding a field: the scan key set grows, the ledger does not.
    grown = dict(scanned, **{"xg.<side>.brand_new_metric": "mutant"})
    assert [k for k in grown if k not in ledger] == ["xg.<side>.brand_new_metric"]


# --- [2026-10-17 review] the pointer check reads CODE, not prose ----------------------------------

_SYN = '''
def reader(ev, n):
    """Reads xg.<side>.oppda, stats.disciplinary.penalties_against_avg and recentMatchDetails_long.cf."""
    # also: xg.<side>.deep_allowed
    cnt = n + 1
    row = ev.get("block")
    return row.get("name"), row.get("cf"), cnt


def other():
    return {"xg": 1, "n": 2}
'''


def test_docstring_and_comment_mentions_are_not_evidence():
    code = code_of_source(_SYN, "reader")
    assert "oppda" not in code and "deep_allowed" not in code and "penalties_against_avg" not in code
    for key in ("xg.<side>.oppda", "xg.<side>.deep_allowed", "stats.disciplinary.penalties_against_avg"):
        assert not _mentions(code, key), key
    assert _mentions(code, "stats.block.name") is True             # a quoted read of a (long enough) leaf
    assert code_of_source(_SYN, "missing") is None


def test_a_short_leaf_needs_a_quoted_read_not_a_variable_or_token():
    code = code_of_source(_SYN, "reader")
    assert not _mentions(code, "xg.<side>.n")                      # `n` is a parameter, not a key read
    assert _mentions(code, "stats.block.cf") is True               # "cf" is read by name and `block` is named
    assert not _mentions(code, "stats.otherblock.cf")              # the block it belongs to is not named
    # the helper-pair case: the block is named elsewhere in the same file's code
    assert _mentions(code, "stats.otherblock.cf", file_code="x = stats_of(ev).get('otherblock')")
    assert _mentions(code_of_source(_SYN, "other"), "xg.<side>.n")  # quoted "n" literal: a read by name


def test_where_may_not_point_into_a_test_file():
    entries = [{"key": "stats.x.longleaf", "source_query": "q", "consumer": "analyst",
                "where": "tools/oracle_engine/test_analyst.py::test_note_truncated_and_flatten_keys"}]
    assert Path(entries[0]["where"].partition("::")[0]).name.startswith("test_")
    # and the real ledger has none
    assert not [e["key"] for e in load_ledger() if Path(e["where"].partition("::")[0]).name.startswith("test_")]


def test_the_six_xg_keys_that_were_docstring_only_are_read_by_name_in_code():
    code = _function_code(ROOT / "tools" / "oracle_engine" / "analyst.py", "_xg_flagged")
    for leaf in ("deep", "deep_allowed", "n", "oppda", "xagf", "xgaSrc"):
        assert f"'{leaf}'" in code, leaf
        assert _mentions(code, f"xg.<side>.{leaf}"), leaf
