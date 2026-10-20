# ORACLE close-out — live status checklist (2026-10-19)

> **Plain English:** this file is the owner-facing scoreboard for the 11 work
> packages in `CLOSE_OUT_PLAN_2026_10_19.md`. It is updated as each phase lands.
> Legend: `[x]` done and verified, `[~]` in progress, `[ ]` pending,
> `[!]` blocked by a named precondition (data, login, soak or deployment).

## Phase 0 — merge the open PR (WP-0)

- [x] Merged `origin/main` (which now carries **#204**, the selection/market
      auto-gates) into `feature/under-low-scoring-gate`.
- [x] Resolved the four conflicts by keeping **both** mechanisms:
      `SOURCE_MANIFEST.md`, `directive_select.py`, `oracle_verify/method.py`,
      `settlement/fit_method_state.py` now carry the EV-gate flip **and** the
      auto-gates/market-promotion blocks.
- [x] `selection_score.py` keeps #204's `decide()` / `killed()` (the
      `ORACLE_SELECTION_AUTO_FLIP` kill switch) and the branch's EV-gate work.
- [x] Targeted Python suites after the merge: **712 passed** (EV-gate parity,
      gate backtest, auto-gates, selection backtest, method params, golden
      replay, Under screen, corners).
- [x] CI green on PR **#205** (merged as `532023ea`).
- [x] **PR #206** (the close-out) merged as `525c9c3f`; `verify` and
      `python-tools` both green (6,533 passed, 42 skipped, 2 xfailed).

## Phase 1 — owner decisions D1-D4/D6 (WP-1)

- [x] **D1** `slips.cap_exempt` = GOALS_ONLY, BTTS_GG, CORNERS_OVER. The
      3-slip fixture cap counts only non-exempt slips; exempt slips are never
      refused and never increment the counter. Engine + verifier + audit.
- [x] **D1 ranking** inside an exempt slip: `p_sel x r_m` (ties growth,
      support, rank_R tail). TOP39 keeps board order, so the 10-09 golden is
      byte-identical.
- [x] **D2** fill order: ELITE, TOP39, GOALS_ONLY, BTTS_GG, CORNERS_OVER,
      HALVES, DEFENCE, RESULTS, SPECIALS, MORNING_KO, EVENING_KO.
- [x] **D3** `slips.booked.<NAME>` (four themed slips false). The engine still
      computes them; the booking layer skips them and the delivery caption
      omits them. The HTML still shows them.
- [x] **D4** `corners.slip.require_non_recent_group`: a corner pick needs a
      `SeasonTable` group; Recent5 + Recent10 alone is refused with
      “needs a season-level corner group” (extras: reason `f`).
- [x] **D6** the selection auto-flip is hardened: `rank_R` is a true off
      switch; `shadow` needs >= 14 distinct days, >= 1,500 paired rows, overall
      and held-out ROI/log-loss bars, a data window + sha256, and an `approved`
      flag consistent with the stamped thresholds. Hysteresis keeps it on
      through one marginal day and the same check flips it back. The verifier
      re-checks, never re-fits. `ORACLE_SELECTION_AUTO_FLIP=off` is preserved.
- [x] METHOD_VERSION `2026-10-19.3`; every assertion site updated; historical
      mentions kept.

## Phase 2 — parity and evidence (WP-2)

- [x] **WP-2.2** `r_m` is wired into the live selection key (the engine binds
      `method_state`; an explicit state still wins). The verifier has the same
      `reliability()` rule and uses it in both keys.
- [x] **WP-2.1** verifier stake mirror (`STAKE_ARITH`): the engine stamps
      `method.p_gate` / `method.ev_pick`; the verifier re-derives Supported 0%,
      pivot 0.25%, banker 0.5% and half-Kelly Value (2% cap) and fails a
      mismatched `stake_pct`.
- [x] **WP-2.3** corner reliability: `cor_t_o95` reads the `cor_t_o` family
      block through the longest-prefix mapping in both engines; clipped to
      [0.5, 1.0] and only above 150 settled rows.

## Phase 3 — markets and books (WP-3)

- [x] **WP-3.1** themed slips are unbooked and undelivered until promoted
      (engine meta + TS `shouldBookSlip` + caption omission).
- [x] **WP-3.2** six shadow markets priced (`tth_2h`, `tta_2h`, `cs_1h`,
      `hsh_home`, `hsh_away`; 10 rows) and three missing grading rules written.
      `wtts` stays excluded (four-way book, no four-way de-vig). Phase 11.
- [ ] **WP-3.3 / 3.4** verifier shadow pricing and the IM/MS half-grid
      decision: gated on >= 150 settled shadow rows and a dedicated independent
      pricer (WP-3.4).
