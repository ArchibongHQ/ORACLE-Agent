# ORACLE — SESSION HANDOFF + SELF-CONTAINED IMPLEMENTATION PLAN v2

**Created:** 2026-09-30
**Produced by:** a read-only probe + planning session (Plan mode) followed by an Act-mode write of this document
**Repo for ALL work:** `C:\Users\HP PC\Documents\ORACLE\ORACLE Agent` (git, branch `main`, HEAD `6f41600`)
**Status:** **PLAN ONLY.** Nothing in the repository was modified during the planning session. The only artefact produced is this handoff document.

---

## A. Purpose of this handoff

A fresh agent must be able to execute the whole plan **with no internet access and no access to the original conversation**. Therefore:

- Every fact that came from a live network probe is written below as **`[RECORDED-FACT]`** — an observation already made on 2026-09-30. **Do not attempt to re-verify it**; treat it as ground truth.
- Nothing that requires the network is part of the work. Those items are quarantined in **§7 Deferrals**.
- Every phase ends in a **PROOF** (commands) and a **Done when** (reviewer-checkable assertions).

---

## B. What the planning session established (one paragraph)

The pre-existing plan ("ONE REPORT, ONE ENGINE, THREE CODES") was probed line-by-line against the real source. Its diagnosis was broadly right but contained: (1) **wrong file paths** — the plan cited `ORACLE/scripts/render_top39_html.py` when the live file is `ORACLE Agent/packages/runtime/scripts/render_top39_html.py`; (2) **three factual errors refuted by live probes** — the "59 MB Telegram cap" (real cap is 50 MB), FotMob having "no venue split" (it does), and "no xG anywhere in Sportradar" (true only for the `gismo` namespace); (3) **a mis-framed root cause** for xG coverage ("matcher failure" when it is mostly source coverage plus a browser-transport failure); (4) **a missed critical bug** — the 09:15 stats gate reads a heartbeat file that nothing in the repo ever writes; and (5) **a missed structural fact** — the legacy Python engine lives in a **separate git repository**, so it cannot be retired from this one. All of these are corrected in the plan below.

---

## C. Suggested skills (required section)

| Skill | Use it for |
|---|---|
| `sportybet-stats-probe` | Phase 6. It owns the Sportradar `gismo` knowledge. **Finding F-05 requires editing this skill's own text** — it currently over-claims that no Sportradar surface has xG. |
| `oracle-engine` | Phases 4 and 8. Pricer wiring, the `Classification`/bar logic in `oracleBetMarketEngine.ts`. |
| `oracle-bet-candidates` | Phases 3 and 8. Slip policy, ticket composition, board rows. |
| `tdd` and/or `test-until-green` | Every phase. The plan's `Done when` clauses are test assertions, not opinions. |
| `independent-verifier-pass` | Before claiming a phase done — this plan's whole point is that unverified claims shipped before. |
| `code-review` | Before the final commit (Phase FINAL). |
| `git-guardrails-claude-code` | Phase 0.1 prunes git worktrees — a destructive-adjacent git operation. |
| `de-sloppify-pass` | After Phase 1 and Phase 3, where dead code and stale comments are removed. |

---

## D. Reference these artefacts — do not duplicate them

| Artefact | Why it matters |
|---|---|
| `docs/IMPLEMENTATION_CHECKLIST.md` | The existing tracker. Phase 10 demotes it to a stub pointing here. |
| `handoff.md` | The existing narrative handoff (2026-09-28, Episode-2 plan). Phase 10 demotes it to a stub. |
| `docs/prompts/unified-markets-analysis-prompt-v6.md` | The prompt-as-law doc. Constants referenced by the engine must not drift from it. |
| `.claude/skills/sportybet-stats-probe/SKILL.md` | Holds the "no xG in Sportradar" claim that F-05 corrects. |
| `tools/source_registry.json` | Declares `"xg.home.xgf": {"primary":"understat", ..., "gismo:proxy"}` — the proxy entry Phase 6 finally defines. |
| `workflows/kaggle_datasets.md` | Documents the Kaggle inputs; already flags at least one dataset as not buildable. |
| `.github/workflows/ci.yml` | The two CI gates. |
| `docs/PIPELINE_MAP.md` | **Does not exist yet** — Phase 0.2 creates it. |

---

## E. Redaction notice

No secrets are reproduced in this document. The repository's `.env` contains `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `CLAUDE_API_KEY`, `GEMINI_API_KEY` and `FOOTBALL_DATA_API_KEY`. They are **named here only** as required-but-not-included. Never print `.env` contents into a handoff, a log, or a report. `.env` is git-ignored (see `.gitignore`, which also ignores `credentials.json`, `token.json`, `CLAUDE.local.md` and `.claude/settings.local.json`).

---

## F. Open blockers carried forward (unresolved owner decisions)

| ID | Question | Blocks |
|---|---|---|
| **D1** | **Which of the two ~3.8 MB daily HTML documents is canonical?** `oracle-top39-bets-{date}.html` or `oracle-fixtures-markets-{date}.html`. | Phase 2 entirely. If unanswered, Phase 2 must be recorded as BLOCKED and skipped — do not guess. |
| **D2** | Are the 12:00/13:00 punt prompts to be deleted? They are **not** spam: they are gated by `shouldReprompt()` and fire only while a slip is unfilled, and there are **two** named slips, not one. | Phase 1.6 (currently: no change). |

---
## §0. How to use this plan

**Reader contract.** You are an LLM agent with **no internet access**. Nothing in this plan requires you to fetch anything. Where a live network probe was performed, the result is written as **`[RECORDED-FACT]`** — an observation already made on 2026-09-30. Treat `[RECORDED-FACT]` as ground truth and **do not attempt to re-verify it**. Steps that genuinely need the network are quarantined in **§7 Deferrals** and are explicitly not your job.

**Conventions.**
- **Anchor** = an exact code string. Always locate code by anchor (`grep -n "<anchor>" <file>`), never by line number alone. Line numbers are given as `L<n> @6f41600` for orientation only.
- **PROOF** = a command you must run and whose raw output you must paste into `docs/evidence/`.
- A reviewer with this document will run **§6 Final Acceptance** and must get the stated results. If not, the phase is not done.

**The one rule.** If a step says "replace anchor A with text B", do exactly that. Do not redesign. Choosing between the two report designs is an **owner decision** (§1.4, D1); if it is unanswered, **skip Phase 2** and record it in the ledger.

---

## §1. Environment and repository topology (verified)

### 1.1 Two separate git repositories — read this twice

```
C:\Users\HP PC\Documents\ORACLE                 <- REPO A (git, branch main)  "legacy"
C:\Users\HP PC\Documents\ORACLE\ORACLE Agent    <- REPO B (git, branch main)  "monorepo"  <- WORK HERE
```

Both contain a real `.git/HEAD` pointing at `refs/heads/main`. Repo A sees Repo B as an untracked nested directory (`git status` in Repo A prints `?? "ORACLE Agent/"`).

| | **Repo A** `Documents\ORACLE` | **Repo B** `Documents\ORACLE\ORACLE Agent` |
|---|---|---|
| Contents | `scripts\oracle_goals_*.py`, `oracle_indep_*.py`, `oracle_dual_audit.py`, `oracle_settlement.py`, `parse_fixtures.py`, loose `*.json`/`*.csv`/`*.md` artefacts | `apps/`, `packages/`, `tools/`, `workflows/`, `docs/`, `.claude/` |
| Role | the **legacy Python engine** the original plan called "engine (a)" | the live monorepo; **all real work happens here** |
| HEAD | `v4.3 conditioned DC12 ...` | `6f41600` |

> **Consequence for Phase 4.** "Retire `ORACLE/scripts` legacy" means retiring a *different repository*, not deleting files in this one. Phase 4 Step 3 is therefore restricted to **repo-internal** legacy only; the cross-repo retirement is deferred to §7 **D3**.

### 1.2 Working directory for every command

```bash
cd "C:\Users\HP PC\Documents\ORACLE\ORACLE Agent"
```

All relative paths below are relative to this directory. In bash, quote it (`cd "…/ORACLE Agent"`) — the space breaks unquoted paths.

### 1.3 Toolchain (verified from `package.json`, `.github/workflows/ci.yml`)

| Tool | Version | Notes |
|---|---|---|
| Node | 24 (LTS) | CI uses `node-version: 24` |
| pnpm | **11.5.0** | `packageManager` field; `pnpm install --frozen-lockfile` |
| turbo | `^2.0.0` | task runner |
| vitest | `^4.0.0` | **771** `*.test.ts` files repo-wide |
| pytest | latest + numpy/pandas/xgboost | **142** `test_*.py` files |
| Python | 3.12 | CI sets `python-version: "3.12"` |

**The two CI gates you must keep green:**

```
pnpm install --frozen-lockfile
pnpm turbo run lint
pnpm turbo run typecheck test build        # env CI=true enables vitest retry:1
python -m pip install -r requirements.txt && pip install pytest numpy pandas xgboost
python -m pytest tools/ -q
```

To run one vitest file quickly:

```
pnpm vitest run packages/notify/test/telegramDedupe.test.ts
```

To run one pytest file:

```
python -m pytest tools/test_xg_funnel.py -q
```

### 1.4 The two open owner decisions

- **D1 — Which daily document is canonical?** Two ~3.8 MB HTML files are produced every day (see §2.3). The original plan assumed one. **Phase 2 cannot start until the owner picks one.** Until then, Phase 1's ledger must accept *either* and merely refuse *duplicates*.
- **D2 — Are the 12:00/13:00 punt prompts to be deleted?** They are *not* spam: they are gated by `shouldReprompt()` and only fire while a slip is unfilled, and there are **two** named slips, not one. Default: **keep them** unless the owner says otherwise.

---
## §2. Verified ground truth

> Everything in §2 was read from disk or probed live on 2026-09-30, and is re-checkable offline from the quoted anchor.

### 2.1 The two daily documents and all four conflicting size numbers

| Symbol | Anchor | Value | Applies to |
|---|---|---|---|
| `TELEGRAM_HTML_BUDGET_BYTES` | `export const TELEGRAM_HTML_BUDGET_BYTES = 45 * 1024 * 1024;` | **45 MB** | the real HTML split budget |
| `TELEGRAM_FILE_BUDGET_BYTES` | `return Math.floor(1.8 * 1024 * 1024);` | **1.8 MB** (up to 50 MB via `ORACLE_TELEGRAM_FILE_BUDGET_MB`) | xlsx only — now vestigial (spreadsheets are no longer sent) |
| QC assertion | `_all_parts_fit = all(b < 50 * 1024 * 1024 for b in _deliverable_bytes)` | **50 MB** | `render_top39_html.py` QC only |
| Three stale comments | `the single HTML must stay within the 59MB Telegram cap` · `confirmed live 2026-08-22: 59MB, delivery rejected` · `(confirmed live: 59MB rejected)` | **59 MB** (WRONG) | `render_top39_html.py`, `fixtureWorkbook.ts`, `dailyAcquisition.ts` |

**F-01 — The "59 MB cap" is a myth told in three files.** `59 MB` was the **size of a file that got rejected**, not the limit. `[RECORDED-FACT]` The Telegram Bot API `sendDocument` upload cap is **50 MB**; the download cap is 20 MB; a self-hosted local Bot API server lifts both. The code's actual budget (`45 MB`) is correct and has headroom. **The fix is documentation only — do not change `45 MB`.**

### 2.2 Sender inventory (the "20 copies")

Worker report path, `apps/worker/src/dailyAcquisition.ts`:

- `sendTelegramText` — 4 call sites (anomaly/quarantine/alert paths)
- `sendTelegramDocument` — 3 call sites (**two of them are the same delivery branch**)

