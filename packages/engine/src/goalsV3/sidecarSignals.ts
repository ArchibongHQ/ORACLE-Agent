/** [§6 — data-consumption audit 2026-10-03] Sidecar signals the scraper already
 *  fetches and the engine barely reads — exposed as named, PURE, fail-open
 *  derivations. Four of the nine plan rows land here; the other five live in
 *  files this session does not own (see the §6 report).
 *
 *  WHAT THIS IS NOT
 *  ----------------
 *  Nothing in this module is wired into a shipped probability or a stake. Every
 *  derivation is reachable only through `deriveSidecarSignals`, which is gated
 *  by `SIDECAR_SIGNALS_ENABLED` — **false by default**. This is INPUT work, not
 *  re-tuning: the golden board must not move while these exist. The gate exists
 *  so that turning them on is a deliberate, separately-reviewed act.
 *
 *  THE ROWS IMPLEMENTED HERE
 *  -------------------------
 *   1. `standings.d/played` → team draw propensity → a draw-probability sanity
 *      band (`drawSanityCheck`). Highest value of the four: draw probability is
 *      central to the DC/DNB families.
 *   2. `h2h.matches[].uts` → recency-weighted H2H with the plan's 6-year cut
 *      (`recencyWeightedH2H`).
 *   3. `congestion.<side>.next_days` → rotation-risk data weight
 *      (`rotationRiskWeight`).
 *   4. `venue.capacity` → HFA scaling tier, applied ONLY when no venue split
 *      exists (`deriveHfaScaling`).
 *
 *  Plus one honest negative: `deriveManagerChange` is implemented to its
 *  fail-open contract and CANNOT fire, because `positionHistory` is absent from
 *  the capture. Its test locks that absence in rather than asserting a fiction.
 *
 *  EVIDENCE
 *  --------
 *  Every threshold below is either (a) the plan's figure, quoted verbatim in
 *  the constant's comment, or (b) a number measured on the COMMITTED capture
 *      docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.reparsed.json.gz
 *  (224 events). Nothing is tuned to make a test pass. Where a plan threshold
 *  produces a near-useless signal on real data the module says so in the
 *  constant's own comment instead of moving the number.
 *
 *  Pure: no I/O, no clock (`asOf` is always passed in), never throws, never
 *  fabricates — an absent or unusable field yields `null`/`status`, never 0.
 */

/* ────────────────────────────────────────────────────────────────────────────
 * ROW 1 — team draw propensity (standings.d / standings.played) → draw sanity
 * ────────────────────────────────────────────────────────────────────────── */

/** Minimum season matches before a side's d/played is read as a rate.
 *
 *  NOT a plan figure — the plan specifies only `d/played`, with no sample floor.
 *  Derived from the data: at n=5 a draw rate can take 6 distinct values
 *  (d = 0…5 → 0/.20/.40/.60/.80/1.00), enough for the two halves of the band
 *  below to be separable; below n=5 the rate is quantised so coarsely that a
 *  0-draw side and a 1-draw-in-3 side can land on the same number. The floor is
 *  deliberately a DISCRIMINATION floor, not a precision target — the band width
 *  comes from `DRAW_SANITY_LEAGUE_DRAW_SD` and `wilsonHalfWidth`, not from here.
 *
 *  Cost on the capture (measured): keeps 197 of 247 usable side-slots (79.8%),
 *  and 97 of 224 fixtures with BOTH sides usable (43.3%). */
export const DRAW_PROPENSITY_MIN_PLAYED = 5;

/** Standard normal 95% quantile. Statistical constant, not a tuned threshold. */
export const DRAW_SANITY_Z = 1.96;

/** Half-width of the sanity band contributed by BETWEEN-LEAGUE variation in the
 *  draw rate — measured on the committed capture, NOT chosen.
 *
 *  Why this and not the fixture's own binomial error: pooling the capture's
 *  standings gives 2765 matches and a Wilson 95% half-width of only 0.0156, i.e.
 *  a ±1.6pt band. That is arithmetically correct and practically useless — it
 *  pools 40+ leagues whose true draw rates genuinely differ, so it would flag
 *  nearly every legitimately-drawn fixture. The real uncertainty is the SPREAD
 *  of league draw rates, not the noise of one pooled proportion.
 *
 *  Measured: per-league d/played over the capture, restricted to leagues with
 *  ≥5 usable side-slots (played ≥ `DRAW_PROPENSITY_MIN_PLAYED`) so each league's
 *  own rate is meaningful — 11 leagues, mean 0.2131, sample sd 0.0833, range
 *  0.0571 (Wiener Stadtliga) to 0.4074 (2nd Division). 0.0833 is that sd.
 *
 *  HOW OFTEN IT ACTUALLY MATTERS: across the 100 capture fixtures that clear the
 *  draw floor, this term is the LARGER of the two on exactly 1. The Wilson term
 *  only overtakes it around n ≈ 96 at a 23% draw rate (later for a low-draw
 *  team), and the season samples here have a median of 9 played. So in practice
 *  `drawSanityCheck` is a wide outlier screen — band half-widths across those
 *  100 fixtures run 0.0833 min / 0.1552 median / 0.2477 max — not a tight
 *  calibration check. That is the honest characterisation of the plan's row, and
 *  it is why the threshold was not loosened to manufacture a flag.
 *
 *  A caller with a better league-level estimate passes its own via
 *  `drawSanityCheck({ leagueDrawSd })`; this stays the documented default. */
