# 041-sar-classifier

**Title.** Ship-type classifier for radar chips, trained on public Sentinel-1 data on the A5000
**Size.** M
**Status.** merged 653a80fe
**Area.** maris/classify.py, requirements-classify.txt, tests/test_classify.py, data/train/ (untracked)
**Secrets.** none

## Goal
For dark vessels (no AIS) we only have radar. Train a small CNN that labels a Sentinel-1 chip as cargo / tanker / fishing / other, with an honestly measured accuracy, so the app can say "probably a tanker (radar model, 78% on held-out data)".

## Acceptance
- Increment 1 (probe; write findings here): find a public Sentinel-1 ship-type chip dataset downloadable without registration: OpenSARShip / OpenSARShip 2.0 (Sentinel-1, AIS-labelled types), FUSAR-Ship (Gaofen-3, only if nothing Sentinel-1 is available), others. Record URL, licence, size, classes and counts, polarisation, pixel spacing, chip format. Stop and write a Question if nothing usable is reachable.
- Increment 2: `python -m maris.classify prepare` builds train/val/test splits by source scene (no scene in two splits), chips rendered like ours (VV and VH dB, the same stretch as runs/<scene>/chips), classes merged to cargo / tanker / fishing / other with counts reported. `python -m maris.classify train` (ResNet-18 or similar, ImageNet init, 64–128 px chips) runs on one GPU in under 45 minutes and writes `data/models/classify/<run>/model.pt` + `metrics.json` (per-class precision/recall, confusion matrix, test-set accuracy).
- `python -m maris.classify apply --scene S` adds `type_model`, `type_model_score` to a copy of the scene's ships (from detect chips), never overwriting inputs.
- Runs on the A5000: provide `scripts/a5000_classify.sh` that rsyncs code + prepared data to `a5000:maris/` (venv `~/maris/venv` with torch 2.9.1+cu128; uv at `~/maris/bin/uv` for missing packages, never replacing torch), trains on GPU 1, copies the model back. Your sandbox cannot ssh: give the exact `scripts/hk job start` command.
- Tests with a tiny synthetic dataset and a fake model. make check green.

## Approach
1. Probe public OpenSARShip / OpenSARShip 2.0 downloads first; record provenance, access, radiometry and labels; stop if unusable.
2. Increment 1: pin dataset findings in a small fixture; validate inventory/provenance checks; run `make check`.
3. Increment 2: implement scene-disjoint preparation and bounded GPU training in `maris/classify.py`, pinned optional dependencies and config settings.
4. Verify rendered pixels, class merging, split isolation and held-out metrics against hand-calculated tiny fixtures; run `make check`.
5. Increment 3: implement immutable scene inference and `scripts/a5000_classify.sh`; test fake-model predictions and job script contract; run `make check`.
6. Leave all downloads/training requiring minutes to an exact command-center job command; record receipts and limitations here.

## Probe findings (increment 1, 2026-11-28)
- Official landing page: https://opensar.sjtu.edu.cn/DataAndCodes.html ; project description: https://opensar.sjtu.edu.cn/openSAR.html . No login needed. HEAD and bounded byte ranges returned HTTP 200/206.
- Direct archives: `https://opensar.sjtu.edu.cn/openSAR/OpenSARShip_1.zip` (915,975,292 bytes; 41 scene ZIPs), `OpenSARShip_2.zip` on the same path (913,504,210 bytes; 46 scene archives, including RARs), `OpenSARShip_original_zip.zip` (1,826,141,314 bytes; combined releases), `OpenSARShip_uint8.zip` (33,710,624 bytes).
- Selected initial source: OpenSARShip_1, **22 GRD DV scenes only**; exclude 19 SLC scenes. Public author page reports 34,528 chips for the combined collection; actual selected counts are computed during prepare, not inferred from that total.
- Licence: no explicit dataset licence found on the official download/project pages or sampled scenes. Authors request citation of Huang et al., DOI 10.1109/JSTARS.2017.2755672, and Li et al., OpenSARShip 2.0 (BIGSARDATA 2017). Do not claim a CC licence or redistribute upstream data.
- Original scene ZIPs contain `Ship.xml`, scene metadata XML, `Patch`, `Patch_Cal`, `Patch_RGB`, `Patch_Uint8`. Calibrated GRD samples are two-band float32 TIFF, without CRS/band descriptions. Newer metadata explicitly gives band 1 VH, band 2 VV; older metadata has '-' polarisation fields. Use configured VH,VV fallback for that release. Patch_Cal is the calibrated power source; never reinterpret uint8/JPEG as sigma0.
- Sampled GRD metadata gives 10 m range spacing and 10.00878 / 10.01915 m azimuth spacing. Chips have variable sizes (sample 73x73); resolution is not the same as sample spacing. Maris preparation centre-crops/zero-pads native pixels to detector chip size, without resizing ground scale.
- Labels: broad AIS types in `Ship.xml`, joined by integer centre x/y to chip filenames; 70–79 cargo, 80–89 tanker, 30 fishing, known remaining types other; unknown/reserved labels excluded. Selected OpenSARShip_1 sample contains 12 calibrated chips (10 cargo, 2 tanker); newer OpenSARShip_2 sample contains 14 TIFFs but its Ship.xml has malformed trailing content and fails strict parsing. Do not use that release without a separately reviewed repair. No class counts for the full calibrated subset have been invented.
- Independently counted uint8 ZIP inventory (VV chips; **not** selected training data): cargo 9423, tanker 2660, fishing 202, other 559 = 12,844 total. Individual other counts: dredging 182, tug 150, passenger 85, law enforcement 37, pilot 27, SAR 19, towing 18, high-speed 13, port tender 12, wing-in-ground 11, pleasure 5. This archive lacks trustworthy scene mapping/render stretch and is rejected.
- Probe artifacts (central inventories and two small scene samples) live in `/home/jorobg/Coding/Maris/.hk/scratch/041-sar-classifier/`; no full download or training ran. Sentinel-1 reachable, so FUSAR fallback was unnecessary.