- [ ] **WP-3.8** booking-map coverage beyond the 2026-10-18 capture. Pending.
- [x] **WP-3.5** every count stat needs its own `stats.league.*` key; a missing
      one is `not_applicable` (the team-average fallback is gone). The scraper
      writes `offsides_avg`, `fouls_avg`, `shots_avg`, `sot_avg`, `yellow_avg`,
      `red_avg`; the referee store is opt-in and sha-stamped. Phase 11.
- [x] **WP-3.6** DEFENCE no-op deleted (it never changed a leg); every slip,
      SPECIALS included, holds one leg per fixture. Engine + verifier.
- [x] **WP-3.7** `writeback.grade_row` forwards all nine specials counts; 1H
      count markets no longer require the half-time goal score. Phase 11.
- [x] **WP-3.9** booking-map coverage: captured shadow-market table
      (2026-10-18 archive, sha256 pinned) + one vitest per market (exact bind or
      `null`). Phase 11.

## Phase 4 — live data (WP-4)

- [!] Blocked on captured gismo `match_details` documents, the real SportyBet
      rule text (login-gated), and a live scrape. No document, no rule.

## Phase 5 — data consumption (WP-5)

- [x] **WP-5.1** zero `"consumer": "CANDIDATE"` entries remain in
      `contract/data_ledger.json` (verified).
- [x] **WP-5.2** ledger value-level tests exist (`test_data_ledger.py`).
- [x] **WP-5.3** `conditions_under_vote` is documented as **report-only** in
      the data ledger (it is recorded in the Under screen detail and changes
      no verdict); the ledger no longer calls it a screen.
- [ ] **WP-5.4 / 5.5** hard-coded thresholds and the SeasonVenue/ShotsProxy
      vote switches. Pending.

## Phase 6 — report (WP-6)

- [x] **WP-6.3** QC tolerance: `noNegativeBadgeOnPassedPicks` now fails
      only when a pick the gate explicitly tests (`ev_gate_applies is True`)
      carries the badge. A seven-slip file that omits the key is
      "not applicable", so it cannot block the whole board. The display keeps
      the legacy badge; the QC is the tolerant part.
- [x] **WP-6.4** Under evidence: every Under 3.5 / 4.5 pick card now states
      the model's expected goals, the league's average total, the total the
      market price implies, and whether the low-score check passed (and on
      which input it failed). Display only.
- [x] **WP-6.1 / 6.2 / 6.5** page weight, mobile screenshots, small report
      fixes: above 60 picks a pick in no booked slip gets a compact card
      (4.2 MB -> ~1/5); `.tblwrap` scrolls on every viewport; the renderer is
      `directive-5`. The 300 KB target at ~35 booked picks is not met (the audit
      tables are the floor); the per-pick guard stays. Phase 11.

## Phase 7 — evidence tables (WP-7)

- [!] Needs archived sidecars, not a fresh scrape (a fresh scrape leaks later
      results into “recent form”). The Under evidence from #205 is present;
      the remaining tables are time-gated.

## Phase 8 — deploy the learning store (WP-8)

- [x] Promoted the staged learning store into the live store (14,897 rows,
      backup kept) and created `contract/method_state.json` from the staged fit
      (`2026-10-16.1`, `selection_backtest.approved=false`, so nothing
      auto-flipped). The state file is generated and git-excluded.

## Phase 9 — hygiene (WP-9)

- [x] **WP-9.1** `pnpm biome ci .` is green (format + lint fixes; exit 0).
- [x] **WP-9.2** method docs updated (§23.16 + version header); this checklist.
- [x] **WP-9.3** test hygiene: the three modules that failed collection when
      an optional package is absent (`defusedxml` in the news fallback and
      cloud-news tests, `xgboost` in the GBM residual test) now use
      `pytest.importorskip`, so `pytest tools/ --collect-only` is clean
      (6,512 tests, 0 errors). This was the cause of the red post-merge
      `python-tools` job on `main`.
