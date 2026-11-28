- **major — [maris/labelkit.py:363](/home/jorobg/Coding/Maris-wt/026-label-kit/maris/labelkit.py:363):** Collection silently replaces supplied split declarations with the manifest split. A returned GeoJSON declaring `train`, at collection or feature level, becomes `test` under a test manifest and can produce falsely held-out scores. **Smallest fix:** reject any supplied split that disagrees with the manifest before publication.

- **major — [maris/labelkit.py:356](/home/jorobg/Coding/Maris-wt/026-label-kit/maris/labelkit.py:356):** Duplicate detection relies on byte-identical coordinates after reprojection. Returning the same ship as a projected shapefile and WGS84 GeoJSON can therefore create two labels. An in-memory probe confirmed that round-trip differences of roughly `8e-15°` evade this check; two nearby detections then score TP=2, FP=0 instead of TP=1, FP=1, inflating precision from 0.5 to 1. **Smallest fix:** reject multiple returned datasets for the same area; this is simpler than introducing tolerant geometric deduplication.

- **minor — [tests/test_labelkit.py:33](/home/jorobg/Coding/Maris-wt/026-label-kit/tests/test_labelkit.py:33):** The crop fixture is spatially constant, so reading the wrong source window while writing the expected transform still passes. **Smallest fix:** add distinct patches at known source pixels and assert their independently calculated crop positions, including across a block boundary.

Checked the requested diff, task acceptance, changed files, and relevant geometry/provenance helpers. Found right:

- Linear power uses `10*log10`, with the specified stretches and separate nodata value. Rectangle lengths and land areas use local metre projections; crop dimensions use ellipsoidal distances.
- AIS queries use UTC and the logger’s timestamp format, including ±15-minute endpoints.
- Area filtering precedes assignment; disjoint gaps remain excluded, original IDs survive filtering, and accepted matches remain one-to-one within the inclusive metre gate. Neutral labels exclude only their matched detections.
- Scoring expectations are hand-counted; stretch values and the 120 m rectangle provide independent expectations. Legacy scoring remains unchanged without labelled areas.
- Implementation is reasonably lean and reuses existing helpers. No unnecessary framework or substantial dead code found.
- No files changed and no suites rerun; only a small in-memory numerical probe was executed.