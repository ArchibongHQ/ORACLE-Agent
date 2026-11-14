# Runbook — network / DNS outage during a booking run

**Scope:** SportyBet unreachable (DNS, socket, 5xx window, proxy) during the daily
chain, and the two recoveries for a card that shipped without its codes:
`--recodes` (re-book what never booked) and `--resend` (re-send the same board with
the current caption logic).
**Last incident:** 2026-11-11 (13 of 14 slips lost their codes to a ~4.5-minute
`TypeError:ENOTFOUND` window during the board re-price — and the first recovery's
caption then lost two of the eight recovered codes at the 1,024-character cap).

---

## 1. What it looks like

In `.tmp/servy_worker_stderr.log` / the worker log:

```
[booking] could not fetch event data for sr:match:… [TypeError:ENOTFOUND]
[pipeline] REPRICE (on): checked 32, kept 32, dropped 0, fetch-failed 32
[pipeline] SLIP-BOOKED TOP39 Top best 40: code=none booked=0 unmatched=32
[booking] code=GU5252 legs=18 odds=756.48           ← the one slip that fetched fresh
[fixture-report] DELIVERED engine top39 report for 2026-11-11 (32 picks / 455 viable)
```

A single line says a lot: on 2026-11-11 the card reported "no picks could be
mapped to SportyBet selections" for 13 slips that were never compared to the live
book at all.

**The signatures that mean "the wire", not "the slip":**
`TypeError:ENOTFOUND`, `EAI_AGAIN`, `ECONNRESET`, `ECONNREFUSED`, `ETIMEDOUT`,
`UND_ERR_CONNECT_TIMEOUT`, `fetch failed`, `socket hang up`, `http_5xx`, `http_429`,
`network_down`, `reprice_budget_exhausted` (budget, not verdict).
`bizCode_*`, `no_data`, `http_4xx`, `unmappable`, `no_live_price` are the server's
verdict on an event — **not** an outage.

## 2. Confirm it is the network (30 s)

```powershell
nslookup www.sportybet.com 8.8.8.8        # resolver answer, or a timeout
nslookup www.sportybet.com                # the machine's own resolver
node -e "require('node:dns').lookup('www.sportybet.com',(e,a)=>console.log(e&&e.code,a))"
```

A 2026-11-11 note worth keeping: `nslookup` against 8.8.8.8 timed out **while** a
12-way Node `dns.lookup` burst succeeded (124 ms). The resolver is flaky, not
dead — one failed lookup is not a diagnosis, and one successful lookup is not an
all-clear.

## 3. What the pipeline does now (automatically)

| Layer | Behaviour |
|---|---|
| `fetchEventData` (`apps/booking`) | Resolver/socket failures get a 6-attempt ladder (~25 s/event); HTTP 4xx/5xx keeps 4. |
| `createLiveFetchCache` (`packages/runtime/src/reprice.ts`) | Failures memoised for 90 s (`LIVE_CACHE_FAILURE_TTL_MS`), successes 2 min. Breaker opens after 3 consecutive transport failures → every event answers `network_down` for 30 s, then one probe. `clearFailures()` at the re-price → booking boundary. |
| `bookDirectiveSlips` | A slip whose **every** failed leg failed on the wire is retried once, out of one budget (`ORACLE_BOOKING_OUTAGE_WAIT_MS`, default 300 s). Logs `[booking] OUTAGE-RETRY …` / `[booking] OUTAGE-BUDGET spent …`. |
| Booking result | `networkDown: true` + `booking unavailable - SportyBet unreachable (<cause>)`. |
| Caption | `plainReason` prints **"network outage — SportyBet unreachable"**. |
| Re-price log | `[pipeline] WARN REPRICE outage: every one of the N fetch failures is a transport/DNS error …` |
| Delivery | A day with ≥1 eligible slip and **zero** codes writes a stderr WARN, a `bookingCodesAlert` heartbeat and one Telegram notice naming the cause. The board still ships. |

Nothing here waits forever: the worst case is one bounded outage budget on top of
the normal render.

## 4. Repair a day that already lost its codes

Do **not** re-run the engine: the board, the method file and the legs are already
on disk, and a re-run can change the board under the owner.

```powershell
# 0. Look before you leap
node -e "const j=require('./.tmp/booking_2026-11-11.json');console.log(j.codes, j.tickets.map(t=>[t.kind,t.code,t.error]))"

# 1. Dry run: re-book + re-render, send nothing
node apps/worker/dist/index.js --recodes --date=2026-11-11 --dry-run ^
  --redeliver-reason "codes missing: DNS outage during booking"

# 2. Real run: re-book the missing kinds, keep every existing code, re-send once
node apps/worker/dist/index.js --recodes --date=2026-11-11 ^
  --redeliver-reason "codes missing: DNS outage during booking"
```

