import { readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
const R = "c:/Users/HP PC/Documents/ORACLE/ORACLE Agent";
const { bookAccumulator } = await import(pathToFileURL(R + "/apps/booking/dist/index.js").href);
const SP = process.argv[2];
const ev = JSON.parse(readFileSync(R + "/.tmp/fixtures/sportybet_today.json", "utf8")).events;
const norm = (s) => s.normalize("NFKD").replace(/[^\x00-\x7f]/g, "").toLowerCase();
const board = JSON.parse(readFileSync(SP + "/board.json", "utf8"));
const CAT = { OU: "Goals Over/Under", "1X2": "1X2", DNB: "Draw No Bet", AH: "Asian Handicap" };
const picks = board.map(([h, a, lg, m, s, o]) => {
  const e = ev.find((x) => norm(x.home).includes(norm(h)) && norm(x.away).includes(norm(a)));
  return { home: e.home, away: e.away, league: e.league, kickoff: e.kickoff_utc, eventId: e.eventId, market: CAT[m], side: s, odds: o, stakePct: 0, confidence: 0, tier: "qualified" };
});
const r = await bookAccumulator(picks);
writeFileSync(SP + "/bookA_result.json", JSON.stringify(r, null, 1));
console.log(JSON.stringify({ code: r.code, loadUrl: r.loadUrl, totalOdds: r.totalOdds, booked: r.bookedLegs.length, unmatched: r.unmatched.map((p) => `${p.home} v ${p.away} | ${p.market} ${p.side}`), error: r.error, drift: r.priceDrift }, null, 1));
