# constellr thermal layer for Maris: corrected proposal

Supersedes the Antigravity draft `constellr-integration-proposal.md` (28 Nov). Branch `constellr`.

**One line.** Radar sees a ship's hull; thermal infrared sees its engine heat. With both at the same moment, Maris can tell a dark ship that is under way from one that is drifting or loitering over a cable, and can flag heat sources that radar misses.

**Where we are.** The thermal detector runs on the five real constellr sample scenes. We have no constellr image taken at the same time as a Sentinel-1 pass, so the radar + thermal step is shown on a clearly labelled **simulated** coincident pass. Funding would pay for tasking constellr passes at the same time as Sentinel-1, which turns the simulation into evidence.

## 1. What the real samples show

Run: `make thermal-demo` (28 Nov). Cue = warm cluster of sea pixels ≥ 900 m from land, above both 4 robust σ and an absolute 1.0 K floor, 1–40 pixels.

| Scene (UTC) | Day / night | Clear open sea | Sea noise σ | Clusters above 3σ / 4σ / 5σ (no floor) | Cues at 1.0 K floor |
|---|---|---|---|---|---|
| Bulgaria–Shabla, 8 Nov 11:46 | day | 53 % | 0.059 K | 759 / 231 / 104 | **1**: +1.53 K, 4 px, 5 km offshore, cold trail −0.62 K beside it (43.3333 N 28.5155 E) |
| Strait of Hormuz, 22 Oct 21:17 | night | 62 % | 0.074 K | 627 / 146 / 43 | **1**: +2.05 K, 9 px, cold trail −0.73 K (26.1591 N 56.5540 E) |
| Kozloduy NPP, 28 Jul 20:46 | night | 4 % (Danube) | 0.20 K | 0 | 0 |
| Canada wildfires, 2 Nov 21:30 | day | 0 % | — | — | 0 |
| Alaska (open data), 13 Feb 09:20 | night | 0 % (36 % of the scene is sea ice, median −30.5 °C) | — | — | 0 |

What this means:
- **The sensor is quiet.** Sea noise of 0.06–0.07 K means a ship's heat stands out clearly once it's there.
- **The sea itself has texture**: fronts, eddies and upwelling. A plain "3σ above background" rule, as in the draft, gives hundreds of clusters per scene. The 1 K floor and the 900 m coast buffer are what keep this honest.
- **Both cues look like a ship and its wake** (a hot spot with a cold trail next to it). Neither is confirmed: there is no AIS or radar from those times.
- **Night works.** Hormuz is a night pass. Kozloduy is night too but has hardly any water.

## 2. What was wrong in the draft, and the fix

| Draft | Problem | Fixed version |
|---|---|---|
| 3σ threshold, 1–15 px | 231–759 texture clusters per scene | 4σ **and** 1.0 K floor, 900 m coast buffer, 1–40 px |
| Cloud = band 1, water = band 4 | Band 1 (0-based) is cast shadow; at night the shadow band is all nodata, so the draft's filter drops all the sea | Cloud band 0, static water band 3, shadow nodata = clear |
| Treat all "water" as sea | Alaska's "water" is sea ice at −30 °C; every open-water lead looks hot (481 false cues) | Colder than −2 °C = frozen, excluded |
| `maris.fuse` on the Shabla scene and a "same-day" SAR pass | Sentinel-1 passes the Black Sea at about 03:40 and 15:40 UTC; Shabla is 11:46, ≥ 3 h 54 min away. A ship moves up to 180 km in that time | Fusion pairs only passes ≤ 15 min apart, otherwise it refuses and says why. Shown on a labelled simulation until tasking is funded |
| `maris.drift`: heading from blob shape, speed from size, "may cross cable in 4.2 h" naming a real MMSI | No heading in our detections (and a blob points both ways); speed is invented; precise times naming a real ship are unsupported | Phase 2: an honest **reach zone** (how far a ship could get at 15 kn in 1/3/6 h, crossed with cables). No named-ship arrival times |
| Shabla "in the AOI, near Shabla" | The scene covers Kaliakra–Balchik and the sea off Varna (43.0–43.4 N, 28.3–28.6 E) | Correct footprint in every summary |
| Kozloduy as a Black Sea asset | It's on the Danube at 23.8 E, outside the AOI | Calibration / night example only |

## 3. What is built (branch `constellr`)

