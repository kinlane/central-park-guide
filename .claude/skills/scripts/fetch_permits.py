#!/usr/bin/env python3
"""Fetch Central Park permits from NYC Open Data into the merge input.

Replaces the inline curl/shell pagination loop that update-events.md used to
document. That loop was unsafe in a specific, silent way:

    COUNT=$(echo "$RESP" | python3 -c "import json,sys; print(len(json.load(sys.stdin)))")
    [ "$COUNT" -lt 1000 ] && break

A Socrata error is a JSON OBJECT, not a list:

    {"message":"Service unavailable","errorCode":"service-unavailable","data":{}}

len() of that dict is 3. The loop read "3 rows, fewer than 1000, done", wrote
the error object to the feed file and exited 0. On 2026-12-05 that is exactly
what happened, and only the implausible row count in the log caught it. Had the
merge run, it would have purged against a feed with no usable rows.

So this script insists on three things the shell loop could not:
  1. the response parses as a LIST, not a dict;
  2. every page succeeds, with retries and backoff, and a hard abort rather
     than a partial feed if one does not;
  3. the total clears a plausibility floor before anything is written.

Nothing is written to the output path unless all three hold, so a bad fetch
leaves the previous good feed in place instead of replacing it with wreckage.
"""
import argparse, json, sys, time, urllib.parse, urllib.request

BASE = "https://data.cityofnewyork.us/resource/tvpp-9vvx.json"
WHERE = "event_location like 'Central Park%'"
PAGE = 1000
MAX_PAGES = 20
# The feed has run 330-430 rows for months. A real collapse below this is
# either an upstream outage or a changed filter, and both need a human.
MIN_PLAUSIBLE_ROWS = 50


def fetch_page(offset, attempts=4, timeout=120):
    url = f"{BASE}?{urllib.parse.urlencode({'$where': WHERE, '$limit': PAGE, '$offset': offset})}"
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                if r.status != 200:
                    raise RuntimeError(f"HTTP {r.status}")
                body = json.load(r)
        except Exception as e:
            print(f"  offset {offset} attempt {attempt}/{attempts}: "
                  f"{type(e).__name__}: {e}")
            if attempt == attempts:
                sys.exit(f"ABORT: offset {offset} failed {attempts} times — "
                         f"leaving the existing feed untouched")
            time.sleep(5 * attempt)
            continue
        if not isinstance(body, list):
            # The error-object case. Retry: it is usually transient.
            print(f"  offset {offset} attempt {attempt}/{attempts}: "
                  f"got {type(body).__name__}, not a list: "
                  f"{json.dumps(body)[:160]}")
            if attempt == attempts:
                sys.exit(f"ABORT: offset {offset} never returned a list — "
                         f"leaving the existing feed untouched")
            time.sleep(5 * attempt)
            continue
        return body


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='/tmp/central_park_events_latest.json')
    ap.add_argument('--min-rows', type=int, default=MIN_PLAUSIBLE_ROWS)
    a = ap.parse_args()

    combined, offset, pages = [], 0, 0
    while True:
        pages += 1
        if pages > MAX_PAGES:
            sys.exit(f"ABORT: more than {MAX_PAGES} pages — refusing to loop")
        rows = fetch_page(offset)
        print(f"  offset {offset} -> {len(rows)} rows")
        combined.extend(rows)
        if len(rows) < PAGE:
            break
        offset += PAGE

    if len(combined) < a.min_rows:
        sys.exit(f"ABORT: {len(combined)} rows is below the plausibility floor "
                 f"of {a.min_rows} — not overwriting {a.out}")

    with open(a.out, 'w') as f:
        json.dump(combined, f)
    print(f"Wrote {len(combined)} rows -> {a.out}")


if __name__ == '__main__':
    main()
