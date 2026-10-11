/** [2026-09-10 — Phase D diagnostic] Runs the REAL engine over the LIVE
 *  09-09 sidecar (first card with Phase-A granular data: recentCorners 186/200,
 *  recentGoals 193/200, possessionValue 135/200) and reports:
 *    1. statuses; 2. confluence distributions (goal/corner/fh);
 *    3. family mix of the SHIPPED slate (the 09-08 card was 19/31 Double
 *    Chance — the owner's directive says goals/corners/HT markets where the
 *    data supports); 4. seat-firing counts.
 *  Pinned to ORACLE_NOW_UTC=2026-09-09T06:00Z so pre-match gating treats the
 *  card as it looked at delivery time. */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { deriveDataConsumption, runOracleBetMarketEngine } from "@oracle/engine";
import { describe, it } from "vitest";

type AnyObj = Record<string, unknown>;

const ROOT = join(__dirname, "..", "..", "..");
const SIDE = join(ROOT, ".tmp", "fixtures", "sportybet_today.json");

// The live-sidecar diagnostic depends on a scraped card being present — on CI
// machines without .tmp/fixtures the whole suite is skipped, never a failure.
let hasSidecar = false;
try {
  const { existsSync } = require("node:fs");
  hasSidecar = existsSync(SIDE);
} catch {
  hasSidecar = false;
}

function loadFixtures(): AnyObj[] {
  const raw = JSON.parse(readFileSync(SIDE, "utf8")) as { events?: AnyObj[] };
  const out: AnyObj[] = [];
  for (const ev of raw.events ?? []) {
    const home = typeof ev.home === "string" ? ev.home : "";
    const away = typeof ev.away === "string" ? ev.away : "";
    const eventId = typeof ev.eventId === "string" ? ev.eventId : "";
    if (!home || !away || !eventId) continue;
    const stats: AnyObj = { ...((ev.stats as AnyObj) ?? {}) };
    for (const k of ["xg", "availability", "weather", "referee", "liveInjuries"]) {
      if (ev[k] != null) stats[k] = ev[k];
    }
    const standings = (ev.stats as AnyObj | undefined)?.["standings"] as
      | { home?: { played?: number }; away?: { played?: number } }
      | undefined;
    out.push({
      home,
      away,
      league: (ev.league as string) ?? "",
      kickoffUtc: (ev.kickoff_utc as string) ?? "",
      eventId,
      marketCount: ev.marketCount ?? 0,
      odds: ev.odds ?? null,
      nHome: typeof standings?.home?.played === "number" ? standings.home.played : undefined,
      nAway: typeof standings?.away?.played === "number" ? standings.away.played : undefined,
      stats,
      statscoverage: ev.statscoverage ?? null,
      // [2026-09-10 Phase D diag] Mirror toOracleEngineFixture's
      // `rawScraped: detail` — deriveDataConsumption reads fx.rawScraped.stats
      // for the confluence signals. Omitting it made goal/corner/fh confluence
      // all 0 even though the sidecar carries recentCorners/recentGoals/
      // recentMatchDetails on 186–193/200 fixtures.
      rawScraped: {
        eventId,
        ...(ev.odds != null ? { odds: ev.odds } : {}),
        ...(stats != null ? { stats } : {}),
        ...(ev.statscoverage != null ? { statscoverage: ev.statscoverage } : {}),
      },
    });
  }
  return out;
}

function familyOf(mt: string): string {
  if (/^corners_/.test(mt)) return "corners";
  if (/^fh_|^ht_/.test(mt)) return "ht_fh";
  if (/^over|^under|^ou/.test(mt)) return "goals_ou";
  if (/^btts|^gg/.test(mt)) return "btts";
  if (/^ah_/.test(mt)) return "asian_handicap";
  if (/^dnb/.test(mt)) return "dnb";
  if (/^dc_|or_/.test(mt)) return "double_chance";
  if (/and_(over|under|btts)/.test(mt)) return "combo";
  return "other";
}