Already-existing guards:

- `workerUtils.ts` — `export function allowPicksText(): boolean { return process.env.ORACLE_ALLOW_PICKS_TEXT === "on"; }`
- `dailyBatch.ts` — `if (allowPicksText()) { … } else { process.stdout.write("[daily-batch] SINGLE-DELIVERY: picks text suppressed …") }`

**F-02 — The genuine duplicate sender is the bot.** `apps/bot/src/index.ts` (1510 lines) defines its **own** transport, bypassing `@oracle/notify`:

```ts
const API = (token: string, method: string) => `https://api.telegram.org/bot${token}/${method}`;
async function sendTo(chatId: string, text: string): Promise<void> { … }
async function sendMessage(text: string): Promise<void> { await sendTo(CHAT_ID(), text); }
async function sendDocumentTo(chatId: string, filePath: string, caption: string): Promise<void> { … }
```

About 80 `sendTo` call sites. **Important scoping:** the overwhelming majority are legitimate *interactive replies* to user commands. Phase 1 must route the transport through `@oracle/notify` **without** converting replies into reported deliveries.

### 2.3 The two documents

| Document | Producer | Split by |
|---|---|---|
| `.tmp/reports/oracle-fixtures-markets-{date}.html` | `fixtureWorkbook.ts` → anchor `` const outPath = join(outDir, `oracle-fixtures-markets-${date}.html`); `` | `writeFixturesMarketsPageWithParts(…, budgetBytes = TELEGRAM_HTML_BUDGET_BYTES)`; parts named `oracle-fixtures-markets-{date}-part{i}of{n}.html` |
| `.tmp/reports/oracle-top39-bets-{date}.html` | `top39Pipeline.ts` → anchor `` `.tmp/reports`, `oracle-top39-bets-${date}.html` ``; rendered by `packages/runtime/scripts/render_top39_html.py` (anchor `out = f'.tmp/reports/oracle-top39-bets-{date}.html'`) | `render_top39_html.py` states: *"Part files are written by the pipeline AFTER this renderer exits"* |

Observed on disk 2026-09-30:

```
oracle-top39-bets-2026-09-30.html          3,913,110 B   <- Top-39 board
oracle-fixtures-markets-2026-09-30.html    3,876,011 B   <- fixture report
```

### 2.4 Dedupe: what exists and what does not

`packages/notify/src/telegram.ts` (**text only**) already dedupes:

```ts
private static readonly DEDUPE_TTL_MS = 10 * 60_000;
private readonly recentSends = new Map<string, number>();
private readonly inflight = new Map<string, Promise<void>>();
private dedupeKey(text: string): string {
  return createHash("sha256").update(`${this.chatId}\n${text}`).digest("hex");
}
```

and it is tested by `packages/notify/test/telegramDedupe.test.ts` (4 cases).

**F-03 — Two gaps in the dedupe:**

1. **`telegramDocument.ts` has no dedupe at all.** Its only limit is `const TELEGRAM_CAPTION_LIMIT = 1024;`. Documents are the *actual* daily deliverable.
2. **`recentSends` is an in-memory `Map` with a 10-minute TTL.** It is destroyed on process restart, so it cannot stop a re-send across cron ticks or a worker restart.

---
### 2.5 The 09:15 gate is permanently broken — root-caused

`apps/worker/src/statsGapFill.ts` contains **exactly four** occurrences of the heartbeat token:

| Line | Kind |
|---|---|
| L12 | docstring: *"stamps a heartbeat (`.tmp/stats_gapfill_heartbeat.json`) that the 09:15 gate checks"* |
| L35 | `export const STATS_GAPFILL_HEARTBEAT = join(ROOT, ".tmp", "stats_gapfill_heartbeat.json");` |
| L322 | `if (!existsSync(STATS_GAPFILL_HEARTBEAT)) return false;` |
| L323 | `const raw = readFileSync(STATS_GAPFILL_HEARTBEAT, "utf8");` |

**There is no write.** The success path instead calls:

```ts
writeHeartbeat("statsGapFill", { date: today, fixtures: fixtures.length, filled, partial, elapsedMs: … });
```

and `writeHeartbeat` (in `workerUtils.ts`) writes to a **different file**:

```ts
export const HEARTBEAT_FILE =
  process.env.ORACLE_HEARTBEAT_FILE?.trim() || join(ROOT, ".tmp", "worker_heartbeat.json");
```

**F-04 — Confirmed on disk:** `.tmp/worker_heartbeat.json` exists (35,332 B) and `.tmp/stats_gapfill_heartbeat.json` **does not exist**. Therefore `isStatsGapFillFreshForToday()` returns `false` unconditionally, and the 09:15 log can never say "fresh/complete". This is the original plan's *"heartbeat path bug (successful run, no file written)"* — now provable in one command:

```bash
test -f .tmp/stats_gapfill_heartbeat.json && echo PRESENT || echo ABSENT   # -> ABSENT
```

### 2.6 Two references in the repo's own skill file are wrong

`.claude/skills/sportybet-stats-probe/SKILL.md` states, under *"Confirmed findings (2026-06-23, do not re-probe)"*:

> *"No real `xG`/expected-goals field exists anywhere in SportyBet/Sportradar's gismo API."*

`[RECORDED-FACT]` — **True for `gismo`, false for Sportradar as a whole.**

- **gismo (no-auth) — CONFIRMED NO xG.** Base `https://stats.fn.sportradar.com/sportybet/en/Etc:UTC/gismo/`. The host answers 200 (probed with a bare `User-Agent`). Probed against a live match `68932042`: `match_xg/68932042`, `stats_match_xg/68932042`, `stats_match_expectedgoals/68932042`, `match_expectedgoals/68932042`, `stats_match_extended/68932042`, `match_shotmap/68932042`, `stats_match_shotmap/68932042` → **all return** `{"queryUrl":"…","doc":[{"event":"exception",…}]}`. `match_get/68932042` returns 200 with 44 top-level keys (`_doc,_doctype,_id,_sid,_seasonid,_rcid,_tid,_utid,_dt,round,roundname,week,coverage,result,periods,updated_uts,ended_uts,p,ptime,timeinfo,teams,status,removed,facts,stadiumid,localderby,weather,pitchcondition,temperature,wind,windadvantage,matchstatus,postponed,cancelled,walkover,hf,periodlength,numberofperiods,overtimelength,tobeannounced,cards`) and **no xG key**.
- **Sportradar Soccer Extended v4 — DOES have xG.** `[RECORDED-FACT]` `GET https://api.sportradar.com/soccer-extended/trial/v4/en/seasons/{season_sr_id}/competitors/{competitor_sr_id}/extended_statistics.json` returns team statistics including `goals_expected`, `goals_expected_created`, `chances_created`, `involvements_in_shots_on_target_goals_expected`, `involvements_in_shots_off_target_goals_expected`. Requires an API key (trial tier exists). **This is a paid/upgrade path, not the no-auth path.**

`SKILL.md`'s separate finding that *"there is NO separate gismo venue query; the data is embedded in `match_info`"* is **correct** and must be left alone.

**F-05 — The skill's xG claim must be re-scoped to `gismo`,** and the Sportradar Extended v4 fact added, or the next agent will re-probe a dead end.

---
### 2.7 FotMob: the documented failure mode has a different root cause

`tools/fetch_fotmob_xg.py` says, at anchor *"[2026-09-09 — wrong-id guard]"*:

> *"Team-id resolution on this box's living consent wall collapses every search to ONE featured team id (live probe: Arsenal/Manchester City/Real Madrid all resolved to **8456**, and every capture carried Arsenal's season xG)."*

and at the module docstring:

> *"No venue split (FotMob team-overview payloads are season-aggregate; unlike Understat's per-match rows, there is no home/away breakdown to preserve here)."*

`[RECORDED-FACT]` — **both statements describe the browser path, and the second is factually false.** FotMob now serves its JSON under `/api/data/`, and **every endpoint below answered HTTP 200 to a plain request carrying only `User-Agent: Mozilla/5.0` — no Playwright, no consent wall, no cookies:**

| Endpoint | Observed response |
|---|---|
| `https://www.fotmob.com/api/data/matches?date=20260930` | **200**, 56,384 B, 36 leagues. Each `leagues[].matches[]` carries `id`, `leagueId`, `time`, `timeTS`, `status`, `tournamentStage`, and **`home.id` / `home.name` / `away.id` / `away.name`**. Examples: `id=5991874 home=USA (6713) away=Chile (9762)`; `id=5071384 home=Red Bull New York (6514) away=St. Louis City (1427963)`. |
| `https://www.fotmob.com/api/data/teams?id=8456` | **200**, 733,329 B. Contains per-team `"xg":10.4988,"xgConceded":7.2473,"xPoints":9.248,"xgDiff":2.5012` and — decisively — `"tableFilterTypes":["all","home","away","xg"]`, i.e. **home/away xG splits exist**. Also player-level `Expected goals (xG)`, `Expected goals (xG) per 90`, `Expected goals on target (xGOT)`, `xG + xA per 90`, and a `fetchAllUrl` of the form `https://data.fotmob.com/stats/47/season/36781/_xg_team.json`. |
| `https://www.fotmob.com/api/data/matchDetails?matchId=5991874` | **200**, 196,441 B. `content.stats.Periods.All[]` contains blocks titled `Top stats`, `Shots`, `Passes`, `Defence`, `Duels`, `Discipline` — and on this **pre-match** fixture every block's `stats` array is **empty**, because xG is populated only after the match. |
| `https://www.fotmob.com/api/data/search/suggest?term=zamalek` | **200**, 2,345 B. (Note: the older `…/api/data/searchapi/suggest?term=…&lang=en` returns **404** — the path moved.) |
| `https://data.fotmob.com/stats/47/season/36781/_xg_team.json` | **403 Forbidden**, including with `Referer: https://www.fotmob.com/`. **Do not build on this host.** |

**F-06 — Three corrections that follow:**

1. `/api/data/matches?date=` returns **team ids and match ids directly**, so **name-matching is unnecessary**. The `_payload_names_team` wrong-id guard exists only to contain the browser id-collapse.
2. **Venue-split xG is available**, contradicting the module docstring.
3. FotMob has **two distinct xG granularities** with two different jobs: `matchDetails` (post-match only) → feeds the *rolling prior*; `teams?id=` (season aggregate) → feeds *today's card*.

---
### 2.8 Why xG coverage is low — the honest cause

On disk, `.tmp/xg/`:

| Artefact | Contents |
|---|---|
| `teams_today.txt` | **197** lines, TSV `team<TAB>league`. Leagues observed: `Egypt Second Division B`, `Liga Alef` (Israel), `Copa de SM La Reina`, `Copa Federacion`, `Serie D, Group A`, `UEFA Champions League Women`, `U19 Friendly Games`, `Gulf Cup`… |
| `fotmob_xg.json` | **55** teams: Accrington Stanley, Barnsley, Bradford City, Bromley, Burton Albion, Cambridge United, Chesterfield, Cheltenham Town, Colchester United, Crawley Town, Crewe Alexandra, Fleetwood Town, Gillingham, Grimsby Town, Leicester City, Luton Town, Milton Keynes Dons, Newport County, Notts County, Oldham Athletic… |
| `ai_mode_xg.json` | **48** teams: 7 de Abril RJ, 1 de Maio de Benguela, Trento, AE Larissa, AFK Csikszereda, Al Duhail, Al Arabi Doha, ASC Otelul Galati, Almusannah, Al Nahda… |
| `team_xg_table.json` | **264** teams (merged). Sample: `"bayern munich": {"xgf":2.6348,"xga":1.0432,"n":8,"div":"D1","src":"understat","home":{…},"away":{…}}` |
| `E0_*.csv`, `D1_*.csv`, `F1_*.csv`, `I1_*.csv`, `SP1_*.csv` | seasons 2014/15 to 2024/25. Header: **`date,home,away,xg_home,xg_away,goals_home,goals_away`**. **Total ≈ 19,837 data rows.** These are **not** football-data.co.uk files (those have ~100 columns) — they are a custom per-match real-xG corpus written by `tools/fetch_xg.py`. |

