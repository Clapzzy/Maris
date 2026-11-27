Inspected: main a55bd02, 28 Nov 00:25, by the command center.

| Check | Result | Evidence |
| --- | --- | --- |
| Fetch completes on a covered box | PASS | job sh-dev2: 16 tiles (9 requests, 7 cache hits) for S1C_..._20261124T155932_..._BA35, bbox 27.9 42.9 28.9 43.6 (footprint covers 100% of the box per scenes.json) |
| sigma0.tif holds data | FAIL | 8109 × 7793 px, VV valid fraction 0.0 (all NaN or ≤ 0), quicklook fetch.png is blank white |
| Data exists in Sentinel Hub | PASS | SH Catalog API (`/api/v1/catalog/1.0.0/search`, collection sentinel-1-grd, same bbox, 20–28 Nov) returns 6 items, including `S1C_IW_GRDH_1SDV_20261124T155932_20261124T155957_010481_014F2A_8B94_CO` at 2026-11-24T15:59:32Z |

Finding: Sentinel Hub on CDSE ingests a converted copy whose id ends `_<4 hex>_CO` and differs from the OData product name (`_BA35` here). If the request filters by product id or matches on the name, nothing matches. Fix: filter the Process request only by timeRange (scene start..stop, padded by ±1 s) plus `acquisitionMode: IW`, `polarization: DV`, `resolution: HIGH`, and, if needed, `orbitDirection`; never by product id. First call the Catalog API with the same bbox and time window and refuse (before any Process request) when it returns no item; log the matched SH item id in the summary. Also check the evalscript returns `dataMask` and that the response is not silently all no-data (fail loudly when a tile's valid fraction is 0 while the Catalog says the item covers it).
Smallest fix: those request changes plus a test with a recorded Catalog response; then rerun job sh-dev2's command; fetch.png must show sea and the Varna–Balchik coast.
