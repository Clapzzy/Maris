---
name: freeze
description: Sunday 29 Nov run-up to code freeze (14:00) and TAIKAI submission (15:00) for Maris. Use from Sun 10:00, or when the founder says "freeze", "submit" or "are we ready to pitch".
---

# Freeze and submit

From Sun 12:00, bug fixes only. Nothing merges after 14:00 except a fix for something broken on the demo laptop, with the founder's yes.

## Checklist (report each line as done / not done / owner)

1. **Demo runs on cached results.** On the demo laptop's checkout: `git log -1` equals `main`; the app starts with the network off and shows the golden scene and the 3 hotspots. Last `/inspect` on that commit: all PASS. Screenshot each demo step.
2. **Numbers on slides** match the latest inspection's "numbers safe for slides", each with its source file. Accuracy is on the held-out Black Sea test set, split by ship size, including misses.
3. **Backup video** (Sun 12:00, designer): recorded from that commit, on two laptops and a USB stick.
4. **Repo.** `hk check main` green; README says what Maris is, how to run the app on the cached scene, data sources and licences (SAR-VesselBench licence noted if used). Push only with the founder's yes. No `.env`, tokens or large data in Git (`git ls-files | xargs du -ch | tail -1`).
5. **TAIKAI** (pitch lead): project published, Bulgaria location tag, Challenge #3 category, all members added, deck uploaded, GitHub link, short summary. Check whether the deck is due before 15:00.
6. **Judging criteria, a third each.** Relevance (Challenge #3 in its own words; Sentinel-1, Copernicus Marine, Galileo OSNMA/EWSS shown), innovativeness and value for users (what EMSA and GFW do not do: cable risk, spoofing check, civilian alerts, whole Black Sea), team (role split slide).
7. **Honest limits slide:** one pass every 1–4 days, ships under ~20 m invisible, results hours after the pass, thin AIS offshore and in war-affected waters.

Send the founder the checklist state at 12:00, 13:30 and 14:00 (`PushNotification`, at most 8 lines, blockers first). After 15:00 stop the loop.
