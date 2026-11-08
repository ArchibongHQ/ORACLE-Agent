# HFPTS engine: output interface spec (consumer-driven)

Scope: `tools/hfpts_selection_engine.py` must write the same two files the retired `python -m tools.oracle_engine run` wrote, so every consumer keeps working:

- `<outDir>/slate_<date>.json` (outDir = `.tmp/oracle_engine`)
- `<outDir>/method_<date>.json`

Frozen real example (read-only): `C:\Users\HP PC\Documents\ORACLE\ORACLE Agent\.tmp\frozen\2026-10-28\` (`slate_`, `method_`, `top39_final_`, `booking_`, `verify_`, `inputs_`).
Legend (all sections written; `UNTRACED` marks gaps, see section 10): **MUST** = consumer breaks or the card is withheld without it. **SHOULD** = feature degrades. **NICE** = display only.

## 0. How the files flow (read this first)

1. TS spawns the engine: `python -m tools.oracle_engine run --date D --inputs P --sidecar P --now ISO --out DIR --analyst on|off|replay` (`engineSlate.ts:468-491`). The new engine MUST accept this exact CLI (or `spawnPythonEngine` must change). Exit codes: 0 ok, 2 bad args, 3 invalid slate, 4 crash (`engineSlate.ts:300-305`). Any non-0 exit becomes a NO-BET "engine failure" card.
2. TS reads `slate_<date>.json`, validates it (schema + `contractViolations`), and requires `slate.date == D` and `Date.parse(slate.nowUtc) == Date.parse(--now)` (`engineSlate.ts:1006-1017`). Mismatch = cause "contract" = NO-BET card.
3. TS spawns `python -m tools.oracle_verify` on `method_<date>.json` only when `ORACLE_VERIFIER` is on (default off since 2026-10-28 D4, `engineSeam.ts` `verifierEnabled`; corrected 2026-11-08). This is the old second-engine cross-check, NOT the Sonnet verifier (that runs inside the engine, `--analyst`, switched by `ORACLE_ANALYST`, default on). It requires `method.NOW` to equal `--now` (`engineSlate.ts:1066-1076`). Verifier verdicts (`verify_<date>.json`) can DROP picks and slip legs.
4. TS builds `top39_final_<date>.json` from the slate (`top39Pipeline.ts:2640-2880`), books slips from `method_<date>.json` (`bookDirectiveSlips`, `:1077`), renders HTML with `render_top39_html.py` -> `render_directive.py` using `top39_final` + `method_` + `verify_` + `booking_`.
5. Settlement/staking read `method_<date>.json` (and `top39_final`/`booking_`) later.

Key structural fact: **`slate.engineMeta.method` is a copy of the method file minus `records`, `gmu`, `referee_store_sha256`, `shadow`, `audit` (frozen example: keys METHOD_VERSION, NOW, profile, league_mu_group, calibration, offsets, recalibration, benter, method_state_sha256, method, census, slips, shrink, slips_meta, seven, allowed_markets, analyst, board).** "Directive slate" detection (TS `isDirectiveEngineMeta` `top39Pipeline.ts:~900`, Python `render_directive.is_directive_slate` `:700`) is `engineMeta.census.selectionMode == "directive"` OR truthy `engineMeta.method.METHOD_VERSION`. If neither is present the renderer silently falls to the legacy renderer and booking is skipped. Keep both.

## 1. Slate: schema + owner-rule checks (`contract/slate.schema.json`, `engineSlate.ts:614-690`)

Verified by running `jsonschema` (Draft 2020-12) on the frozen slate and mutated copies.

### 1.1 Top level (`additionalProperties:false` = closed)

| Key | Type | Req | Notes |
|---|---|---|---|
| `schemaVersion` | string `^\d+\.\d+\.\d+$` | MUST | major must equal `CONTRACT_VERSION` major = `1` (`contractViolations`). Use `"1.0.0"`. |
| `engine` | enum `"ts"` or `"python"` | MUST | **`"hfpts"` is rejected.** Keep `"python"`; put the real id in `engineMeta.engineId`. |
| `date` | `YYYY-MM-DD` | MUST | must equal `--date`. |
| `nowUtc` | string | MUST | must equal `--now` as an instant. Use the injected clock, never the host clock. |
| `engineMeta` | object | MUST | see 1.2 |
| `boardCounts` | object | MUST | `ceiling` (int>=0) and `selectedRows` (int 0..**39**) MUST; `quarantinedRows`, `fixtureReports` optional; open object. |
| `fixturesAnalyzed`, `viableCount`, `fixtureCount` | int>=0 | MUST | `fixtureCount` = distinct fixtures on board, <= selectedRows. |
| `top39`, `selectedTop39`, `reserves` | row arrays, `maxItems:39` | MUST | `reserves` may be `[]`. TS uses `selectedTop39` if non-empty else `top39` (`pythonSlateToResult`). Keep them identical. |
| `noBet` | bool | MUST | if `true`, `noBetCause` (string) is required (schema `allOf`). |
| `noBetCause`, `generatedAt`, `analysisVersion` | string | optional | |
| `verdictTable`, `fixtureReports`, `gapManifest`, `strengthIndex`, `rawFixtures` | array of objects | SHOULD/NICE | defaulted to `[]` by TS if absent. |
| `verdictSummary`, `sanityGates`, `calibrationFit`, `validationChecks`, `vetoCensus`, `selectionV3Census`, `mdScreenCensus`, `priceIntegrityCensus`, `divergenceReport`, `nullMapCensus`, `candidateCensus`, `boardPolicyCensus` | object | optional | see 1.4 for the traps |
| `tailGuardedRows` | int>=0 | optional | |
| `noBetFixtures` | array | SHOULD | each item: `eventId, home, away, league, kickoff_utc, reason, closest` all required, `additionalProperties:false`; `reason` regex `^(BETTING_CLOSED\|INSUFFICIENT_DATA\|RESTRICTED_NO_PIVOT\|DATA_DISAGREEMENT\|NO_MARKET_PASSES\|DATA_ENTITY_MISMATCH\|AUDIT_FAIL\([A-Z_]+\))$`; `closest` null or `{type_key, why_rejected[]}`. |
| `engineFallback`, `engineFallbackCause` | | TS-only | never write. |

**Any other top-level key is a schema failure -> NO-BET card.** (Verified: adding top-level `sfpt` fails.)

### 1.2 `engineMeta` (open object)

MUST: `engine` (`"python"`), `schemaVersion`, `analystStatus` (enum `on|partial|unavailable|off|replay`), `inputsHash` (non-empty string).
SHOULD: `engineVersion`, `warnings` (string[]; `analystAlert.ts` greps for `^analyst (unavailable|partial):`), `census` (needs `selectionMode:"directive"`), `method` (needs `METHOD_VERSION`; see section 0), `audit`, `ledgerN`, `calibrationFactor`, `sidecar`, `sidecarSha256`, `webGateBlocked`, `analystUnreviewed`.
Extra keys such as `engineId` are tolerated (verified).

### 1.3 Row (`$defs/row`, open object)

MUST (schema): `home`, `away` (non-empty strings), `market` (non-empty), `marketType` (`^[a-z][a-z0-9_]*$`), `bookOdds` (number or numeric string, TS coerces with `Number()`), `ev` (number or null), `track` (enum `value|banker|supported`).
MUST (contractViolations, `engineSlate.ts:614-656`), checked on both `selectedTop39` and `top39`:
- `marketType` must be in `contract/market_types.json` (`MARKET_TYPE_SET`, 221 types, sourced from `packages/engine/src/marketsV3/marketTypes.ts`). Unknown = "contract" failure.
- Under legs are banned (`underLeg:true` in the table) except `under35` and `under45`.
- One row per fixture: keyed `id:<eventId>` or normalized `home|away`. Duplicate = failure.
- `tier` case-insensitively `"supported"` requires `track:"supported"`, and any supported row needs `stakePct == 0`.
- `rows.length <= 39` (hard-coded, `engineSlate.ts:623`).

Ranges: `stakePct` 0..2, `modelProb`/`marketFair`/`pShip`/`methodConfidence` 0..1, `overallScore` 0..100. `classification` enum (incl. null); `methodTag` enum.
Other consumers need these on the row (not schema-required): `eventId` (harness V2-ID regex `^(\d+\|sr:match:\d+)$`; reprice join; verifier drop map; booking exclusion), `kickoffUtc` (ISO; V2-KO needs `> cutoff`), `league`, `pShip`, `evShip`, `modelProb`, `marketFair`, `edge`, `stakePct`, `pPush`, `tier`, `cPrime`, `xPrime`, `corroborationCount`, `tally`, `pVote` (from method if absent), `pickId`.

`row.market` MUST equal either the method candidate `type_key` (e.g. `"Away Team Total Corners Over 3.5"`) or, for full-time totals only, the `side` alone (`"Over 1.5"`); other categories are `"<cat> <side>"` (this is `methodLabel`, `slipPolicy.ts:~860`). The reprice/board join key is `eventId|market` (`top39Pipeline.ts:2464-2468`, `directiveBoardIndex :990-1003`).

`analystVerdict` (optional on row): `{action: KEEP|DOWNGRADE|VETO|SWITCH, to?, reason?(enum of 7), evidence?[], note?(<=200 chars)}`; extra keys tolerated, but `action:"REMOVE"` is rejected.

### 1.4 Traps in optional slate objects

`top39Pipeline.ts:2254-2305` dereferences nested fields of these when present and will throw `TypeError` (pipeline crash) if present but malformed. Either omit them or shape them exactly:
- `priceIntegrityCensus`: `tolPp` (0.5..25), `matched`, `mismatched`, `candidateLegsChecked`, optional `legsChecked`; `matched+mismatched <= legsChecked ?? candidateLegsChecked`; also `mode`.
- `divergenceReport`: `marketGroups`, `blindSpotCount`, `strongBlindSpotCount`, `bars{blindSpotPp,minN,minBlindShare}`, `marketGroupsRanked[]{n,meanAbsEdgePp,shareOver10pp,exploitability}`, `blindSpots[]`, `strongBlindSpots[]`; `exploitability == n*meanAbsEdgePp` exactly; ranked sorted desc; `len(ranked) == min(80, marketGroups)`.
- `nullMapCensus`: `mode, fixturesAudited, fieldCount, missingByField{}` (len == fieldCount, each 0..fixturesAudited), `noGoalsSourceCount == len(noGoalsSource)`. Also `mode:"on"` activates the tail-guard check.
- `sanityGates`: `sideSkew, sideSkewTripped, sideAwayCount, sideHomeCount` read when present.
- `validationChecks`: map name->bool; **any `false` value withholds the whole board** (`runPreFinalGate`). Omit or all-true. Absent = `{}` = "not computed".
- `boardPolicyCensus`: renderer reads `diversityDropped`, `unmappedDropped`, `underLegBanned`, `dropped[]{key,fixture,league,market,reason}`; TS learning log reads `dropped[].policyTier/wouldDropReason`. All optional.
- `mdScreenCensus`: `fixturesScreened, excluded, flaggedOnly, htInferred, allLost, fixtures[]` if present.

## 2. Minimal valid `method_<date>.json` skeleton

Verified: this exact JSON (together with a `top39_final` built from the slate in section 3) renders through `render_top39_html.py` with `QC pass` (exit 0), 2 picks. It is a floor, not the full frozen shape; fields the frozen file has beyond this are listed in section 4 with their consumer. Two legs: a corner pick (the corner candidate here is also the record `pick`) and a Both-Halves-Under pick. Slip entries must each resolve to a `records[].pick` / `.candidates[]` / `.corners.candidates[]` entry with the same `eventId|type_key`, otherwise that leg is dropped from the code ("no candidate record").

```json
{
 "calibration": {"H":1.0,"rho":-0.2,"S":1.0,"target_n":325,"market_means":[0.4041,0.2287,0.5683],"model_means":[0.4509,0.2282,0.5612],"kappa":1.45,"kappa_fit":{"kappa":1.45,"n":343,"D_mkt":0.3667,"D_model":0.3667}},
 "METHOD_VERSION": "2026-10-19.3",
 "NOW": "2026-10-28T05:36:59.704000Z",
 "seven": true,
 "slips": {
  "ELITE_BANKERS": [],
  "TOP39": [{"eventId":"sr:match:66887126","type_key":"Away Team Total Corners Over 3.5","market_id":"cor_a_o35","odds":2.12,"tier":"STRONG"},{"eventId":"sr:match:71945354","type_key":"Both Halves Under 1.5 No","market_id":"bhu15_no","odds":1.4,"tier":"STRONG"}],
  "BTTS_GG": [],
  "GOALS_ONLY": [],
  "CORNERS_OVER": [],
  "MORNING_KO": [],
  "EVENING_KO": [{"eventId":"sr:match:66887126","type_key":"Away Team Total Corners Over 3.5","market_id":"cor_a_o35","odds":2.12,"tier":"STRONG"},{"eventId":"sr:match:71945354","type_key":"Both Halves Under 1.5 No","market_id":"bhu15_no","odds":1.4,"tier":"STRONG"}],
  "HALVES": [{"eventId":"sr:match:71945354","type_key":"Both Halves Under 1.5 No","market_id":"bhu15_no","odds":1.4,"tier":"STRONG"}],
  "DEFENCE": [],
  "RESULTS": [],
  "SPECIALS": [],
  "XG_BACKED": []
 },
 "slips_meta": {
  "ELITE_BANKERS": {"max_legs":15,"label":"Elite / Bankers","legs":0,"n_legs":0,"fair_joint":null,"p_joint":null,"total_odds":null,"book_by_default":true,"booked":true,"cap_exempt":false},
  "TOP39": {"max_legs":39,"label":"Top best 39","legs":2,"n_legs":2,"fair_joint":0.0,"p_joint":0.0,"total_odds":868642722.0703,"book_by_default":true,"booked":true,"cap_exempt":false},
  "BTTS_GG": {"max_legs":39,"label":"BTTS/GG","legs":0,"n_legs":0,"fair_joint":null,"p_joint":null,"total_odds":null,"book_by_default":true,"booked":true,"cap_exempt":true},
  "GOALS_ONLY": {"max_legs":39,"label":"Goals","legs":0,"n_legs":0,"fair_joint":null,"p_joint":null,"total_odds":null,"book_by_default":true,"booked":true,"cap_exempt":true},
  "CORNERS_OVER": {"max_legs":39,"label":"Corners","legs":0,"n_legs":0,"fair_joint":null,"p_joint":null,"total_odds":null,"book_by_default":true,"booked":true,"cap_exempt":true},
  "MORNING_KO": {"max_legs":39,"label":"Morning kickoffs","legs":0,"n_legs":0,"fair_joint":null,"p_joint":null,"total_odds":null,"book_by_default":true,"booked":true,"cap_exempt":false},
  "EVENING_KO": {"max_legs":39,"label":"Evening kickoffs","legs":2,"n_legs":2,"fair_joint":0.0,"p_joint":0.0,"total_odds":126241102.0067,"book_by_default":true,"booked":true,"cap_exempt":false},
  "HALVES": {"max_legs":15,"label":"Halves","legs":1,"n_legs":1,"fair_joint":0.0002,"p_joint":0.0004,"total_odds":1447.6399,"book_by_default":true,"booked":true,"cap_exempt":false},
  "DEFENCE": {"max_legs":15,"label":"Defence","legs":0,"n_legs":0,"fair_joint":null,"p_joint":null,"total_odds":null,"book_by_default":true,"booked":true,"cap_exempt":false},
  "RESULTS": {"max_legs":12,"label":"Results","legs":0,"n_legs":0,"fair_joint":null,"p_joint":null,"total_odds":null,"book_by_default":true,"booked":true,"cap_exempt":false},
  "SPECIALS": {"max_legs":15,"label":"Specials","legs":0,"n_legs":0,"fair_joint":null,"p_joint":null,"total_odds":null,"book_by_default":true,"booked":true,"cap_exempt":false},
  "XG_BACKED": {"max_legs":39,"label":"xG backed","legs":0,"n_legs":0,"fair_joint":null,"p_joint":null,"total_odds":null,"book_by_default":false,"booked":false,"cap_exempt":true}
 },
 "records": [
  {
   "eventId": "sr:match:66887126",
   "home": "Red Bull Bragantino SP",
   "away": "Chapecoense SC",
   "league": "Brasileiro Serie A",
   "leagueId": "sr:tournament:325",
   "kickoff_utc": "2026-10-28T22:30:00Z",
   "status": "PICK",
   "labels": {"senior":true,"thin":false,"goal_rich":false,"goal_rich_tier":null,"goal_rich_reason":null,"cup":false},
   "pick": {"eventId":"sr:match:66887126","market_id":"cor_a_o35","cat":"Away Team Total Corners","side":"Over 3.5","type_key":"Away Team Total Corners Over 3.5","cap_type":"Away Team Total Corners|total=3.5","market_name":"Away Team Total Corners","specifier":"total=3.5","selection_desc":"Over 3.5","book_as":{"market_name":"Away Team Total Corners","specifier":"total=3.5","selection_desc":"Over 3.5","odds":2.12},"odds":2.12,"fair":0.4417,"p":0.4699,"push":0,"edge":0.1325,"ev":-0.0038,"c":0.4592,"ev_gate":-0.0265,"ev_pick":0.2174,"per_family":{"Recent5":{"p_raw":0.8196,"p_q3":0.7038,"p_debiased":0.7038,"vote":"green"},"Recent10":{"p_raw":0.5854,"p_q3":0.5492,"p_debiased":0.5492,"vote":"green"},"SeasonTable":{"p_raw":0.5236,"p_q3":0.5135,"p_debiased":0.5135,"vote":"green"}},"green":["Recent5","Recent10","SeasonTable"],"opposing":[],"applicable":["Recent5","Recent10","SeasonTable"],"contract_market_type":"corners_away_over_3_5","tier":"STRONG","p_vote":0.5743,"rank":{"key":[-2,-3,-1.0,-0.1325,-0.5743,-1,-0.925,"sr:match:66887126",54],"position":1},"booking":{"live_odds":null,"bound_market":null,"bound_selection":null,"dropped_from":[]},"slips":["TOP39","CORNERS_OVER","EVENING_KO"],"track":null},
   "candidates": [{"market_id":"cor_a_o35","cat":"Away Team Total Corners","side":"Over 3.5","type_key":"Away Team Total Corners Over 3.5","cap_type":"Away Team Total Corners|total=3.5","market_name":"Away Team Total Corners","specifier":"total=3.5","selection_desc":"Over 3.5","book_as":{"market_name":"Away Team Total Corners","specifier":"total=3.5","selection_desc":"Over 3.5","odds":2.12},"odds":2.12,"fair":0.4417,"p":0.4699,"push":0,"contract_market_type":"corners_away_over_3_5","p_vote":0.5743,"green":["Recent5","Recent10","SeasonTable"],"opposing":[],"applicable":["Recent5","Recent10","SeasonTable"]}],
   "method_version": "2026-10-19.3",
   "dq": {"score":0.925,"deductions":[{"code":"PROXY_XG","amount":0.075,"plain":"xG exists but is a goals proxy / one-sided"}]},
   "calibration": {"H":1.0,"rho":-0.2,"S":1.0,"target_n":325,"kappa":1.45}
  },
  {
   "eventId": "sr:match:71945354",
   "home": "Monza",
   "away": "Napoli",
   "league": "Serie A",
   "leagueId": "sr:tournament:23",
   "kickoff_utc": "2026-10-28T19:45:00Z",
   "status": "PICK",
   "labels": {"senior":true,"thin":false,"goal_rich":true,"goal_rich_tier":"B","goal_rich_reason":"slate mean 2.975 goals over >= 2 fixtures","cup":false},
   "pick": {"eventId":"sr:match:71945354","market_id":"bhu15_no","cat":"Both Halves Under 1.5","side":"No","type_key":"Both Halves Under 1.5 No","cap_type":"Both Halves Under X.5|total=1.5","market_name":"Both Halves Under X.5","specifier":"total=1.5","selection_desc":"No","book_as":{"market_name":"Both Halves Under X.5","specifier":"total=1.5","selection_desc":"No","odds":1.4},"odds":1.4,"fair":0.6877,"p":0.7101,"push":0.0,"edge":0.13,"ev":-0.0059,"c":0.7112,"ev_gate":-0.0044,"ev_pick":0.1447,"per_family":{"Season":{"p_raw":0.8115,"p_q3":0.811,"p_debiased":0.8115,"vote":"green"},"Recent5":{"p_raw":0.865,"p_q3":0.865,"p_debiased":0.865,"vote":"green"},"xG(real)":{"p_raw":0.7971,"p_q3":0.797,"p_debiased":0.7971,"vote":"green"},"H2H":{"p_raw":0.6607,"p_q3":0.661,"p_debiased":0.6607,"vote":"display"},"SeasonVenue":{"p_raw":0.743,"p_q3":0.743,"p_debiased":0.743,"vote":"green"}},"green":["Season","Recent5","xG(real)","SeasonVenue"],"opposing":[],"applicable":["Season","Recent5","xG(real)","SeasonVenue"],"contract_market_type":"bh_under15_no","tier":"STRONG","p_vote":0.8176,"rank":{"key":[-2,-3,-1.0,-0.13,-0.8176,-2,-0.9,"sr:match:71945354",8],"position":2},"booking":{"live_odds":null,"bound_market":null,"bound_selection":null,"dropped_from":[]},"slips":["TOP39","BTTS_GG","GOALS_ONLY","CORNERS_OVER","EVENING_KO","HALVES","XG_BACKED"],"track":"live"},
   "candidates": [{"market_id":"bhu15_no","cat":"Both Halves Under 1.5","side":"No","type_key":"Both Halves Under 1.5 No","cap_type":"Both Halves Under X.5|total=1.5","market_name":"Both Halves Under X.5","specifier":"total=1.5","selection_desc":"No","book_as":{"market_name":"Both Halves Under X.5","specifier":"total=1.5","selection_desc":"No","odds":1.4},"odds":1.4,"fair":0.6877,"p":0.7101,"push":0.0,"contract_market_type":"bh_under15_no","p_vote":0.8176,"green":["Season","Recent5","xG(real)","SeasonVenue"],"opposing":[],"applicable":["Season","Recent5","xG(real)","SeasonVenue"]}],
   "method_version": "2026-10-19.3",
   "dq": {"score":0.9,"deductions":[{"code":"NO_BASELINE","amount":0.1,"plain":"a team has played < 10 games"}]},
   "calibration": {"H":1.0,"rho":-0.2,"S":1.0,"target_n":325,"kappa":1.45}
  }
 ],
 "method_state_sha256": "e5cd5cc4cac65453dd4991392202004f817b63ac20c6f57e6431d51b53952a76",
 "analyst": {"status":"on","reviewed":2,"verdicts":{},"shortlisted":2,"reason":null,"unreviewed":[],"passes":1},
 "board": [],
 "census": {},
 "method": {"seven":true}
}
```

Annotations:
- `METHOD_VERSION` and `NOW` MUST. `NOW` must equal the CLI `--now` (TS rejects a method file with another clock, `engineSlate.ts:1066`). The verifier compares `METHOD_VERSION` with its own `2026-10-19.3` (`tools/oracle_verify/__init__.py:12`); a different value or a different `method_state_sha256` degrades the verifier to `SAFETY_ONLY` (picks labelled, no method-based DROP). `method_state_sha256` is only compared when the verifier profile has method state.
- `seven:true` (or any seven-slip key in `slips`/`slips_meta`) selects the seven-slip family; without it `slipKindsOf` falls back to the retired eleven/legacy sets and the Top best 39 slip is not recognised.
- `status:"PICK"` records with a dict `pick` are the board; renderer orders them by `pick.rank.position` (missing sorts last). Non-PICK records (`NO_BET`, `BETTING_CLOSED`, `INSUFFICIENT_DATA`, `DATA_ENTITY_MISMATCH`) carry no pick; the frozen file has one record per analysed fixture (399), 85 PICK and 314 NO_BET.
- `pick.book_as` {market_name, specifier, selection_desc, odds}: MUST for booking (a leg without a complete `book_as` is dropped "no book_as outcome on the method candidate", `top39Pipeline.ts:1121`).
- `pick.rank` can be `{"position": n}` only for the renderer; staking sorts on it too. The frozen `rank.key` array is not read by any consumer found.
- `board` is the frozen file's duplicate of the TOP39 legs (`slips.TOP39 == board`); `settle_daily`/`directive.py` use `method["board"]` only when the file has neither `TOP39` nor `ACCA39` in `slips` (`directive.py:~585`).

## 3. Minimal valid `slate_<date>.json` skeleton

Verified with `jsonschema` (Draft 2020-12) against `contract/slate.schema.json`: 0 errors, and passes every `contractViolations` rule. `engineMeta.engineId` is the extra key tolerated by the schema. `engineMeta.method` and `engineMeta.census` exist only to flip "directive slate" detection; in the frozen slate `engineMeta.method` is a full copy of the method file minus `records` (nothing was found that reads more than `METHOD_VERSION` from it; `UNTRACED` for `render_top39_html.py` non-directive paths, which are not reached).

```json
{
 "schemaVersion": "1.0.0",
 "engine": "python",
 "date": "2026-10-28",
 "nowUtc": "2026-10-28T05:36:59.704000Z",
 "engineMeta": {"engine":"python","engineId":"hfpts","schemaVersion":"1.0.0","analystStatus":"on","inputsHash":"929d61c78f5eb528","engineVersion":"hfpts-1","census":{"selectionMode":"directive"},"warnings":[],"method":{"METHOD_VERSION":"2026-10-19.3","NOW":"2026-10-28T05:36:59.704000Z","seven":true}},
 "boardCounts": {"ceiling":39,"selectedRows":2},
 "fixturesAnalyzed": 398,
 "viableCount": 7023,
 "fixtureCount": 2,
 "top39": [
  {"home":"Red Bull Bragantino SP","away":"Chapecoense SC","league":"Brasileiro Serie A","kickoffUtc":"2026-10-28T22:30:00Z","eventId":"sr:match:66887126","market":"Away Team Total Corners Over 3.5","marketType":"corners_away_over_3_5","bookOdds":2.12,"modelProb":0.4699,"marketFair":0.4417,"pShip":0.4699,"evShip":-0.0038,"ev":-0.0038,"edge":0.0282,"track":"value","stakePct":2,"pPush":0,"tier":"STRONG","cPrime":3,"xPrime":0,"corroborationCount":3,"tally":{"c":3,"x":0,"blocks":[{"block":"Recent5","vote":1,"observed":null},{"block":"Recent10","vote":1,"observed":null},{"block":"SeasonTable","vote":1,"observed":null}]},"pickId":"sr:match:66887126|corners_away_over_3_5","marginSource":"de-vig"},
  {"home":"Monza","away":"Napoli","league":"Serie A","kickoffUtc":"2026-10-28T19:45:00Z","eventId":"sr:match:71945354","market":"Both Halves Under 1.5 No","marketType":"bh_under15_no","bookOdds":1.4,"modelProb":0.7101,"marketFair":0.6877,"pShip":0.7101,"evShip":-0.0059,"ev":-0.0059,"edge":0.0224,"track":"value","stakePct":2,"pPush":0,"tier":"STRONG","cPrime":4,"xPrime":0,"corroborationCount":4,"tally":{"c":4,"x":0,"blocks":[{"block":"Season","vote":1,"observed":null},{"block":"Recent5","vote":1,"observed":null},{"block":"xG(real)","vote":1,"observed":null},{"block":"SeasonVenue","vote":1,"observed":null}]},"pickId":"sr:match:71945354|bh_under15_no","marginSource":"de-vig"}
 ],
 "selectedTop39": [
  {"home":"Red Bull Bragantino SP","away":"Chapecoense SC","league":"Brasileiro Serie A","kickoffUtc":"2026-10-28T22:30:00Z","eventId":"sr:match:66887126","market":"Away Team Total Corners Over 3.5","marketType":"corners_away_over_3_5","bookOdds":2.12,"modelProb":0.4699,"marketFair":0.4417,"pShip":0.4699,"evShip":-0.0038,"ev":-0.0038,"edge":0.0282,"track":"value","stakePct":2,"pPush":0,"tier":"STRONG","cPrime":3,"xPrime":0,"corroborationCount":3,"tally":{"c":3,"x":0,"blocks":[{"block":"Recent5","vote":1,"observed":null},{"block":"Recent10","vote":1,"observed":null},{"block":"SeasonTable","vote":1,"observed":null}]},"pickId":"sr:match:66887126|corners_away_over_3_5","marginSource":"de-vig"},
  {"home":"Monza","away":"Napoli","league":"Serie A","kickoffUtc":"2026-10-28T19:45:00Z","eventId":"sr:match:71945354","market":"Both Halves Under 1.5 No","marketType":"bh_under15_no","bookOdds":1.4,"modelProb":0.7101,"marketFair":0.6877,"pShip":0.7101,"evShip":-0.0059,"ev":-0.0059,"edge":0.0224,"track":"value","stakePct":2,"pPush":0,"tier":"STRONG","cPrime":4,"xPrime":0,"corroborationCount":4,"tally":{"c":4,"x":0,"blocks":[{"block":"Season","vote":1,"observed":null},{"block":"Recent5","vote":1,"observed":null},{"block":"xG(real)","vote":1,"observed":null},{"block":"SeasonVenue","vote":1,"observed":null}]},"pickId":"sr:match:71945354|bh_under15_no","marginSource":"de-vig"}
 ],
 "reserves": [],
 "noBet": false
}
```

## 4. Booking + `slipPolicy.ts` reads (priority 2)

Code: `slipPolicy.ts:400-1186`, `top39Pipeline.ts:757-1330` (`directiveBindIndex :897`, `directiveBoardIndex :990`, `loadDirectiveInputs :1053`, `bookDirectiveSlips :1077`).

### 4.1 File-level

| Path in `method_<date>.json` | Type | Req | Used for / if missing |
|---|---|---|---|
| `slips` | object kind -> array | MUST | Only the kinds in `slipKindsOf` are read: seven (`ELITE_BANKERS, TOP39, BTTS_GG, GOALS_ONLY, CORNERS_OVER, MORNING_KO, EVENING_KO`) + themed (`HALVES, DEFENCE, RESULTS, SPECIALS`); `XG_BACKED` is display-only. **Unknown kinds (e.g. `TOP39_CORE`) are ignored by booking.** Missing kind = empty slip, omission text "method listed no qualifying legs". Entry without string `eventId` is filtered. |
| `slips.<K>[].eventId`, `.type_key` | string | MUST | join key `eventId\|type_key` into records. Entry `odds`, `tier`, `market_id`: NOT read by booking (settlement reads `tier`/`odds` of booked entries; the renderer hides entries whose `market_id` is not an allowed market). |
| `slips_meta.<K>` | object | SHOULD | `max_legs` (int>0; ceiling = `min(max_legs, 39)` for the seven kinds; fixed table if absent), `book_by_default` (**`false` = slip computed and shown, NOT booked, not delivered**), `fair_joint`, `p_joint`, `total_odds`, `legs`, `description`, `optional_long_shot`. Absent meta = booked with the fixed ceiling. `label`, `n_legs`, `booked`, `cap_exempt` are not read by the TS side (the verifier compares `legs`, `max_legs`, `total_odds`, section 6.3). |
| `seven` (bool), or any seven key in `slips`/`slips_meta`, or `method.seven` | | MUST | selects the seven-slip family (`slipKindsOf :492`). |
| `records` | array | MUST | leg index. Missing/not an array = renderer exit 2 ("no method records"), no slips booked. |
| `METHOD_VERSION`, `NOW` | string | MUST | `NOW` must equal `--now`. |

### 4.2 Per record: pick and candidates

Legs are indexed from `records[].pick`, then `records[].candidates[]`, then **`records[].corners.candidates[]`** (corner candidates live only there; `recordCandidatesOf :776`). First entry per `eventId|type_key` wins.

| Field | Where | Req | Effect |
|---|---|---|---|
| `eventId`, `home`, `away` | record | MUST | fixture label `"home v away"`; renderer crashes or fails QC without them (verified) |
| `status` | record | MUST | board rows come only from `status=="PICK"` with a dict `pick` (renderer, staking, settlement) |
| `league`, `kickoff_utc` | record | SHOULD | leg league/kickoff; renderer rows degrade |
| `labels.goal_rich` | record | SHOULD | `goalRich` on the leg; chips |
| `type_key` | candidate | MUST | join key |
| `odds` | candidate | MUST | leg dropped if not a number `> 1` ("unpriced leg") |
| `book_as{market_name, selection_desc}` strings | candidate | MUST for booking | `specifier` string optional (defaults `""`), `odds` optional. A leg without it is excluded from every slip. The booker binds on exact equality of this triple against the LIVE SportyBet market list; a divergent bind drops the leg. |
| `cat`, `side` | candidate | MUST | `methodLabel`: `cat=="Over/Under" ? side : "cat side"`; Under test uses it. |
| `contract_market_type` | candidate | SHOULD | leg `marketType` (null allowed; corner candidates carry none). Under test, goal-market test, push test. |
| `market_id` | candidate | SHOULD | `ou_u35`/`ou_u45` exemption from the Under ban; goal-rich floors; renderer allowed-market filter (section 5). |
| `cap_type` | candidate | NICE | 12-per-type cap; the seven kinds are exempt (`isTypeCapExempt :641`) |
| `p`, `fair` | candidate | SHOULD | `modelProb`, `marketFair`; slip chance is the product, a null makes it unknown |
| `p_vote` | candidate | SHOULD | `pVote` for the live re-check |
| `push` | candidate | NICE | `pushProb` if `> 0` |
| `green[]` | candidate | NICE | `corroborationCount = len(green)` |
| `tier` | candidate | SHOULD | `"SUPPORTED"` -> track `supported`; else `value` |
| `pivot.from_type_key`, `dc12_screen` | pick/candidate | NICE | |
| `booking.dropped_from[]` | pick | NICE | engine writes `[]`; settlement reads `{slip}` entries |

### 4.3 Defensive drops in `buildMethodSlipCodes` (`slipPolicy.ts:1011-1090`)

Each slip is walked in the engine's order. A leg is dropped when: its fixture is excluded (verifier DROP, banned event, removed from the board, safety blacklist); there is no candidate record; `odds <= 1`; **it is an Under leg (`isUnderDesc` on `market` or `marketType`) other than `ou_u35/ou_u45/under35/under45`** (`Both Halves Under 1.5 No` is exempt); it is a second leg on a fixture in the same slip; the slip is over its ceiling; or (non-seven kinds only) 12 legs of one `cap_type` are already in. Refill = the next entry in the same list, so the engine may list spare entries, but must never exceed `max_legs`.
Any fixture on `slate.selectedTop39` but missing from the board rows when booking runs (live re-price drop) is excluded from every slip (`codesFromRows :1080`).

### 4.4 Board-row join for re-price and booking (`boardRepriceRow :1019`, `top39Pipeline.ts:2462-2500`)

Slate row `eventId` + `market` is looked up in `directiveBoardIndex` by `eventId|type_key` then `eventId|methodLabel`. A miss sends the row down the legacy label path (live re-price may drop it). Row `bookOdds`, `pShip`/`modelProb`, `pPush`, `evShip`, `ev`, `track`, `stakePct`, `kickoffUtc` feed the re-price; `pVote` falls back to the method leg's `p_vote`. Seven-slip files book at whatever live price exists (`skipPriceGuard`).

## 5. Renderer reads (`render_top39_html.py` -> `render_directive.py`, version directive-5)

Method: static reading plus an empirical fuzz. The minimal skeleton of section 2 was rendered with one key deleted at a time (every path to depth 5, 314 method paths and 122 payload paths) and the HTML compared with the baseline. **MUST** = exit non-zero or QC fail (no card); **SHOULD** = page renders but loses a column, chip, number or section; **NICE** = byte-identical output (not read by the renderer, but may be read by booking/settlement).

Inputs: `top39_final_<date>.json` (positional `src`, built by TS from the slate), `method_<date>.json` (found beside `src`, in `.tmp/oracle_engine`, or via `--method`), optional `verify_`, `booking_`, `stakes_<date>.json`, `.tmp/learning/outcomes.jsonl`. A QC failure exits 2 and nothing is delivered.

QC assertions that fail the card (`render_directive.run :4871-4999`): `pickRowsMatchPicks`, `pickCardsMatchPicks` (counts equal the PICK records left after the allowed-market filter), `codeRowsMatchSlips`, `summaryHasEightColumns`, **`noPlaceholders` (any visible word `None|null|NaN|nan|undefined|N/A|TBD|lorem`: a null in a printed field, e.g. a slip entry `eventId`, is fatal)**, **`boardUnderCeiling` (`slate.boardCounts.selectedRows <= contract/method_params.json caps.max_picks`, now 39)**, `everyFixtureOnce`, **`noEmptyTables` (a header with an empty body, e.g. the Calibration table when `method.calibration` is absent)**, `noRawNoBetCodes`, `noNegativeBadgeOnPassedPicks`.

### 5.1 Method file

| Path | Class | Detail |
|---|---|---|
| `records` | MUST | list |
| `records[].eventId`, `.home`, `.away` | MUST | |
| `slips.TOP39` | MUST | `KeyError` when absent in a seven file. Write all 11 kinds as lists (`[]` allowed). |
| `slips.<K>[].eventId`, `.type_key` (non-empty kinds) | MUST | null/absent prints `None` -> `noPlaceholders` |
| `calibration` with `H, rho, S, target_n, market_means, model_means` | MUST (object), sub-keys SHOULD | absent = empty table = QC fail. `kappa`, `kappa_fit` NICE. |
| `METHOD_VERSION`, `NOW` | SHOULD | header/version text |
| `slips_meta.<K>` (`fair_joint`, `p_joint`, `book_by_default`, `optional_long_shot`) | SHOULD | slip chance when legs lack `p`/`fair`; booked/shown flag |
| `analyst{status, reviewed, shortlisted}` | SHOULD | Opus status line. `analyst.verdicts` is an **object** keyed `"<eventId>\|<type_key>"` -> `{action, reason?, evidence?, note?}`. A list crashes the renderer (`AttributeError`, verified). `action` must be KEEP, DOWNGRADE, VETO or SWITCH or the verdict is ignored. `analyst.reason`, `.unreviewed`, `.passes` NICE. |
| `records[].status` | SHOULD | `PICK` rows drawn; others listed as no-bet |
| `records[].league`, `.kickoff_utc`, `.labels{senior, goal_rich, goal_rich_tier}` | SHOULD | `labels.thin, cup, goal_rich_reason`, `leagueId`, `method_version` NICE |
| `records[].dq{score, deductions[]}`, `records[].calibration` | SHOULD | data-quality cell; per-record calibration (falls back to method) |
| `records[].pick` | SHOULD | the whole card |
| `pick.type_key, market_id, odds, fair, p, p_vote, push, edge, ev, c, ev_pick, tier, green, applicable, per_family, rank.position, slips, book_as{market_name,specifier,selection_desc}` | SHOULD | table cells, card numbers, banker chip, row order (`rank.position`), slip chips. `ev_gate_applies is True` is what arms the negative-EV badge QC (frozen file sets it; skeleton omits it). |
| `pick.eventId, cat, side, cap_type, market_name, specifier, selection_desc, book_as.odds, ev_gate, opposing, contract_market_type, booking, track, rank.key` | NICE (renderer) | still needed by booking, staking, settlement (sections 4, 6.4) |
| `pick.per_family.<family>{p_raw, p_debiased, vote}` | SHOULD | families `Season, SeasonVenue, Recent5, xG(real), H2H, Table, ShotsProxy, Context`; corner rows `Recent5, Recent10, SeasonTable`. Settlement reads the same three sub-keys. |
| `records[].candidates[]` | NICE in the skeleton | masked there because the candidate equals the pick. The full frozen candidate feeds "other markets considered", odds profile and no-bet closest-candidate text (`why_rejected`, `sop_ok`, `floor_ok`, `ev_gate`, `groups`). `UNTRACED` line by line: copy the frozen candidate shape. |
| `records[].families`, `lambda{home,away,total}`, `corners`, `goalGap`, `ah_sign_proof`, `data_reach`, `selection_shadow`, `xg_present`, `mu_league`, `gmu`, `fh_share` | SHOULD (frozen has them) | probability, lambda and score-grid blocks (score grid uses `lambda` + `calibration.rho`), AH sign proof, xG chips. The skeleton omits them; the page renders without those blocks. |
| `census`, `method`, `offsets`, `recalibration{R,G,H,C}`, `benter{alpha,beta,source,n}`, `shrink.<class>{w_used,source,n}`, `allowed_markets`, `audit`, `shadow`, `board`, `method_state_sha256`, `seven` | NICE in the skeleton | frozen values feed the self-audit, calibration/recalibration/shrink panels, glossary numbers (`census.no_bet_reasons`, `census.selection`). Missing = section empty or omitted, no crash. |

Allowed-market filter (seven files): `pick.market_id` and slip entry `market_id` must satisfy `contract/method_params.json` `markets` allowed ids/prefixes (`ou_o15, ou_o2, ou_o25, ...`, prefixes `ah_h_`, `ah_a_`, `cor_t_u`, corner `cor_t_o`, `cor_h_o`, `cor_a_o`). Anything else is hidden from tables and named in the self-audit.

### 5.2 `top39_final` payload keys the renderer reads

`boardCounts.selectedRows/quarantinedRows/ceiling`, `selectedTop39[]` (self-audit "BOARD ROWS" identity check), `boardPolicyCensus.{diversityDropped, unmappedDropped, underLegBanned}`, `noBetFixtures[]`, `rawFixtures[].detail.stats.xg.{home,away}.{xgf,xga}` (xG-backed slip membership), `engineMeta.census.selectionMode` / `engineMeta.method.METHOD_VERSION`. In production the TS call passes no `--method`, so those last two decide whether the directive renderer runs at all (the fuzz was NICE only because it passed `--method`). Deleting any single other key of the slim payload (122 paths) left the HTML byte-identical.

## 6. Harness, verifier, worker, staking, settlement reads (priority 4)

### 6.1 `validationHarness.ts` (called from `top39Pipeline.ts:2150-2330`)

Mode: `ORACLE_V3_HARNESS` = `live` | `shadow` (default) | `off`. Only `live` withholds the board (`harnessFailed = live && boardBlocked`); in `shadow` failures are logged and reported but nothing is withheld. Board-scope failure = whole card replaced by a "withheld" card; row-scope failure = quarantine (withheld only in `live`).

| Check | Reads | Fails when | Skips when |
|---|---|---|---|
| V-1 (python branch) | per row `cPrime`, `xPrime`, `corroborationCount`, `tally.c`, `tally.x`, `tally.blocks[{block, vote}]` (`pythonTallySample :660`) | any claimed C' or X' differs from the count of blocks with `vote>0` / `vote<0`; a block name outside the whitelist; a block voting twice; blocks from mixed vocabularies; counts claimed but `tally.blocks` null ("no tally blocks"). Board scope (`V1-MISMATCH`). | no claim at all (all four of cPrime/tally.c/corroborationCount/xPrime/tally.x null/absent) |
| `PYTHON_TALLY_*` whitelists (`:576-653`) | block names | legacy `ou,h2h,standings,form,xg,venue,recent,news,doctrine`; family `F1..F10`; source `Season, SeasonVenue, Recent5, xG(real), xG, H2H, Table, ShotsProxy, Context`; corner `Recent5, Recent10, SeasonTable`. A row must use ONE vocabulary (legacy, family, or method = source U corner). Parity-pinned to python names by `packages/runtime/test/tallyVocabularyParity.test.ts`, which reads `tools/oracle_engine/{evidence,signal_families,source_families,corners_slip}.py`. | |
| V-2 per row (row scope) | `eventId` (`^(\d+\|sr:match:\d+)$` else `V2-ID`), `bookOdds` (>1; must appear verbatim as a string in the fixture's captured odds payload else `V2-PRICE`; `V2-PRICE-SKIP` if catalogue empty), `modelProb` in [0,1], `kickoffUtc` > run cutoff (`V2-KO`), fixture present in the sidecar index by normalised `home\|away` (`V2-PHANTOM`), `scoringN` (not in python rows) | as listed | |
| V2-STATUS | `fixtureReports[].status` | a status outside `ANALYZED, SKIPPED_STARTED, GATE_VETOED, INSUFFICIENT_DATA, NO_GRANULAR, BAD_KICKOFF`; or `len(fixtureReports) != sidecar fixture count` when `fixturesScraped>0` | empty `fixtureReports` still passes only if `fixturesScraped == 0`; **an engine that writes no `fixtureReports` fails V2-STATUS (board scope) on a normal day.** The frozen slate has 399 reports (398 `ANALYZED` + 1 `SKIPPED_STARTED`) for 399 scraped events. |
| V-PI | `priceIntegrityCensus` | arithmetic corrupt, or a sampled row has no catalogue twin within `tolPp`, or the sample is not covered by the census counts | census absent -> `V-PI-SKIP` (ok) |
| V-DIV | `divergenceReport` | exploitability arithmetic, ordering, slice sizes, blind-spot bars | report absent -> `V-DIV-SKIP` (ok) |
| V-NULL | `nullMapCensus` | arithmetic (`fieldCount == len(missingByField)`, values 0..fixturesAudited, `noGoalsSourceCount == len(noGoalsSource)`), sample recount exceeding the census, tail-guarded rows shipped while `mode=="on"` | census absent -> `V-NULL-SKIP` |
| V-3 | `.tmp/v3_harness_checklist.json` (`loadHarnessChecklist :1811`): `{analyst: non-empty string, fixtureIds: >=3 strings, outcome: non-empty string}` | only if `ORACLE_V3_CHECKLIST_REQUIRED=true` | otherwise `PENDING` (advisory) |
| Pre-final gate | `validationChecks` (name -> bool), `sanityGates.{sideSkew, sideSkewTripped, sideAwayCount, sideHomeCount}` | any `false` in `validationChecks`: board scope, whole card withheld (`PF-PRE-FINAL`) | key absent |

Safest choice for the new engine: omit `priceIntegrityCensus`, `divergenceReport`, `nullMapCensus`, `validationChecks`, `sanityGates` (each is a stated skip), keep `fixtureReports` complete (one per scraped event, status from the whitelist), and keep `tally` consistent with `cPrime`/`xPrime`.

### 6.2 `analystAlert.ts` and `dailyAcquisition.ts` (~:960-1180)

- `analystAlert.ts`: reads the board file `top39_final_<date>.json` -> `engineMeta.warnings[]` (first string matching `^analyst (unavailable|partial):`) and `engineMeta.analystStatus === "unavailable"`. If the new engine has no Opus analyst, write `analystStatus:"off"` and no such warning to avoid a Telegram alert.
- `dailyAcquisition.ts` consumes the pipeline result, not the slate: `harnessFailed` (withheld card + alert), `harness.checks[].code/detail/scope` (alert text), `htmlPath`/`htmlPartPaths`, `caption` (empty caption blocks the send: `caption-missing`), `verifyQcMatches(htmlPath)` (sha256 in `oracle-top39-qc-<date>.json` must equal the html), `boardPreserved`, `selectedCount`, `viableCount`, `harness.quarantine`. Booking codes are merged into the caption from `booking_<date>.json` (`withBookingCodes`). Everything the caption states comes from `slipPolicy.codes` (booked slips), `slate.verifier.status` (TS-set), `engineMeta.analystStatus`, `slate.engineAlerts` (TS-set) and counts (`picks`, `valueCount`, `bankerCount`, `pivotCount` from rows' `track`/`isPivot`/`pivotedFrom`).
- Withheld/empty guard: `slateFileGuard.ts` keeps an earlier non-empty `top39_final_<date>.json` if a rerun produces 0 rows (`boardPreserved`).

### 6.3 `tools/oracle_verify` (spawned only when `ORACLE_VERIFIER` is on; default off)

Spawned as `python -m tools.oracle_verify --slate method_<date>.json --sidecar S --now ISO --profile normative --out verify_<date>.json` (`engineSlate.ts:540`). The verifier recomputes the whole method independently from the sidecar and labels or DROPs picks. Exit 0 + `ALL CHECKS PASS` marker + `all_checks_pass:true`, or exit 1 with verdicts; anything else (crash, unreadable output, wrong `NOW`, inconsistent exit/flag) = every row labelled `UNVERIFIED` (card still ships, alert raised).
Fields it needs from the method file (`checks.py:296-355, 1230-1420`, `checks7.py`):
- `METHOD_VERSION` (must equal `2026-10-19.3`, `tools/oracle_verify/__init__.py:12`, else `VERSION_MISMATCH` -> `SAFETY_ONLY` mode: safety checks only, no method DROP), `method_state_sha256` (compared when the profile has method state), `NOW` (clock-skew alert).
- `records[]` with `pick` carrying `REQUIRED = eventId, cat, side, odds, fair, p, edge, tier, green, opposing, applicable, per_family` (a null among them -> info label `MISSING_FIELDS`), plus `type_key`, `market_id`, `p_vote`, `kickoff_utc`, `book_as`, `booking.bound_market/bound_selection`; `records[].candidates[]` as the "engine universe" for pick-level parity (`slate_universe`).
- `slips` (membership by `eventId`; non-seven kinds in `slips` are carried but not modelled, `MODELLED_KINDS`), `slips_meta.<K>`: `max_legs` must equal `contract/method_params.json slips7.max_legs.<K>`, `legs` must equal `len(slips[K])`, `total_odds` must equal the product of leg odds, empty slip needs `total_odds` null/1 (`checks7._meta_structural :353-380`). Mismatch = `SLIPS_META_MISMATCH` alert (labelled, not a DROP).
- `analyst.verdicts` object (`<eventId>|<type_key>` -> `{action}`); a `DOWNGRADE` action removes a leg from Elite; `VETO` makes it ineligible. Unknown `action` values are treated as KEEP.
- Verifier DROPs act on `eventId` (fixture-level, `verify.picks[]`) or `slip|eventId|type_key` (`verify.slip_legs[]`).

### 6.4 Staking and settlement

`tools.staking.plan` (`tools/staking/plan.py:104-260`, input `method_<date>.json`): `records[]` where `status=="PICK"` and `pick` is a dict; sorted by `pick.rank.position` (null last); per pick `tier` (only `"STRONG"` stakes), `book_as.odds` else `odds` (must be `>1`), `ev_pick` else `ev_gate` (must be `>= gates.ev_min`), `c`, `p`, `p_gate`, `fair`, `push`, `ev_gate_source`, `market_id`, `type_key`, `cat`, `side`, `rank.position`; record `eventId, home, away, league, leagueId, kickoff_utc`; method `METHOD_VERSION`, `NOW`. Missing `ev_pick`/`ev_gate` = skipped `NO_EV_GATE`. Caps come from `contract/method_params.json` `staking`.

`tools/settlement/directive.py` (`collect_method_legs :549`) reads `method_<date>.json`: `records[]` (`pick` + `candidates[]` + `corners.candidates[]`), `slips.<K>[]` (`eventId`, `type_key`, `tier`, `odds`), `board` only when neither `TOP39` nor `ACCA39` exists in `slips`, `METHOD_VERSION`, `calibration`, per pick `type_key, contract_market_type, cat, side, ah{handicap,side}, odds, p, p_raw, fair, fair_method, edge, ev, push, share, offset, per_family, green, green_groups, groups, opposing, applicable, pivot, dc12_screen, market_id, line, cls, booking.dropped_from`, record `labels.goal_rich, dq.score, calibration{H,rho,S}`. A pick without `contract_market_type` (and not a corner/count market) is unsettleable ("nothing to grade"). Settled legs are keyed `eventId|type_key`; ledger upsert key `(date, eventId, marketType, method_version)`.
`tools/settle_daily.py:833` reads the board payload `top39_final_<date>.json` (`top39[]`/`rows[]` -> `home, away, market, marketType, bookOdds, pShip, marketFair, ev, edge, track, stakePct, league, kickoffUtc, eventId`) and `slipPolicy.codes[].{kind, label, legs[], combinedOdds}`; booked codes from `booking_<date>.json` (`tickets[].{kind, code, totalOdds, legs[]}` / `codes`).
`learning.py` / `closing_odds.py` / `backfill_staging.py` read `method_<date>.json` `records[]` with non-empty `candidates` (`kickoff_utc` for the T-30 window, candidate `p_raw, p, p_vote, fair, fair_prop, c, ev, ev_gate, odds, odds_open, selectable, restricted, groups, per_family`). **A record with no `candidates` list is invisible to the learning loop and closing-odds capture.**

## 7. Fields the SFPT engine will add: tolerance check

Tested by rendering the skeleton with the extensions added, running `jsonschema` on the slate, and running `directive.collect_method_legs` on the method.

| Addition | Slate schema | Renderer | Booking / slipPolicy | Harness | Verifier / settlement | Verdict |
|---|---|---|---|---|---|---|
| `row.sfpt{p_mkt,p_stats,p_comb,W,sd,n_src,srcs[]}` on slate rows | ok (rows open) | ok (rows copied verbatim into `top39_final`, not read) | ok | ok | ok | tolerated |
| `pick.sfpt` / `candidate.sfpt` in method | n/a | ok (verified) | ok (unknown keys ignored) | n/a | ok (verifier ignores unknown keys; `REQUIRED` set unchanged) | tolerated |
| `engineMeta.engineId` | ok (open object) | ok | ok | ok | ok | tolerated |
| `engine: "hfpts"` (top level or `engineMeta.engine`) | **REJECTED** (enum `ts\|python`) | | | | | keep `"python"`, use `engineMeta.engineId` |
| any new top-level slate key | **REJECTED** (`additionalProperties:false`) | | | | | put it under `engineMeta` or a row |
| `slips.<KIND>_CORE` lists | n/a | ok (verified; renderer `slip_kinds` ignores it) | ignored (not in `ALL_SLIP_KINDS`) | n/a | **settlement treats it as an extra unknown slip** (`known_kind:false`, label = key, counted in the slip panel/ledger). Verifier ignores it (not in `MODELLED_KINDS`). | tolerated, but it will appear as its own settled slip; filter it in `directive.collect_method_legs` or name it so that is intended |
| `slips_meta.<KIND>_CORE.{core_of, p_joint, ...}` | n/a | ok (not read) | ignored | n/a | ignored (verifier only iterates the seven kinds) | tolerated |
| `slips_meta.TOP39.core_of` | n/a | ok | ok | n/a | ok | tolerated |
| analyst verdict extension `{verdict: KEEP\|MODIFY\|REMOVE, action: KEEP\|SWITCH\|VETO, source: llm\|deterministic}` in `analyst.verdicts[...]` | not validated | ok (verified; reads `action`, `reason`, `evidence`, `note`) | n/a | n/a | verifier reads `action` only; `DOWNGRADE` is the only value with Elite effect, `SWITCH`/`VETO` treated as in current code | tolerated |
| same extension in slate `row.analystVerdict` | `action` enum is `KEEP\|DOWNGRADE\|VETO\|SWITCH`; extra keys ok; **`REMOVE` rejected** | | | | | `action` must stay in the legacy enum; `verdict`/`source` are free extras |
| new `tally.blocks[].block` names (e.g. `SFPT`) | n/a | n/a | n/a | **V1-MISMATCH `unknown block` (board scope)**; only withholds when `ORACLE_V3_HARNESS=live`, but always raises the failure in the log/alert; `tallyVocabularyParity.test.ts` fails in CI unless the python name lists it reads are extended | | reuse an existing vocabulary or extend `PYTHON_TALLY_*` and the parity test together |
| v5 (2026-11-08): `sfpt.p_mm`, `sfpt.ev_mm`, `sfpt.mm_fit_rmse` on slip legs / rows | ok (rows open) | ok (not read) | ok (unknown keys ignored) | ok | `sharp_baseline` reads `p_mm` (`calibration_vs_market`); others ignore it | tolerated |
| v5: `method.audit{mean_uplift_vs_mm, n_legs_with_mm, alert}` | n/a (`audit` is excluded from the `engineMeta.method` copy) | ok (not read) | n/a | n/a | n/a | tolerated |
| v5: `analyst.transport{mode, answered_by}`, `analyst.inputs_missing`, `analyst.live_hard_removes`, verifier packet blocks `market_model` / `live` / `web` / `deterministic.flags` | not validated (analyst block open) | ok (not read) | n/a | n/a | n/a | tolerated |
| `tools/oracle_engine/*.py` no longer present | | | | `tallyVocabularyParity.test.ts` reads those sources | | the parity test must be re-pointed at the new file |

## 8. Where the number 39 is hard-coded

Owner change: the TOP39 slip becomes 40 legs (kind key stays `TOP39`; labels become "Top best 40"; that slip is exempt from the per-fixture slip cap). Because in a seven-slip file the board IS the Top best 39 slip, the board (`top39`, `selectedTop39`, `boardCounts`) must also reach 40, so the slate-side caps below are on the critical path. All paths are relative to the worktree root. None were changed.

### 8.1 Hard limits that REJECT or truncate a 40-leg board (change first)

| Where | What |
|---|---|
| `contract/slate.schema.json:66` | `boardCounts.selectedRows` `maximum: 39` |
| `contract/slate.schema.json:155` | `$defs.rows.maxItems: 39` (applies to `top39`, `selectedTop39`, `reserves`) |
| `contract/slate.schema.json:62, 153` | descriptions mention 39 (text only) |
| `packages/runtime/src/engineSlate.ts:623` | `rows.length > 39` -> "contract" violation -> NO-BET card |
| `packages/runtime/src/engineSlate.ts:777` | failure slate `ceiling: 39` |
| `packages/runtime/src/slipPolicy.ts:534` | `BOOKING_CODE_MAX_LEGS = 39` |
| `packages/runtime/src/slipPolicy.ts:558` | `SLIP_MAX_LEGS.TOP39 = BOOKING_CODE_MAX_LEGS` (also :559-585 other kinds) |
| `packages/runtime/src/slipPolicy.ts:976` | `Math.min(m, BOOKING_CODE_MAX_LEGS)`: even `slips_meta.TOP39.max_legs = 40` is clamped to 39 for booking |
| `packages/runtime/src/top39Pipeline.ts:1524` | `BOARD_MAX_PICKS = 39` -> `payload.boardCounts.ceiling` (:2706 area) |
| `contract/method_params.json:641` | `caps.max_picks: 39` -> renderer `ceiling` and QC `boardUnderCeiling` (`render_directive.py:233, 1345`), verifier `tools/oracle_verify/method.py:2884`, engine caps |
| `contract/method_params.json:443` | `slips7.max_legs.TOP39: 39` (verifier compares `slips_meta.TOP39.max_legs` to it: `checks7.py:~366`) |
| `contract/method_params.json:398` | `slips7.cap_exempt` list `["GOALS_ONLY","BTTS_GG","CORNERS_OVER","XG_BACKED"]`: this is the per-fixture slip-cap exemption list; add `TOP39` there (verifier mirrors it: `tools/oracle_verify/selection_score.py:378`, `slips7.py:524, 583`) |
| `packages/runtime/scripts/render_top39_html.py:1174` | `MAX_PICKS = 39` (legacy renderer; text "N picks (max 39)" at :1173, :4246-4284, :5426-5438; used as fallback when `boardCounts.ceiling` absent, ~:1898) |

### 8.2 Labels and captions that say "39" (display only)

| Where | Text |
|---|---|
| `packages/runtime/src/slipPolicy.ts:502` | `SLIP_NAMES.TOP39 = "Top best 39"` (caption/ticket label via `label: SLIP_NAMES[kind] (n)`) |
| `packages/runtime/src/deliveryCaption.ts:160` | short caption name `"Top 39"`; :251 `maxPicks ?? 39` ("N picks (max 39)"); :65 comment |
| `apps/worker/src/captionCodes.ts:56, 95` | `TOP39: "Top best 39"`, alias map `"Top 39": "Top best 39"` |
| `contract/method_params.json:429` | `slips7.labels.TOP39 = "Top best 39"` (renderer `SLIP_LABELS` reads it) |
| `packages/runtime/scripts/render_directive.py:113` | fallback label `"Top best 39"`; :327 note text uses `mx.get('TOP39', 39)`; :339 same for XG_BACKED; :1446, :1522-1532 audit sentences "Top best 39"; :2852 "A slip has 39 legs at most"; :551, :818, :1695, :1770, :1832, :1842, :1984-1993, :3040 legacy "39-acca" text (older five-slip files only) |
| `tools/settlement/directive.py:82` and `tools/settlement/panel.py:356` | `"Top best 39"` labels in settlement panel/caption |
| `tools/oracle_engine/directive_slips.py:40-47` (old engine) | `"Top best 39: ... maximum 39, never padded"` description string (the frozen `slips_meta.TOP39.description`) |
| `packages/runtime/src/pipelineAlerts.ts:49` | `BOARD_CEILING = 39` (alert "board exactly 39 three days running") |
| `packages/runtime/src/topBankers.ts:40` (`n = 39`), `apps/web/src/page.ts:339` (`.slice(0, 39)`), :361-368 titles | local web page "Top-39 Value Picks" (would show only 39 rows) |
| `apps/bot/src/index.ts:511` | `gb.target ?? 39` goals-acca lottery, unrelated to the board |
| `packages/runtime/scripts/send_top39_telegram.mjs`, `top39_runner.mjs`, `scripts/send_top39_report.mjs` | file names/captions "Top-39" |

File names `top39_final_<date>.json`, `oracle-top39-bets-<date>.html`, `oracle-top39-qc-<date>.json`, the JSON keys `top39` / `selectedTop39` and the slip key `TOP39` stay as they are (consumers hard-code them).

## 9. Gotchas

1. **Clock.** Write `nowUtc`, `method.NOW`, every `record` timestamp from `--now`. TS compares by instant (`Date.parse`), so `2026-10-28T05:36:59.704000Z` equals `...704Z`. A slate for another date/clock is rejected as "concurrent run on the same date".
2. **Paths.** Slate path is per DATE; a concurrent live+manual run on one date can overwrite the other. Write atomically (temp file + `os.replace`) like the old engine did (`run.py:~910`).
3. **`supersedes` archiving (old engine behaviour, `run.py:380-420, 895-925`).** If `method_<date>.json` already exists and the new content differs (content compared with `supersedes` stripped), the old file is first copied to `<outDir>/archive/method_<date>_<stamp>.json` (stamp = the old file's own `NOW`, suffix `-2`, `-3` on name clash with different bytes) and the new file gets a top-level `supersedes: {archivedAs, archivedNow, archivedSha256}`. Identical content writes nothing. First write of a date has no `supersedes`. No TS/Python consumer reads `supersedes`; the verifier and renderer ignore it. It exists so a later non-delivering rerun cannot silently replace a delivered file. Reproduce it or the delivered evidence is lost on rerun.
4. **Companion files.** The old engine also wrote `odds_open_<date>.json` (candidate `odds_open` stamps) beside the method file; `learning`/`closing_odds` read candidate `odds_open` when present (null otherwise is fine).
5. **Hashes.** `inputsHash` is only stamped (carried into `shadowDiff` reports), never compared; it must be a non-empty string. TS computes its own sha256 of the inputs file for failure slates only. `method_state_sha256` is compared by the verifier against `contract/method_state.json` (section 6.3); `engineMeta.sidecarSha256` is informational. The renderer QC records `artifactSha256`; `verifyQcMatches` re-hashes the html before sending, so never touch the html after render.
6. **Directive detection.** Keep `engineMeta.census.selectionMode = "directive"` and `engineMeta.method.METHOD_VERSION`; without them booking (`directiveMode`, `top39Pipeline.ts:2984`), re-price binding (`:2470`) and the renderer all fall back to legacy paths, and the renderer exits 2 for a directive-less slate with method records absent.
7. **`records` must exist for every analysed fixture** (including NO_BET ones): the renderer's no-bet section, `fixtureReports` count (V2-STATUS), learning (`candidates`), and closing-odds capture use them. The frozen file has 399 records for 399 events.
8. **Row/record agreement.** For each slate row there must be a PICK record whose `pick.type_key` equals the row `market` (or the label rule in 1.3), else booking falls back to the legacy label path and the renderer's "BOARD ROWS" audit names the mismatch.
9. **Under legs.** Slate rows with Under markets other than `under35`/`under45` fail `contractViolations`; slip legs of any Under market other than Under 3.5/4.5 are silently dropped by booking.
10. **Freshness/kickoff.** V2-KO fails a row whose kickoff is not strictly after the run cutoff (pipeline clock). Rows already started must not be shipped; `stillToPlay`/`bettableByUtc` are stamped by TS (`stampKickoffGateRow`), not needed from the engine.
11. **Nulls in printed fields** fail the renderer QC (`noPlaceholders`). Prefer omitting a key over writing `null` when the field is printed (slip entry `eventId`/`type_key`, `NOW`, `home`, `away`).
12. **Verifier/engine coupling.** The verifier derives its own picks from the sidecar; with a new `METHOD_VERSION` string it runs `SAFETY_ONLY` (no method DROPs, a visible alert). To keep full verification, either keep `2026-10-19.3` and the same method state sha, or replace the verifier (the planned Sonnet 5.5 verifier) and update `spawnVerifier` args and `parseVerifierOutput` (`engineSlate.ts:826`): required keys `mode` (string), `picks[]{eventId, verdict: PASS|DROP|SAFETY_ONLY, reasons[]}`, `summary{}`, `all_checks_pass` (bool), optional `alerts[]`, `NOW`, `slip_legs[]{slip,eventId,type_key,verdict,reasons}`; exit 0 only with `ALL CHECKS PASS` in stdout.
13. **CLI and exit codes.** Keep `--date --inputs --sidecar --now --out --analyst` and exit codes 0/2/3/4; stdout tail (4 KB) is quoted in failure alerts.
14. **Inputs file.** `--inputs` is the TS-written `inputs_<date>.json` (frozen example is 7 MB); its schema was not traced here (`UNTRACED`, out of scope: this spec covers outputs).

## 10. Untraced / limits of this spec

- `render_top39_html.py` legacy (non-directive) paths: not reached for seven-slip files, not traced.
- Renderer reads inside the full frozen `candidates[]`, `families`, `corners`, `lambda` blocks: only the keys proven by the fuzz are classified; the rest are "copy the frozen shape".
- `packages/runtime/test/*` contract tests (e.g. `slateContract.test.ts` golden snapshot) could not be run (no `node_modules` in the worktree); TS rules are from reading, schema rules from `jsonschema`, renderer rules from execution.
- `tools/oracle_verify/checks18.py`, `checks20.py`, `slips18.py`, `slips20.py` (retired eleven/thirteen slip paths) not traced.
- `apps/bot`, `apps/web` consumption of `top39_final` beyond the `slice(0,39)` found by grep.