export const DRAW_SANITY_LEAGUE_DRAW_SD = 0.0833;

/** One side's standings row, as the sidecar carries it
 *  (`stats.standings.home` / `.away`): {pos, points, played, gf, ga, w, d, l, diff}.
 *  All fields optional — the scraper's shape has drifted and this module must
 *  never assume a field exists. */
export interface StandingsRow {
  played?: number | null;
  d?: number | null;
  w?: number | null;
  l?: number | null;
  gf?: number | null;
  ga?: number | null;
  pos?: number | null;
  points?: number | null;
}

export type DrawPropensityStatus =
  /** d and played both finite, played ≥ DRAW_PROPENSITY_MIN_PLAYED. */
  | "ok"
  /** The block is missing entirely. */
  | "absent"
  /** Present but d or played is not a finite number. */
  | "malformed"
  /** played below the floor — a real row, too thin to read as a rate. */
  | "thin"
  /** played === 0: the scraper's zero-filled placeholder. NEVER 0/0. */
  | "no_matches_played";

export interface DrawPropensity {
  status: DrawPropensityStatus;
  /** d/played, or null unless status === "ok". Never 0 as a stand-in for absent. */
  drawRate: number | null;
  draws: number | null;
  played: number | null;
}

/** Draw propensity for ONE side. Pure, total, never throws.
 *
 *  `played === 0` is a distinct status, not a zero rate: the capture carries 1
 *  fully zero-filled standings row ({pos:9, points:0, played:0, …}) and reading
 *  it as "draws never" would manufacture a confident 0-draw signal out of a
 *  placeholder. */
export function deriveDrawPropensity(row: StandingsRow | null | undefined): DrawPropensity {
  if (!row || typeof row !== "object") {
    return { status: "absent", drawRate: null, draws: null, played: null };
  }
  const played = row.played;
  const draws = row.d;
  if (!Number.isFinite(played) || !Number.isFinite(draws)) {
    return { status: "malformed", drawRate: null, draws: null, played: null };
  }
  const p = played as number;
  const d = draws as number;
  if (p < 0 || d < 0) {
    return { status: "malformed", drawRate: null, draws: null, played: null };
  }
  if (p === 0) {
    return { status: "no_matches_played", drawRate: null, draws: null, played: 0 };
  }
  if (p < DRAW_PROPENSITY_MIN_PLAYED) {
    return { status: "thin", drawRate: null, draws: d, played: p };
  }
  return { status: "ok", drawRate: d / p, draws: d, played: p };
}

/** Pool both sides' draws and matches into one observed draw rate.
 *  `status` is "ok" only when the pool itself clears the floor — one thin side
 *  cannot drag a thick one below it, and pooling matches is what makes the
 *  pooled rate the right comparison target for a two-sided fixture. */
export function poolDrawPropensity(
  home: StandingsRow | null | undefined,
  away: StandingsRow | null | undefined
): DrawPropensity {
  const h = deriveDrawPropensity(home);
  const a = deriveDrawPropensity(away);
  const contribs = [h, a].filter((x) => x.status === "ok");
  if (contribs.length === 0) {
    // Report the most informative reason present rather than a bare "absent".
    const statuses = [h.status, a.status];
    const status: DrawPropensityStatus = statuses.includes("malformed")
      ? "malformed"
      : statuses.includes("no_matches_played")
        ? "no_matches_played"
        : statuses.includes("thin")
          ? "thin"
          : "absent";
    return { status, drawRate: null, draws: null, played: null };
  }
  const draws = contribs.reduce((s, x) => s + (x.draws as number), 0);
  const played = contribs.reduce((s, x) => s + (x.played as number), 0);
  return { status: "ok", drawRate: draws / played, draws, played };
}

/** Wilson score interval half-width for a proportion — the honest "how little
 *  does this sample actually say" term. Returns a finite number for any n ≥ 1;
 *  half-width → 0 as n → ∞, so it can only ever WIDEN the band, never close it. */
export function wilsonHalfWidth(successes: number, n: number, z: number): number {
  if (!Number.isFinite(n) || n <= 0) return Number.POSITIVE_INFINITY;
  const p = successes / n;
  const denom = 1 + (z * z) / n;
  const spread = (p * (1 - p)) / n + (z * z) / (4 * n * n);
  return (z * Math.sqrt(Math.max(0, spread))) / denom;
}

export type DrawSanityStatus = "ok" | "no_standings" | "thin_standings" | "bad_probability";

export interface DrawSanityResult {
  status: DrawSanityStatus;
  /** Pooled observed draw rate from the standings, or null when unusable. */
  observedDrawRate: number | null;
  /** The half-width actually used = max(league sd, Wilson half-width). */
  halfWidth: number | null;
  bandLow: number | null;
  bandHigh: number | null;
  /** observed − model, in probability points (null unless status === "ok"). */
  deltaPoints: number | null;
  /** True only when the model sits strictly outside the band. A SANITY signal
   *  for the report and the V-harness — it is not, by itself, a veto. */
  outsideBand: boolean;
}