The tool (`packages/runtime/src/recodes.ts` + `apps/worker/src/recodes.ts`):

1. reads `.tmp/booking_<date>.json` and lists the kinds that were **due** a code
   and have none (optional long shots and `book_by_default: false` slips are not
   "due" one);
2. loads the day's method file and re-books **only those kinds** (`onlyKinds`) —
   a kind that already has a code is never re-booked, so the owner can never be
   handed a second code for a slip they hold;
3. merges the fresh tickets into the artifact: old tickets keep their slot and
   their code (`GU5252` survives), `codes`/`code`/`error` are re-derived from the
   merged list, the re-coded kinds' omissions are dropped, and a `recodes` block
   records `{ at, reason, rebooked, issued }`;
4. re-renders the HTML from `top39_final_<date>.json` with the same renderer prep
   (stats manifest + staking plan), split and gzip policy as the pipeline;
5. re-sends through `sendTelegramDocument` with `forceRedelivery: true` and the
   reason — the ledger records it, so the day still holds one authoritative card.

`--dry-run` does steps 1–4 and then stops: **it never rewrites
`.tmp/booking_<date>.json`** (the day's only record) and sends nothing. Its log
still reports what a real run would issue, so it is the thing to read before
committing.

**Preconditions it refuses to fake:** the reason must be ≥ 12 characters; the
booking artifact must exist; the board must be a directive-engine board; the
renderer must produce a page (a stale page is never sent).

**If it still says `WARN still no code for …`:** the live book genuinely cannot
price those legs (market closed, kickoff passed, selections suspended, or the
outage is still on). The message names the kind and the reason — that is a real
"no code", not a defect. Check kickoffs: a slip whose legs have kicked off cannot
be booked at any price.

## 4b. …unless the artifacts are right and only the caption is wrong

`--recodes` can succeed and still deliver a card that loses codes, because the
caption is a separate 1,024-character budget. On 2026-11-11 exactly that happened:
`.tmp/booking_2026-11-11.json` held **eight** codes, the merged caption was 1,226
characters, `truncateCaption` cut the tail, and `VZFDHR` (Defence & Results) and
`YLSZY8` (Random 25) never reached the owner. The artifact was right, the card was
wrong.

**Diagnose it without sending anything:**

```powershell
node -e "const j=require('./.tmp/booking_2026-11-11.json');const c=Object.values(j.codes||{});console.log(c.length,'codes in artifact:',c.join(' '))"
# then compare with the caption on the card the owner actually holds
```

`--resend --dry-run` prints the exact caption length and part count it *would*
send, so the cap can be checked before a second delivery:

```powershell
node apps/worker/dist/index.js --resend --date=2026-11-11 --dry-run ^
  --redeliver-reason "caption cut two codes (RESULTS, RANDOM_25) at the 1024 cap"
```

Drop `--dry-run` only when the printed caption carries every code. Like
`--recodes`, this is one-shot, needs a written reason (≥ 12 chars) and goes
through the delivery ledger.

`--resend` never books, never touches `.tmp/booking_<date>.json` and never rebuilds
the board — it re-renders the HTML from `top39_final_<date>.json` and re-sends it
with the **current** caption logic. That is the whole point: a delivery defect is
fixed by re-delivering the same analysis, never by producing a new one.

**The cap rule (the 2026-11-11 fix):** 1,024 characters is a promise about the
**codes**, not about the prose. `fitCodesUnderCap` in
`apps/worker/src/captionCodes.ts` is the only thing allowed to shed content: it
drops code-less slip lines first, then notes, and prints exactly one
`… and N more categories` trailer. Code lines are never dropped while prose
remains. The second defect on that path was a short-name lookup: the caption merges
by slip **name**, and `CAPTION_SHORT_NAMES.RESULTS` is `"Def & Results"` while the
ticket label is `"Defence & Results"` — one missing alias silently lost a code.
`SHORT_NAME_ALIAS` now maps it, and a test fails if that entry ever disappears.

## 4c. …or the ledger says "delivered" and nothing arrived

**The 2026-11-12 case.** `.tmp/delivery_ledger.json` carries a record for the day
(so a 2xx came back) and the owner's chat shows nothing. Do not re-send on the
strength of the record alone: until 2026-11-14 a 2xx was **never read**. The
fetch path returned on `res.ok` and the https path classified on the status code,
so any 200 — a captive portal, an ISP interception page, an empty body — was
recorded as a delivery.

**The rule now** (`readTelegramVerdict` in
`packages/notify/src/telegramRetryPolicy.ts`): a 2xx is a delivery only when the
body is Telegram's own JSON with `"ok": true`. Then:

- `result.message_id` is captured and stored as `telegramMessageId` in the ledger
  record;
- stdout gets `[telegram-document] <file> delivered (message N)` (and
  `[notify] telegram text delivered (message N)` for text sends);
- a 2xx with a non-JSON body is a **retriable failure**, not a delivery;
- a 2xx with `"ok": false` (chat not found, bot blocked) is a **terminal
  refusal** — one attempt, no retry.

Check what actually happened:

```powershell
Select-String -Path .tmp\servy_worker_stdout.log -Pattern "delivered \(message"
Get-Content .tmp\delivery_ledger.json | Select-String -Pattern "telegramMessageId"
```

A record from **before** 2026-11-14 will have no `telegramMessageId` — the Bot API
cannot list chat history, so receipt for those days cannot be proven locally.
Only the owner can confirm, and a re-send then needs a written reason via
`--resend` (see §4b).

## 5. Guardrails (do not break)

- **One code per slip.** Never hand-run a booking for a kind that already carries
  a code.
- **A delivered day is re-sent only with a written reason** (≥ 12 chars), stored
  in the ledger.
- **R2 is a maximum, not a quota** — zero codes on a day with no bookable leg is
  legitimate; zero codes while slips were *due* one is an incident (this runbook).
- **Never re-run the engine to fix a booking-only problem.** Board, method and
  re-price outputs are the record of what was analysed.
- **A caption that fits is not a caption that is correct.** After any recovery,
  count the codes on the card against `codes` in the booking artifact; the
  1,024-character cap sheds prose, never codes.
- **A 2xx is not proof of delivery.** Only Telegram's `{"ok":true,…}` body is;
  it is what supplies `telegramMessageId`. Never re-introduce an `res.ok` early
  return in a send path.

## 6. Verification after a repair

```powershell
node -e "const j=require('./.tmp/booking_2026-11-11.json');console.log(Object.keys(j.codes), j.recodes)"
Get-Content .tmp/servy_worker_stderr.log -Tail 40   # [recodes] … / [recodes] DELIVERED …
```

The card must show one line per category with its code; the caption's codes must
match `.tmp/booking_<date>.json` `codes` — **all of them, not as many as fit** — and
the ledger must have one record for the date whose `redeliveryReason` is the text
you passed.

```powershell
# code census on the card vs the artifact (the 11-11 test that would have caught it)
node -e "const j=require('./.tmp/booking_2026-11-11.json');const want=new Set(Object.values(j.codes||{}));console.log(want.size,'codes:',[...want].join(' '))"
```

## 7. Tests that pin this behaviour

| Test | What it protects |
|---|---|
| `packages/runtime/test/liveCacheOutage.test.ts` | failure TTL, `clearFailures`, breaker, matcher parity with `apps/booking` |
| `packages/runtime/test/bookingOutageRetry.test.ts` | one bounded retry for a wire slip, none for a market verdict, budget give-up, honest reason |
| `packages/runtime/test/recodes.test.ts` | only-missing-kinds booking, `GU5252` preserved, derived fields, no-op day, refusals |
| `apps/booking/test/bookingResilience.test.ts` | `networkDown` + "unreachable" wording, mixed-failure rule, transport list |
| `apps/booking/test/fetchEventData.test.ts` | 6-attempt resolver ladder vs 4-attempt HTTP ladder |
| `apps/worker/test/captionCodes.test.ts` | "network outage — SportyBet unreachable", census / `allMissing`, `fitCodesUnderCap` (code lines survive, one trailer), all eight 11-11 codes inside 1,024 chars, the short-name alias |
| `apps/worker/test/recodes.test.ts` | `--recodes` and `--resend` CLIs: one delivery per run, reason required, dry run sends nothing, resend never books and never rebuilds the board |
| `packages/notify/test/telegramEgress.test.ts` | 2xx verdict: `ok:true` + `message_id` is a delivery; HTML / empty 200 is retriable, `ok:false` is terminal; the document sender records nothing for an interception page |
| `packages/notify/test/notify.test.ts` | text path records `telegramMessageId`; a 2xx `ok:false` throws without a retry loop or ledger record |
