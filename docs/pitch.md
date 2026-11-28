# Maris pitch: choose the next vessel to review

Presenter copy for the Sunday pitch. The three-minute duration and two-minute
alternative come from [the task brief](../tasks/037-pitch-script.md); all timings
below are rehearsal allocations, not measured product performance. Read only the
quoted words aloud. Bracketed names need the team's actual owners before delivery.

## Three-minute script, 0:00–3:00

The five demo stages follow [docs/demo.md](demo.md): select the scene, then click
**Next** four times. Launch and prepare before the pitch using that document's
commands. Use the approved cached scene; do not fetch or compute on stage.

| Time | Action | Say |
| --- | --- | --- |
| 0:00–0:20 | Opening; show the decision slide. | “A Black Sea analyst is choosing which vessel near a cable to review first. Radar shows a target. Its broadcast may be missing, and the cable may be close. Maris brings those clues together so the analyst can choose where to look.” |
| 0:20–0:35 | Demo stage: **Scene**. Point to the footprint and acquisition label. | “We start with a dated Copernicus Sentinel-1 radar pass. This is a replay of cached evidence. Radar gives us a view through cloud and darkness.” |
| 0:35–0:55 | **Next → Radar**. Point to candidates; hover the count's source help. | “These marks are vessel candidates from the radar image. The count comes from the saved detection summary. A bright return can also be clutter, so every candidate needs evidence we can inspect.” |
| 0:55–1:15 | **Next → AIS**. Point to matched candidates and unmatched broadcasts. | “We compare radar with AIS broadcasts received around the acquisition time. A dark candidate has no matching broadcast in this comparison. Reception gaps can cause that too. A position disagreement is a reason to check, not proof of spoofing.” |
| 1:15–1:35 | **Next → Risk**. Point to infrastructure, reasons and any placeholder label. | “The saved rules combine proximity to cables or pipelines with the available vessel evidence to order the review queue. These are explainable priority scores. Any route labelled placeholder is illustrative; an operational pilot needs verified infrastructure positions.” |
| 1:35–1:55 | **Next → Review**. Show the draft, chip, time and reasons; use the fallback line below when applicable. | “The analyst gets a radar crop, position, acquisition time and recorded reasons. This card supports human review. The next action is to compare the evidence with patrol or vessel traffic service observations before deciding what to do.” |
| 1:55–2:10 | Evidence slide; the ledger below supplies the source. | “We have inspected real radar candidates and compared detectors. That helps us find problems; it does not establish accuracy. Pitch counts, held-out precision and recall are still to fill after labels.” |
| 2:10–2:25 | Prior-art line; sources below, not read aloud. | “SheerSea at CASSINI eleven already proposed SAR–AIS reconciliation, and Sun and colleagues combined CFAR with machine learning; our focus is the cable and pipeline review workflow, with the evidence and uncertainty visible.” |
| 2:25–2:45 | Buyer and pilot ask. | “Our proposed buyers are cable and pipeline operators, paying for a monitoring pilot and then an analyst-team subscription. Demand and pricing are unvalidated. We are seeking an operator to provide a verified corridor and analyst feedback, measuring review time, false alarms and missed vessels.” |
| 2:45–2:55 | Team slide; replace the placeholders with confirmed owners. | “Our delivery roles are [name: radar], [name: AIS and matching], [name: analyst experience], and [name: customer and pilot work].” |
| 2:55–3:00 | Close on the review decision. | “Maris helps the analyst choose what to review next.” |

At the review stage, replace its first sentence according to the visible state:

- **Draft available:** “This is a draft candidate for review, with its radar crop and recorded reasons.”
- **Fallback visible:** “No cached alert draft is available; this labelled fallback shows the highest-ranked risk candidate for review.”
- **Evidence unavailable:** “This evidence is unavailable in the cached run; we cannot draw a conclusion from it.”

Keep the remaining review sentences. Never describe the fallback as a generated
alert or imply the scene contains a threat. If a stage has no dark candidates or
position disagreements, explain the category without pointing to an invented
example. If no candidates exist, say so; continue to the recorded evidence limits.

## Evidence ledger: what we can defend

No result count or accuracy percentage is approved for the spoken script or
slides yet. The repository's pitch rule requires code-computed results from a
labelled test set separate from training, with its filename in the summary.
Pitch counts and accuracy are **to fill after labels**. Product identifiers and
acquisition times are source metadata, not accuracy claims.

The historical counts below are **backstage troubleshooting context only**,
from recorded inspections rather than measurements performed for this script.
They explain the demo's possible states; do not read them aloud or put them on
slides. The app's operational totals describe its cached run; quoting those
totals as pitch results also needs the labelled-test evidence required above.

