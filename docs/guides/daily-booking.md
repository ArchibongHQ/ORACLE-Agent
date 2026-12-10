# Booking Guide: Turning Picks into a SportyBet Share Code

Purpose: take a list of chosen football selections (picks), check each one
against SportyBet's live market, and create one shareable booking code
(a "share code") that loads the valid selections as a slip.

What this guide does NOT do:

- It does not log in to any account.
- It does not place a stake or a bet. The output is only a code that someone
  can open on the SportyBet site and bet on themselves.
- It does not choose the picks. Picks come from another process.

Everything here is self-contained. No project code, paths or configuration are
needed. For fixture and odds acquisition, see
[daily-fixture-acquisition.md](daily-fixture-acquisition.md).

---

## 0. Plain-English terms

| Term | Meaning |
|---|---|
| Pick | One selection to book: a match, a market and an outcome, with the odds it was analysed at. |
| Event ID | SportyBet's unique match ID, for example `sr:match:12345678`. |
| Market | A type of bet, for example "1X2" or "Total goals". |
| Outcome | One choice inside a market, for example "Over 2.5". |
| Specifier | The line or number that makes a market unique, for example `total=2.5`. Empty for markets without a line. |
| Game ID | SportyBet's internal ID for the match (different from the event ID). Returned by the event call. |
| Share code | A short code that stores a slip. Anyone who opens it sees the same selections. |
| Live odds | The price SportyBet shows right now. It can differ from the odds analysed earlier. |
| Kickoff buffer | A minimum time before kickoff below which a selection is not sold. |
| Bind | Matching a pick to one exact market and outcome on the live book. |
| Transport failure | A network-level failure (DNS error, dropped socket, timeout) as opposed to a reply from the server. |
| bizCode | SportyBet's status number inside a JSON reply. `10000` means success. |

---

## 1. Inputs

Each pick needs these fields:

| Field | Required | Example | Notes |
|---|---|---|---|
| `eventId` | Yes | `sr:match:12345678` | Must match `^sr:match:\d+$`. |
| `home` | Yes | `Arsenal` | Used for team-relative outcome names. |
| `away` | Yes | `Chelsea` | Same. |
| `market` | Yes | `Total goals` | Your name for the market. |
| `side` | Yes | `Over 2.5` | Your name for the outcome. |
| `odds` | Yes | `1.85` | The price you analysed at. Used for the drift check. |
| `bookAs` | Optional | `{ "market_name": "Total - Over/Under", "specifier": "total=2.5", "selection_desc": "Over 2.5" }` | The exact SportyBet names, if you have them. Preferred over a label mapping. |
| `modelProb` | Optional | `0.55` | Your probability for the outcome. Only needed if you apply an expected-value rule (Step 3c). |

Plan the slip before booking: decide the list, then book it once. Booking
drops selections that fail checks, so the code may hold fewer legs than you
sent. Report that gap; never add picks to fill it.

---

## 2. Endpoints

All requests use `https://www.sportybet.com/api/ng` as the base. Send a normal
browser User-Agent. Send `Origin: https://www.sportybet.com` and
`Referer: https://www.sportybet.com/ng/` on POST requests.

| # | Purpose | Request | Reply |
|---|---|---|---|
| E1 | Reachability probe | `GET /factsCenter/flexiblebet/v2/getOddsKey?product=3` | Any HTTP reply (even 4xx) means the site is reachable. A network error means it is not. |
| E2 | One match, all markets | `GET /factsCenter/event?eventId={eventId}&productId=3&_t={epoch_ms}` (URL-encode `eventId`) | `{ "bizCode": 10000, "data": { gameId, estimateStartTime, markets[] } }` |
| E3 | Create share code | `POST /orders/share` with body `{ "selections": [...] }` | `{ "bizCode": 10000, "data": { "shareCode", "shareURL" } }` |
| E4 | Open a share code (page) | `https://www.sportybet.com/ng/?shareCode={code}` | Web page that lists the slip's legs. |

Each item in `selections` in E3:

```json
{
  "eventId": "sr:match:12345678",
  "gameId": "9876543",
  "marketId": "16",
  "specifier": "total=2.5",
  "outcomeId": "12",
  "odds": 1.85
}
```

Values come from E2 (`gameId`, `markets[].id`, `markets[].specifier`,
`outcomes[].id`, `odds`). Send `odds` as a number, not a string.

In E2, `estimateStartTime` is either epoch milliseconds or epoch seconds. Treat
any value above `1e12` as milliseconds, and anything smaller as seconds.

---

## 3. Steps

Run the steps in order. Keep a record of every decision (Section 5).