- [!] **WP-9.4** delete the H12 dead path after a two-week soak. Time-gated.
- [x] **WP-9.5** removed four clean scratch worktrees, then `wt-run` after a
      hash comparison: 3 of its 5 modified files were identical to `main` and 2
      were stale (`directive-4`, without the WP-6.1 compact cards). Its branch
      only carries four old integration merges (#193-#198), all re-landed in
      #205/#208. `wt-fix`, `wt-ste100`, `wt-audit-1012` untouched (report-only).

## Phase 11 — close-out part 2 (2026-10-19.4, PR #208)

- [x] **D3 automation** — `promotion_report.py --write-slip-promotion` stamps
      `slip_promotion` (all member markets must clear the §23.13 bar; no
      members = never ready; data window + sha256). The engine reads the stamp,
      the verifier re-checks its shape, and a missing/inconsistent stamp leaves
      the slip unbooked. The nightly learning loop now writes it.
- [x] **WP-3.5** — every count stat needs its own `stats.league.*` key; a
      missing one is `not_applicable` (no team-average fallback). The scraper
      now writes `offsides_avg`, `fouls_avg`, `shots_avg`, `sot_avg`,
      `yellow_avg`, `red_avg`. The lake referee store is opt-in
      (`ORACLE_REFEREE_STORE`) and stamped by sha256.
- [x] **WP-3.7** — `writeback.grade_row` forwards all nine specials counts;
      1H count markets no longer require the half-time goal score.
- [x] **WP-3.2** — six markets priced (`tth_2h`, `tta_2h`, `cs_1h`,
      `hsh_home`, `hsh_away`; 10 rows). Three missing grading rules written.
      `wtts` stays excluded: it is a four-way book and there is no four-way
      de-vig.
- [x] **WP-3.9** — captured shadow-market table (2026-10-18 archive, sha256
      pinned) + one vitest per market: exact bind or `null`.
- [x] **WP-6.1 / 6.2 / 6.5** — above 60 picks a pick in no booked slip gets a
      compact card (4.2 MB -> ~1/5); `.tblwrap` scrolls on every viewport so
      sticky headers work on a phone; `RENDERER_VERSION` = `directive-5`.
      The 300 KB target at ~35 booked picks is **not** met (audit tables are
      the floor); the per-pick guard stays.
- [~] **WP-5.4** — `new_manager_days` moved to the contract. E2 total/venue
      BTTS and ShotsProxy possession share still pending: they change the
      family shape and need their own PR.
- [!] **WP-3.3** — needs >= 150 settled shadow rows before the IM/MS
      half-grid decision is evidence-based.
- [!] **WP-3.4** — an independent verifier that prices the shadow rows is a
      dedicated module; not started (a copy of the engine is exactly what the
      plan forbids).
- [!] **WP-5.5** — SeasonVenue/ShotsProxy automatic vote switches: own PR,
      because they change the evidence-group structure.

## Phase 10 — deploy and post-deploy (WP-10)

- [x] Merge -> build -> restart services. #208 squash-merged as `2d267080`;
      live checkout pulled, built 9/9, `OracleWorker` and `OracleBot` restarted
      and Running; the D3 stamp was written live (4 unbooked, ready=none).
- [x] Next-morning checklist on the 2026-10-20 board (delivered 11:01 WAT,
      39 picks / 1,263 viable): METHOD_VERSION `2026-10-19.3`; **HALVES and
      DEFENCE `code=none booked=0`** (D3 fail-safe, the four themed slips are
      unbooked); every other slip booked with a code (ELITE 15, TOP39 39,
      BTTS_GG 7, GOALS_ONLY 35, CORNERS_OVER 12, MORNING_KO 4, EVENING_KO 33);
      V-HARNESS PARTIAL, V-1 39/39, quarantine 1 enforced (V2-PRICE). The
      `[learning] ... graded=N` line is written by the nightly fit, after this
      checklist.

## Phase 12 — browser-scrape port (2026-10-20)

- [x] The nightly workflow now runs on `[self-hosted, windows, x64]` with
      PowerShell steps: checkout, setup-python (cache on `requirements.txt`),
      pip + Chromium, Understat fetch, consolidated table, output check and a
      commit of `data/xg` to the `data` branch. PR **#210**.
- [x] Wiring run (`skip_fetch=true`):
      `actions/runs/39393727319` — every executed step green on
      `ORACLE-Windows`.
- [x] Full run: `actions/runs/39404489529` — **success**, steps 1-8 green
      including **“Commit outputs to data branch”**. `origin/data` advanced
      `0450acca -> 3a654da2` at 10:14Z: the first successful refresh since the
      failures began on 10-18.
- [x] `workflow_dispatch.skip_fetch` input (default false) skips the ~17-minute
      fetch for future wiring tests.
- [x] Removed the stale `ci.yml` from the generated `data` branch (`0450acca`):
      it still had `on.push.branches: ["**"]` and `runs-on: ubuntu-latest`, so
      every data commit reddened CI on a branch that carries no code.

## Previously known issue — resolved

- [x] **Nightly `browser-scrape`** failed on 2026-10-18, 10-19 and 10-20 with no
      runner assigned (hosted-runner policy). Resolved by Phase 12; no hosted
      budget is needed.