**F-07 — The real cause of "2 of 168" is three-fold, and name-matching is the least of it:**

1. **Source coverage.** FotMob's daily set that day was 36 leagues and did **not** include Egyptian Second Division B, Liga Alef, Copa de la Reina or Copa Federación. No name-matcher can resolve data that does not exist.
2. **Understat covers only E0/D1/F1/I1/SP1** (the five `.csv` prefixes) — top-5 European leagues only.
3. **The Playwright id-collapse** (§2.7) silently drops captures via the wrong-id guard.

**F-08 — The original claim "2 of 168 is a matcher failure, not an endpoint failure" is wrong in both directions.** It is *mostly* a coverage limit and *partly* a browser-transport failure. Neither is fixed by better string matching. The correct fix is §4 Phase 6.

### 2.9 The "STRONGLY Recommended" bar — both halves

`packages/engine/src/marketsV3/oracleBetMarketEngine.ts`:

```ts
// anchor: const classification: Classification =
overall = 0.3*scoreA + 0.25*scoreB + 0.2*scoreC + 0.15*scoreD + 0.1*scoreE;   // minus occamPenalty, clamped 0..100
const classification: Classification =
  overall > 85 ? "STRONGLY Recommended"
  : overall >= 75 ? "Recommended"
  : overall >= 60 ? "Viable / Conservative"
  : overall >= 45 ? "Consider"
  : "Avoid / Insufficient Evidence";
```

```ts
// anchor: Classification floors: a "STRONGLY Recommended" pick must clear
let cls = classification;
if (cls === "STRONGLY Recommended" && prob <= 0.65) cls = "Recommended";
if (cls === "Recommended" && prob <= 0.55) cls = "Viable / Conservative";
```

**F-09 — The bar is a *conjunction*, not one number:** `overall > 85` **AND** `prob > 0.65`. The renderer counts the *label*:

```python
n_strong = sum(1 for c in top39 if c.get('classification') == 'STRONGLY Recommended')
```

So the counter is correct and the bar is the reason it reads zero. Reporting "the bar" as a single number (as the original plan did) is wrong. Both must be displayed and both must move.

### 2.10 Top-5 is taken by board position

`packages/runtime/scripts/render_top39_html.py` (L1028–1037):

```python
    # Top 5 highlights
    t5 = top39[:5]
    highlights = []
    for c in t5:
        ev = c.get('ev', 0)
        highlights.append(
            f"{c.get('home','')} vs {c.get('away','')} — {c.get('market','')} @ {c.get('odds',0):.2f} "
            f"(EV {'+' if ev>=0 else ''}{ev*100:.1f}%, "
            f"{c.get('flagCount',0)} flags, DQS {c.get('dqs',0)})"
        )
```

**Confirmed: `top39[:5]` slices by position.** (`ev` is a **fraction**: `ev*100` is used for display.) This is **F-13**.

---
### 2.11 Flags and the existing rationale contract

- `fr-flag` is already inline: `.fr-flag{{display:inline-block;background:rgba(46,204,113,.15);color:#27ae60;border-radius:4px;padding:1px 6px;margin:0 4px 3px 0;font-size:11px}}` inside `.fr-flags{{margin:6px 0}}`. Chips are built as `<span class="fr-flag">{label}</span>` (max 8) with a `no green flags` fallback.
- A **rationale contract already exists** in the renderer (anchor `tally-supremacy — rationale contract, owner wording`), emitting:
  `<div class="fr-answer">DATA SUPPORT: {YES|NO} — All indicators; METHODOLOGY: {tally-supremacy argmax over 12 priority and ALL other priced markets on slate|legacy EV fallback} — {n} priced candidate(s) compared; seated tally {t}; runner-up {ru}; lead +{lead}</div>`
  fed by fields `dataSupport`, `methodologyApplied`, `tallyContext{fixtureCandidates, ranked, runnerUpTally, lead}`.
- **There is no `because`-style sentence anywhere** — `grep -n "because" packages/runtime/scripts/render_top39_html.py` returns nothing.
- `corroborationReasons` is already stamped per row and rendered as a list.

### 2.12 Slips and tickets

`packages/runtime/src/slipPolicy.ts` computes: `singles` (Over-1.5-type in the 1.15–1.30 band, ≥2 required or it refuses with a stated reason), up to **2 builders** capped at `EP2_SLIP_MAX_LEGS`, plus `buildExtraTickets()` which adds labels:

```
`Full board (${full.length} legs, informational — not the policy ticket)`
`Mega-combo (${mega.length} legs, informational — not the policy ticket)`
```

Modes are `off | shadow | on` via `ORACLE_SLIP_POLICY`.

**F-10 — The original plan's ticket names ("Single 1, Single 2, Builder 1, Builder 2, 28-leg informational") do not exist as literals.** The actual artefacts are `singles[]`, `builders[]`, `Full board (N legs…)`, `Mega-combo (N legs…)`. And **the board ceiling is 50, not 39** (`boardCounts: { ceiling: 50, … }` in `top39Pipeline.ts`; the comment there reads *"50 is a CEILING, not a floor … the legacy 44/42/39 question was a stale OUTPUT_A_MAX=39 constant, now unified"*).

`packages/runtime/src/puntState.ts`:

```ts
export const SLIP_LABELS = ["39 Billion - Universe", "9z 40 ACCA"] as const;
```

Two slips. Retries are gated by `shouldReprompt(root, slipIndex, date) → slip ? !slip.fulfilled : false`.

### 2.13 Roadmap artefacts

| File | Exists? |
|---|---|
| `handoff.md` | YES |
| `docs/IMPLEMENTATION_CHECKLIST.md` | YES (**not** repo root — the original plan had the path wrong) |
| `AGENTS.md` | NO |
| `CLAUDE.md` | YES, 183 lines, routes skills via `.claude/rules/gstack-integration.md` |
| `docs/prompts/unified-markets-analysis-prompt-v6.md` | YES (the existing handoff doc had listed it as missing; it now exists) |

`.claude/skills/` contains **12** directories, not 5:
`build-until-green`, `coverage-until-threshold`, `de-sloppify-pass`, `independent-verifier-pass`, `oracle-bet-candidates`, `oracle-engine`, `orchestrator`, `review`, `ship-pr-until-green`, `sportybet-stats-probe`, `test-until-green`, `webperf`.

`.claude/worktrees/` contains **8 stale worktrees** (Jul–Aug 2026), each a full clone of `tools/`, `packages/` and `apps/`:
`agent-a38f98f92b1472215`, `agent-a52763a7c4a9ea450`, `agent-a8b70031558b744ff`, `agent-ace579387f077ac96`, `agent-ad490cd892c34d3a9`, `agent-ad7ec0d5ce7893de0`, `agent-ae1149270bee6079c`, `fix-effective-config-v3patterns`.

**F-11 — These 8 clones are why every repo-wide file search during the probe timed out and why "duplicates" appear everywhere.** Any agent that greps the repo without excluding `.claude/worktrees` will "find" nine copies of every tool. Prune them first (Phase 0).

### 2.14 Cron schedule (`apps/worker/src/index.ts`)

| Time (WAT) | Job |
|---|---|
| 07:00 | `stats-gapfill` — `runStatsGapFill` (stats gap-fill + xG refresh) |
| 09:15 | gate — logs `isStatsGapFillFreshForToday()` |
| 09:30 | acquire |
| 09:35 | main batch (`runUnifiedBatchOnce("cron", () => sendDailyFixtureReport())`) |
| 09:40 | goals-only batch |
| 09:42 | catalog diff |
| 10:00 | resolve yesterday |
| 10:00 / 12:00 / 13:00 | punt prompts (`sendDailyPuntPrompt(false)`, then `(true)` twice) |
| hourly | `checkHeartbeatFreshness` |
| every 10 min | `checkBotHeartbeatFreshness` |
| every 5 min | `closing-odds-sweep` |
| Sat 04:00 | weekly Kaggle refresh |
| Sun 03:00 | GBM re-validation |

### 2.15 Residual note (F-14)

`.tmp/worker_heartbeat.json` currently holds many accumulated event keys (observed 35,332 B) and is never pruned. Phase 5.4 bounds it.

---
## §3. Findings register

| ID | Severity | Finding | Fixed by |
|---|---|---|---|
| F-01 | Doc | "59 MB cap" myth in 3 files; real cap is 50 MB, real budget 45 MB | P1.5 |
| F-02 | High | `apps/bot/src/index.ts` has its own Telegram transport, bypassing `@oracle/notify` | P1.4 |
| F-03 | **High** | Documents have **no** dedupe; text dedupe is 10-min, in-memory, restart-fragile | P1.2, P1.3 |
| F-04 | **Critical** | `.tmp/stats_gapfill_heartbeat.json` is read but **never written** → 09:15 gate permanently false | P1.1 |
| F-05 | Doc | Skill claims "no xG anywhere in Sportradar" — only true for gismo | P6.6 |
| F-06 | **High** | FotMob: ids come free from `/api/data/matches`; venue split **does** exist | P6.1–P6.3 |
| F-07 | **High** | xG low-coverage cause is source coverage + browser transport, not name matching | P6.1, P6.4 |
| F-08 | High | "Matcher failure" framing is wrong; reframe before building | P6 |
| F-09 | **High** | STRONGLY bar is a conjunction (`>85` AND `>0.65`); reporting one number is wrong | P8.3 |
| F-10 | Medium | Ticket names and the "39" ceiling in the original plan are stale; ceiling is 50 | P3 |
| F-11 | Medium | 8 stale worktrees make every repo-wide search slow/wrong | P0.1 |
| F-12 | Medium | Repo A (legacy Python) is a **separate git repository** | P4.3, §7 D3 |
| F-13 | Medium | Top-5 by board position (`top39[:5]`) | P8.2 |
| F-14 | Low | Heartbeat file grows unbounded (`worker_heartbeat.json` = 35 KB) | P5.4 |

---
## §4. Implementation phases

Each phase: **Steps** (exact edits) -> **Proof** (commands) -> **Done when** (reviewer-checkable).

---

### PHASE 0 — Ground truth and hygiene

**Steps**

**0.1 Prune the 8 stale worktrees** (fixes F-11). Inspect first, then prune:

```bash
cd "C:\Users\HP PC\Documents\ORACLE\ORACLE Agent"
git worktree list
git worktree prune -v
```

If `git worktree list` shows the `agent-*` entries as locked or not-prunable, delete the directories manually **only after confirming `git worktree list` no longer references them**:

```bash
rm -rf .claude/worktrees/agent-a38f98f92b1472215 .claude/worktrees/agent-a52763a7c4a9ea450 \
       .claude/worktrees/agent-a8b70031558b744ff .claude/worktrees/agent-ace579387f077ac96 \
       .claude/worktrees/agent-ad490cd892c34d3a9 .claude/worktrees/agent-ad7ec0d5ce7893de0 \
       .claude/worktrees/agent-ae1149270bee6079c .claude/worktrees/fix-effective-config-v3patterns
```

> If any of these is a **checked-out worktree with uncommitted work**, stop and report it in the ledger instead of deleting.

**0.2 Create `docs/PIPELINE_MAP.md`** containing, verbatim from §1.1, §2.1, §2.3 and §2.14:

