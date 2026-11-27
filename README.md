# Maris

Maris finds every ship in Sentinel-1 radar passes over the Black Sea, flags the ones that are dark (no AIS) or whose AIS position disagrees with the radar, ranks them by risk to undersea cables and pipelines, and drafts alerts for authorities and nearby civilian vessels. Built at the 12th CASSINI Hackathon (Challenge #3), 27–29 November 2026.

## Working in this repo

- `AGENTS.md`: rules for Codex sessions. `CLAUDE.md` and `docs/hq.md`: the Claude command center.
- `scripts/hk status | new | spawn | result | check | merge | sync | job | lab`: the command center tool (Python 3.11+, stdlib only).
- `docs/lab.md`: using the CDSE JupyterLab from the laptop without SSH.
- Secrets go in `.env` (see `.env.example`); large data in `data/` (git-ignored).