export interface DrawSanityInput {
  home: StandingsRow | null | undefined;
  away: StandingsRow | null | undefined;
  /** The model's own P(draw). Must be a real probability; anything outside
   *  (0,1) is rejected rather than clamped (same R10 discipline as
   *  `normaliseScoringSide` in marketsV3/dataConsumption.ts). */
  modelDrawProb: number | null | undefined;
  /** Override for the between-league spread term; defaults to the measured
   *  `DRAW_SANITY_LEAGUE_DRAW_SD`. */
  leagueDrawSd?: number;
}

/** Is the model's P(draw) inside the range the standings data cannot rule out?
 *
 *  The question is deliberately NOT "does the model match the observed rate" —
 *  the observed rate is itself a noisy estimate over a handful of matches, and a
 *  team is under no obligation to draw at its season rate in one fixture. The
 *  question is the weaker, still-useful one: does the model's draw probability
 *  fall inside a band that a plausible league draw rate could produce?
 *
 *  band = observedDrawRate ± max(leagueDrawSd, Wilson half-width).
 *
 *  Statuses are distinguished so a caller can tell "no evidence" from
 *  "evidence, and the model is outside it" — collapsing those is how a sanity
 *  check gets wired into a veto it was never designed for. */
export function drawSanityCheck(input: DrawSanityInput): DrawSanityResult {
  const p = input.modelDrawProb;
  const pooled = poolDrawPropensity(input.home, input.away);
  if (!Number.isFinite(p) || (p as number) <= 0 || (p as number) >= 1) {
    return {
      status: "bad_probability",
      observedDrawRate: pooled.drawRate,
      halfWidth: null,
      bandLow: null,
      bandHigh: null,
      deltaPoints: null,
      outsideBand: false,
    };
  }
  if (pooled.status !== "ok" || pooled.drawRate === null) {
    return {
      status: pooled.status === "thin" ? "thin_standings" : "no_standings",
      observedDrawRate: null,
      halfWidth: null,
      bandLow: null,
      bandHigh: null,
      deltaPoints: null,
      outsideBand: false,
    };
  }
  const leagueSd = Number.isFinite(input.leagueDrawSd)
    ? Math.abs(input.leagueDrawSd as number)
    : DRAW_SANITY_LEAGUE_DRAW_SD;
  const hw = Math.max(
    leagueSd,
    wilsonHalfWidth(pooled.draws as number, pooled.played as number, DRAW_SANITY_Z)
  );
  const rate = pooled.drawRate;
  const bandLow = Math.max(0, rate - hw);
  const bandHigh = Math.min(1, rate + hw);
  const model = p as number;
  return {
    status: "ok",
    observedDrawRate: rate,
    halfWidth: hw,
    bandLow,
    bandHigh,
    deltaPoints: (rate - model) * 100,
    outsideBand: model < bandLow || model > bandHigh,
  };
}

/* ────────────────────────────────────────────────────────────────────────────
 * ROW 2 — recency-weighted H2H (h2h.matches[].uts, plan's 6-year cut)
 * ────────────────────────────────────────────────────────────────────────── */

/** A meeting older than this is ignored outright.
 *
 *  THE PLAN'S FIGURE, quoted: "recency-weighted H2H (a meeting older than 6
 *  years ignored)". Not measured, not tuned.
 *
 *  It is load-bearing on this feed: the capture's 995 meetings run from
 *  01/02/06 to 31/10/25 — a median age of 2.42y but a p90 of 12.33y. Restricted
 *  to meetings that actually belong to the fixture, the 6-year cut drops 210 of
 *  889 (23.6%) and empties 59 of the 180 h2h fixtures outright. */
export const H2H_MAX_AGE_YEARS = 6;

/** Meetings required before the recency-weighted result is reported as usable.
 *
 *  NOT a plan figure — the plan gives the age cut but no sample floor. Cited
 *  precedent: marketsV3/dataConsumption.ts's H2H-overs confluence indicator gates
 *  on n ≥ 3 with the note "a single 4-3 meeting is not evidence (mirrors the
 *  MIN_H2H_SAMPLE discipline used for H2H win-share elsewhere)". This module
 *  applies the same n ≥ 3 discipline to the recency-weighted form rather than
 *  inventing a second, looser rule.
 *
 *  Cost on the capture: of the 180 fixtures carrying an h2h block (44 more carry
 *  none), the 6-year cut leaves ≥1 meeting on 171, ≥3 on 100 and 0 on 9. */
export const H2H_MIN_MEETINGS = 3;

const MS_PER_YEAR = 365.25 * 24 * 60 * 60 * 1000;

/** One meeting as the sidecar carries it. `uts` is the Unix-second stamp; the
 *  `date` string is DD/MM/YY and is NOT parsed (4 of 995 stamps disagree with
 *  their own date string by more than a day on this capture — the numeric stamp
 *  is the reliable one, the string is not). */
export interface H2hMeeting {
  uts?: number | null;
  date?: string | null;
  home_team?: string | null;
  away_team?: string | null;
  home_goals?: number | null;
  away_goals?: number | null;
  winner?: string | null;
}

