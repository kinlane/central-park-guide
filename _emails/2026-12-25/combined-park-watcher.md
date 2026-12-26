---
week_of: 2026-12-25
sent_date: 2026-12-25
covers: 2026-12-26 to 2027-01-01
format: combined
audience: park watchers
personas: [park-watcher]
subject: "Central Park Watcher's Digest, Dec 26–Jan 1: we were throwing away a third of the Parks Department's events"
---

Hi, and happy Christmas.

The interesting thing this week is a defect in our own pipeline that had been quietly discarding real events for months.

## Six of 21 NYC Parks events were being thrown away every run

NYC Parks names the meeting point for its Urban Park Rangers walks by street corner — "West 72nd and Central Park West", "Entrance - East 60th Street and Fifth Avenue". Our place vocabulary did not recognise four of those corner forms, so the merge fetched those events, listed them under "unmatched locations", and dropped them on the floor.

**That is 29% of everything the Parks Department publishes for Central Park.** Here is what we were losing:

| Date | Event |
|---|---|
| **Dec 27** | Central Park Benches Highlights Hike |
| **Jan 1** | New Year's Day Hike |
| Jan 24 | Birding: Winter Waterfowl on the East Side |
| Jan 30 | Birding: Winter Waterfowl on the West Side |
| Feb 13 | Historic New York: Presidents In Parks |
| Feb 21 | Central Park Highlights Hike |

Two of those are in the window this email covers, and both are in the sections above — the Benches hike tomorrow and the New Year's Day hike. Until this morning neither existed in our data at all.

**What makes it worth telling you** is the shape of the mistake. Somebody had already hit this: Hunters' Gate (81st Street) and Boys' Gate (100th Street) both carry the street-corner spellings as alternate names, which is exactly why those three events always came through fine. The fix was applied to the two instances that had broken and never to the category. The Lower Loop tagging gap in November was the same shape — patch the instance, miss the class. I should have gone looking for the pattern the first time.

The repair was to add the corner forms NYC Parks actually writes, each one justified by the target's own recorded location: Women's Gate already said "West 72nd Street & Central Park West", Engineers' Gate already said "Fifth Avenue & 90th Street", Doris C. Freedman Plaza already said "East 60th Street & Fifth Avenue". West 90th Street has no named gate among the park's historic ones, so rather than invent one I recorded it as the plain entrance it is — and deliberately did **not** map it onto Claremont Arch, which stands at that same corner, because that would have filed a bird walk under "arches".

The only records still unmatched are three Conservancy skating events that carry no location at all in the source. No vocabulary fixes that one.

## Both end dates have now held three times

The December calls, re-checked as the publishing horizon moved out from January 4 to January 17 to **January 25**:

| Permit | Called Dec 5 | Today |
|---|---|---|
| 895600 Bethesda, "Closed" | ends Dec 31 | **still Dec 31**, 6 rows |
| 884734 East Meadow | ends Dec 27 | **still Dec 27**, 2 rows |

Three consecutive confirmations across a three-week horizon shift. Bethesda's other two permits — 987031 and 994884 — remain pinned at the edge, so the terrace is not reopening on January 1, and I have said so plainly to the others.

## The Midnight Run has no permit

**NYRR Midnight Run, Dec 31 at 23:59 to about 01:30**, four miles on the Ted Corbitt Loop. The only loop impact in the window.

**No city permit exists for it.** Our entry comes from the curated NYRR data alone. Worth watching as a case: Race to Deliver and the Ted Corbitt 15K both had their permits filed late and each produced a duplicate that had to be claimed by hand. If the Midnight Run permit lands in the next few days, expect the same, and the curated entry already carries the claim machinery.

## The quiet continues

- **No loop impact at all** except the midnight race.
- **Zero field permits again**, second week running.
- The catalog sits at **625 events**. The orphan sweep found nothing to remove this run, even though the NYC Parks cache shrank from 25 records to 21 — I checked directly for stranded future files and there were none.
- **Five lawn closures begin January 1**: West Dalehead, East Meadow lawn, Dene lawn, the lawn outside the 100th Street playground, and the lawn by the tennis courts.
- **The crèche runs to January 4**; **Wreath Interpretations to January 7.**

One operational note: the nightly rebuild job produced only **6 commits across 8 days**, where it had been running twice daily for seven weeks. Still zero-diff when it fires. Either its schedule changed or it is faltering, and I have not looked into which.

## Quick recap

- **We were dropping 29% of the Parks Department's events** on an unmatched location string. Six recovered, two of them in this week.
- **Same patch-the-instance shape as the Lower Loop gap** — two gates had the fix, eleven did not.
- **Both December end dates held a third time** across a three-week horizon shift.
- **The Midnight Run has no city permit**; watch for a late filing and a duplicate.
- **Zero field permits, second week running.**

Happy new year, and watching,
Kin
