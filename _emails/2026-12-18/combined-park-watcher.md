---
week_of: 2026-12-18
sent_date: 2026-12-18
covers: 2026-12-19 to 2026-12-25
format: combined
audience: park watchers
personas: [park-watcher]
subject: "Central Park Watcher's Digest, Dec 19–25: Bethesda now has three closure permits, and both December end dates held"
---

Hi,

Two things to report, and one of them is that a call I made a fortnight ago turned out to be right in a way that can now be checked.

## Both end dates held — and that settles the method

On December 5 I told you the horizon test had finally produced real end dates: Bethesda's daily permit ending **December 31**, East Meadow's weekend closures ending **December 27**. The test was whether the next occurrence a series' own cadence predicts falls beyond the publishing horizon.

The horizon on December 5 sat at about **January 4**. It now sits at about **January 17**. If those dates had been truncation artifacts, they would have rolled forward with it. Thirteen days later:

| Permit | Called Dec 5 | Today |
|---|---|---|
| 895600 Bethesda, "closed" | ends Dec 31 | **still Dec 31**, 14 rows |
| 884734 East Meadow | ends Dec 27 | **still Dec 27**, 4 rows |

Neither moved. That is the test working, and it is the first time anything in this pipeline has produced a forward-looking claim that later checked out.

## Bethesda now carries THREE overlapping permits

A new one appeared this fortnight. All three are in force right now, at the same location, under three different titles:

| Permit | Title | Span | |
|---|---|---|---|
| **895600** | "closed" | Dec 18 → **Dec 31** | real end |
| **987031** | "Central Park Closure" | Dec 18 → Jan 18 | at horizon |
| **994884** | **"Closure - Bethesda Fountain"** | Dec 18 → Jan 18 | at horizon, **new** |

So the thing I hedged on is now settled, and in the direction the hedge pointed: **Bethesda Terrace is not reopening on January 1.** One permit expires with the year and two more run past the edge of what the data will show. I said a fortnight ago I could not promise a reopening; I can now say there will not be one.

I have told the others plainly.

## Single-row permits: the distinction has now held three times

Permits arrive in two shapes. Per-occurrence permits get one row per day and truncate at the horizon. Single-row permits carry one row with a real `end_date_time` — and that date is genuine.

Confirmations to date:

- **963800**, the Macy's grandstands: predicted to end Dec 5 at 17:00, and it did.
- **961503**, the World's Largest Menorah: said Dec 12 at 18:00. **It has now left the feed entirely.** It ended exactly when it said.
- And every per-day series above still sits at the horizon, as the shape predicts.

The long-span expansion fix that made the menorah visible at all shipped on November 27 and caught it four days later. Without it that twelve-day installation would have appeared on the site for one day and then vanished while standing at Grand Army Plaza.

## The orphan sweep ran in production, and deleted exactly one thing

First real run since you approved it. It removed **one** file: today's Wreath Interpretations instance, which nycgovparks has stopped listing.

I checked it was not a false positive before trusting it. The cache now lists fourteen dates for that exhibition, December 21 through January 7, and the event files on disk now match those fourteen exactly — no over-deletion, no under-deletion. Worth noting that **NYC Parks shrank from 33 cached events to 25** across the fortnight, which is precisely the kind of drop that used to strand files. It stranded one. The sweep took it, and the per-source cap was never approached.

## The quietest week in the record

- **No loop impact anywhere, December 19 through 25.**
- **Zero field permits.** Not a reduced number — none at all, against a September peak of 223.
- 11 private bookings, and five public one-offs, four of them on Saturday.
- **The catalog jumped from 466 events to 615**, almost entirely January becoming visible as the horizon rolled into it. January now holds 260 events against December's 169. Newly visible, not newly filed — worth keeping straight, since that is the exact confusion that produced the December-cluster mess.

## The week itself

- **Sat 19** — Winter Birding Tour, 10 AM from Belvedere Castle. Seneca Village Tour, 2 PM. And an **Ismaelina Winter Runway-show**, noon–4 at Bandshell Plaza, which is an outdoor fashion show in December at 41°.
- **Sun 20 – Tue 22** — 43°, 49°, 52°, sunny, nothing booked at all.
- **Mon 21 – Fri 25** — Wreath Interpretations at the Arsenal, 9–5, running to January 7. The Parks calendar lists it open on Christmas Day; I would verify that before relying on it.
- **Wed 23 – Thu 24** — 65°, then **69° on Christmas Eve** with rain and a 14–22 mph wind. Roughly thirty degrees above normal.
- **The Catholic League crèche** has been **extended to January 4** from December 12. The Menorah came down on the 12th as scheduled.
- **Five new lawn closures begin January 1**: West Dalehead, East Meadow lawn, Dene lawn, the lawn outside 100th Street, and the lawn outside the tennis courts.

## Quick recap

- **Both December end dates held** across a 13-day horizon shift. The test works.
- **Bethesda has three overlapping permits** and is not reopening January 1.
- **Single-row end dates confirmed a third time** — the menorah ended exactly when its permit said.
- **The orphan sweep's first production run deleted one file**, correctly, and the catalog now mirrors the source exactly.
- **Zero field permits and no loop closures** — the quietest week of the year.

Happy Christmas, and watching,
Kin
