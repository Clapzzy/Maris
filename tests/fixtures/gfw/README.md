# GFW response fixtures

SAR responses recorded from official documentation on 2026-11-28.

- `sar_unmatched.json`: verbatim response JSON from
  https://api-doc.globalfishingwatch.org/our-apis/documentation/docs/examples/report/report-example8
  (Chile, hourly unmatched SAR counts).
- `sar_matched.json`: verbatim response JSON from
  https://api-doc.globalfishingwatch.org/our-apis/documentation/docs/examples/report/report-example9
  (Indonesia, matched SAR count; vessel fields are deliberately ignored).
- `empty.json`: hand-written empty collection using the documented pagination envelope.
- `gaps_page1.json`, `gaps_page2.json`: exact response bytes from two authenticated
  POSTs to `https://gateway.api.globalfishingwatch.org/v3/events`, recorded
  2026-11-28 using `User-Agent: maris-hackathon/0.1` and `GFW_TOKEN` (not recorded).
  Both use `datasets=["public-global-gaps-events:latest"]`,
  `startDate=2020-01-01`, `endDate=2026-11-28`, `timeFilterMode=OVERLAP`, and the
  bbox polygon `[27.4, 40.9, 41.8, 46.7]`. Page 1 uses offset=0/limit=1;
  page 2 offset=1/limit=6. The seven events include gear/device identities;
  these are reference gap records, not seven verified ship incidents.
  The returned metadata resolves the dataset to `public-global-gaps-events:v5.0`.
  The pagination test replays this underfilled-first-page sequence to prove
  offsets follow the actual response, not the requested page size.

Tests' expected polygons are hand calculations: HIGH is a 0.01-degree grid,
so each boundary is center +/- 0.005 degrees. Periods are hourly UTC bins,
not acquisition times. Counts add across match categories, never across time
as though they were unique vessels. Synthetic merge/error cases are identified
in the tests. No fixture is an accuracy label. Gap expectations are transcribed
by hand from the recorded response, including short ssvids that are not MMSIs.

Protocol references:
https://api-doc.globalfishingwatch.org/our-apis/documentation/docs/v3/4wings/report
https://api-doc.globalfishingwatch.org/our-apis/documentation/docs/v3/events/get-all-events
https://api-doc.globalfishingwatch.org/our-apis/documentation/docs/v3/general-api-doc/pagination

The APIs' documented `metadata.dateRange` is the requested interval, not global
availability. Summaries report the newest returned bin/event with an explicit
query scope; empty responses report null. They do not imply current coverage.