export type H2hRecencyStatus =
  | "ok"
  /** No h2h block, or an empty meeting list. */
  | "no_meetings"
  /** Meetings exist but none carried both a usable stamp and a usable score. */
  | "no_dated_meetings"
  /** Dated meetings exist, and every one of them is older than the window. */
  | "all_too_old"
  /** Inside the window but below H2H_MIN_MEETINGS. */
  | "too_thin"
  /** `fixtureHomeTeam` was supplied but the meetings name neither fixture side
   *  under exact string equality, so there was nothing left to attribute. THIS
   *  IS THE FEED'S NORMAL STATE, not a caller mistake — see
   *  `H2hAttribution`. Reported separately from `too_thin` precisely so the two
   *  are never confused: `too_thin` means the data was thin, `unattributed`
   *  means the data could not be matched to the fixture. */
  | "unattributed";

/** How a meeting was attributed to the fixture's home side.
 *
 *  `by_meeting_home` — no name was passed, so a win was counted whenever
 *    `home_goals > away_goals`, i.e. whoever was at HOME in that meeting. THE
 *    DEFAULT, and the only mode the capture supports today.
 *  `by_team_name` — the caller passed `fixtureHomeTeam` using the SAME spelling
 *    the sidecar uses inside `h2h.matches`. Correct in principle, rarely
 *    reachable in practice.
 *
 *  WHY THE DEFAULT IS THE WEAKER-LOOKING ONE: the sidecar spells the same club
 *  differently in the two places. Measured on the committed capture, only 206 of
 *  995 meetings (20.7%) name both of the fixture's teams exactly, and 136 of the
 *  180 fixtures carrying an h2h block (75.6%) have NO exactly-matching meeting
 *  at all — `Al Ain FC v Ajman Club` lists its meetings as "Al Ain"/"Ajman",
 *  `China PR v Palestine` as "China"/"Palestine", `Club Deportivo Eldense v Real
 *  Oviedo` as "Eldense"/"Oviedo". Applying the n ≥ H2H_MIN_MEETINGS floor on
 *  top of the 6-year cut, 100 fixtures would qualify and exact naming leaves 19
 *  of them. So `fixtureHomeTeam` is for a caller that has ALREADY normalised
 *  names (the adapter's team resolver) — never for one that forwards the
 *  fixture's own `home` string. */
export type H2hAttribution = "by_team_name" | "by_meeting_home";

export interface RecencyWeightedH2H {
  status: H2hRecencyStatus;
  attribution: H2hAttribution;
  /** Meetings inside the H2H_MAX_AGE_YEARS window with a usable stamp + score. */
  meetingsInWindow: number;
  /** Meetings dropped for being older than the window (informational). */
  meetingsTooOld: number;
  /** Meetings dropped for a missing/!finite stamp or score — a FEED defect. */
  meetingsUnusable: number;
  /** Meetings dropped because their team names matched neither fixture side — a
   *  NAME defect. Always 0 in `by_meeting_home` mode. Kept apart from
   *  `meetingsUnusable` because the remedy is a team resolver, not a fix to the
   *  scraper, and conflating them sends triaging in the wrong direction. */
  meetingsUnattributed: number;
  /** Σ weight over the window. Each weight ≤ 1, so this is ≤ meetingsInWindow
   *  and > 0 whenever status === "ok". */
  weightTotal: number;
  /** Recency-weighted win share for the side this function attributes to — in
   *  `by_meeting_home` mode that is the MEETING's home side, not the fixture's.
   *  Read `attribution` before using it. */
  homeWinShare: number | null;
  /** Unweighted home-win share over the SAME window — the number this
   *  derivation exists to improve on. Equal to `homeWinShare` only when every
   *  surviving meeting carries the same weight. */
  homeWinShareUnweighted: number | null;
  /** Recency-weighted draw share, in [0,1]. Draws are venue-symmetric, so this
   *  figure is identical in both attribution modes. */
  drawShare: number | null;
  /** Unweighted draw share over the same window — the before/after counterpart
   *  of `drawShare`, so a caller can see what the recency weighting actually
   *  did rather than taking it on trust. */
  drawShareUnweighted: number | null;
  /** Oldest surviving meeting's age in years, for the report line. */
  oldestAgeYears: number | null;
}

export interface H2hRecencyOptions {
  /** The fixture's HOME side, spelled EXACTLY as `h2h.matches[].home_team` /
   *  `away_team` spell it — NOT as the fixture's own `home` field, which the
   *  sidecar spells differently (the measured cost is spelled out on
   *  `H2hAttribution`). Supplying it switches attribution to `by_team_name`; a
   *  meeting naming neither side under exact equality is DROPPED as
   *  unattributed, never guessed at. Omit it and the function falls back to
   *  meeting-home attribution, which is what the capture supports today. */
  fixtureHomeTeam?: string | null;
}

