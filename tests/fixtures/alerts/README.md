# Synthetic alerts fixtures

No real vessels or observations. `risk.geojson` follows task 010's output schema.
Hand-added points: dark 3 + near cable 3 + length 1 = 7; matched near cable 3
+ slow 2 + AIS gap 2 = 7; suspected spoofing 3; far dark 3; outer cable 1.
Expected order: matched (600 m), dark (1400 m), spoof (15000 m), dark with
unknown infrastructure distance. LOW adds the last ship. Reasons are copied
verbatim, not recomputed by alerts. `dark.md` is the hand-written golden draft.
Sofia is UTC+2 on 27 November and UTC+3 on 27 June. Decimal minutes are degrees
times 60, rounded to hundredths with carry. All output uses temporary directories.

`raster.json` generates a two-band 160 × 160 float32, NaN-nodata WGS84 raster
at about 10 m/pixel (in tests only). The full file is never checked into git.
10*log10(0.01) = -20 dB, giving 51/255 over [-25, 0]; VH is deliberately
different to catch reading the wrong band. A 1 km crop spans about 100 pixels
per side; the small latitude approximation is allowed 1 pixel tolerance.
The centre/edge/outside crops test coverage independently of the alert code.
