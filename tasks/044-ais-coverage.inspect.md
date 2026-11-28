# 044 AIS coverage, cached demo inspection

**Status.** Both published entry points now show verified aggregate counts beneath the original provenance error. The full 0FF7 replay remains blocked. The follow-up wording increment passes its synthetic UI checks and the isolated 0FF7 replay.

Inspected trunk `4f53ed8` on 28 Nov 2026, 18:10–18:12 UTC, with scene `S1D_IW_GRDH_1SDV_20261124T040437_20261124T040502_005604_00ABDB_0FF7`.

| Check | Result | Evidence and smallest fix |
| --- | --- | --- |
| Open the published scene, both modes | FAIL | Guided mode shows “Cannot read cached demo” and standard mode shows “Cannot read cached scene”. Both errors name `no-tnr.grd.summary.json` and say “scene provenance disagrees”. The diagnostic names the exact scene with a trailing `.SAFE`. The current `grd.summary.json` gives the bare product name and the same acquisition time. Validate the summaries the app consumes and keep its provenance checks on those inputs. |
| Guided AIS caption and empty state | FAIL in isolated replay | Step 3 says “Comparing radar with received AIS separates matched vessels from candidates with no matching broadcast.” In fact the scene received zero reports. “No cached AIS positions available” leaves the reason ambiguous. When reception is known to be zero, use “No AIS reports were received in this scene window. Radar candidates are unverified.” Retain the cache warning for a missing input. |
| Draft versus fallback | FAIL in isolated replay | Step 5 is titled “Draft for review”. Its caption says “The evidence becomes a draft for human review”. The same screen shows “Top risk candidate · reasons fallback”. The alerts summary records zero drafts. For the fallback, use “Candidate for review” with “No alert was drafted for this scene.” Show the category “Unverified (no AIS coverage)” next to the existing “No AIS reception here at this time” reason. |
| Guided and standard category counts | PASS in isolated replay | Both display 101 “Unverified (no AIS coverage)”, 0 dark and 8 ignored, matching `match.summary.json`. Step 4 shows 101 low, 0 medium and 0 high, matching `risk.summary.json`. |
| Map labels and detail | PASS in component output | Each of the 101 unverified guided map labels in steps 3 and 4 uses “Unverified (no AIS coverage)”. The standard map also emits that label and the correct reception reason in popup content. Step 3's separate map key describes the category colours and received AIS markers generically. |
| Browser legend and popup appearance | NOT CHECKED | Streamlit AppTest exposes the Folium component payload and widgets. It does not paint the Leaflet map or simulate clicking its markers. |

**Approach and receipts.** Used Streamlit AppTest against `app.py` with the published data path in both modes. To inspect the screens behind the startup failure, a second run excluded exactly `no-tnr.grd.summary.json` from file enumeration in the test process. All artifacts stayed at their published paths. In that replay, the guided Next control advanced four times and both modes completed without a Streamlit exception. The isolated replay does not establish that the published entry point passes.

**Numbers safe for slides.** None. The tables above use cached process counts to diagnose the UI. Black Sea accuracy and pitch counts require independent held-out labels under the project rules.

**Follow-up approach, one increment.** Use the cached coverage and alerts summaries to select the captions in the guided UI. Exercise known-zero and missing-evidence cases with a synthetic fixture, retain the existing drafted-alert check and run `make check`.

**Summary-only approach, one additional increment.** On a selected run's load error, keep the error visible and independently read only the canonical match and alerts summaries. Cap each file read and whitelist the aggregate fields after validating product, acquisition time and step. Test both modes, missing and invalid input, source isolation, and the published 0FF7 error path.

**Follow-up receipts.** The two new AppTest cases and the existing drafted-alert navigation test passed (3 passed, exit 0). After the wording change, the isolated 0FF7 replay showed “The AIS archive contains no reports for this scene and time window, so vessel broadcasts cannot be verified” in step 3 and “Candidate for review” with “No alert was drafted for this scene” in step 5.

`make check` exited 2 after 917 tests passed. `test_recording_arguments_and_server_lifecycle` could not open the fixture's temporary localhost listener (`listen EPERM`). The log is `/tmp/maris-044-copy-check.log`.

**Summary-only receipts.** At 18:21 UTC, launched the unchanged published cache in Streamlit AppTest with both guided and standard arguments, without a file exclusion. Each mode displayed the original `no-tnr.grd.summary.json` provenance error, then “Cached summary only” with 0 received AIS reports, 101 unverified, 0 dark and 0 drafted alerts. No map, individual detail or guided navigation was available on either error screen. These are diagnostic counts only.

The fallback, guided, standard and detector UI suites passed together (78 passed, exit 0, `/tmp/maris-044-summary-focused.log`). The new fixture cases exercised wrong product, time and step, absent summaries, aliases, oversized files, negative and boolean counts, and independent acceptance of the other summary. Command center owns the combined `make check` receipt for this increment.

**Deviations.** The new captions are editable in `config.yaml` alongside the existing guided copy. In-process tests exercised the cached views. No published artifacts changed.

**Questions.** None.

**Next.** The summary-only screen is available on 0FF7. Full guided and standard replay of this scene still require reconciliation of the provenance disagreement.