/** Recency-weight a fixture's head-to-head meetings, dropping the ones the
 *  plan says to ignore.
 *
 *  The weight is LINEAR IN AGE, `1 − ageYears / H2H_MAX_AGE_YEARS`, floored at 0
 *  — chosen so the function has exactly ONE free parameter, and that parameter
 *  is the plan's own 6. An exponential half-life would need a second number the
 *  plan does not supply; inventing one would be a tuned constant pretending to
 *  be a spec.
 *
 *  `meetings` is taken as already scoped to THIS fixture's two teams, but that
 *  assumption is not free and this function is built to SHOW when it is wrong:
 *  in `by_team_name` mode a meeting naming neither fixture side is counted in
 *  `meetingsUnattributed` and, if it leaves too little to weigh, the status
 *  becomes `unattributed` rather than `too_thin`. Scoping the list to the
 *  fixture needs a team-name normaliser (the sidecar spells clubs differently
 *  inside `h2h.matches` than in the fixture's own `home`/`away` fields — see
 *  `H2hAttribution` for the measured 206/995), and a normaliser belongs to the
 *  adapter's team resolver, not in a weighting function.
 *
 *  Fail-open and total: a missing block, an undateable block, a block whose
 *  every meeting is older than the window, and too few surviving meetings each
 *  get their OWN status with `null` rates — never a fabricated 0.5 "evenly
 *  split", and never a 0 rate standing in for "no data". */
export function recencyWeightedH2H(
  meetings: readonly H2hMeeting[] | null | undefined,
  asOf: number,
  opts: H2hRecencyOptions = {}
): RecencyWeightedH2H {
  const wantTeam = typeof opts.fixtureHomeTeam === "string" ? opts.fixtureHomeTeam : null;
  const attribution: H2hAttribution = wantTeam === null ? "by_meeting_home" : "by_team_name";
  const blank = (
    status: H2hRecencyStatus,
    extra: Partial<RecencyWeightedH2H> = {}
  ): RecencyWeightedH2H => ({
    status,
    attribution,
    meetingsInWindow: 0,
    meetingsTooOld: 0,
    meetingsUnusable: 0,
    meetingsUnattributed: 0,
    weightTotal: 0,
    homeWinShare: null,
    homeWinShareUnweighted: null,
    drawShare: null,
    drawShareUnweighted: null,
    oldestAgeYears: null,
    ...extra,
  });

  if (!Array.isArray(meetings) || meetings.length === 0) {
    return blank("no_meetings");
  }
  let tooOld = 0;
  let unusable = 0;
  let unattributed = 0;
  let inWindow = 0;
  let weightTotal = 0;
  let homeWinsW = 0;
  let drawsW = 0;
  let homeWinsRaw = 0;
  let drawsRaw = 0;
  let oldest = 0;

  for (const m of meetings) {
    if (!m || typeof m !== "object") {
      unusable++;
      continue;
    }
    const hg = m.home_goals;
    const ag = m.away_goals;
    if (!Number.isFinite(hg) || !Number.isFinite(ag)) {
      unusable++;
      continue;
    }
    const uts = m.uts;
    if (!Number.isFinite(uts)) {
      unusable++;
      continue;
    }
    const ageYears = (asOf - (uts as number) * 1000) / MS_PER_YEAR;
    if (ageYears >= H2H_MAX_AGE_YEARS) {
      tooOld++;
      continue;
    }
    // A stamp in the FUTURE is a data defect, not a very fresh meeting: weight
    // it 0 rather than let it dominate the average.
    const w = ageYears <= 0 ? 0 : 1 - ageYears / H2H_MAX_AGE_YEARS;
    if (w <= 0) {
      tooOld++;
      continue;
    }
    const h = hg as number;
    const a = ag as number;
    // `[mine, theirs]` = the attributed side's goals and the opponent's, in that
    // order. Null when the meeting names neither fixture side under exact
    // equality — counted and dropped, never re-attributed to the meeting's home
    // side, which is the mistake the second tuple slot exists to prevent.
    const sides: [number, number] | null = ((): [number, number] | null => {
      if (wantTeam === null) return [h, a]; // by_meeting_home
      if (m.home_team === wantTeam) return [h, a];
      if (m.away_team === wantTeam) return [a, h];
      return null;
    })();
    if (sides === null) {
      unattributed++;
      continue;
    }
    const [mine, theirs] = sides;
    if (mine > theirs) {
      homeWinsW += w;
      homeWinsRaw++;
    } else if (mine === theirs) {
      drawsW += w;
      drawsRaw++;
    }
    inWindow++;
    weightTotal += w;
    oldest = Math.max(oldest, ageYears);
  }

  // The tally block: one object, so every status path reports the same three
  // drop counters and none of them can quietly go missing on a new branch.
  const tally = {
    meetingsInWindow: inWindow,
    meetingsTooOld: tooOld,
    meetingsUnusable: unusable,
    meetingsUnattributed: unattributed,
  };

  if (inWindow === 0) {
    // Three distinct "nothing survived" causes, kept apart because each sends
    // triaging somewhere different: the feed was stale, the feed was undated,
    // or the caller's team name did not match the meetings.
    const status: H2hRecencyStatus =
      unattributed > 0 ? "unattributed" : tooOld > 0 ? "all_too_old" : "no_dated_meetings";
    return blank(status, tally);
  }
  if (inWindow < H2H_MIN_MEETINGS) {
    return blank(unattributed > 0 ? "unattributed" : "too_thin", {
      ...tally,
      oldestAgeYears: oldest,
    });
  }
  return {
    status: "ok",
    attribution,
    ...tally,
    weightTotal,
    homeWinShare: weightTotal > 0 ? homeWinsW / weightTotal : null,
    homeWinShareUnweighted: inWindow > 0 ? homeWinsRaw / inWindow : null,
    drawShare: weightTotal > 0 ? drawsW / weightTotal : null,
    drawShareUnweighted: inWindow > 0 ? drawsRaw / inWindow : null,
    oldestAgeYears: oldest,
  };
}