1. the two-repo topology (§1.1);
2. the two-document table (§2.3) with an explicit blank line: **`CANONICAL DOCUMENT (D1): ______`**;
3. the four size numbers (§2.1) with the note that **50 MB is the cap and 45 MB is the budget**;
4. the cron table (§2.14);
5. a "known-broken" list naming F-01 to F-14.

**0.3 Record the design hashes** for both documents (this is Phase 2 Step 1's input):

```bash
sha256sum .tmp/reports/oracle-top39-bets-2026-09-30.html \
          .tmp/reports/oracle-fixtures-markets-2026-09-30.html
```

Append both hashes and their byte counts to `docs/PIPELINE_MAP.md`.

**0.4 Create the evidence directory** `docs/evidence/`.

**Proof**

```bash
git worktree list                        # no agent-* entries
ls .claude/worktrees                     # empty or absent
ls docs/PIPELINE_MAP.md docs/evidence    # both exist
```

**Done when**

- `git worktree list` outputs only the main working tree.
- `.claude/worktrees/` is empty or gone.
- `docs/PIPELINE_MAP.md` exists and contains the strings `CANONICAL DOCUMENT (D1)`, `45 MB`, `50 MB`, and both recorded sha256 hashes.
- `docs/evidence/` exists.
- A repo-wide search for a tool name (e.g. `grep -rl "fetch_fotmob_xg.py" --include=*.ts .`) returns **one** hit per file, not nine.

---
### PHASE 1 — Delivery integrity (fixes F-01, F-02, F-03, F-04)

**1.1 Fix the heartbeat the gate reads** (F-04). This is the single highest-value edit in the plan.

In `apps/worker/src/statsGapFill.ts`, the success block currently ends with:

```ts
  // 4. Stamp the heartbeat the 09:15 gate reads.
  writeHeartbeat("statsGapFill", {
    date: today,
    fixtures: fixtures.length,
    filled,
    partial,
    elapsedMs: Date.now() - startedAt,
  });
```

Replace it with a version that writes **both** files, so `worker_heartbeat.json` keeps its existing consumers and the gate finally receives its file:

```ts
  // 4. Stamp the heartbeat the 09:15 gate reads.
  //    [F-04] Previously this wrote ONLY `worker_heartbeat.json`, while
  //    isStatsGapFillFreshForToday() read STATS_GAPFILL_HEARTBEAT
  //    (`.tmp/stats_gapfill_heartbeat.json`) — a file nothing in the repo ever
  //    wrote, so the 09:15 gate reported "missing or partial" even after a
  //    perfectly successful 07:00 run. Write the gate's own file too.
  const gapFillState = {
    date: today,
    fixtures: fixtures.length,
    filled,
    partial,
    elapsedMs: Date.now() - startedAt,
    at: new Date().toISOString(),
  };
  writeHeartbeat("statsGapFill", gapFillState);
  try {
    mkdirSync(dirname(STATS_GAPFILL_HEARTBEAT), { recursive: true });
    writeFileSync(
      STATS_GAPFILL_HEARTBEAT,
      JSON.stringify({ statsGapFill: gapFillState }, null, 2),
      "utf8"
    );
  } catch (err) {
    process.stderr.write(`[stats-gapfill] gate-heartbeat write failed: ${String(err)}\n`);
    partial = true;
  }
```

Add to the existing `node:fs` / `node:path` imports in that file whatever is missing — the file already imports `existsSync` and `readFileSync` from `node:fs` and `join`, `dirname` from `node:path`; add `mkdirSync` and `writeFileSync` to the `node:fs` import if absent.

> Do **not** change the `partial` semantics or the `{ statsGapFill: … }` wrapper — `isStatsGapFillFreshForToday()` reads `state.statsGapFill.date` and `state.statsGapFill.partial`.

**Proof for 1.1**

```bash
grep -c "writeFileSync(STATS_GAPFILL_HEARTBEAT" apps/worker/src/statsGapFill.ts   # -> 1
test -f .tmp/stats_gapfill_heartbeat.json && echo PRESENT || echo ABSENT          # -> PRESENT after a run
```

---
**1.2 Create a persistent, date-scoped delivery ledger** (F-03). New file `packages/notify/src/deliveryLedger.ts`:

```ts
/** Persistent delivery ledger — [F-03] the missing half of Telegram dedupe.
 *
 *  The existing TelegramNotifier dedupe (telegram.ts) is an in-memory Map with a
 *  10-minute TTL: it dies on process restart and cannot span cron ticks, so a
 *  restarted worker could re-send the same daily report. This ledger is
 *  file-backed and keyed by DELIVERY DATE + content hash, so a duplicate
 *  delivery is refused regardless of which process or which hour attempts it.
 *
 *  Pure-ish and synchronous: one small JSON file, read-modify-write, atomic via
 *  temp-file rename (matches the repo's atomic_io convention).
 */
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";

export type DeliveryKind = "document" | "text";

export interface DeliveryRecord {
  /** WAT calendar date the delivery belongs to (YYYY-MM-DD). */
  date: string;
  kind: DeliveryKind;
  /** sha256 of the exact bytes (document) or UTF-8 text (text). */
  contentHash: string;
  /** File name for documents, or "text" for text deliveries. */
  subject: string;
  byteLength: number;
  telegramMessageId?: number;
  at: string;
}

interface LedgerFile {
  version: 1;
  records: DeliveryRecord[];
}

export const LEDGER_ENV = "ORACLE_DELIVERY_LEDGER_FILE";

export function ledgerPath(root: string): string {
  return process.env[LEDGER_ENV]?.trim() || join(root, ".tmp", "delivery_ledger.json");
}

export function hashContent(content: Buffer | string): string {
  return createHash("sha256").update(content).digest("hex");
}

export function readLedger(path: string): LedgerFile {
  try {
    const parsed = JSON.parse(readFileSync(path, "utf8")) as LedgerFile;
    if (Array.isArray(parsed.records)) return { version: 1, records: parsed.records };
  } catch {
    /* absent or corrupt — start fresh; a corrupt ledger must never block delivery */
  }
  return { version: 1, records: [] };
}

/** Stable dedupe key: date + kind + content hash. Deliberately does NOT include
 *  the file name, so a re-render that produces byte-identical content under a
 *  different filename is still recognised as the same delivery. */
export function ledgerKey(r: Pick<DeliveryRecord, "date" | "kind" | "contentHash">): string {
  return `${r.date}|${r.kind}|${r.contentHash}`;
}
```

(continued in the next file — see 1.2 part 2)

---
**1.2 part 2** — rest of `packages/notify/src/deliveryLedger.ts`:

```ts
export function findDelivery(
  path: string,
  rec: Pick<DeliveryRecord, "date" | "kind" | "contentHash">
): DeliveryRecord | undefined {
  const key = ledgerKey(rec);
  return readLedger(path).records.find((x) => ledgerKey(x) === key);
}

/** True when this exact content was already delivered for this date+kind.
 *  Never throws: an unreadable ledger returns false so delivery proceeds. */
export function alreadyDelivered(
  path: string,
  rec: Pick<DeliveryRecord, "date" | "kind" | "contentHash">
): boolean {
  return findDelivery(path, rec) !== undefined;
}

/** Record a successful delivery. Atomic write via temp + rename. */
export function recordDelivery(path: string, rec: DeliveryRecord): void {
  const ledger = readLedger(path);
  const key = ledgerKey(rec);
  const idx = ledger.records.findIndex((x) => ledgerKey(x) === key);
  if (idx >= 0) ledger.records[idx] = rec;
  else ledger.records.push(rec);
  mkdirSync(dirname(path), { recursive: true });
  const tmp = `${path}.tmp`;
  writeFileSync(tmp, JSON.stringify(ledger, null, 2), "utf8");
  renameSync(tmp, path);
}

/** Date-scoped cleanup so the ledger cannot grow without bound. */
export function pruneLedger(path: string, keepDates: string[]): void {
  const ledger = readLedger(path);
  const keep = new Set(keepDates);
  const next = ledger.records.filter((r) => keep.has(r.date));
  if (next.length === ledger.records.length) return;
  mkdirSync(dirname(path), { recursive: true });
  const tmp = `${path}.tmp`;
  writeFileSync(tmp, JSON.stringify({ version: 1, records: next }, null, 2), "utf8");
  renameSync(tmp, path);
}
```

Export it from `packages/notify/src/index.ts` alongside the existing exports:

```ts
export {
  alreadyDelivered,
  findDelivery,
  hashContent,
  ledgerKey,
  ledgerPath,
  pruneLedger,
  readLedger,
  recordDelivery,
  LEDGER_ENV,
} from "./deliveryLedger.js";
export type { DeliveryKind, DeliveryRecord } from "./deliveryLedger.js";
```

> Note: `existsSync` is imported in the snippet above for parity with `telegramDocument.ts`'s style; if the linter flags it as unused, drop it from the import list.

---
**1.3 Wire the ledger into the document path** (F-03). In `packages/notify/src/telegramDocument.ts`, at the top of the exported `sendTelegramDocument` function, add a guard **before** any network work, and record **only after** a confirmed success. Keep the function's existing signature and return type so no caller churns.

```ts
// [F-03] Persistent, date-scoped dedupe. The in-memory TelegramNotifier dedupe
// does not cover documents at all, and would not survive a restart anyway.
const bytes = readFileSync(filePath);
const contentHash = hashContent(bytes);
const record: DeliveryRecord = {
  date: deliveryDate,                    // pass in from the caller; see below
  kind: "document",
  contentHash,
  subject: basename(filePath),
  byteLength: bytes.byteLength,
  at: new Date().toISOString(),
};
const ledger = ledgerPath(ROOT);
if (alreadyDelivered(ledger, record)) {
  process.stdout.write(
    `[notify] document ${record.subject} already delivered for ${record.date} ` +
    `(sha256 ${contentHash.slice(0, 12)}) — skipped\n`
  );
  return "duplicate" as SendOutcome;      // reuse the module's existing outcome type
}
```

and on the success branch, before returning:

```ts
record.telegramMessageId = messageId;
recordDelivery(ledger, record);
```

> **Implementation notes.**
> 1. `telegramDocument.ts` currently does not know the delivery *date*. Add an **optional** field to its existing options interface — `deliveryDate?: string` — defaulting to the current WAT date string, and have `dailyAcquisition.ts` pass the real card date. Backward-compatible: do not change positional arguments.
> 2. **Check the existing outcome type first.** Read `packages/notify/src/telegramRetryPolicy.ts` for `SendOutcome` and reuse its existing non-send member; if there is none, add `"duplicate"` to that union and update the `dailyAcquisition.ts` call sites that test truthiness so a duplicate is treated as *not an error*.

**1.4 Route the bot's transport through `@oracle/notify`** (F-02). In `apps/bot/src/index.ts`, replace the private transport body of the existing `sendTo` and `sendDocumentTo` with calls to the shared package, **leaving every call site untouched**:

```ts
// [F-02] Was a private fetch to api.telegram.org, bypassing @oracle/notify —
// so bot-originated report deliveries were invisible to the shared retry
// policy, the 429 Retry-After handling, and (now) the delivery ledger.
import { sendTelegramText, sendTelegramDocument } from "@oracle/notify";

async function sendTo(chatId: string, text: string): Promise<void> {
  const token = TOKEN();
  if (!token) return;
  await sendTelegramText(token, chatId, text);
}
```

For `sendDocumentTo`, delegate to `sendTelegramDocument` and keep the function's existing early-return when the file is missing.

> **Do not** route chat *replies* through the ledger. Replies are interactive and must always send. Only the daily-report delivery path (1.3) consults the ledger. If `apps/bot`'s report-forwarding command sends `oracle-*.html`, set `deliveryDate` for it; if it forwards arbitrary files, pass `deliveryDate` and let the ledger dedupe — that is still correct because the hash differs per file.

**1.5 Delete the three "59 MB cap" comments** (F-01). Replace the comment text (**do not** touch code) at:

- `packages/runtime/scripts/render_top39_html.py`, anchor `the single HTML must stay within the 59MB Telegram cap` -> `the single HTML is split at 45MB (TELEGRAM_HTML_BUDGET_BYTES) to stay under the 50MB Telegram sendDocument cap`
- `packages/runtime/src/fixtureWorkbook.ts`, anchor `confirmed live 2026-08-22: 59MB, delivery rejected` -> `50MB sendDocument cap; 59MB was the REJECTED FILE SIZE on 2026-08-22, not the limit`
- `apps/worker/src/dailyAcquisition.ts`, anchor `(confirmed live: 59MB rejected)` -> `(50MB sendDocument cap; 59MB was the rejected file, not the limit)`

**1.6 Punt retries (D2)** — **no change by default.** Record D2 in the ledger as "owner decision pending; behaviour unchanged."

---
**PROOF for Phase 1**

```bash
# F-04
test -f .tmp/stats_gapfill_heartbeat.json && echo PRESENT || echo ABSENT
# F-03 — the new suites
pnpm vitest run packages/notify/test/deliveryLedger.test.ts
pnpm vitest run packages/notify/test/telegramDocumentDedupe.test.ts
pnpm vitest run packages/notify/test/telegramDedupe.test.ts
# F-01
grep -rn "59MB" packages apps tools docs 2>/dev/null | grep -v worktrees   # -> 0 hits
# F-02
grep -n "api.telegram.org/bot\${token}" apps/bot/src/index.ts              # -> 0 hits in sendTo/sendDocumentTo
pnpm turbo run lint typecheck test build
python -m pytest tools/ -q
```

**New tests to write (these are the Done-when evidence — do not skip):**

1. `packages/notify/test/deliveryLedger.test.ts` — at least 6 cases:
   - `recordDelivery` then `alreadyDelivered` -> `true`
   - different `date` -> `false`
   - different `kind` -> `false`
   - different content (one byte) -> `false`
   - `recordDelivery` twice is idempotent (ledger has 1 record)
   - `pruneLedger` keeps only the named dates
   - corrupt ledger file -> `readLedger` returns empty and does not throw
2. `packages/notify/test/telegramDocumentDedupe.test.ts` — mock `fetch`; call `sendTelegramDocument` twice with the same file -> `fetch` called **once**; call with a different file -> twice. Point `ORACLE_DELIVERY_LEDGER_FILE` at an `mkdtemp` path. This mirrors the repo's own precedent for exactly this reason — see `workerUtils.ts`'s comment anchor `test/production heartbeat-path leak fix`, which introduced `ORACLE_HEARTBEAT_FILE` so a test run never stamps the live `.tmp/worker_heartbeat.json`.
3. A `statsGapFill` test asserting **the file the gate reads is the file the job writes**: after `runStatsGapFill()` (with the Python runners stubbed), `.tmp/stats_gapfill_heartbeat.json` exists and `isStatsGapFillFreshForToday()` returns `true` for today and `false` for yesterday. Locate the existing worker test conventions first:
   ```bash
   grep -rl "isStatsGapFillFreshForToday" apps packages --include=*.ts
   ```

**Done when**

- `test -f .tmp/stats_gapfill_heartbeat.json` -> `PRESENT` after a gap-fill run.
- `isStatsGapFillFreshForToday()` returns `true` on a successful same-day run, and a unit test proves it. (This was impossible before — it returned `false` unconditionally.)
- `packages/notify/test/deliveryLedger.test.ts` and `packages/notify/test/telegramDocumentDedupe.test.ts` exist and pass.
- `grep -rn "59MB" packages apps tools docs` returns **zero** hits.
- `apps/bot/src/index.ts` no longer contains a private `api.telegram.org` POST inside `sendTo`/`sendDocumentTo`; both delegate to `@oracle/notify`.
- `pnpm turbo run lint typecheck test build` is green, and `python -m pytest tools/ -q` is green.
- `docs/evidence/P1.md` contains the raw output of every PROOF command above.

---
### PHASE 2 — One canonical design — **BLOCKED on D1**

**Steps**

1. Read `CANONICAL DOCUMENT (D1)` from `docs/PIPELINE_MAP.md`.
2. If blank -> **stop**, write `P2: BLOCKED — D1 unanswered` in the ledger, and continue to Phase 3. **Do not guess.**
3. If answered, add a **design pin** to `packages/notify/src/deliveryLedger.ts`:

```ts
/** [D1] Only the pinned design may be delivered. Set from
 *  docs/PIPELINE_MAP.md's recorded sha256; a re-render with the same date must
 *  reproduce it, and any other design is refused here rather than shipped. */
export const PINNED_DESIGN_SHA256: string | undefined =
  process.env.ORACLE_PINNED_DESIGN_SHA256?.trim() || undefined;
```

4. In the Phase 1.3 guard, after the duplicate check, add: if `PINNED_DESIGN_SHA256` is set and `contentHash !== PINNED_DESIGN_SHA256` **and** the file's basename matches the canonical document's basename pattern -> refuse with a loud log and return the duplicate/refused outcome.
   > **Why the basename check matters:** both documents are ~3.8 MB, so a size check cannot tell them apart, and a strict global hash pin would refuse every future day (the content changes daily). Pin the **design** (the builder identity), not the day's bytes — implement this as "the canonical document's basename pattern is allow-listed; the other pattern is refused", and record the day's *observed* sha256 in the ledger for audit.
5. Delete the caption builder **only if** `grep -rn "formatTopBankers\|summarizeTopPicks" apps packages` shows it is still on a live path; otherwise record it as already-suppressed by the SINGLE-DELIVERY LAW (`allowPicksText()`).

**Proof**

```bash
grep -n "PINNED_DESIGN_SHA256\|deliveryDate" packages/notify/src/*.ts
pnpm vitest run packages/notify
```

**Done when**

- With `ORACLE_PINNED_DESIGN_SHA256` unset, behaviour is unchanged and all tests pass.
- With the canonical basename configured, a non-canonical document is **refused** and the refusal is logged with the basename; a test proves both branches.
- The ledger records `{date, kind, contentHash, subject, telegramMessageId}` for every accepted delivery.
- **Or:** `P2: BLOCKED — D1 unanswered` is recorded and nothing was changed.

---

### PHASE 3 — Three booking codes (fixes F-10)

**3.1** In `packages/runtime/src/slipPolicy.ts`, add three explicit builders beside the existing `buildExtraTickets` (which step 3.2 deletes). Keep `slip.singles` and `slip.builders` — they remain the policy ticket.

```ts
/** [P3] The three delivered booking codes. Replaces the open-ended ticket list
 *  (which had grown to include a "full board" and a "mega-combo" informational
 *  ticket) with exactly three named, deterministic builders.
 *  Board ceiling is 50 (top39Pipeline's boardCounts.ceiling), NOT 39 — the
 *  "39" was a stale OUTPUT_A_MAX constant. */
export type BookingCodeKind = "full-board" | "goals-only" | "dc12-only";

export interface BookingCode {
  kind: BookingCodeKind;
  label: string;
  legs: SlipLeg[];
  combinedOdds: number;
}

/** Market-type predicates. NOTE: verify these against the real marketType
 *  values produced by the engine before relying on them:
 *    python -c "import json;d=json.load(open('.tmp/top39_final_<date>.json'));print(sorted({r.get('marketType') for r in d.get('selectedTop39',[])}))"
 *  and extend the sets to match. An unmapped leg must be a HARD ERROR (3.3),
 *  so a missing value here must fail loudly, never silently drop. */
const GOALS_MARKET_TYPES = new Set([
  "over15", "over25", "over35", "under15", "under25", "under35",
  "team_home_over15", "team_away_over15",
  "btts", "btts_yes", "btts_no",
]);
const DC12_MARKET_TYPES = new Set([
  "dc", "double_chance", "dc_1x", "dc_12", "dc_x2",
  "dc12", "dc1x", "dcx2", "dnb",
]);
```

---
**3.1 (continued)** the builder itself:

```ts
export function buildBookingCodes(
  boardRows: readonly SlipRow[],
  slip: SlipPolicy,
  maxLegs = 50
): BookingCode[] {
  const bookableRows = bookable(boardRows);
  if (bookableRows.length === 0) return [];

  // 3.3 — unmapped legs are a HARD ERROR, never a silent skip.
  const unmapped = bookableRows.filter(
    (r) =>
      !GOALS_MARKET_TYPES.has(String(r.marketType ?? "")) &&
      !DC12_MARKET_TYPES.has(String(r.marketType ?? ""))
  );
  if (unmapped.length > 0) {
    throw new Error(
      `[slipPolicy] ${unmapped.length} bookable leg(s) match no booking-code bucket — ` +
        `marketType(s): ${[...new Set(unmapped.map((r) => String(r.marketType)))].join(", ")}. ` +
        `Add them to GOALS_MARKET_TYPES or DC12_MARKET_TYPES; never skip silently.`
    );
  }

  const toCode = (
    kind: BookingCodeKind,
    label: string,
    rows: readonly SlipRow[]
  ): BookingCode | null => {
    const legs = rows.slice(0, maxLegs).map(toLeg);
    if (legs.length === 0) return null;
    return {
      kind,
      label,
      legs,
      combinedOdds: legs.reduce((p, l) => p * (l.odds > 1 ? l.odds : 1), 1),
    };
  };

  const out: BookingCode[] = [];
  const full = toCode(
    "full-board",
    `Full board (${Math.min(bookableRows.length, maxLegs)} legs)`,
    bookableRows
  );
  if (full) out.push(full);
  const goals = toCode(
    "goals-only",
    "Goals only",
    bookableRows.filter((r) => GOALS_MARKET_TYPES.has(String(r.marketType ?? "")))
  );
  if (goals) out.push(goals);
  const dc = toCode(
    "dc12-only",
    "DC / 1-2 only",
    bookableRows.filter((r) => DC12_MARKET_TYPES.has(String(r.marketType ?? "")))
  );
  if (dc) out.push(dc);
  return out;
}
```

> The `unmapped` guard does not reference `slip`; keep the `slip` parameter only if you also need the policy ticket inside this function. If unused, drop it and update the call site — do not leave an unused parameter that trips `noUnusedParameters`.

**3.2** Delete the two informational tickets. Remove `buildExtraTickets` **and** its use in `packages/runtime/src/top39Pipeline.ts` (anchor `Owner-requested extra display tickets (full board + mega-combo). Computed`). Locate everything first:

```bash
grep -rn "buildExtraTickets" --include=*.ts packages apps
```

Then at that call site, replace `extraTickets` with `bookingCodes = buildBookingCodes(slipInputRows, shadowSlip)` and publish `bookingCodes` on the artifact under that key so the renderer can read it. Delete the corresponding tests.

**3.3** (implemented inside the snippet above — the `unmapped` throw.)

**3.4** Send exactly three codes in the one text message. Find the composer with:

```bash
grep -rn "bookingCode" packages/notify/src/types.ts apps/worker/src/dailyBatch.ts
```

`packages/notify/src/types.ts` already emits `🎟 SportyBet Booking Code: *${s.bookingCode}*` and a `shareCode` link. Extend `BatchSummary` with `bookingCodes?: { label: string; code: string; combinedOdds: number }[]` and render one line per code; **keep** `bookingCode` for backward compatibility.

**PROOF**

```bash
grep -rn "buildExtraTickets" --include=*.ts packages apps     # -> 0 hits
grep -rn "Mega-combo" --include=*.ts packages apps           # -> 0 hits
pnpm vitest run packages/runtime
```

**New tests:** `buildBookingCodes` returns at most 3 codes; `full-board` has at most 50 legs and equals `bookable(boardRows).length` when under the cap; a `marketType` outside both sets **throws** (assert the message contains `never skip silently`); `goals-only` and `dc12-only` contain only their own market types; an empty board returns `[]`.

**Done when**

- `grep -rn "buildExtraTickets"` -> 0 hits; `grep -rn "Mega-combo"` -> 0 hits in `packages/` and `apps/`.
- The artifact publishes a `bookingCodes` array of **exactly 3** entries on a real slate (or fewer only when a bucket is legitimately empty, which must be logged).
- An unmapped `marketType` throws; a test asserts it.
- The daily text message contains at most three `SportyBet Booking Code` lines.
- All suites green.

---
### PHASE 4 — One engine (fixes F-12)

**Steps**

1. Add `docs/ENGINE_ROLES.md` naming the two roles and their exact entry points:
   - **PRICER** = `packages/engine/src/marketsV3/oracleBetMarketEngine.ts` (exported via `packages/engine/src/index.ts`), driven by `packages/runtime/src/oracleBetMarketSlate.ts` -> `runOracleBetMarketSlate`.
   - **GATE** = `tools/oracle_audit/` (`audit_run.py`, `slots.py`, `divergence.py`), already wired as the audit cron (`cron.schedule("42 9 * * *", …)` region of `apps/worker/src/index.ts`).
2. Wire the audit as a **required veto**. Inspect the existing hooks first:

```bash
grep -rn "auditSlot\|divergence" apps/worker/src/*.ts packages/runtime/src/*.ts | head -40
```

Follow the **existing optional/chained pattern** rather than inventing a new one; make the board's "ship" condition require gate agreement, and **fail closed with a stated reason** (never silently ship).

3. Retire **repo-internal** legacy only. **Exclude `.claude/worktrees` from every search** or you will "find" nine copies:

```bash
grep -rn "oracle_goals_" --include=*.ts --include=*.py --include=*.mjs \
     packages apps workflows tools docs | grep -v ".claude/worktrees"
```

Move any hit that is a live path into `archive/`. **Repo A's `scripts/oracle_goals_*.py` are OUT OF SCOPE** — separate repository (F-12, §7 D3).

4. Add `docs/PROMOTION_CHECKLIST.md` — a numbered list:
   1. edit `ORACLE/scripts` canonical Python (Repo A);
   2. run its self-test;
   3. copy to `tools/oracle_audit`;
   4. run `python -m pytest tools/oracle_audit -q`;
   5. diff the two copies and record that only the expected files differ.
   Note explicitly that "canonical Python" referred to **Repo A**, which this repo cannot enforce.

**Proof**

```bash
ls docs/ENGINE_ROLES.md docs/PROMOTION_CHECKLIST.md
grep -rn "oracle_goals_" packages apps --include=*.ts   # live-path hits only, each documented
pnpm turbo run test
python -m pytest tools/oracle_audit -q
```

**Done when**

- `docs/ENGINE_ROLES.md` names both roles with the exact entry-point paths above.
- The audit is a veto: an injected audit mismatch makes the board **not** ship, with a stated reason. A test proves it.
- `docs/PROMOTION_CHECKLIST.md` exists with the 5 steps.
- `python -m pytest tools/oracle_audit -q` green.

---

### PHASE 5 — Deterministic gap-fill (F-04 fixed in P1; F-14 here)

**Steps**

1. Write `tools/gapfill_daily.py` — one deterministic script covering xG, injuries, squad availability, referee, weather, corners. **Reuse, do not reinvent:** call the existing `tools/fetch_xg.py`, `tools/fetch_xg_fallback.py`, the injuries fetcher (`grep -l "injuries" tools/*.py`), `tools/fetch_squad_availability.py`, `tools/fetch_weather.py`, and `tools/fetch_corners.py` (which may not exist — `statsGapFill.ts` already treats its absence as "no gap"). Accept `--date YYYY-MM-DD --out .tmp/stats/{fixture_id}.json` and emit one JSON per fixture plus a summary. **Exit 0 with a named-missing report; exit non-zero only on a hard crash.**
2. Wire it to the 07:00 cron in `apps/worker/src/index.ts` at anchor `cron.schedule("0 7 * * *", () => logJob("stats-gapfill@07:00-WAT", runStatsGapFill)`. Replace the Cline step by having `runStatsGapFill` (`statsGapFill.ts`) shell out to `tools/gapfill_daily.py` through the existing `runPythonScript` helper, keeping the existing per-field degradation and `partial` flag.
3. Heartbeat: **already fixed in P1.1** — do not touch it again.
4. Bound the heartbeat file (F-14). In `workerUtils.ts`, in `writeHeartbeat`, cap retained keys: after `current[event] = {…}`, delete the oldest entries when `Object.keys(current).length > 60`, keeping the 60 most recent by `.at`. Add a test.
5. Kaggle: reconcile `workflows/kaggle_datasets.md` against what is on disk (`ls .tmp/kaggle`). Mark each documented dataset **present**, **missing** or **dead**; delete the dead ones from that document and from `tools/source_registry.json`.

**Proof**

```bash
python tools/gapfill_daily.py --date 2026-09-30 --out .tmp/stats --dry-run
python -m pytest tools/ -q
node -e "const h=require('./.tmp/worker_heartbeat.json');console.log(Object.keys(h).length)"   # <= 60
```

**Done when**

- `tools/gapfill_daily.py` exists, is deterministic (prove it: run twice and diff the output — must be byte-identical), and names every missing source in its summary.
- The 07:00 cron invokes it.
- `.tmp/worker_heartbeat.json` retains at most 60 keys.
- Every Kaggle entry in `workflows/kaggle_datasets.md` is labelled present/missing/dead; no "dead" source remains in `tools/source_registry.json`.
- `python -m pytest tools/ -q` green.

---
### PHASE 6 — xG and scrape coverage (fixes F-05, F-06, F-07, F-08)

> **Offline constraint.** You cannot call FotMob. All code below is written from `[RECORDED-FACT]` payload shapes. You **must** test against recorded fixture files, and the live switch-over is §7 **D1-ONLINE**. Do not stub the network in production code — write the code as if the network works, and inject a `fetchImpl` in tests.

**6.1 Replace the Playwright/search resolver with the plain-HTTP date endpoint.**

In `tools/fetch_fotmob.py` (which `fetch_fotmob_xg.py` imports as `fetch_fotmob_batch`), add a new, primary resolver:

```python
FOTMOB_MATCHES_URL = "https://www.fotmob.com/api/data/matches?date={yyyymmdd}"
FOTMOB_TEAMS_URL   = "https://www.fotmob.com/api/data/teams?id={team_id}"
FOTMOB_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
```

`[RECORDED-FACT]` shape of `matches`:

```json
{"leagues":[{"id":914609,"name":"Friendlies","ccode":"INT",
  "matches":[{"id":5991874,"leagueId":914609,"time":"...","timeTS":1790880300000,
              "statusId":12,"status":{...},"tournamentStage":"..",
              "home":{"id":6713,"name":"USA"},
              "away":{"id":9762,"name":"Chile"}}]}]}
```

Build `{normalise(home.name): home.id, normalise(away.name): away.id}` **and** a `(home_slug, away_slug) -> match_id` map from that one response. **Team ids then require no search at all** — this is the fix for F-06/F-07's transport component.

**6.2 Fetch season xG per team id, and capture the venue split** (F-06).

`[RECORDED-FACT]` `GET /api/data/teams?id={id}` (200, ~733 KB) contains, per team row:

```json
{"teamId":8456,"teamName":"Manchester City","xg":10.4988,"xgConceded":7.2473,
 "xPoints":9.2482,"xgDiff":2.5011,"scoresStr":"13-5","goalConDiff":8,"pts":15,"position":2}
```

and at league level `"tableFilterTypes":["all","home","away","xg"]`, i.e. per-venue splits are present.

- Parse **`xg`** -> `xgf` and **`xgConceded`** -> `xga`, **normalising to per-match** (divide by the same table's played/matches count if present; if it is not present, record `n` from the team's fixture count and store totals with `n` — do **not** silently emit totals as averages). The existing table stores `{"xgf","xga","n","div","src","home":{"xgf","xga","n"},"away":{...}}` — match that contract exactly.
- Populate `home`/`away` from the venue-filtered tables when available.
- **Then delete this comment** from `fetch_fotmob_xg.py`:
  > `No venue split (FotMob team-overview payloads are season-aggregate; unlike Understat's per-match rows, there is no home/away breakdown to preserve here).`

  and replace it with a note that venue splits come from `tableFilterTypes`'s `home`/`away` tables.

**6.3 Split the two xG roles.** Document in `tools/fetch_fotmob_xg.py`'s docstring: `matchDetails` xG is **post-match only** (verified: pre-match stat blocks are empty) -> it feeds the rolling prior/training, never today's card; `teams?id=` season aggregate -> today's card.

---
**6.4 Build the shot-based xG proxy for the long tail** — this is what actually raises coverage.

1. `tools/fit_xg_proxy.py`: read every `.tmp/xg/{DIV}_{SEASON}.csv` (header `date,home,away,xg_home,xg_away,goals_home,goals_away`, about 19,837 rows). Emit `tools/out/xg_proxy_coeffs.json` with the fitted coefficients of
   `xG ~ a + b*(shots_on_target) + c*(shots) + d*(corners)` (per side).
   > **Data caveat — state it in the output file.** Those CSVs carry **xG and goals only**, not shots/corners. So you must join them to a shots source. Use, in priority order: (a) `gismo:stats_season_uniqueteamstats` season averages — `[RECORDED-FACT]` its per-stat shape is `{name, average, total, matches}` and it includes `shots_on_goal`, `shots_off_goal`, `corner_kicks`, `shots_blocked`, `ball_possession`, `goals_scored`, `goals_conceded`, keyed by team **`_id`**; (b) if that join is not possible offline, fit on `goals` as the target instead and label the output `goals_proxy`, **not** `xg_proxy`. **Never label a proxy as real xG.** The registry entry `"xg.home.xgf": {"primary":"understat","fallbacks":["fbref","gismo:proxy"],…}` in `tools/source_registry.json` is where the proxy must be registered, with the distinction preserved.
2. Record in `tools/out/xg_proxy_coeffs.json`: source CSV count, row count, the fit's R-squared, and the exact seasons/divisions used.
3. Wire the proxy as the last tier in `build_xg_table.py`'s traversal order (Understat > FotMob > Sofascore > FBref > **proxy**), tagged `"src": "gismo-proxy"` so `xg_funnel.py` reports it distinctly.

**6.5 Use the existing coverage reporter — do not invent one.** `tools/xg_funnel.py` already exposes `format_coverage_note(coverage)` and `coverage_warnings(coverage)`, and `apps/worker/src/xgCoverageNote.ts` already renders `xG coverage: {covered}/{total} fixtures ({src} {n}, …)`. Extend the warning path to name **specific uncovered leagues** (from `teams_today.txt`'s league column) rather than only counts.

**6.6 Correct the skill.** In `.claude/skills/sportybet-stats-probe/SKILL.md`, under the `2026-06-23` findings block, replace the sentence *"No real `xG`/expected-goals field exists anywhere in SportyBet/Sportradar's gismo API."* with:

> *"No `xG` field exists in SportyBet/Sportradar's **gismo** API — re-verified live 2026-09-30: `match_xg`, `stats_match_xg`, `stats_match_expectedgoals`, `match_expectedgoals`, `stats_match_extended`, `match_shotmap`, `stats_match_shotmap` all return `event:"exception"`, and `match_get` returns 44 keys with no xG. This does NOT extend to Sportradar generally: Sportradar's paid **Soccer Extended v4** exposes real xG via `GET api.sportradar.com/soccer-extended/trial/v4/en/seasons/{season}/competitors/{competitor}/extended_statistics.json` -> `goals_expected`, `goals_expected_created`, `involvements_in_shots_on_target_goals_expected` (API key required; not available on the no-auth gismo host). Do not re-probe gismo for xG; use the proxy (`tools/out/xg_proxy_coeffs.json`) for the long tail."*

**PROOF**

```bash
python -m pytest tools/test_fotmob_xg_refresh.py tools/test_xg_funnel.py tools/test_xg_fallback_merge.py -q
python tools/fit_xg_proxy.py --csv-dir .tmp/xg --out tools/out/xg_proxy_coeffs.json
cat tools/out/xg_proxy_coeffs.json
grep -rn "api/data/matches\|api/data/teams" tools/fetch_fotmob.py tools/fetch_fotmob_xg.py
grep -in "no venue split" tools/fetch_fotmob_xg.py        # -> 0 hits
grep -n "gismo\*\* API" .claude/skills/sportybet-stats-probe/SKILL.md
```

**Done when**

- `tools/fit_xg_proxy.py` runs offline and emits `tools/out/xg_proxy_coeffs.json` containing: row count (~19,837, within 5%), the R-squared, the divisions/seasons used, and the proxy label (`xg_proxy` or `goals_proxy` — never plain `xG`).
- `build_xg_table.py` includes the proxy as the final tier and tags its output with a distinct `src`.
- `tools/fetch_fotmob_xg.py` contains the `/api/data/` URLs, resolves ids from `matches?date=`, and no longer contains the false "No venue split" sentence.
- A test exists that feeds a **recorded** `matches` payload and a **recorded** `teams?id=` payload (store them under `tools/testdata/`) and asserts the parsed table shape `{xgf,xga,n,div,src,home{xgf,xga,n},away{…}}`.
- The coverage note names uncovered leagues, not just a count.
- `python -m pytest tools/ -q` green.
- `docs/evidence/P6.md` records what is proven offline vs deferred to §7 D1-ONLINE.

---
### PHASE 7 — Flags row + STE sentence

**Steps**

1. **Horizontal flags + one dropdown.** In `packages/runtime/scripts/render_top39_html.py`, the pick-detail evidence currently renders as vertical lists. Change the container at the `.fr-flags` / `.fr-flag` anchors to a single flex row (`display:flex;flex-wrap:wrap;gap:4px;align-items:center`) under the fixture name and market, and move the flag chips inside the pick's existing `<details>` block so **one button** reveals both flags and evidence.
2. **STE sentence.** Add a pure helper near the rationale contract (anchor `tally-supremacy — rationale contract`):

```python
def _ste_sentence(c):
    """STE rationale: one sentence, one number. Merges into the existing
    tally-supremacy contract rather than sitting beside it — the count IS the
    tally, the reason list IS corroborationReasons."""
    _tc = c.get('tallyContext') or {}
    n = _tc.get('ranked')
    if not isinstance(n, (int, float)):
        n = c.get('corroborationCount')
    if not isinstance(n, (int, float)):
        return ''
    return (f"Select {c.get('market','')} because {int(n)} data points agree, "
            f"most support of all markets on this fixture.")
```

   Render it inside the same `<details>` as the flags.
   > `[RECORDED-FACT]` the fields available on a board row are: `home, away, market, marketType, odds, bookOdds, modelProb, ev, edge, flagCount, flags, dqs, classification, corroborationCount, corroborationReasons, dataSupport, methodologyApplied, tallyContext, stillToPlay, tailGuard`. **Use only those** — do not invent fields.
3. Show the datapoint count and the `corroborationReasons` list under the same dropdown.
4. Keep the old tally text under an audit expander — wrap the existing `fr-answer` div in `<details><summary>Audit</summary>…</details>`. **Do not delete it.**

**Proof**

```bash
python -m pytest tools/test_render_top39_html.py -q
grep -n "_ste_sentence" packages/runtime/scripts/render_top39_html.py
grep -n "display:flex" packages/runtime/scripts/render_top39_html.py
```

**Done when**

- `tools/test_render_top39_html.py` passes, and **you add a test** asserting one `Select <market> because <n> data points agree` sentence is emitted per pick.
- A fixture-driven snapshot written to `docs/evidence/P7.html` shows one horizontal flag row behind one dropdown per pick.
- The old tally text still exists inside an `<details>` audit expander (`grep -c "fr-answer"` unchanged or moved into details — not removed).

---

### PHASE 8 — Best definition, Top 5, live counters (fixes F-09, F-13)

**Steps**

1. **Define "best" explicitly** and put the definition in one place. Grades map to the engine's existing `Classification` union:

| Grade | `classification` |
|---|---|
| A | `STRONGLY Recommended` |
| B | `Recommended` |
| C | `Viable / Conservative` |
| D | `Consider` |
| E | `Avoid / Insufficient Evidence` |

   Ordering (descending): grade A->C first, then **weighted support** (`corroborationCount`), then **shrunk EV** (`ev`).
   > **"Shrunk EV" must be defined, not assumed.** Check whether the engine already exposes a shrunk value: `grep -rn "shrunk\|shrink\|skewShrink" packages/engine/src packages/runtime/src`. If `packages/engine/src/marketsV3/skewShrink.ts` exposes a shrunk value on the row, use it; if not, use `ev` and **record in a comment that no shrinkage was applied**, so the ordering is honest.

2. **Replace the positional slice** (F-13). At the anchor `    t5 = top39[:5]`, replace with:

```python
    _GRADE_ORDER = {
        'STRONGLY Recommended': 0, 'Recommended': 1, 'Viable / Conservative': 2,
        'Consider': 3, 'Avoid / Insufficient Evidence': 4,
    }
    t5 = sorted(
        top39,
        key=lambda c: (
            _GRADE_ORDER.get(str(c.get('classification', '')), 9),
            -(c.get('corroborationCount') or 0),
            -(c.get('ev') or 0),
        ),
    )[:5]
```

   Keep the rest of the highlight loop unchanged so display formatting is untouched.

---
**Phase 8 (continued)**

3. **Recalibrate the bar and its display** (F-09). The bar is a conjunction, so display **both** numbers.
   - Locate the ledger inputs: `results_ledger.csv`, `.tmp/learning_*.json`, `scripts/oracle_settlement_*.json`, and the 21W/15L figure the original plan cites:
     ```bash
     grep -rn "21W\|15L\|21W/15L" docs *.md packages scripts tools 2>/dev/null
     ```
   - Write `tools/calibrate_strong_bar.py`: read settled rows, bucket by `(overallScore, modelProb)`, and choose the pair that maximises settled **precision** subject to a minimum sample (`n >= 10`); emit `docs/strong_bar_calibration.json` with:
     `{overall_gt, prob_gt, n, wins, losses, precision, derivedAt, method, ledgerRows, confidence}`.
   - **Be explicit about thinness.** About 36 settled rows cannot support a robust threshold. The script **must** emit `"confidence": "low"` when `ledgerRows < 100`, and the report must display that word. Do not present a 36-row threshold as calibrated.
   - Read the bar from that JSON in the engine (env override `ORACLE_STRONG_BAR_JSON`, default path `docs/strong_bar_calibration.json`), replacing the hard-coded `overall > 85` and `prob > 0.65`, with the current values as the **fallback** when the file is absent (so behaviour can never regress silently).
   - In the renderer, beside `n_strong`, print the bar: e.g. `(bar: score > 85 AND prob > 65%; basis: 36 settled rows, low confidence)`.

4. **Near-misses under each counter.** In the same block:

```python
    near = [c for c in top39
            if c.get('classification') in ('Recommended', 'Viable / Conservative')]
    near_sorted = sorted(near, key=lambda c: -(c.get('overallScore') or 0))
    n_near = sum(1 for c in near_sorted if (c.get('overallScore') or 0) >= (BAR_OVERALL - 2))
```

   Render `· 3 picks within 2 points` under the STRONGLY counter.
   > **Field check:** `overallScore` is returned by `rankMarket` in the engine — confirm it is stamped onto the board row before relying on it:
   > ```bash
   > grep -n "overallScore" packages/engine/src/marketsV3/oracleBetMarketEngine.ts packages/runtime/src/top39Pipeline.ts
   > ```
   > If it is not on the row, add it at the engine's row-construction site. Do not recompute it in Python — two implementations would drift.

**PROOF**

```bash
python tools/calibrate_strong_bar.py --out docs/strong_bar_calibration.json
cat docs/strong_bar_calibration.json
python -m pytest tools/test_render_top39_html.py -q
pnpm turbo run typecheck test build
```

**Done when**

- `docs/strong_bar_calibration.json` exists with all listed keys, including `confidence` and `ledgerRows`.
- The bar values in the engine are read from config with the old constants as fallback; a test proves that deleting the JSON restores `85 / 0.65`.
- The report displays **both** bar numbers and the basis/confidence beside the counter.
- Top 5 is the five highest-ranked by (grade, weighted support, shrunk EV) — a test with a deliberately out-of-order `top39` proves the 5 are not the first 5.
- Near-miss text renders (e.g. `3 picks within 2 points`).
- All suites green.

---
### PHASE 9 — Skills inventory and `AGENTS.md`

**Steps**

1. Write `docs/SKILLS_INVENTORY.md` listing all **12** repo skills (§2.13) with their one-line purpose (read each `SKILL.md` front-matter `description`), plus a clearly separate section for machine-level skills. **Do not enumerate machine paths you cannot inspect** — write `[not inspectable from this repo]` instead of guessing.
2. Create root `AGENTS.md` that mirrors `CLAUDE.md`'s routing **without duplicating rules**: a short index linking `.claude/rules/gstack-integration.md`, `.claude/rules/verification.md`, `.claude/rules/typescript.md`, `.claude/rules/git-workflow.md`, plus the 12-skill table.
3. **Rename nothing.** Add this line verbatim to `AGENTS.md`:
   > *"This repo uses `.md` files for agent instructions. Do not convert `.md` to any other extension — every reference in `CLAUDE.md`, `docs/`, and `workflows/` would break."*
4. Add one line to `CLAUDE.md` pointing at `AGENTS.md` so the router references it.

**Proof**

```bash
ls AGENTS.md docs/SKILLS_INVENTORY.md
test $(ls -d .claude/skills/*/ | wc -l) -eq 12 && echo "12 skills"
grep -c "AGENTS.md" CLAUDE.md
git status --short | grep -E "^.R" || echo "no renames"
```

**Done when**

- `docs/SKILLS_INVENTORY.md` lists exactly the 12 directories present in `.claude/skills/` (counts must match).
- `AGENTS.md` exists at repo root, links the 4 rules files, and contains the no-rename warning sentence.
- `CLAUDE.md` references `AGENTS.md`.
- `git status` shows **no renames/deletions** of any `.md` file.

---

### PHASE 10 — One handoff ledger

**Steps**

1. Create root `HANDOFF.md` that **replaces** `handoff.md` and `docs/IMPLEMENTATION_CHECKLIST.md` as the single tracker. Keep the old files as thin stubs whose entire body is a link to `HANDOFF.md` (**do not delete history**).
2. Copy the **§5 checklist verbatim** into `HANDOFF.md` as the live tracker, with a `Status` column and an `Evidence` column pointing at `docs/evidence/P{n}.md`.

**Proof**

```bash
ls HANDOFF.md
head -5 handoff.md docs/IMPLEMENTATION_CHECKLIST.md   # both are stubs linking HANDOFF.md
grep -c "\[ \]" HANDOFF.md
```

**Done when**

- `HANDOFF.md` exists at root with the full checklist.
- `handoff.md` and `docs/IMPLEMENTATION_CHECKLIST.md` each contain a pointer to `HANDOFF.md` and no competing checklist.
- Every checklist row links to an evidence file.

> **Note on this very document — CORRECTED 2026-09-30 (probe finding).** A root `HANDOFF.md` **already existed** before this plan was saved, and on Windows `handoff.md` and `HANDOFF.md` are the **same file** (case-insensitive filesystem). It held **4,074 lines / 464,496 chars** of the 2026-09-28 Episode-2 plan. **Do NOT overwrite it.** As executed on 2026-09-30, this plan was **prepended** as the `# CURRENT - 2026-09-30` section, the prior section was demoted to `# ARCHIVE (superseded 2026-09-30)`, and a byte-identical copy of the prior content was preserved at `docs/HANDOFF_ARCHIVE_2026-09-28.md`. A standalone copy of this plan lives at `HANDOFF_2026-09-30_PLAN_V2.md`.
>
> **Phase 10 remaining work is therefore:** wire the §5 checklist into this document as the live tracker with `Status` / `Evidence` columns, and demote `docs/IMPLEMENTATION_CHECKLIST.md` to a stub pointing here. Do **not** create or replace `HANDOFF.md` — it is already the single tracker.

---
## §5. The single handoff ledger (copy into `HANDOFF.md`)

| # | Item | Status | Evidence |
|---|---|---|---|
| P0.1 | 8 stale worktrees pruned; repo searches return single hits | [ ] | `docs/evidence/P0.md` |
| P0.2 | `docs/PIPELINE_MAP.md` written; `CANONICAL DOCUMENT (D1)` recorded | [ ] | `docs/evidence/P0.md` |
| P0.3 | Both document sha256 + byte counts recorded | [ ] | `docs/evidence/P0.md` |
| P1.1 | **Heartbeat fixed** — gate's file is written; `test -f` says PRESENT; test proves fresh-today | [ ] | `docs/evidence/P1.md` |
| P1.2 | `packages/notify/src/deliveryLedger.ts` created + exported | [ ] | `docs/evidence/P1.md` |
| P1.3 | Document path consults the ledger; restart-safe; dedupe test green | [ ] | `docs/evidence/P1.md` |
| P1.4 | Bot transport delegates to `@oracle/notify`; replies still always send | [ ] | `docs/evidence/P1.md` |
| P1.5 | All "59MB" comments gone; one rule documented (50 MB cap / 45 MB budget) | [ ] | `docs/evidence/P1.md` |
| P2 | Canonical design pinned and enforced — **or** `BLOCKED: D1 unanswered` | [ ] | `docs/evidence/P2.md` |
| P3.1 | `buildBookingCodes` emits exactly 3 codes | [ ] | `docs/evidence/P3.md` |
| P3.2 | `buildExtraTickets` + "Mega-combo" removed; tests removed | [ ] | `docs/evidence/P3.md` |
| P3.3 | Unmapped `marketType` is a hard error; test asserts the throw | [ ] | `docs/evidence/P3.md` |
| P3.4 | One text message carries at most 3 codes | [ ] | `docs/evidence/P3.md` |
| P4.1 | `docs/ENGINE_ROLES.md`; audit wired as required veto; fail-closed test | [ ] | `docs/evidence/P4.md` |
| P4.2 | Repo-internal legacy retired; `docs/PROMOTION_CHECKLIST.md` added | [ ] | `docs/evidence/P4.md` |
| P5.1 | `tools/gapfill_daily.py` deterministic; wired to 07:00 | [ ] | `docs/evidence/P5.md` |
| P5.2 | Heartbeat file bounded at 60 keys | [ ] | `docs/evidence/P5.md` |
| P5.3 | Kaggle inputs reconciled; dead sources removed from registry | [ ] | `docs/evidence/P5.md` |
| P6.1 | FotMob on `/api/data/`; ids from `matches?date=`; no name search | [ ] | `docs/evidence/P6.md` |
| P6.2 | Venue split parsed; false "No venue split" comment deleted | [ ] | `docs/evidence/P6.md` |
| P6.3 | `tools/fit_xg_proxy.py` -> `tools/out/xg_proxy_coeffs.json` with R-squared, rows, honest label | [ ] | `docs/evidence/P6.md` |
| P6.4 | Proxy wired as final tier; `src` tagged distinctly | [ ] | `docs/evidence/P6.md` |
| P6.5 | Coverage warning names uncovered leagues | [ ] | `docs/evidence/P6.md` |
| P6.6 | Skill's xG claim re-scoped to gismo; Extended-v4 fact added | [ ] | `docs/evidence/P6.md` |
| P7.1 | Horizontal flag row behind one dropdown | [ ] | `docs/evidence/P7.md` |
| P7.2 | STE sentence per pick; test asserts it | [ ] | `docs/evidence/P7.md` |
| P7.3 | Count + reason list under the same dropdown; audit expander retained | [ ] | `docs/evidence/P7.md` |
| P8.1 | "Best" defined (grade -> weighted support -> shrunk EV); shrinkage honesty noted | [ ] | `docs/evidence/P8.md` |
| P8.2 | Top 5 by merit; out-of-order test proves it | [ ] | `docs/evidence/P8.md` |
| P8.3 | Bar read from `docs/strong_bar_calibration.json`; **both** numbers + confidence shown | [ ] | `docs/evidence/P8.md` |
| P8.4 | Near-miss count under each counter | [ ] | `docs/evidence/P8.md` |
| P9 | `AGENTS.md` + `docs/SKILLS_INVENTORY.md` (12 skills); no `.md` renames | [ ] | `docs/evidence/P9.md` |
| P10 | `HANDOFF.md` is the single tracker; old files are stubs | [ ] | `docs/evidence/P10.md` |
| FINAL | `pnpm turbo run lint typecheck test build` green | [ ] | `docs/evidence/FINAL.md` |
| FINAL | `python -m pytest tools/ -q` green | [ ] | `docs/evidence/FINAL.md` |
| FINAL | Worker restarted on merged code; one document + one text delivered | [ ] | `docs/evidence/FINAL.md` |

---
## §6. Final acceptance — what the reviewer will run, and the expected result

A reviewer (the session that wrote this plan) will run exactly this and expect exactly these outcomes:

```bash
cd "C:\Users\HP PC\Documents\ORACLE\ORACLE Agent"

# 1. Hygiene
git worktree list                                  # -> main only
ls .claude/worktrees 2>/dev/null                   # -> empty / absent

# 2. The heartbeat bug is actually fixed
test -f .tmp/stats_gapfill_heartbeat.json && echo PRESENT || echo ABSENT   # -> PRESENT (after a gap-fill run)

# 3. The myth is gone
grep -rn "59MB" packages apps tools docs 2>/dev/null | grep -v worktrees   # -> 0 hits

# 4. The new dedupe exists and is persistent
grep -n "deliveryLedger" packages/notify/src/index.ts                      # -> export present
test -f packages/notify/test/deliveryLedger.test.ts && echo OK             # -> OK
pnpm vitest run packages/notify                                            # -> all pass

# 5. Tickets
grep -rn "buildExtraTickets\|Mega-combo" packages apps --include=*.ts      # -> 0 hits
grep -n "never skip silently" packages/runtime/src/slipPolicy.ts           # -> present

# 6. Top 5 is not positional
grep -n "t5 = top39\[:5\]" packages/runtime/scripts/render_top39_html.py   # -> 0 hits
grep -n "_GRADE_ORDER" packages/runtime/scripts/render_top39_html.py       # -> present

# 7. STE + flags
grep -n "_ste_sentence" packages/runtime/scripts/render_top39_html.py      # -> present
grep -c "most support of all markets on this fixture" packages/runtime/scripts/render_top39_html.py

# 8. Bar is data-derived and dual-numbered
test -f docs/strong_bar_calibration.json && python -c "import json;d=json.load(open('docs/strong_bar_calibration.json'));print(sorted(d))"
# -> ['confidence','derivedAt','ledgerRows','losses','method','n','overall_gt','precision','prob_gt','wins']

# 9. xG work
test -f tools/out/xg_proxy_coeffs.json && python -c "import json;print(sorted(json.load(open('tools/out/xg_proxy_coeffs.json'))))"
grep -n "api/data/matches\|api/data/teams" tools/fetch_fotmob.py tools/fetch_fotmob_xg.py
grep -in "no venue split" tools/fetch_fotmob_xg.py                          # -> 0 hits
grep -n "gismo\*\* API" .claude/skills/sportybet-stats-probe/SKILL.md       # -> re-scoped sentence present

# 10. Docs
ls AGENTS.md HANDOFF.md docs/PIPELINE_MAP.md docs/ENGINE_ROLES.md docs/SKILLS_INVENTORY.md docs/PROMOTION_CHECKLIST.md
test $(ls -d .claude/skills/*/ | wc -l) -eq 12 && echo "12 skills"
git status --short | grep -E "^.R" || echo "no renames"

# 11. Both CI gates
pnpm turbo run lint typecheck test build
python -m pytest tools/ -q
```

**Rejection criteria — the work is sent back if any of these hold:**

- Any step claims done without a `docs/evidence/P{n}.md` containing the raw command output.
- `docs/strong_bar_calibration.json` exists but lacks `confidence`, or reports a 36-row threshold without `"confidence": "low"`.
- The proxy is labelled `xG` rather than `xg_proxy` / `goals_proxy`.
- Any file that previously read `59MB` still does.
- Any `.md` file was renamed.
- `docs/PIPELINE_MAP.md` shows `CANONICAL DOCUMENT (D1)` blank **and** Phase 2 made changes anyway.
- Any live network call was added to a code path that a test cannot stub.

---

## §7. Explicit deferrals (not the implementing agent's job)

| ID | Deferred item | Why | Who |
|---|---|---|---|
| **D1** | Choose the canonical daily document | Owner product decision; two ~3.8 MB documents exist | Owner |
| **D2** | Delete the 12:00/13:00 punt prompts? | They are `shouldReprompt()`-gated and there are two named slips, not one retry chain | Owner |
| **D3** | Retire **Repo A** (`C:\Users\HP PC\Documents\ORACLE\scripts\oracle_goals_*.py`) | A separate git repository; cannot be done from this repo | Owner + separate session |
| **D1-ONLINE** | Flip FotMob from Playwright to `/api/data/` against the live host, and confirm the venue-split parse on real data | Needs internet. Code + recorded-fixture tests are Phase 6; the live flip is a short online follow-up | Online session |
| **D4** | Confirm Sportradar Soccer Extended v4 API access | Paid/trial key; the no-auth path provably has no xG | Owner |
| **D5** | Re-derive the STRONGLY bar once at least 100 settled rows exist | 36 rows cannot support a robust threshold | Future |

---

## Bottom line

The original plan was a good *diagnosis* with three defects that would have stopped an offline implementer: it leaned on unverifiable web claims, it under-specified the edits, and it missed that the legacy engine lives in a **second repository**. This version:

1. inlines every `[RECORDED-FACT]` so nothing needs re-checking;
2. gives each phase exact anchors, code and commands;
3. states the acceptance checks and every **Done when** as command-plus-expected-output;
4. quarantines everything that genuinely needs the network into §7;
5. treats the two owner decisions (D1, D2) as explicit blockers rather than silent guesses.

**Start at Phase 0. Then do P1.1** — the one-line heartbeat fix that has been keeping the 09:15 gate permanently red is the highest value-per-character change in the entire plan.
