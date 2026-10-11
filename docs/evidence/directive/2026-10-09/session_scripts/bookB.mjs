import { readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
const R = "c:/Users/HP PC/Documents/ORACLE/ORACLE Agent";
const { bookAccumulator, mapMarket } = await import(pathToFileURL(R + "/apps/booking/dist/index.js").href);
const SP = process.argv[2];
const sel = JSON.parse(readFileSync(SP + "/sel.json", "utf8"));
const score = (r, t) => r.ev + 0.5 * Math.min(r.ev_lo, r.ev) + (t === 1 ? 0.01 : t === 2 ? 0.005 : 0);
const legs = [];
for (const b of sel.board) {
  if (b.status || !b.best) continue;
  const keep = b.orig_ok && score(b.orig, b.tier) >= score(b.best, b.tier) - 0.02;
  const r = keep ? b.orig : b.best;
  legs.push({ src: keep ? "KEEP" : "MODIFY", eid: b.eid, home: b.home, away: b.away, league: b.league, ko: b.ko, r });
}
for (const e of sel.extra) legs.push({ src: "ADD", eid: e.eid, home: e.home, away: e.away, league: e.league, ko: e.ko, r: e.best });
const catSide = (r) => {
  const m = r.market;
  if (m === "Goal Bounds - Home") return ["Goal Bounds", "Home 1-3+"];
  if (m === "Goal Bounds - Away") return ["Goal Bounds", "Away 1-3+"];
  if (m === "Home Team Or Over") return [m, r.sel];
  return [m, r.sel];
};
const FILTER = process.argv[3] || "all";
const tierOf = (eid) => (sel.board.find((b) => b.eid === eid) || sel.extra.find((e) => e.eid === eid) || {}).tier;
for (let i = legs.length - 1; i >= 0; i--) {
  const l = legs[i];
  if (FILTER === "core" && l.src === "ADD") legs.splice(i, 1);
  if (FILTER === "rich" && !(tierOf(l.eid) >= 1)) legs.splice(i, 1);
}
const picks = [];
for (const l of legs) {
  const [cat, side] = catSide(l.r);
  const map = mapMarket(cat, side);
  l.cat = cat; l.side = side; l.mapped = !!map;
  picks.push({ home: l.home, away: l.away, league: l.league, kickoff: l.ko, eventId: l.eid, market: cat, side, odds: l.r.odds, stakePct: 0, confidence: 0, tier: "qualified" });
}
console.log("legs", legs.length, "mapMarket-null:", legs.filter((l) => !l.mapped).map((l) => `${l.home}|${l.cat}|${l.side}`));
const res = await bookAccumulator(picks);
writeFileSync(SP + "/bookB_result_" + FILTER + ".json", JSON.stringify({ legs, res }, null, 1));
console.log(JSON.stringify({ code: res.code, loadUrl: res.loadUrl, totalOdds: res.totalOdds, booked: res.bookedLegs.length, unmatched: res.unmatched.map((p) => `${p.home} v ${p.away} | ${p.market} ${p.side} @${p.odds}`), error: res.error, drift: res.priceDrift }, null, 1));
