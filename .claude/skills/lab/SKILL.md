---
name: lab
description: Use the CDSE JupyterLab (Large server) from the laptop without SSH, via `scripts/hk lab`. Use when code must run next to Copernicus data (whole GRD downloads, preprocessing, CFAR on full scenes), when the founder asks how to use the lab, or when a lab job needs checking.
---

# The CDSE JupyterLab, driven from here

Full guide and what is verified: `docs/lab.md`. Short version:

- **No SSH.** The lab is a JupyterHub single-user server. `hk lab` talks to it over its REST API (files) and the kernel websocket (code), authenticated by a token in `.env` as `LAB_TOKEN`. The founder gets the token once from the lab's Terminal: `echo $JUPYTERHUB_API_TOKEN`. It is valid while that server runs; after a restart, a new one is needed.
- **The founder starts the server** in the browser and picks **Large**. `hk` never starts it (the API could pick Small).
- **Only `mystorage/` survives** (10 GB, kept 30 days). Everything else, including `pip install`s, is wiped on restart. The server stops 8 hours after the last activity.

## Commands

```
hk lab whoami                      # user, server URL, last activity
hk lab doctor                      # CPUs, RAM, GPU, disk, /eodata, packages, network: run first, paste the facts into docs/lab.md
hk lab deploy [REF]                # git archive of REF -> mystorage/maris (+ pip install -r requirements-lab.txt)
hk lab sh 'cmd'                    # one shell command, output streamed back
hk lab py -f script.py             # run a Python file in a fresh kernel (or --session NAME to keep state)
hk lab bg NAME 'cmd'               # long job: nohup in mystorage/maris, log in mystorage/jobs/NAME.log
hk lab ps | tail NAME | stop NAME
hk lab put LOCAL REMOTE | get REMOTE LOCAL | ls [PATH]
hk lab kernels [--kill] [--specs]
```

## Rules

- Results that must survive go under `mystorage/` and are pulled back with `hk lab get` into `$MARIS_DATA/runs/`. Raw GRDs can live in the lab's scratch disk (wiped on restart) if they are re-downloadable.
- 10 GB is small: one whole-sea day is several GRDs of 1–2 GB each. Download, process, keep only the tiles/detections, delete the GRD.
- Never print `LAB_TOKEN`. Never run `env` unfiltered on the lab (it holds tokens).
- A lab job is a job: it appears in the tick via `hk lab ps`.