| Claim or number | Source file and scope | How to use it |
| --- | --- | --- |
| CFAR and xView3 found the same **5 ships** in the Burgas Bay comparison. | [tasks/006-cfar.inspect.md](../tasks/006-cfar.inspect.md), “xView3 … vs CFAR on A1F4, 12:55”; crop grid `xview3_compare.r34-10m-v1.png`. | Backstage historical observation; no labelled-test filename is established here, so this count is not approved for the pitch. |
| The inspected alert run had **0 MEDIUM+ alerts**, with **5 LOW ships**. | [tasks/028-demo-mode.inspect.md](../tasks/028-demo-mode.inspect.md), opening record after `maris.alerts`. | Explains why a fallback is legitimate; never promise a high-risk alert on this scene. |
| The historical scene is `S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4`; acquisition start **2026-11-28 04:21:15 UTC**. | Product name in both inspection files above; timestamp encoded in the product name. | This identifies the historical comparison only. The selected pitch scene may differ; read its on-screen product and acquisition time. |
| Live scene counts, match categories, risk totals and draft availability: **read the selected cache**. | `$MARIS_DATA/runs/<SCENE_ID>/detect.summary.json`, `match.summary.json`, `risk.summary.json`, `alerts/alerts.summary.json`, with the draft collection `alerts/alerts.json`; source display described in [docs/demo.md](demo.md). | Hover the displayed count's source; these are operational totals, not approved pitch results. Do not recount map dots, assume historical counts still apply, or turn LOW candidates into threats. |
| Pitch counts, held-out precision, recall, F1, labelled ship count and labelled area: **to fill after labels**. | Required evidence: actual `accuracy_<method>.json`/`.md` naming its labels file, test split, evaluated scenes/areas and method; contract in [tasks/013-accuracy.md](../tasks/013-accuracy.md). [tasks/035-evaluate.md](../tasks/035-evaluate.md) requests a consolidated table but is still marked ready. | Publish no result count or accuracy percentage until those results exist and the labels are confirmed separate from training/tuning. Synthetic test-fixture scores are never field accuracy. |

The comparison inspection contains earlier failed runs and later fixes; use the
specific comparison entry named above. [docs/now.md](now.md) records later CFAR
changes and pending calibration work on the western shelf, so counts from those
older detector versions cannot establish a current ranking. Detector selection
waits for labels. It also reports the guided demo working after fixes, whereas
the older demo inspection records a startup failure. Rehearse the selected cache
offline; this script does not certify that a fresh visual inspection has passed.

Prior-art sources: [docs/research/cassini-winners.md](research/cassini-winners.md),
“For Maris” and the SheerSea entry (**CASSINI 11**, spoken as “eleven”);
[tasks/032-xview3-detector.md](../tasks/032-xview3-detector.md), hybrid acceptance,
which cites **Sun et al., 2023**, CISP-BMEI, DOI
`10.1109/CISP-BMEI60920.2023.10373385` for CFAR plus a learned classifier.
This sentence acknowledges prior work; it does not claim Maris reproduced that
paper or invented SAR–AIS reconciliation.

