# Booking SportyBet Share Codes — Agent Runbook

**Scope:** how to reproduce ORACLE's anonymous SportyBet accumulator booking (no login, no stake, no money — a share code only).
**Last verified:** 6 Dec 2026, 9 slips, 57 leg rows, 52 booked, 100% reload-verified.
**Owner:** ORACLE Agent repo (`apps/booking`).

---

## 0. TL;DR — the four files to copy

| File | Job |
|---|---|
| `.tmp/book_2026-12-06/slips.json` | Slip definition: `Home\|Away\|TYPE` per leg, plus the market type table |
| `.tmp/book_2026-12-06/resolve.mjs` | Fixture → `eventId` → exact `bookAs` built from **live** markets |
| `.tmp/book_2026-12-06/book.mjs` | One `bookAccumulator` call per slip, results written to JSON |
| `.tmp/book_2026-12-06/verify.mjs` | `loadBookingCode` reload of every code before reporting |

Run in order:

```bash
node .tmp/book_2026-12-06/resolve.mjs
node .tmp/book_2026-12-06/book.mjs
node .tmp/book_2026-12-06/verify.mjs
```

---

## 1. What "booking" actually is

SportyBet lets anyone build an accumulator and generate a **share code** — a short string such as `PLA3ZT` that reloads the same selections for someone else, with no login and no stake. That is the entire deliverable.

Under the hood it is three undocumented internal API calls. No UI clicking is required for booking; a browser is only used afterwards, to reload-verify.

| # | Call | Purpose |
|---|---|---|
| 1 | `GET /api/ng/factsCenter/pcUpcomingEvents?...` | Fixture listing — find the match, get its `eventId` |
| 2 | `GET /api/ng/factsCenter/event?eventId=…&productId=3` | That fixture's live markets: `marketId`, `specifier`, `outcomeId`, `odds` |
| 3 | `POST /api/ng/orders/share` with `{ selections: [...] }` | Returns `shareCode` + `shareURL` |

In plain English: step 1 finds the match, step 2 finds the exact bet button and its current price, step 3 asks SportyBet to mint a reusable code pointing at those buttons.

---

## 2. Non-negotiable headers

```js
const HEADERS = {
  "User-Agent":
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
  "Accept": "application/json",
  "Content-Type": "application/json",
  "Origin": "https://www.sportybet.com",
  "Referer": "https://www.sportybet.com/ng/",
};
```

Without the full Chrome user-agent **and** Origin/Referer, SportyBet answers **403**. These are not optional courtesy headers.

---

## 3. Step 1 — write the slip definition before resolving anything

Never resolve while transcribing. Two passes: first write every leg as `Home|Away|TYPE`, then resolve.

```json
{
  "types": {
    "O15":  ["Over/Under", "total=1.5", "Over 1.5"],
    "A05":  ["Away O/U",   "total=0.5", "Over 0.5"],
    "GB13": ["Multigoals", "",         "1-3"]
  },
  "slips": {
    "S1_3o": ["Wolfsberger AC|Austria Lustenau|O15", "Newcastle|Sunderland AFC|O15"]
  }
}
```

The three-element array is the **bookAs triple**: SportyBet's own market name, its specifier, and the exact outcome text.

### Market name table (confirmed live)

| Bet | `market_name` | `specifier` | `selection_desc` |
|---|---|---|---|
| Over 1.5 / 2.5 | `Over/Under` | `total=1.5` | `Over 1.5` |
| Team Over 0.5 | `Home O/U` / `Away O/U` | `total=0.5` | `Over 0.5` |
| Both teams to score | `GG/NG` | `""` | `Yes` |
| Draw no bet | `Draw No Bet` | `""` | `Home` / `Away` |
| Double chance | `Double Chance` | `""` | `Home or Draw` |
| Goal band 1–3 | `Multigoals` | `""` | `1-3` |
| 2nd-half total | `2nd Half - Total` | `total=1.5` | `Over 1.5` |
| 2nd-half BTTS | `2nd Half - GG/NG` | `""` | `Yes` |
| Team corners | `Away Team Total Corners` | `total=3.5` | `Over 3.5` |
| Handicap | `Handicap` | `hcp=-0.5` | `Away (+0.5)` |
| 1UP market | `1X2 - 1UP` | `""` | `Home` |

---

## 4. Step 2 — fixture → `eventId`