/* ────────────────────────────────────────────────────────────────────────────
 * ROW 3 — rotation risk (congestion.<side>.next_days) → data weight
 * ────────────────────────────────────────────────────────────────────────── */

/** "a big match within 3 days ⇒ ×0.5 data weight for that side".
 *
 *  THE PLAN'S FIGURE, quoted. NOT re-tuned — and note what the capture says
 *  about it: across 304 populated side-slots `next_days` has a MINIMUM of
 *  exactly 3.0 and ZERO values below it. A "≤ 3 day" window on this feed can
 *  therefore only ever catch the 3.00–3.99 band; it cannot distinguish a squad
 *  playing on one day's rest from one playing on three. It fires on 11 of 224
 *  fixtures (4.9%). Real, but thin, and coarser than the plan's wording
 *  implies. Kept at the plan's number because the capture gives no basis to move
 *  it and a threshold is not a fitting parameter. */
export const ROTATION_RISK_WINDOW_DAYS = 3;

/** THE PLAN'S FIGURE, quoted: "×0.5 data weight for that side". */
export const ROTATION_RISK_DATA_WEIGHT = 0.5;

/** Weight applied to ONE side's data when it has a big match inside
 *  ROTATION_RISK_WINDOW_DAYS. 1.0 means "no rotation risk observed" — which
 *  includes "we have no data", because absent ≠ clean (fail-open: an absent
 *  `next_days` must not silently vouch for a side's freshness).
 *
 *  Named rather than inlined at the call site so the weight and its trigger can
 *  never drift apart, and so a caller can read the 0.5 without a grep. */
export function rotationRiskWeight(nextDays: number | null | undefined): number {
  if (!Number.isFinite(nextDays)) return 1;
  return (nextDays as number) <= ROTATION_RISK_WINDOW_DAYS ? ROTATION_RISK_DATA_WEIGHT : 1;
}

export interface RotationRisk {
  /** True only when a finite next_days actually tripped the window. */
  atRisk: boolean;
  /** The raw field, or null when absent — a caller reporting on this must be
   *  able to say "unknown", not "fine". */
  nextDays: number | null;
  /** Weight for this side's data. Always defined; 1.0 when unknown. */
  dataWeight: number;
}

/** The flag plus the weight in one call, so the report line and the number can
 *  never disagree. `atRisk: false` with `nextDays: null` means "no data". */
export function deriveRotationRisk(nextDays: number | null | undefined): RotationRisk {
  const has = Number.isFinite(nextDays);
  return {
    atRisk: has && (nextDays as number) <= ROTATION_RISK_WINDOW_DAYS,
    nextDays: has ? (nextDays as number) : null,
    dataWeight: rotationRiskWeight(nextDays),
  };
}

/* ────────────────────────────────────────────────────────────────────────────
 * ROW 4 — venue HFA scaling tier (venue.capacity), only when no venue split
 * ────────────────────────────────────────────────────────────────────────── */

/** Upper bound (inclusive) of the SMALL tier. THE PLAN'S FIGURE, quoted:
 *  "≤5k: ×1.06". */
export const HFA_SMALL_MAX_CAPACITY = 5_000;

/** Upper bound (inclusive) of the MEDIUM tier. THE PLAN'S FIGURE, quoted:
 *  "5–20k: ×1.10". */
export const HFA_MEDIUM_MAX_CAPACITY = 20_000;

/** THE PLAN'S FIGURE, quoted: "(≤5k: ×1.06, 5–20k: ×1.10, >20k: ×1.12)". */
export const HFA_MULTIPLIER = {
  small: 1.06,
  medium: 1.1,
  large: 1.12,
} as const;

export type HfaTier = keyof typeof HFA_MULTIPLIER;

/** Tier for a stadium capacity, or null when the capacity is unusable.
 *
 *  Note on the plan's boundary wording: "≤5k … 5–20k" reads as overlapping at
 *  exactly 5000. Resolved by taking each tier's bound as INCLUSIVE of its own
 *  number and the next tier as strictly greater, so 5000 → small and 20000 →
 *  medium. Both readings are defensible; this one is stated rather than
 *  accidental, and the boundary values are pinned by tests.
 *
 *  Data check that all three tiers are reachable on this feed (measured): of 124
 *  populated capacities, 39 ≤ 5k, 53 in 5k–20k, 32 > 20k. */
export function venueHfaTier(capacity: number | null | undefined): HfaTier | null {
  if (!Number.isFinite(capacity)) return null;
  const c = capacity as number;
  if (c < 0) return null;
  if (c <= HFA_SMALL_MAX_CAPACITY) return "small";
  if (c <= HFA_MEDIUM_MAX_CAPACITY) return "medium";
  return "large";
}