### Step 0: Check the site is reachable (E1)

1. Call E1 with a 6-second timeout.
2. Any HTTP reply, including 4xx, means reachable.
3. A network error or timeout means unreachable. Stop and retry later (for
   example after 10 minutes). Do not mark any pick as "not offered" when the
   site is down. That is a network failure, not a market failure.

### Step 1: Fetch the live match for each pick (E2)

Retry policy:

- Attempts: 4 for HTTP errors, 6 for network-level errors.
- Wait between attempts: start at 1.2 seconds and double each time, capped at
  10 seconds, with random jitter of plus or minus 25%.
- If the reply has a `Retry-After` header, wait that long instead (max 30
  seconds).
- Retry only these: network errors, HTTP 408, 425, 429 and any 5xx.
- Do not retry: other 4xx, a `bizCode` other than `10000`, or a reply with no
  `data`. Those are the server's answer about this match.

If the fetch still fails, record the reason as `fetch_failed:<reason>` and move
on to the next pick.

Requests are paced: wait about 0.15 seconds between requests to be polite.

### Step 2: Check the kickoff time

1. Read `estimateStartTime` from the E2 reply.
2. If the kickoff is less than 10 minutes away, or has already passed, skip the
   pick. Record `kickoff_too_close`.
3. If the field is missing, continue. The match is treated as not yet started.

Why: a selection close to kickoff can be suspended in the middle of creating
the code, so the code would list a market that is no longer sold.

### Step 3: Bind each pick to one market and outcome

**3a. Exact bind (preferred, when `bookAs` is given).** Find the market where
all three match exactly:

- The market `name` or `desc` equals `bookAs.market_name`.
- The `specifier` equals `bookAs.specifier` (compare as text; an empty
  specifier must match an empty one).
- An outcome's `desc` equals `bookAs.selection_desc`.

If nothing matches, record `BOOK_AS_NOT_OFFERED`. Do not fall back to a looser
match. A missing outcome means the bookmaker does not offer that bet for this
match.

**3b. Label mapping (when `bookAs` is not given).** Map your `market` and `side`
to SportyBet's market and outcome names with your own table. Then apply these
rules, which exist because loose matching caused wrong bets before:

- Compare text by exact equality after lowercasing and removing punctuation.
  Keep decimal points: "1.5" and "15" are different.
- Never use substring matching. "over 1" must not match "over 15" or
  "home team total".
- The line in your outcome must equal the market's specifier line (for
  example `2.5`). A line-free outcome must not carry a line.
- Collect every candidate that passes. If exactly one survives, use it. If none
  survive, record `no_outcome`. If more than one survives, record `ambiguous`
  and skip the pick.

**3c. Price and drift check.** Compare the live odds with `odds` (the price you
analysed at).

- Record the live odds and the difference, always.
- Optional rule (your choice): if you have `modelProb`, compute expected value
  at the live price as `modelProb * live_odds - 1`. Skip the pick if this is
  below zero. Record `negative_ev_at_live_price`.
- Optional rule: skip the pick if the live price has fallen more than a set
  percentage below the analysed price (for example 4%). Record `odds_drift`.
- Without either rule, keep the pick and report the drift.

Keep the bound values for the output: the market ID, its name and description,
specifier, outcome ID, outcome description and the live odds.

### Step 4: Create the share code (E3)

1. Build `selections` from every pick that passed Steps 2 and 3.
2. If no pick passed, stop. Do not send an empty POST. Record
   `no picks could be mapped`.
3. If every failed pick failed only on network errors, record
   `networkDown: true`. The slip was never compared to the live book, so the
   reason is the network, not the markets.
4. POST the body with a 15-second timeout.
5. Success: `bizCode` is `10000` and `data.shareCode` is present. Use
   `data.shareURL` if given, otherwise build
   `https://www.sportybet.com/ng/?shareCode={shareCode}`.
6. Failure: keep the server's `message` as the error.
7. Total odds = the product of the booked odds (for example 1.85 x 1.60 = 2.96).

### Step 5: Verify the code

Pick one of these, depending on how much certainty you need:

- **Quick check:** open the load URL from Step 4 (E4) and confirm the number of
  legs matches the number booked.
- **Full check:** re-run Step 1 for each booked pick just before handing the code
  over. If any market, outcome or odds have changed, report it. Do not silently
  re-create the code.

Never claim a code is verified unless one of these checks ran and passed.

### Step 6: Write the result

Return one record:

```json
{
  "code": "ABC123",
  "loadUrl": "https://www.sportybet.com/ng/?shareCode=ABC123",
  "requested": 12,
  "booked": 10,
  "totalOdds": 24.7,
  "bookedAt": "2026-12-01T10:15:00Z",
  "booked_legs": [
    {
      "eventId": "sr:match:12345678",
      "match": "Arsenal vs Chelsea",
      "bound_market": "Total - Over/Under",
      "bound_outcome": "Over 2.5",
      "bound_odds": 1.85,
      "analysed_odds": 1.90
    }
  ],
  "unmatched": [
    { "eventId": "sr:match:87654321", "match": "Leeds vs Everton", "reason": "BOOK_AS_NOT_OFFERED" }
  ],
  "networkDown": false,
  "error": null
}
```

Tell the person how many legs were requested and how many were booked. A code
with fewer legs than requested is a different slip, and it must be reported as
one.

---

## 4. Failure reasons

| Reason | Meaning | Action |
|---|---|---|
| `no_event_id` | The pick has no event ID. | Fix the input. |
| `fetch_failed:http_4xx` | The match could not be read (for example removed). | Skip. Do not retry. |
| `fetch_failed:http_5xx` or network error | Temporary failure, retries used up. | Retry the whole run later. |
| `bizCode_<n>` or `no_data` | SportyBet's answer for this match. | Skip. |
| `kickoff_too_close` | Kickoff is inside the 10-minute buffer or past. | Skip. |
| `BOOK_AS_NOT_OFFERED` | The exact market or outcome is not on the live book. | Skip. Do not map it to a different bet. |
| `no_outcome` | The label mapping found no matching outcome. | Skip. |
| `ambiguous` | More than one outcome matched. | Skip. Ask the person which one they meant. |
| `negative_ev_at_live_price` | Your optional value rule failed. | Skip. |
| `odds_drift` | Live price fell past your threshold. | Skip. |
| `networkDown` | Every failure was a network failure. | Stop and retry later. |

---

## 5. Recording decisions

For every pick, keep the reason it was kept or skipped. The person must be able
to see why each leg is missing. Write the record to a file next to the other
outputs, for example `booking_<date>.json`, and print a one-line summary:
`code=<code> requested=<n> booked=<m> total_odds=<x.xx>`.

---

## 6. Loading an existing share code (reverse direction)

Use this to read a slip someone else made, for example to compare it with
your own picks.

1. Open `https://www.sportybet.com/ng/?shareCode={encodeURIComponent(code)}`
   in a headless browser (Playwright, a library that drives a real browser).
2. Wait for the page to finish loading (allow up to 45 seconds).
3. Capture the network reply that contains the selections. The URL is under
   `https://www.sportybet.com/api/ng/` and contains `order`, `share`,
   `booking` or `bet`. The exact path is not documented, so confirm it on the
   first run.
4. If no such reply is seen, read the selections from the page. Page layout
   changes often, so treat DOM reading as the fallback.
5. Return each leg as: home, away, league, market description, outcome
   description, odds. Also return the total odds.

On failure, return an error string. Never throw an exception out of this step.

---

## 7. Operating rules

- Use only the public endpoints above. No login, no account, no stored
  credentials.
- Keep request rates low (Section 3, Step 1). Do not run many booking jobs at
  the same time.
- Never create a code for a match that has already kicked off.
- Never create a code with zero legs.
- Never silently change a pick to make it bookable. Skip it and say so.
- Booking creates a code that anyone can load. Treat codes as shared content:
  do not post them publicly without the person's agreement.
- Gambling rules differ by country and by age. Check that the person is allowed
  to use the site before sharing any code.
- These endpoints are unofficial and may change without notice. Use the
  error-handling rules above when a field is missing.

---

## 8. Verify before relying on it

Confirm these on the first run, with one real match and one real code:

- The exact JSON shape of E2: the names of the market list, outcome list,
  `specifier` and `odds` fields. Odds may arrive as text, so convert them.
- That E3 returns `data.shareURL`. If it does not, use the built URL from Step 4.
- The 10-minute kickoff buffer still suits your use. It was chosen for one
  bookmaker and may need adjusting.
- The page structure for Section 6, because page layouts change often.

Save one real sample of each reply before writing your parser. Do not rely on
the field names in this guide without checking them.

---

## 9. Links

| Source | Site | Reference |
|---|---|---|
| SportyBet | [sportybet.com](https://www.sportybet.com) | No public API docs. Check endpoints with a sample request. |
| Playwright (for Section 6) | [playwright.dev](https://playwright.dev) | [Python docs](https://playwright.dev/python/docs/intro) |
| Gambling responsibility | [begambleaware.org](https://www.begambleaware.org) | General guidance for anyone booking or sharing bets. |

The links to the documentation are general references. Confirm them before
sharing this guide.