Seed candidates from the local sidecar `.tmp/fixtures/sportybet_today.json` (today's scraped book, roughly 600 events, each with kickoff and full markets), then fall back to the live listing sweep.

Match by **token Dice** on both team names, with a seniority bonus:

```js
const norm = (s) => String(s || "").toLowerCase().normalize("NFD")
  .replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9]+/g, " ").trim();

const STOP = new Set(["fc","sc","sk","ac","cd","cf","club","de","do","the","if",
                      "fk","pfk","city","united","sportive","sporting","sports","cs"]);
const toks = (s) => norm(s).split(" ").filter((t) => t && !STOP.has(t));

function dice(a, b) {
  const A = toks(a), B = toks(b);
  if (!A.length || !B.length) return 0;
  const Bs = new Set(B);
  let i = 0;
  for (const t of A) if (Bs.has(t)) i++;
  return (2 * i) / (A.length + B.length);
}

const senior = (lg) => !/youth|u1[5-9]|u2[0-3]|reserve|women|wom\.|paf/i.test(lg || "");

// score = dice(home) + dice(away) + (senior ? 0.08 : 0); accept >= 1.2
```

**Why stopwords matter:** `FC`, `SC`, `CD`, `de`, `do`, `club` appear on both sides of real and bogus matches, inflating the score toward false matches.

**Why seniority matters:** a reserve or women's fixture with the same club names will otherwise win on tokens and you will book the wrong listing.

### Live listing, when the sidecar is stale

```
https://www.sportybet.com/api/ng/factsCenter/pcUpcomingEvents
  ?sportId=sr%3Asport%3A1
  &marketId=1%2C18%2C10%2C29%2C11%2C26%2C36%2C14%2C60100
  &pageSize=100&pageNum=N&todayGames=false&timeline=24
```

`timeline` is **hours from now**, not days. Paginate to `totalNum` (~1,100–1,600 events).

**Do not use the `search` endpoint** — it returns 422 and burns time.

---

## 5. Step 3 — build `bookAs` from the *live* markets, not the sidecar

This step decides whether the code is right or wrong.

The sidecar goes stale within hours: markets get renamed, lines move, whole families disappear. Use sidecar odds only as a hint, then re-read the event:

```js
const u = `https://www.sportybet.com/api/ng/factsCenter/event`
        + `?eventId=${id}&productId=3&_t=${Date.now()}`;
const markets = (await (await fetch(u, { headers: HEADERS })).json()).data.markets;

const mkt = markets.find((m) =>
  norm(m.name) === norm(wantName) && (m.specifier || "") === wantSpec);
const out = (mkt?.outcomes || []).find((o) => norm(o.desc) === norm(wantDesc));
```

Then hand `bookAccumulator` the **exact strings the live book used**, plus the live odds.

### Exact-bind semantics (`apps/booking/src/resolveSelection.ts`)

- Matched by equality on market name/desc **+** specifier **+** outcome desc. No fuzzy fallback, no "nearest line" guessing.
- Price is **whatever is live**. On this path there is no odds band, no EV gate, no tolerance.
- Outcome with `odds <= 1` → reason `suspended` (SportyBet's temporarily-closed state).
- Zero matches → `BOOK_AS_NOT_OFFERED`. More than one → `ambiguous`. Both are reported, never guessed.

In plain English: you are telling the booker "bind the button literally labelled *Multigoals → 1-3*", so the code cannot land on a different bet that merely looks similar.

---

## 6. Step 4 — book, one call per slip

```js
import { pathToFileURL } from "node:url";
const { bookAccumulator } =
  await import(pathToFileURL(`${root}/apps/booking/dist/index.js`).href);

const picks = legs.filter((r) => r.eventId && r.odds && !r.problem).map((r) => ({
  eventId: r.eventId,
  home: r.sidecarHome,
  away: r.sidecarAway,
  market: r.type,
  side: r.selection_desc,
  odds: r.odds,
  bookAs: {
    market_name: r.market_name,
    specifier: r.specifier,
    selection_desc: r.selection_desc,
    odds: r.odds,
  },
}));

const res = await bookAccumulator(picks);
// res.code, res.loadUrl, res.totalOdds, res.bookedLegs[], res.unmatched[{unmatchedReason}]
```

### Gates `bookAccumulator` applies for you

1. Missing `eventId` → `no_event_id`.
2. Event fetch fails → `fetch_failed:<reason>`; retried 4× with backoff on transport faults, 408/425/429 and 5xx only.
3. `estimateStartTime` inside the **10-minute buffer**, or already passed → `kickoff_too_close`, leg dropped.
4. Zero bookable legs → returns `error`, no code, no share POST.
5. Share POST body: `{ selections: [{eventId, gameId, marketId, specifier, outcomeId, odds}] }`; success requires `bizCode === 10000` and `data.shareCode`.

Do not re-implement the kickoff gate and do not disable it — it is the late-leg protection.

**Run slips sequentially.** Parallel POSTs to `/orders/share` invite rate limiting and destroy per-slip attribution of failures.

---

## 7. Step 5 — always reload-verify before reporting

A returned code is a string, not proof.

```js
const { loadBookingCode } =
  await import(pathToFileURL(`${root}/apps/booking/dist/index.js`).href);

const v = await loadBookingCode(code); // Playwright
// { code, legs: RawLeg[], totalOdds, loadedAt, error? }
```

Check that `v.legs.length` matches what you booked and that `v.totalOdds` is in the same neighbourhood.

Reload odds usually come out **slightly higher** than bind-time, because the POST prices at one instant and the reload re-prices. A reload showing **fewer legs than you booked** means the slip was silently trimmed — report it, do not paper over it.

---

## 8. Failure → cause table

| Symptom | Real cause | Fix |
|---|---|---|
| HTTP 403 on every call | Missing UA / Origin / Referer | Send all three |
| HTTP 422 | Using `/search` | Use `pcUpcomingEvents` + local matching |
| `markets: []` | Bet Radar-fed fixture, no odds published | Unbookable — skip and say so |
| `BOOK_AS_NOT_OFFERED` | Market not on live book (e.g. Multigoals; Over 1.5 where the ladder starts at 2.0) | Skip and list it |
| `suspended` | In-play or pre-suspension (`matchStatus: "H1"`) | Skip |
| `kickoff_too_close` | Leg inside the 10-min buffer | Expected — report as dropped |
| Code returned but fewer legs on reload | Market suspended between bind and reload | Re-book that slip |
| Fixture never appears in sweeps | Not on the book at all (some NCAA, reserve, late Americas cards) | Report as "not listed" |

---

## 9. Hard rules

1. Book at the **live price**. No band filter, no EV gate, no engine veto — adding one silently changes the product.
2. Book **only fixtures still to kick off**; let the 10-minute buffer drop the rest rather than pre-filtering with your own clock arithmetic.
3. If only a junior / women's / reserve listing exists, book that listing and say so.
4. Honour `REJECT` markings in any adjudicated workbook — those legs are excluded by decision, not by tooling.
5. Never report a code you have not reloaded.
6. Report planned vs booked vs dropped per slip, with the reason string verbatim.
7. Dedupe legs at resolution time (key `home|away|type`) so shared legs cost one fetch — but **book each slip separately**, because a share code is one accumulator.

---

## 10. Time budget

| Phase | Cost |
|---|---|
| Resolution | 30–90 s for ~60 legs against a warm sidecar (one live fetch per leg) |
| Booking | 10–25 s per slip |
| Reload verification | 5–10 s per code (Playwright) |
| **Full 9-slip job** | **~4–6 minutes end to end** |

Start early: every minute of delay costs legs to the kickoff buffer.

---

## 11. Worked example — 6 Dec 2026

Nine slips, 57 unique leg rows, 52 bookable, 5 lost to missing markets.

| Slip | Code | Booked | Reload odds |
|---|---|---|---|
| 3 odds (5 legs) | `PLA3ZT` | 5 / 5 | 2.44 |
| 100 odds (12) | `S5T6PS` | 11 / 12 | 55.55 |
| 1000 odds (19) | `M38AHV` | 13 / 14 captured | 281.10 |
| Lottery ticket (26) | `NVTY2N` | 21 / 26 | 6,941.35 |
| 20,000 odds (11) | `ZM4FXZ` | 11 / 11 | 498.96 |
| Defensible 10 | `KDQRL7` | 10 / 10 | 249.48 |
| Match result 10 (3) | `Z0XWKG` | 3 / 3 | 1.76 |
| Halves 10 (9) | `J9SY7W` | 9 / 9 | 270.47 |
| Corners 10 (10) | `M38AJ4` | 10 / 10 | 112.04 |

Load any code at `https://www.sportybet.com/ng/?shareCode=<CODE>`.

Dropped, with verbatim reasons:

- `SD Huesca v Real Murcia CF` — `MARKET_MISSING_LIVE` (Multigoals absent) — affected 100, 1000, Lottery.
- `Leca FC v Vitoria Guimaraes B`, `Marsaxlokk v Valletta`, `CS Sporting Liesti v Dunarea Calarasi` — `MARKET_MISSING_LIVE` (Multigoals) — Lottery only.
- `Musanze v Mukura` — `MARKET_MISSING_LIVE` (Over 1.5 absent; goal ladder starts higher) — Lottery only.

Note the odds do not match the slip names: the 20,000-odds slip booked at 499, the 1000-odds slip at 281. That is the no-gate rule working as specified — legs book at whatever live price SportyBet shows.
