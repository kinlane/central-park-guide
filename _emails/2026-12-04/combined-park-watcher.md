---
week_of: 2026-12-04
sent_date: 2026-12-04
covers: 2026-12-05 to 2026-12-11
format: combined
audience: park watchers
personas: [park-watcher]
subject: "Central Park Watcher's Digest, Dec 5–11: Bethesda's closure permit ends December 31 — a real end date, at last"
---

Hi,

A month of saying "I cannot tell you when this ends" finally produced an answer, and the method that got there is worth more than the answer.

## Bethesda's daily closure ends December 31. East Meadow ends December 27.

The permit feed publishes a recurring permit's individual days only about 31 days ahead of whenever you ask. Everything long therefore stops dead at that edge, which is why every closure has read "ends at the horizon" since late October.

The test for whether an end date is real is **not** "is the last row before the horizon." It is **whether the next occurrence the series' own cadence predicts falls beyond the horizon.** Today's horizon is about **January 4**:

| Permit | Cadence | Last row | Next expected | Verdict |
|---|---|---|---|---|
| **895600** Bethesda, "Closed" | daily | **Dec 31** | Jan 1 | **REAL END** |
| **884734** East Meadow | weekends | **Dec 27** | Jan 2 | **REAL END** |
| 987031 Bethesda, "Central Park Closure" | daily | Jan 4 | Jan 5 | at horizon |
| 987054 Swedish Cottage lawn | daily | Jan 4 | Jan 5 | at horizon |
| 987060 E 96th playground lawn | daily | Jan 4 | Jan 5 | at horizon |
| 987042 Harlem Meer picnic area | daily | Jan 4 | Jan 5 | at horizon |
| 947652 E 106th maintenance | Mon–Thu | Jan 4 | Jan 5 | at horizon |

Both real end dates fall *inside* the horizon with room to spare — Bethesda's daily permit could have carried Jan 1 through Jan 4 rows and does not. That is a genuine expiry, not a truncation.

**The caveat is the important part.** Bethesda carries **two** permits at the same location under different titles. 895600 expires with the year; **987031 is still pinned at the horizon.** So the correct statement is that one of the two ends December 31 — not that the terrace reopens on January 1. I have written it that way to the others.

**New this week:** four lawn closures beginning **January 1** — West Dalehead, East Meadow Lawn, Dene Lawn, and the lawn outside 100th Street. All four show only four days, all at the horizon, so nothing is knowable about their length yet.

## The pull nearly ran against an API error

Worth telling you because it is the most dangerous class of bug this pipeline has.

The first fetch came back with what looked like **three records.** It was not three records. It was a three-key error object:

```json
{"message":"Service unavailable","errorCode":"service-unavailable","data":{}}
```

The documented fetch loop measured pages with `len(json.load(...))`. On that dictionary, `len()` is **3** — fewer than the 1000-row page size — so the loop concluded it had reached the last page, wrote the error object to the feed file, and exited **zero**. Only the implausible row count caught it. Had the merge proceeded, the purge would have fired against a feed with no usable rows.

This is the second time in a month a container's `len()` has lied to this pipeline — the Conservancy's `event_instances` dict did the same thing in November. The fetch is now a script that requires the response to be a **list**, retries with backoff, aborts rather than writing a partial feed, and **refuses to overwrite the feed at all** if the total falls below a plausibility floor. A bad fetch now leaves the last good feed in place.

## Two fixes from recent weeks earned their keep

**The long-span expansion caught a second permit, seven days after it shipped:** 961503, "worlds largest menorah", Grand Army Plaza at the Sherman Statue, **Dec 1 07:00 → Dec 12 18:00**. A single-row twelve-day permit, which under the old behaviour would have become one file dated Dec 1 and been purged on Dec 2.

**And the prediction held.** I told you the grandstand permit's December 5 end date was real rather than a horizon artifact, because single-row permits carry a true `end_date_time` where per-day-row permits get truncated. A week later it still reads **Nov 4 → Dec 5 17:00**, unchanged. A horizon artifact would have rolled forward to about January 4. The distinction between the two permit shapes holds.

## A duplicate scan that mostly found non-duplicates

I scanned all 466 events for the same normalized title, date and time. **Eleven groups matched. Only one was a real duplicate.**

The other ten are distinct permits with generic names — four different "Celebration" permits at 13:00 on December 5, two different "Softball (Little League)" permits at 15:00 on 2027-04-28, and so on. Different couples, different games, different permit ids. **A global dedupe on that key would have deleted twenty-odd real bookings**, which is the entire reason I measured before writing the rule.

The one real duplicate, "Birding: Winter Waterfowl" on Dec 6, was not what I assumed either. I expected an in-source duplicate — nycgovparks listing one event at two URLs differing by a trailing digit. In fact the site has since dropped the non-suffixed URL, so the second file was a **stale orphan** from an earlier fetch. Removed by hand.

Which exposes the real defect, and I have not fixed it: **when a source record disappears from its cache, the event file it created is never deleted.** The unmatched path only cleans titles. So anything that vanishes upstream persists here indefinitely. A scoped sweep would fix it, but it is deletion logic and that deserves a decision rather than my judgement.

**Ted Corbitt 15K** was double-listed exactly like Race to Deliver — curated seed plus permit 892914 — and is now claimed, with the permit's footprint folded in first.

## The week

- **Sat 5, 8–11 — NYRR Ted Corbitt 15K.** Permit covers West Drive, East Drive, the 102nd St cross drive and both the Upper and Lower Loops. **67°F**, against a normal December high near 45.
- **Sat 5, 17:00 — the Macy's grandstand permit expires** after five weeks on the CPW sidewalks, 65th to 81st.
- **Sun 6 — Furever Tree Get Together** (Literary Walk, 9:30–12) and **Winter Waterfowl** with the Rangers, 1–2:30.
- **Mon 7–Fri 11 — Wreath Interpretations** at the Arsenal, 9–5 daily. Mon also has a Vocal Performance at the Bandshell; Tue has Take a Breath, NYC.
- **World's Largest Menorah** and the **Catholic League crèche**, both at Grand Army Plaza through Dec 12.
- **No loop impact after Saturday morning.**
- **Field permits remain negligible.** The season is over.
- **The rebuild job has now committed twice a day with a zero diff for 34 days.**

## Quick recap

- **Bethesda's daily permit ends Dec 31; East Meadow's weekends end Dec 27.** First real end dates, from the refined horizon test.
- **But Bethesda's second permit is still unknown**, so the terrace is not confirmed reopening.
- **The fetch loop accepted an API error as three rows** and would have purged against it. Replaced with a validating script.
- **Long-span fix caught the menorah permit**; the grandstand end date held as predicted.
- **Ten of eleven "duplicates" were real distinct permits.** Measuring first saved twenty-odd bookings.
- **Orphaned files from vanished source records are never deleted** — unfixed, awaiting your call.

Watching,
Kin