export interface HfaScalingInput {
  /** Stadium capacity. Accepts the STRING form too: the capture carries it both
   *  ways — `stats.venue.capacity` is a number (124/224) and
   *  `stats.teamProfiles.home.stadium.capacity` is a STRING like "8000"
   *  (112/224). Coercion happens here so the caller cannot get it wrong. */
  capacity: number | string | null | undefined;
  /** Does the feed carry a home/away VENUE SPLIT for this fixture? The plan
   *  gates the tier on "when no venue split exists". Measured on the capture:
   *  no venue-split aggregate exists — `stats.venue` has exactly four keys
   *  (name, city, country, capacity) and no other block carries one — so today
   *  the condition is always true. The flag is still explicit rather than
   *  assumed, so the tier cannot start applying behind a future split's back. */
  venueSplitPresent: boolean;
}

export interface HfaScaling {
  applies: boolean;
  tier: HfaTier | null;
  /** 1.0 whenever the tier does not apply — a caller can multiply blindly. */
  multiplier: number;
  reason: "applied" | "venue_split_exists" | "no_capacity" | "bad_capacity";
}

/** The HFA tier multiplier, or 1.0 with a stated reason for why not.
 *
 *  Applies ONLY when `venueSplitPresent` is false. When a venue split exists the
 *  split already measures the effect directly and a capacity proxy would be
 *  double-counting it. */
export function deriveHfaScaling(input: HfaScalingInput): HfaScaling {
  if (input.venueSplitPresent) {
    return { applies: false, tier: null, multiplier: 1, reason: "venue_split_exists" };
  }
  const raw = input.capacity;
  const n =
    typeof raw === "number"
      ? raw
      : typeof raw === "string" && raw.trim() !== ""
        ? Number(raw)
        : Number.NaN;
  if (raw == null || (typeof raw === "string" && raw.trim() === "")) {
    return { applies: false, tier: null, multiplier: 1, reason: "no_capacity" };
  }
  const tier = venueHfaTier(n);
  if (tier === null) {
    return { applies: false, tier: null, multiplier: 1, reason: "bad_capacity" };
  }
  return { applies: true, tier, multiplier: HFA_MULTIPLIER[tier], reason: "applied" };
}

/* ────────────────────────────────────────────────────────────────────────────
 * ROW 5 — manager change in the last 30 days: implemented, and CANNOT fire
 * ────────────────────────────────────────────────────────────────────────── */

/** "manager change in the last 30 days" — THE PLAN'S FIGURE, quoted. */
export const MANAGER_CHANGE_WINDOW_DAYS = 30;

/** What `deriveManagerChange` needs and the capture does not have. The plan's
 *  row is "`teamProfiles.manager` + `positionHistory`"; `positionHistory` (or
 *  any spelling of it) is ABSENT from all 224 events at every depth — measured,
 *  not inferred. `manager` itself is present on 141 home / 129 away sides, but
 *  it is a bare name string with no tenure date, and the capture spans a single
 *  day, so a change cannot be dated from it either. */
export const MANAGER_CHANGE_SOURCE_FIELDS = ["positionHistory", "position_history"] as const;

export interface TeamProfileRow {
  manager?: string | null;
  /** Intentionally typed as unknown: the field the plan names is not in the
   *  capture, so there is no verified shape to declare. Callers may pass one
   *  when the scraper starts delivering it; until then it is unreachable. */
  positionHistory?: unknown;
}

export type ManagerChangeStatus =
  /** History present and a change inside the window was found. Unreachable on
   *  today's feed; exists so the contract is complete, not speculative. */
  | "changed"
  /** History present, no change inside the window. */
  | "unchanged"
  /** No history field at all — the feed's actual state. Not "unchanged": there
   *  is no evidence either way. */
  | "no_history"
  /** History present but not parseable into dated entries. Never guessed at. */
  | "unparseable_history";

export interface ManagerChange {
  status: ManagerChangeStatus;
  /** True ONLY on status "changed". */
  changed: boolean;
  manager: string | null;
  /** Days since the change when one was found; null otherwise. */
  daysSinceChange: number | null;
}

/** Derive the manager-change flag.
 *
 *  DATED, on purpose. A bare "the manager's name is not the one we expected"
 *  comparison is not the plan's signal and would be a different (and much
 *  noisier) claim: it fires on every rename, transliteration and "Caretaker"
 *  suffix. This takes the history's own dates.
 *
 *  `history` is duck-typed as `{ changedAt?: string | number }` — a string
 *  parsed as an ISO date, a number read as epoch MILLISECONDS (the module never
 *  guesses seconds-vs-millis on a bare number: an epoch-seconds stamp read as
 *  millis lands in 1970 and would read as a 56-year-old tenure). Anything else,
 *  including the absent field the feed actually sends, yields
 *  `status: "no_history"` or `"unparseable_history"` — never a fabricated 0.
 *
 *  The test suite pins that the capture cannot produce "changed": that is the
 *  point of shipping this function. */