| Piece | What it does | Output |
|---|---|---|
| `maris/thermal.py` | Real detector for any constellr LSTprecision product (both folder layouts) | `$MARIS_DATA/thermal/<product>/thermal.geojson`, `.summary.json`, `thermal.png`, `thermal_overlay.png`, `thermal_anomaly.tif` |
| `maris/fuse.py` | Radar ships × thermal cues. Each ship reads *heat* / *no heat* / *no view*; heat without a radar ship = *thermal only*. Refuses when passes are > 15 min apart | `fuse.geojson`, `fuse.summary.json` |
| `maris/thermal_sim.py` | **SIMULATED** coincident pass: keeps real Shabla sea texture (clipped below the floor), injects hull heat (0.6 K + 1.2 K per 100 m, capped at 4 K, only if the engine runs) and a cool wake along the course | `$MARIS_DATA/thermal_sim/SIMULATED_*/` with `truth.geojson` |
| `docs/demo/thermal_scenario.geojson` | 6 illustrative ships (fake MMSIs 999…) on neutral sea in the Shabla footprint | — |
| `app_thermal.py` | Streamlit page: map with thermal overlay, cues, radar ships coloured by thermal reading, quicklook, tables, "how it works". Reads files only; SIMULATED banner on every simulated screen | `streamlit run app_thermal.py` |
| Tests | 19 tests on tiny hand-built rasters (`tests/test_thermal*.py`, `test_fuse.py`, `test_app_thermal.py`) | `make check` |

Simulated scenario result (28 Nov run), the same detector and fusion code as for real data:

| Ship (illustrative) | Truth | Maris reading |
|---|---|---|
| sim-dark-1, 180 m, dark, 2.5 km south of the Balchik–Poti route, heading NE | engine running | **Radar + heat**, +2.7 K, cold trail |
| sim-ais-1, 190 m cargo on AIS, 12.4 kn | running | **Radar + heat**, cold trail |
| sim-dark-2, 70 m, dark | engine off | **Radar, no heat** → drifting or loitering |
| sim-ais-2, 120 m on AIS at anchor | off | **Radar, no heat** |
| sim-small-1, 25 m, dark | running, but only 0.9 K | **Radar, no heat** (+0.87 K, below the 1 K floor): too small for 30 m pixels (an honest limit) |
| sim-wood-1, 60 m wooden boat, missed by radar | running | **Heat only** (+1.32 K), flagged for review |

## 4. Pitch flow (90 seconds)

1. **Real constellr sample, Hormuz at night**: "0.07 K sea noise; one heat spot with a cold wake behind it, at night, when optical satellites see nothing."
2. **SIMULATED coincident pass off Kaliakra** (banner visible): "Same radar ships, now with heat. The dark ship near the cable is under way; the other dark ship is cold, so it's drifting or loitering. And a wooden boat radar missed shows up as heat only."
3. **The ask**: "This simulation becomes evidence once constellr images the Black Sea at the same time as Sentinel-1."

Never present a simulated number as a measurement. Every simulated file, map and table says SIMULATED.

## 5. What funding buys, and how we'd prove it

1. **Tasking timed to the radar passes**: constellr passes over the Bulgarian and Romanian EEZ within 15 min of Sentinel-1 (about 03:40 and 15:40 UTC), plus night passes between them.
2. **Validation**: 20+ coincident passes with our AIS log as ground truth. Report the share of AIS ships under way that read *heat* and of anchored ones that read *no heat*, and the *thermal only* false-alarm rate per 1,000 km². These numbers are computed by code, not from the simulation.
3. **Phase 2 reach zone**: for each dark ship, the area it could reach at 15 kn in 1/3/6 h, crossed with cables and pipelines. Warnings go to operators and coast guards as candidates for review.

## 6. Limits we state up front

- 30 m pixels: boats under about 30 m running a small engine stay below the 1 K floor.
- One image per pass gives position, not track. Course comes from the wake direction or AIS.
- Thermal can't see through cloud. Radar still covers those ships, which then read *no view*.
- Heat model in the simulation is a plausible assumption, not calibrated. Coincident passes would replace it.

## 7. Run it

```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
make thermal-demo                 # ~10 s: 5 real samples + 1 simulated pass + fusion
streamlit run app_thermal.py
# Real radar ships from a Maris run overlapping the Shabla footprint, instead of the scenario:
THERMAL_S1_SCENE=<S1 product name> make thermal-demo
```
