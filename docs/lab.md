# The CDSE JupyterLab ("Large" server) without SSH

The hackathon's compute is the Copernicus Data Space Ecosystem JupyterLab at <https://jupyterhub.dataspace.copernicus.eu>. It is a JupyterHub server: there is no SSH, but it has a full HTTP API, which is what `scripts/hk lab` uses. You (or Claude) can upload files, run code and shell commands, start background jobs and download results from the laptop.

## Facts from the CDSE documentation (checked 27 Nov 2026)

- Three flavours: Small, Medium, Large. CPU and RAM per flavour are **not stated**; GPU is **not stated**. Run `hk lab doctor` to measure.
- Kernels in the launcher: Python 3, Geo Science, OpenEO, Sentinel Hub (`hk lab kernels --specs` gives their API names).
- `mystorage/`: 10 GB, survives logout and restarts, deleted 30 days after the last login. **Everything outside it is deleted when the server restarts**, including `pip install`s.
- The server stays up while used and **8 hours after the last activity**, then stops.
- Outbound ports listed as open include 80, 443, 8000–8014, 8080, 8501, 9000–9003 and others.
- `pip install` works from a notebook or the Terminal.

Source: <https://documentation.dataspace.copernicus.eu/Applications/JupyterHub.html>

## Measured with `hk lab doctor` (27 Nov, 23:40, Large server on Raya's CDSE account)

- **4 CPUs** (cgroup quota; the host shows 32), **16 GiB RAM** limit, **no GPU**.
- **No `/eodata` mount.** Scenes are downloaded over S3 (`eodata.dataspace.copernicus.eu` is reachable) or OData.
- Disk: 132 GB free in the home directory outside `mystorage/` (scratch, wiped on restart); `mystorage/` 10 GB.
- Kernels: `python3` has no science packages. **`geo`** (the `hk lab py` default) has numpy, scipy, rasterio, xarray, geopandas, shapely, pyproj, boto3 and scikit-learn (no sentinelhub, no torch). Conda envs: geo, openeo, sentinelhub. No SNAP `gpt`.
- Network: PyPI, aisstream.io, the GFW API and the EODATA S3 endpoint are reachable.
- CDSE resets connections to `/api/kernels`, so `hk lab` starts kernels through `/api/sessions`; the kernel websocket works.

So the lab is not faster than a laptop at computing. It is good for downloading and storing whole GRDs next to the archive (132 GB scratch) and running CFAR or preprocessing on them, then bringing back small outputs.

## One-time setup (5 minutes, the founder)

1. Sign in at <https://jupyterhub.dataspace.copernicus.eu> with your CDSE account and start the **Large** server. (`hk` never starts it, because the API could start the default flavour.)
2. In the lab: File → New → Terminal, then run `echo $JUPYTERHUB_API_TOKEN`. Put the value in `maris/.env` as `LAB_TOKEN=...`. This token is valid while this server runs; after a restart, repeat this step. (If the hub offers a Token page at `/hub/token`, a token from there lasts longer; not checked.)
3. From the repo: `scripts/hk lab whoami`, then `scripts/hk lab doctor`. If `whoami` answers 403, also set `LAB_SERVER=https://jupyterhub.dataspace.copernicus.eu/user/<name>/` (the URL your browser shows, up to the user name).
4. Optional, for editing on the lab yourself: VS Code's Jupyter extension → "Select kernel" → "Existing Jupyter server" → paste `https://jupyterhub.dataspace.copernicus.eu/user/<name>/?token=<LAB_TOKEN>`. Not checked on CDSE.

## What Maris uses it for

The lab sits in the same cloud as the Copernicus archive, so it is the right place for the heavy, data-near part: downloading whole Sentinel-1 GRD files (1–2 GB each), calibrating and tiling them, and running CFAR over a whole-sea pass. Only the small outputs come back (tiles for labelling, detections, quicklooks). YOLO training stays on the 2× A5000 PC; the laptop runs the app on cached results.

```sh
hk lab deploy                         # current commit -> mystorage/maris (+ requirements-lab.txt)
hk lab bg s1-0610 'python -m maris.fetch_s1 --scene S1D_... && python -m maris.preprocess --scene S1D_... && python -m maris.detect --scene S1D_... --method cfar'
hk lab ps                             # RUNNING/DEAD and the last log line
hk lab tail s1-0610 -n 40
hk lab get mystorage/maris-runs/S1D_.../detect.geojson data/runs/S1D_.../detect.geojson
```

Steps that run on the lab write under `mystorage/maris-runs/` (set `MARIS_DATA=$PWD/../maris-runs` in the job command) so results survive a restart. GRDs go to the scratch disk and are deleted after preprocessing: 10 GB does not hold a whole-sea day.

## Limits and care

- No SSH, no inbound ports for us: the app is never served from the lab.
- The token is a password: it stays in `.env`, never in prompts, logs or Git. Do not run `env` on the lab without a filter.
- A background job dies when the server stops (8 hours idle, or a restart). Long jobs write progress so they can resume; `hk lab ps` in each tick counts as activity.
- `hk lab py` runs in a fresh kernel and deletes it afterwards; `--session NAME` keeps a kernel and its variables between calls.

## How `hk lab` works

`scripts/lab.py`, Python standard library only. Files: the Jupyter Server contents API (`/api/contents`, 8 MB chunked uploads) and `/files/` for downloads. Code: `/api/kernels` plus the kernel websocket (`execute_request`, output streamed back, non-zero exit on an error). Shell and background jobs run through the kernel with `subprocess`/`nohup setsid`. Tested on 27 Nov against a local Jupyter Server 2.21: code, errors, shell, 20 MB round trip, sessions, deploy, background start/ps/tail/stop. Not yet run against the CDSE hub itself.