export function deriveManagerChange(
  row: TeamProfileRow | null | undefined,
  asOf: number
): ManagerChange {
  if (!row || typeof row !== "object") {
    return { status: "no_history", changed: false, manager: null, daysSinceChange: null };
  }
  const manager = typeof row.manager === "string" && row.manager.trim() !== "" ? row.manager : null;
  const raw = (row as Record<string, unknown>).positionHistory;
  if (raw == null) {
    return { status: "no_history", changed: false, manager, daysSinceChange: null };
  }
  const changedAtMs = (() => {
    if (typeof raw === "string") {
      const t = Date.parse(raw);
      return Number.isFinite(t) ? t : null;
    }
    if (typeof raw === "object" && raw !== null) {
      const v = (raw as Record<string, unknown>).changedAt;
      if (typeof v === "number" && Number.isFinite(v)) return v;
      if (typeof v === "string") {
        const t = Date.parse(v);
        return Number.isFinite(t) ? t : null;
      }
    }
    return null;
  })();
  if (changedAtMs === null) {
    return { status: "unparseable_history", changed: false, manager, daysSinceChange: null };
  }
  const days = (asOf - changedAtMs) / (24 * 60 * 60 * 1000);
  if (days < 0) {
    // A future change date is a clock/feed defect. Report it as unchanged-with-
    // no age rather than as a change inside the window.
    return { status: "unchanged", changed: false, manager, daysSinceChange: null };
  }
  if (days <= MANAGER_CHANGE_WINDOW_DAYS) {
    return { status: "changed", changed: true, manager, daysSinceChange: days };
  }
  return { status: "unchanged", changed: false, manager, daysSinceChange: days };
}

/* ────────────────────────────────────────────────────────────────────────────
 * THE GATE — every row above is OFF by default
 * ────────────────────────────────────────────────────────────────────────── */

/** THE MASTER FLAG. FALSE = none of the derivations in this module can reach a
 *  shipped probability or a stake.
 *
 *  Why it exists and why it ships off: these are new INPUTS to signals that
 *  already move money (draw sanity feeds the DC/DNB families; the HFA tier
 *  scales a λ; rotation risk scales a data weight). Turning a new input on is a
 *  re-tuning act with a board consequence, and it must be a separate, measured,
 *  separately-signed-off decision — not a side effect of the row being
 *  implemented. With this false, `deriveSidecarSignals` returns the inert object
 *  and the golden board is byte-identical, which the §6 test asserts. */
export const SIDECAR_SIGNALS_ENABLED = false;

export interface SidecarSignalsInput {
  homeStandings?: StandingsRow | null;
  awayStandings?: StandingsRow | null;
  modelDrawProb?: number | null;
  h2hMeetings?: readonly H2hMeeting[] | null;
  /** The fixture's home side, as the sidecar spells it — required for correct
   *  H2H attribution (see `H2hRecencyOptions.fixtureHomeTeam`). */
  fixtureHomeTeam?: string | null;
  homeNextDays?: number | null;
  awayNextDays?: number | null;
  venueCapacity?: number | string | null;
  venueSplitPresent?: boolean;
  homeProfile?: TeamProfileRow | null;
  awayProfile?: TeamProfileRow | null;
  /** Injected, never read from a clock, so every derivation is reproducible. */
  asOf: number;
}

export interface SidecarSignals {
  /** Always present so a caller can branch on the gate instead of on undefined. */
  enabled: boolean;
  drawSanity: DrawSanityResult | null;
  h2h: RecencyWeightedH2H | null;
  rotation: { home: RotationRisk; away: RotationRisk } | null;
  hfa: HfaScaling | null;
  managerChange: { home: ManagerChange; away: ManagerChange } | null;
}

/** The inert shape. Exported so the disabled path is a single tested object
 *  rather than seven `null`s a caller could each read differently. */
export function inertSidecarSignals(): SidecarSignals {
  return {
    enabled: false,
    drawSanity: null,
    h2h: null,
    rotation: null,
    hfa: null,
    managerChange: null,
  };
}

/** Single entry point for every row in this module. With
 *  `SIDECAR_SIGNALS_ENABLED === false` it returns `inertSidecarSignals()`
 *  unconditionally — the gate is checked FIRST and no derivation runs, so
 *  turning it on later cannot be half-wired. */
export function deriveSidecarSignals(input: SidecarSignalsInput): SidecarSignals {
  if (!SIDECAR_SIGNALS_ENABLED) return inertSidecarSignals();
  return {
    enabled: true,
    drawSanity: drawSanityCheck({
      home: input.homeStandings,
      away: input.awayStandings,
      modelDrawProb: input.modelDrawProb,
    }),
    h2h: recencyWeightedH2H(input.h2hMeetings, input.asOf, {
      fixtureHomeTeam: input.fixtureHomeTeam,
    }),
    rotation: {
      home: deriveRotationRisk(input.homeNextDays),
      away: deriveRotationRisk(input.awayNextDays),
    },
    hfa: deriveHfaScaling({
      capacity: input.venueCapacity,
      venueSplitPresent: input.venueSplitPresent === true,
    }),
    managerChange: {
      home: deriveManagerChange(input.homeProfile, input.asOf),
      away: deriveManagerChange(input.awayProfile, input.asOf),
    },
  };
}