Buyer, subscription and pilot statements are proposals, following the buyer,
team and evidence recommendations in
[docs/research/cassini-winners.md](research/cassini-winners.md#for-maris-ranked-changes-to-pitch-demo-and-submission).
There is no confirmed customer, price, partnership or revenue claim. The pilot
would compare analyst review time and false alarms with the current workflow,
and measure missed vessels against independently labelled held-out areas.
Agree success criteria with the operator before the pilot; no performance or
revenue forecast is implied. Team placeholders state proposed responsibilities;
confirm owners and actual contributions before speaking them.

## Two-minute cut: 0:00–2:00

Keep the same five stages and four **Next** clicks, following [docs/demo.md](demo.md).
Drop the standalone validation paragraph, count hover, extended radar-clutter
explanation and expanded pilot measures. Condense the opening, prior art and team
lines as below; retain the AIS uncertainty, placeholder warning, buyer and ask.
These are editorial cuts against the task brief's shorter duration. Read this
table instead of trying to shorten the longer script live.

| Time | Action | Say |
| --- | --- | --- |
| 0:00–0:15 | Opening, then **Scene**; point to the acquisition label. | “A Black Sea analyst is choosing which vessel near a cable to review first. Maris brings together a dated Copernicus radar pass, received AIS and infrastructure context.” |
| 0:15–0:30 | **Next → Radar**. | “These are radar vessel candidates, with their source recorded. We are replaying cached evidence. Held-out precision and recall are still to fill after labels.” |
| 0:30–0:45 | **Next → AIS**. | “A dark candidate has no matching broadcast in this comparison. Reception gaps can cause that too. Position disagreement needs checking; it does not prove spoofing.” |
| 0:45–1:00 | **Next → Risk**. | “Proximity and recorded rules order the review queue. Routes labelled placeholder are illustrative. An operational pilot needs verified positions.” |
| 1:00–1:20 | **Next → Review**. State the visible draft/fallback status first. | “This card supports human review: a radar crop, time, position and reasons. Check it against patrol or vessel traffic service observations before deciding what to do.” |
| 1:20–1:30 | Prior art. | “SheerSea proposed SAR–AIS reconciliation; Sun and colleagues combined CFAR with machine learning. We focus on cable and pipeline review.” |
| 1:30–1:45 | Buyer and ask. | “We seek a cable or pipeline operator for a paid monitoring pilot, providing a verified corridor and analyst feedback. An analyst subscription is our unvalidated business hypothesis.” |
| 1:45–1:55 | Team; use confirmed names and combined roles if needed. | “Our roles are [name: radar], [name: AIS and matching], [name: analyst experience], and [name: customer and pilot work].” |
| 1:55–2:00 | Close. | “Maris helps the analyst choose what to review next.” |

Use the same visible-state replacement sentence at **Review** as in the longer
script; it fits inside that stage's allocation. The evidence ledger supplies the
same sources and limitations for both versions. The abbreviated prior-art line
refers to the same CASSINI edition and paper named above.

## Slide outline

Use these seven slides for either duration (maximum from
[tasks/037-pitch-script.md](../tasks/037-pitch-script.md)); slides supporting the
demo can be held behind the live app. Each line below is the slide's content.

1. **The decision:** a Black Sea analyst chooses which vessel near a cable to review first; show the dated scene footprint.
2. **Radar evidence:** show the cached vessel candidates and source summary; candidates need checking.
3. **AIS comparison:** matched and no-match categories, with reception and observability limits visible.
4. **Review queue:** infrastructure proximity → reasons → radar crop and review card; label placeholders and any fallback.
5. **Evidence and prior art:** inspected real candidates; pitch counts and accuracy “to fill after labels”; SheerSea and Sun references from the ledger.
6. **Buyer and pilot:** proposed operator-funded monitoring pilot → analyst subscription; ask for a verified corridor and feedback, with demand and pricing unvalidated.
7. **Team and close:** confirmed names for radar, AIS/matching, analyst experience and customer/pilot work; “Maris helps the analyst choose what to review next.”

In the shorter version, skip the longer validation explanation on the evidence slide
and speak only the shortened prior-art line. Neither deck needs an accuracy
percentage before the held-out report exists.

## Questions judges may ask

- **How accurate is it?** Held-out precision, recall and pitch counts are **to fill after labels**. Scene inspections expose failures, but they are not a labelled test; the published report must name the test file, method and evaluated areas. [Accuracy contract](../tasks/013-accuracy.md), [current label handover](now.md).
- **What causes false alarms?** Speckle, split radar responses and calibration problems appeared in inspected runs. We inspect crops and preserve the evidence; sea masking and candidate filtering need validation on held-out areas, especially for small vessels. [Detector inspections](../tasks/006-cfar.inspect.md).
- **Does missing AIS mean the ship switched it off?** No. Our logger brief warns of uneven shore-station reception and thin offshore coverage. “Dark” means no match in the received comparison, not deliberate silence; AIS outside observable radar coverage is treated separately. [Logger limitations](../tasks/001-ais-logger.md), [matching handover](../tasks/008-matching.md).
- **Why not just use Global Fishing Watch?** It is useful context. The GFW SAR feed integrated here supplies density grids rather than individual ship ground truth. Maris assembles scene-level radar, received AIS, infrastructure reasons and a review card; we have not established superiority over GFW. [GFW integration](../tasks/016-gfw.md), [demo workflow](demo.md).
- **Can an alert establish illegal activity or be used as legal evidence?** This product drafts a candidate for human review, with provenance and checks against patrol or vessel traffic service observations. We make no claim of illegality or legal admissibility. [Alert wording contract](../tasks/027-alerts.md).
- **Does the risk score predict an attack?** No. It orders review using configured rules and available evidence; it is not a calibrated probability or a judgment of intent. Placeholder infrastructure cannot establish a real ship-to-cable distance. [Risk contract](../tasks/010-risk.md), [demo labels](demo.md).
- **Is this live, continuous surveillance?** The pitch replays precomputed files from a dated acquisition. New passes and AIS reception constrain coverage; this demo does not demonstrate continuous tracking. [Offline workflow](demo.md).
- **Who will pay, and is a pilot agreed?** The proposed buyer is a cable or pipeline operator; the offer is a paid monitoring pilot, followed by an analyst-team subscription. Demand, pricing and a pilot agreement remain unvalidated. [Business and pilot recommendations](research/cassini-winners.md#for-maris-ranked-changes-to-pitch-demo-and-submission).

## Before rehearsal

Confirm the name placeholders against actual team contributions. Choose the
approved cached product and use [docs/demo.md](demo.md) to prepare before going
offline. Walk through every stage on the disconnected laptop, checking the
product/time label, summary sources, placeholder warnings and whether Review
shows a draft, fallback or unavailable evidence. Do not change detections or
thresholds to manufacture an alert for the pitch.

If held-out results arrive, replace “to fill after labels” only with numbers
computed from that test set; cite the exact result and labels filenames, method,
evaluated area and split beside every number. Keep current-run operational
totals separate from test metrics. Do not promote the historical observations
or synthetic fixtures into accuracy results. Time the chosen script with the
actual clicks; if the app cannot open, describe the available cached evidence
honestly rather than claiming a live walkthrough succeeded.
