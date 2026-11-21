/** [v6 phase 2, Set 4] A hand-written ladder-v1 method file and contract fragment, built to the
 *  Phase 2 spec sections C and I: 13 base slips, rungs TOP3/5/10/20 (NONSENIOR TOP5/TOP10, MULTISCORE
 *  TOP2/3/5), MULTISCORE full shown but not booked, 53 codes. Every leg books the same simple market so
 *  the in-memory book can bind it. */

// biome-ignore lint/suspicious/noExplicitAny: loose fixture JSON
type Json = Record<string, any>;

export const LADDER_KINDS = [
  "TOP39",
  "PATTERN40",
  "BTTS_GG",
  "GOALS_ONLY",
  "CORNERS_OVER",
  "MORNING_KO",
  "EVENING_KO",
  "HALVES",
  "RESULTS",
  "MULTISCORE",
  "LOTTERY",
  "ODDS3",
  "NONSENIOR",
] as const;

/** The live ladder-v1 contract list: Pattern 40 retired 2026-11-17 (the method fixture above keeps it, as an older file would). */
export const LIVE_LADDER_KINDS = LADDER_KINDS.filter((k) => k !== "PATTERN40");

export const CORE_V1_KINDS = [
  "ELITE_BANKERS",
  "TOP39",
  "BTTS_GG",
  "GOALS_ONLY",
  "CORNERS_OVER",
  "MORNING_KO",
  "EVENING_KO",
  "HALVES",
  "RESULTS",
  "RANDOM_25",
  "LOWCONF",
];

const LABELS: Record<string, string> = {
  TOP39: "Top best 40",
  PATTERN40: "Pattern 40",
  BTTS_GG: "BTTS/GG",
  GOALS_ONLY: "Goals",
  CORNERS_OVER: "Corners",
  MORNING_KO: "Morning kickoffs",
  EVENING_KO: "Evening kickoffs",
  HALVES: "Halves",
  RESULTS: "Defence & Results",
  MULTISCORE: "Multiscore",
  LOTTERY: "Lottery — 40 legs",
  ODDS3: "3-odds",
  NONSENIOR: "Women's, youth & reserve",
};
const MAX_LEGS: Record<string, number> = {
  MULTISCORE: 40,
  LOTTERY: 40,
  ODDS3: 5,
  NONSENIOR: 40,
};
/** Full-slip leg counts. */
const SIZE: Record<string, number> = {
  TOP39: 40,
  PATTERN40: 35,
  BTTS_GG: 25,
  GOALS_ONLY: 30,
  CORNERS_OVER: 22,
  MORNING_KO: 21,
  EVENING_KO: 23,
  HALVES: 24,
  RESULTS: 21,
  MULTISCORE: 10,
  LOTTERY: 30,
  ODDS3: 4,
  NONSENIOR: 12,
};
export const RUNGS: Record<string, number[]> = {
  MULTISCORE: [2, 3, 5],
  LOTTERY: [],
  ODDS3: [],
  NONSENIOR: [5, 10],
};
const rungsOf = (k: string): number[] => RUNGS[k] ?? [3, 5, 10, 20];

/** The contract `slips` fragment of spec C. */
export function contractSlipsFragment(): Json {
  return {
    kinds: [...CORE_V1_KINDS],
    layout: "ladder-v1",
    kinds_by_layout: { "core-v1": [...CORE_V1_KINDS], "ladder-v1": [...LIVE_LADDER_KINDS] },
    labels: {
      MULTISCORE: "Multiscore",
      LOTTERY: "Lottery — 40 legs",
      ODDS3: "3-odds",
      NONSENIOR: "Women's, youth & reserve",
    },
    max_legs: MAX_LEGS,
  };
}

const KO = (i: number): string => `2026-11-20T${String(10 + (i % 10)).padStart(2, "0")}:00:00Z`;