## Receipts
- Increment 1: targeted inventory fixture tests: exit 0 (2 passed); `make check` exit 0: 1195 passed in 143.57 s; scratch `check-1.log`.

- Increment 2: `make check` exit 0: 1203 passed in 144.66 s; after final integrity changes, exit 0: 1203 passed in 151.87 s (`check-2-final.log`). Targeted fixture tests: 10 passed.

- Increment 3: targeted synthetic/fake-model/fake-remote tests exit 0: 22 passed; shell syntax, CLI help and `git diff --check` exit 0. Final `make check` exit 0: 1215 passed in 148.74 s (`check-3.log`).

## Deviations
- Outside the named module/test/requirements area: added classifier settings to `config.yaml`, tiny fixture files under `tests/fixtures/classify/`, and the explicitly requested `scripts/a5000_classify.sh`.
- Added `fetch` CLI and wrapper `--prepare` so the command center can perform the full download/prepare/train handoff in one job. No packages installed, full archive downloaded, SSH attempted, or GPU training run in this session (per long-work/sandbox rules).
- All inference candidates receive model fields in a new `classify.geojson`; AIS/matching inputs remain unchanged. The model summary carries measured test accuracy separately from uncalibrated softmax scores.
- Preparation refuses missing class coverage across scene-disjoint splits; it does not silently weaken the four-class acceptance. Training uses validation only for checkpoint selection and reports the test manifest/checksum, per-class metrics and confusion matrix.
- The 40-minute training-loop cap and 45-minute remote command timeout are configured; actual A5000 end-to-end runtime and real-data accuracy are **not yet verified**. No trained checkpoint or pitch accuracy is claimed.
- Remote failures preserve isolated work and the shared A5000 lock for command-center inspection; no process is killed. Successful jobs remove only their own isolated work/lock and retain the returned local model.
- No explicit upstream dataset licence was found; this is recorded as unknown, not replaced by an inferred licence. No data/weights are committed.

## Questions
None requiring an implementer stop. Operational follow-up: verify the dataset's reuse terms before redistribution; recommended: retain author citation and do not redistribute upstream chips.

## Next
Run from this worktree (command center only; downloads ~916 MB, prepares and verifies all four classes, then trains on A5000 GPU 1):

```bash
scripts/hk job start sar-classifier-041 --mem 9G -- scripts/a5000_classify.sh --data /home/jorobg/Coding/Maris/data --prepare --run opensarship-v1-041
```

Expected outputs: `/home/jorobg/Coding/Maris/data/models/classify/opensarship-v1-041/{model.pt,metrics.json,train.summary.json}`. Inspect `metrics.json` and actual runtime before citing any accuracy. Prepared manifests/counts live under `data/train/opensarship/prepared/`; unknown AIS codes are excluded, selected scene chips are split by scene only. If coverage/strict XML validation fails, inspect the logged data issue; never relax scene isolation or relabel automatically. Cached ImageNet initialization may fetch the official torchvision ResNet18 weights (~45 MB) on the A5000; no paid service or credential.

After a successful job, apply to a fresh scene with existing detector outputs:

```bash
MARIS_DATA=/home/jorobg/Coding/Maris/data python -m maris.classify apply --scene OFFICIAL_SENTINEL_1_PRODUCT_NAME
```

The default `classify.model_run` selects `opensarship-v1-041`; `--model` accepts an explicit model directory under `data/models/classify/`. Outputs are `runs/<scene>/classify.geojson` and `classify.summary.json`. App integration is outside this task. Existing outputs are refused; use a fresh model run/prepared directory for retries. Do not remove an A5000 lock after a timeout until command center verifies that the job has ended.
