Synthetic scan cases. No catalogue excerpt or pitch evaluation labels.
The synthetic metric projection maps one coordinate unit to 1000 metres.
Pipeline x=0, y=1..4 has length 3 km; the shorter footprint clips it at y=2
for 1 km. The near footprint starts 1 km away, the far one 3 km away.
Land is x<=0; the first footprint is half sea by hand rectangle areas.
AIS window endpoints are included, duplicate MMSIs count once, and reports
outside the footprint/window do not count. All expected values are hand derived.
GB/MB are decimal: 20 GB reserve + 3 GB product needs exactly 23,000,000,000 bytes.
Large-file tests use sparse files in pytest temporary directories, not fixture data.

`step.py` is a synthetic child CLI, launched under a real memory cap. It writes
three-byte raw data, a five-byte sigma0 surrogate and four-byte prep/mask
surrogates; its saved counts (3 detections; 1 matched, 1 dark, 1 uncovered;
1 LOW, 1 MEDIUM, 1 HIGH) are hand supplied. Its image bytes are cache surrogates,
not radar evidence. App integration separately uses the existing 2×2-pixel
`app/fixture.json` and `app/demo.json` fixtures to prepare actual PNG overlays.
Those tests prove both overlays remain byte-identical after owned cleanup,
while changed settings, inputs, images or incomplete manifests are rejected.
Deferred GPU tests replace the remote launcher with this same child fixture;
no network, GPU or production data is used.