function candidate(i: number): Json {
  const odds = 1.3 + (i % 7) * 0.05; // inside the 1.30-5.00 price band (owner 2026-11-21)
  return {
    type_key: "Over/Under Over 1.5",
    cat: "Over/Under",
    side: "Over 1.5",
    market_id: "ou_o15",
    cap_type: "Over/Under|total=1.5",
    contract_market_type: "over15",
    odds,
    fair: 0.7,
    p: 0.74,
    p_win: 0.74,
    p_push: i % 5 === 0 ? 0.08 : 0,
    p_notlose: i % 5 === 0 ? 0.82 : 0.74,
    q: 0.71,
    d: 0.78,
    r: 0.8,
    n_agree: 1,
    n_red: 1,
    value: 0.03,
    fair_odds: 1.35,
    flags: [
      { name: "recent rate", value: 0.8, line_breakeven: 0.7, agrees: true, red: false },
      { name: "h2h", value: 0.4, line_breakeven: 0.7, agrees: false, red: true },
    ],
    tier: "STRONG",
    book_as: {
      market_name: "Over/Under",
      specifier: "total=1.5",
      selection_desc: "Over 1.5",
      odds,
    },
  };
}

export function ladderMethod(): Json {
  const records: Json[] = [];
  for (let i = 1; i <= 40; i++) {
    const c = candidate(i);
    records.push({
      eventId: `sr:match:${i}`,
      home: `Home ${i}`,
      away: `Away ${i}`,
      league: "Test League",
      kickoff_utc: KO(i),
      status: "PICK",
      pick: { ...c, rank: { position: i } },
      candidates: [c],
    });
  }
  const slips: Json = {};
  const meta: Json = {};
  const order: string[] = [];
  const entry = (i: number): Json => ({
    eventId: `sr:match:${i}`,
    type_key: "Over/Under Over 1.5",
    odds: candidate(i).odds,
  });
  const maths = (legs: Json[]): Json => {
    const total = legs.reduce((a, l) => a * l.odds, 1);
    const pj = 0.74 ** legs.length;
    return {
      legs: legs.length,
      n_legs: legs.length,
      p_joint: pj,
      fair_joint: 0.7 ** legs.length,
      total_odds: total,
      avg_return: pj * total,
      avg_return_with_bonus: pj * total * 1.1,
      bonus_rate: legs.length >= 3 ? 0.1 : 0,
      bonus_multiplier: legs.length >= 3 ? 1.1 : 1,
      maths_source: "engine-v6",
      honest_note: `pays ~${total.toFixed(1)}x · wins about 1 day in ${Math.round(1 / pj)}`,
    };
  };
  for (const k of LADDER_KINDS) {
    const offset = k === "NONSENIOR" ? 20 : 0;
    const full = Array.from({ length: SIZE[k] as number }, (_, j) =>
      entry(((j + offset) % 40) + 1)
    );
    slips[k] = full;
    meta[k] = {
      label: LABELS[k],
      max_legs: MAX_LEGS[k] ?? 40,
      ...maths(full),
      description: `${LABELS[k]}: test slip`,
      reason: null,
      book_by_default: k !== "MULTISCORE" && k !== "LOTTERY",
      booked: k !== "MULTISCORE" && k !== "LOTTERY",
    };
    if (k !== "MULTISCORE") order.push(k);
    for (const n of rungsOf(k)) {
      const key = `${k}_TOP${n}`;
      slips[key] = full.slice(0, n);
      meta[key] = {
        label: `${LABELS[k]} (Top ${n})`,
        max_legs: n,
        ...maths(full.slice(0, n)),
        book_by_default: true,
        booked: true,
        derived_of: k,
        derived_rule: { first: n },
      };
      order.push(key);
    }
  }
  return {
    METHOD_VERSION: "2026-11-20.v6",
    NOW: "2026-11-20T05:49:00.000Z",
    engine: "hfpts",
    engineId: "hfpts",
    seven: true,
    method: { seven: true, slip_layout: "ladder-v1" },
    slip_layout: "ladder-v1",
    slip_order: order,
    slip_policy: {
      extra_kinds: ["PATTERN40", "MULTISCORE", "LOTTERY", "ODDS3", "NONSENIOR"],
      derived: { default: { TOP3: { first: 3 } } },
    },
    v6: { evidence_rule: "v6-interim-1", median_ko: "14:00" },
    analyst: { status: "off" },
    census: {},
    records,
    slips,
    slips_meta: meta,
  };
}

/** The keys a ladder-v1 day books (53 codes in all; MULTISCORE full is shown only, LOTTERY is not
 *  booked by default under decision 38). */
export function ladderCodeKeys(): string[] {
  return (ladderMethod().slip_order as string[]).slice();
}