describe.skipIf(!hasSidecar)(
  "[Phase D diagnostic] engine over the live 09-09 granular card",
  () => {
    it("reports confluence firing + shipped family mix", () => {
      const fixtures = loadFixtures() as never[];
      const slate = runOracleBetMarketEngine(fixtures, {
        date: "2026-09-09",
        nowUtc: "2026-09-09T06:00:00Z",
        outputSize: 50,
      });
      const statusCounts: Record<string, number> = {};
      for (const fr of slate.fixtureReports ?? []) {
        statusCounts[fr.status] = (statusCounts[fr.status] ?? 0) + 1;
      }
      console.log("statuses:", JSON.stringify(statusCounts));
      console.log("vetoCensus:", JSON.stringify(slate.vetoCensus?.byCategory));
      console.log(
        "vetoCensus samples:",
        JSON.stringify(slate.vetoCensus?.samples ?? {}).slice(0, 1200)
      );

      // Confluence distributions from the shipped candidate pool.
      const all = slate.candidates ?? [];
      const gc = all.filter((c) => c.goalConfluence);
      const cc = all.filter((c) => c.cornerConfluence);
      const fc = all.filter((c) => c.fhConfluence);
      const dist = (xs: Array<{ count?: number }>, bars: number[]) =>
        bars.map((b) => `≥${b}:${xs.filter((x) => (x.count ?? 0) >= b).length}`).join(" ");
      console.log(
        `candidates=${all.length} goalConfluence=${gc.length} [${dist(gc, [2, 3, 4, 5])}] ` +
          `cornerConfluence=${cc.length} [${dist(cc, [2, 3, 4, 5])}] ` +
          `fhConfluence=${fc.length} [${dist(fc, [2, 3, 4])}]`
      );

      // Shipped-slate family mix (the 09-08 card shipped 19/31 DC).
      const sel = slate.selectedTop39 ?? [];
      const fam: Record<string, number> = {};
      for (const c of sel) {
        const f = familyOf(c.marketType as string);
        fam[f] = (fam[f] ?? 0) + 1;
      }
      console.log(`shipped ${sel.length} rows:`, JSON.stringify(fam));
      // Top 15 shipped rows for eyeballing the directive compliance.
      for (const c of sel.slice(0, 15)) {
        console.log(
          `  ${String(c.marketType).padEnd(22)} ${String(c.label ?? "").padEnd(28)} ` +
            `ev=${typeof c.ev === "number" ? c.ev.toFixed(3) : c.ev} ` +
            `gc=${c.goalConfluence?.count ?? "-"} cc=${c.cornerConfluence?.count ?? "-"} ` +
            `fc=${c.fhConfluence?.count ?? "-"}`
        );
      }
      // [2026-10-09] Explicit timeout: this runs the REAL engine over the LIVE
      // sidecar (a 40 MB, 371-event card), and it measured 20.6s green on an
      // idle box but flips past vitest's 30s default under ordinary load — a
      // diagnostic that turns the suite red depending on machine traffic is
      // worse than a slow test. Behaviour is unchanged; only the ceiling is.
    }, 120_000);

    it("derive-layer confluence sweep over all 200 live fixtures", () => {
      // The evidence layer, measured WITHOUT engine gating: how many fixtures on
      // the live 09-09 granular card would seat into goals / corners / FH markets
      // under the VL bars (goals ≥ 3, corners ≥ 5, fh ≥ 2)? This is the honest
      // Phase-D signal — per-node gating (min-edge etc.) is a separate,
      // nourishment-dependent concern the production pipeline feeds with
      // lake-baselines + calibration.
      const fixtures = loadFixtures();
      let gc = 0,
        cc = 0,
        fc = 0,
        any = 0,
        errs = 0;
      const maxGc: Array<{ fx: string; n: number }> = [];
      const firstDs: Array<{ fx: string; ds: unknown }> = [];
      for (const f of fixtures) {
        try {
          const ds = deriveDataConsumption(f as never);
          if (firstDs.length < 3) firstDs.push({ fx: `${f.home} v ${f.away}`, ds });
          const gn = ds.goalConfluence?.count ?? 0;
          const cn = ds.cornerConfluence?.count ?? 0;
          const fn = ds.fhConfluence?.count ?? 0;
          if (gn >= 3) {
            gc++;
            maxGc.push({ fx: `${f.home} v ${f.away}`, n: gn });
          }
          if (cn >= 5) cc++;
          if (fn >= 2) fc++;
          if (gn >= 3 || cn >= 5 || fn >= 2) any++;
        } catch (e) {
          errs++;
          if (errs <= 2) console.log("derive threw:", String(e).slice(0, 200));
        }
      }
      console.log(
        `confluence seats: goals≥3=${gc}/200, corners≥5=${cc}/200, fh≥2=${fc}/200, any=${any}/200, threw=${errs}`
      );
      for (const r of firstDs) {
        const d = r.ds as {
          goalConfluence?: { count?: number; detail?: string[] };
          corners?: unknown;
          recentGoals?: unknown;
        };
        console.log(
          `  ${r.fx}: gc=${d.goalConfluence?.count ?? 0} [${(d.goalConfluence?.detail ?? []).join(", ")}] ` +
            `recentGoals=${JSON.stringify(d.recentGoals)} corners=${JSON.stringify(d.corners)}`
        );
      }
      for (const r of maxGc.sort((a, b) => b.n - a.n).slice(0, 6)) {
        console.log(`  goals-rich ${r.n}: ${r.fx}`);
      }
    });
  }
);
