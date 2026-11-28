"""Run the existing scene CLIs in order, preserving outputs when resuming."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

import yaml

from maris import scenes
from maris.scene_id import ROOT, canonical, data_root, interval, acquisition_in_interval


@dataclass(frozen=True)
class Step:
    name: str
    outputs: tuple[str, ...]
    module: str | None = None

    @property
    def summary_name(self):
        return f"{self.name}.summary.json"


STEPS = (
    Step("grd", ("sigma0.tif", "grd.png")),
    Step("preprocess", ("prep.tif", "mask.tif", "tiles", "tiles.csv", "preprocess.png")),
    Step("detect", ("detect.geojson", "chips", "detect.png")),
    Step("ais_lookup", ("ais_at_scene.parquet",)),
    Step("match", ("match.geojson", "match.png")),
    Step("aisgaps", ("aisgaps.geojson",)),
    Step("risk", ("risk.geojson", "risk.png")),
    Step("alerts", ("alerts",)),
    Step("app", ("app.png", "demo-*.png", "demo-*.json", "demo-land.geojson",
                 "demo.summary.json"), "app_data"),
)


def memory_bytes(value):
    match = re.fullmatch(r"([1-9][0-9]*)([KMGT]?)", str(value).upper())
    if match is None:
        raise ValueError("memory limits must be positive bytes or an integer with K/M/G/T suffix")
    return int(match[1]) * 1024 ** (" KMGT".index(match[2]) if match[2] else 0)


def load_settings(path):
    settings = yaml.safe_load(Path(path).read_text())["run"]
    for key in ("memory_max", "memory_swap_max"):
        memory_bytes(settings[key])
    if not isinstance(settings["method"], str) or not settings["method"].strip():
        raise ValueError("run.method must be nonempty")
    if settings["alerts_min_level"] not in ("LOW", "MEDIUM", "HIGH"):
        raise ValueError("run.alerts_min_level must be LOW, MEDIUM or HIGH")
    west, south, east, north = settings["sea_bbox"]
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("invalid run.sea_bbox")
    if not math.isfinite(settings["min_sea"]) or not 0 <= settings["min_sea"] <= 1:
        raise ValueError("run.min_sea must be between 0 and 1")
    for key in ("ais_window_minutes", "lookback_hours", "every_seconds"):
        if not math.isfinite(settings[key]) or settings[key] <= 0:
            raise ValueError(f"run.{key} must be positive")
    return settings


def memory_wrapper(settings):
    """Probe a real scope: an installed binary alone does not imply a user bus."""
    systemd = shutil.which("systemd-run")
    if systemd:
        command = [systemd, "--user", "--scope", "--quiet", "-p",
                   f"MemoryMax={settings['memory_max']}", "-p",
                   f"MemorySwapMax={settings['memory_swap_max']}", "--"]
        try:
            probe = subprocess.run(command + ["/bin/true"], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=5, check=False)
            if probe.returncode == 0:
                return command, "systemd"
        except (OSError, subprocess.TimeoutExpired):
            pass
    prlimit = shutil.which("prlimit")
    if prlimit:
        size = memory_bytes(settings["memory_max"])
        return [prlimit, f"--as={size}:{size}", "--"], "prlimit"
    raise RuntimeError("no hard memory cap available: need a working systemd user scope or prlimit")


def execute(command, wrapper, env, stdout, stderr, run):
    """Stream logs to disk and optionally measure this child's RSS via GNU time."""
    timer = shutil.which("time")
    with tempfile.TemporaryDirectory(prefix=".run-rss-", dir=run) as temporary:
        rss_path = Path(temporary) / "rss"
        measured = ([timer, "--format=%M", f"--output={rss_path}", "--"] + command
                    if timer else command)
        with stdout.open("x") as out, stderr.open("x") as err:
            result = subprocess.run(wrapper + measured, env=env, stdout=out, stderr=err, check=False)
        peak = None
        if rss_path.exists():
            # GNU time may add a signal/exit diagnostic before the numeric RSS.
            for line in rss_path.read_text().splitlines():
                if line.strip().isdigit():
                    peak = int(line.strip()) / 1024
        return result, peak


def step_command(step, scene, config_path, method):
    command = [sys.executable, "-m", f"maris.{step.module or step.name}",
               "--scene", scene, "--config", str(config_path)]
    if step.name == "grd":
        command.append("--delete-raw")
    elif step.name == "detect":
        command.extend(("--method", method))
    elif step.name == "alerts":
        command.extend(("--min-level", load_settings(config_path)["alerts_min_level"]))
    elif step.name == "app":
        command.append("--prepare")
    return command


def read_summary(path, scene):
    document = json.loads(path.read_text())
    identities = [document[key] for key in ("scene_id", "product_name") if key in document]
    if not identities or any(canonical(value) != scene for value in identities):
        raise ValueError(f"{path.name}: summary does not match scene {scene}")
    for key in ("acquisition_time", "acquisition_time_utc"):
        if key in document and not acquisition_in_interval(document[key], scene):
            raise ValueError(f"{path.name}: acquisition time does not match scene")
    return document


def preserve(path, stamp):
    """Rename files, directories and dangling symlinks; never replace a backup."""
    if path.exists() or path.is_symlink():
        target = path.with_name(f"{path.name}.prev.{stamp}")
        if target.exists() or target.is_symlink():
            raise FileExistsError(f"refusing to overwrite backup {target}")
        path.rename(target)


def publish_summary(run, document):
    # A reader sees either the previous complete state or the next complete state.
    with tempfile.NamedTemporaryFile(mode="w", dir=run, prefix=".run-", delete=False) as output:
        staged = Path(output.name)
        json.dump(document, output, indent=2, allow_nan=False)
        output.write("\n")
    try:
        staged.replace(run / "run.summary.json")
    finally:
        staged.unlink(missing_ok=True)


def key_counts(step, summary):
    if step.name == "detect":
        return {"detections": summary["count"]} if "count" in summary else {}
    if step.name == "ais_lookup":
        return {"ais_ships": summary["output_ships"]} if "output_ships" in summary else {}
    if step.name == "match":
        counts = summary.get("counts_by_category", {})
        return {key: counts[key] for key in ("matched", "dark", "no_ais_coverage") if key in counts}
    if step.name == "risk" and "high" in summary.get("counts_by_level", {}):
        return {"high_risk": summary["counts_by_level"]["high"]}
    return {}


def first_line(path):
    fallback = None
    with path.open(errors="replace") as source:
        for line in source:
            if not line.strip() or line.startswith("MARIS_DATA="):
                continue
            if fallback is None:
                fallback = line.strip()[:1000]
            if any(token in line.lower() for token in ("error", "failed", "cannot allocate", "killed")):
                return line.strip()[:1000]
    return fallback


def run_scene(scene, data, config_path=ROOT / "config.yaml", method=None, force=None, selection=None):
    scene = canonical(scene)
    data, config_path = Path(data).resolve(), Path(config_path).resolve()
    settings = load_settings(config_path)
    wrapper, cap = memory_wrapper(settings)
    run = data / "runs" / scene
    run.mkdir(parents=True, exist_ok=True)
    # Exclusive ownership prevents a second runner from backing up active outputs.
    lock = run / ".run.lock"
    with lock.open("x") as output:
        output.write(str(os.getpid()))
    try:
        return _run_scene(scene, data, run, config_path, method or settings["method"], force,
                          settings, wrapper, cap, selection)
    finally:
        lock.unlink()


def _run_scene(scene, data, run, config_path, method, force, settings, wrapper, cap, selection):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ") + "-" + uuid4().hex[:8]
    force = "app" if force == "app_data" else force
    names = [step.name for step in STEPS]
    if force is not None and force not in names:
        raise ValueError(f"unknown force step {force}")
    if force is not None:
        for step in STEPS[names.index(force):]:
            # A killed GRD child can leave its empty exclusive lock behind.
            locks = (".grd.lock",) if step.name == "grd" else ()
            for name in (*step.outputs, *locks, step.summary_name,
                         f"run.{step.name}.stdout.log", f"run.{step.name}.stderr.log"):
                # App owns dynamic demo chip names as well as fixed caches.
                # Extension-anchored globs leave earlier .prev.* backups alone.
                for path in sorted(run.glob(name)):
                    preserve(path, stamp)
    preserve(run / "run.summary.json", stamp)
    start, stop = interval(scene)
    document = {"scene_id": scene, "product_name": scene,
                "acquisition_time": start.isoformat(), "acquisition_end": stop.isoformat(),
                "step": "run", "status": "running", "steps": [], "counts": {},
                "input_files": [str(config_path), str(data / "scenes.json")],
                "thresholds": dict(settings, method=method), "force": force,
                "selection": selection,
                "memory_cap": {"wrapper": cap, "memory_max_bytes": memory_bytes(settings["memory_max"]),
                               "swap_max_bytes": memory_bytes(settings["memory_swap_max"]) if cap == "systemd" else None,
                               "semantics": "cgroup memory and swap" if cap == "systemd" else "hard process address-space limit"}}
    started = time.monotonic()
    publish_summary(run, document)
    for step in STEPS:
        tick = time.monotonic()
        record = {"step": step.name, "seconds": 0, "peak_rss_mib": None, "counts": {}}
        document["steps"].append(record)
        try:
            summary_path = run / step.summary_name
            if summary_path.exists():
                summary = read_summary(summary_path, scene)
                record["status"] = "skipped"
                print(f"skip {step.name}", flush=True)
            else:
                command = step_command(step, scene, config_path, method)
                record["command"] = command
                record["memory_wrapper"] = wrapper
                stdout = run / f"run.{step.name}.stdout.log"
                stderr = run / f"run.{step.name}.stderr.log"
                for path in (stdout, stderr):
                    preserve(path, stamp)
                print(f"run {step.name}", flush=True)
                env = dict(os.environ, MARIS_DATA=str(data))
                result, peak = execute(command, wrapper, env, stdout, stderr, run)
                record["peak_rss_mib"] = peak
                record["peak_rss_source"] = "GNU time child maximum RSS" if peak is not None else None
                record.update(returncode=result.returncode, stdout=stdout.name, stderr=stderr.name)
                if result.returncode:
                    error_line = first_line(stderr) or first_line(stdout) or f"process exited {result.returncode}"
                    if (result.returncode in (-9, 137) or any(token in error_line.lower() for token in
                            ("memoryerror", "cannot allocate", "bad_alloc", "out of memory"))):
                        record["memory_failure"] = (f"killed or exhausted memory under {cap} hard cap "
                                                    f"{settings['memory_max']}; inspect step logs")
                        print(record["memory_failure"], file=sys.stderr, flush=True)
                    raise RuntimeError(error_line)
                summary = read_summary(summary_path, scene)
                record["status"] = "ok"
            record["counts"] = key_counts(step, summary)
            document["counts"].update(record["counts"])
            if summary.get("peak_memory_mib") is not None:
                record["peak_rss_mib"] = summary["peak_memory_mib"]
                record["peak_rss_source"] = "step summary: process lifetime maximum RSS"
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
            record.update(status="failed", error=str(error).splitlines()[0][:1000])
            document.update(status="failed", failed_step=step.name)
            print(f"failed {step.name} under {cap} hard cap {settings['memory_max']}: "
                  f"{record['error']}", file=sys.stderr, flush=True)
        record["seconds"] = round(time.monotonic() - tick, 3)
        document["runtime_seconds"] = round(time.monotonic() - started, 3)
        publish_summary(run, document)
        if record["status"] == "failed":
            return 1
    document["status"] = "ok"
    publish_summary(run, document)
    return 0


def now_utc():
    return datetime.now(timezone.utc)


def detector_data_root(data, method):
    """A second data root keeps ordinary CLI filenames and official scene IDs."""
    if method not in ("hybrid", "xview3"):
        raise ValueError("tagged detector must be hybrid or xview3")
    return Path(data).resolve() / "detectors" / method


def prepare_detector_run(scene, data, method):
    """Link only shared inputs; never put a detector output in the CFAR run."""
    scene, data = canonical(scene), Path(data).resolve()
    source = data / "runs" / scene
    summary = read_summary(source / "run.summary.json", scene)
    if summary.get("status") != "ok" or summary.get("thresholds", {}).get("method") != "cfar":
        raise ValueError("source run must be a successful CFAR run")
    for name in ("sigma0.tif", "mask.tif", "ais_at_scene.parquet"):
        if not (source / name).is_file():
            raise FileNotFoundError(source / name)
    tagged = detector_data_root(data, method)
    tagged.mkdir(parents=True, exist_ok=True)
    for name in ("ais", "context", "gfw", "models", "scenes.json", "scenes.summary.json"):
        target = tagged / name
        if target.exists() or target.is_symlink():
            if not target.is_symlink() or target.resolve() != (data / name).resolve():
                raise FileExistsError(f"refusing unrelated shared input {target}")
        else:
            target.symlink_to(data / name)
    run = tagged / "runs" / scene
    run.mkdir(parents=True, exist_ok=False)
    for name in ("sigma0.tif", "prep.tif", "mask.tif", "ais_at_scene.parquet",
                 "fetch.summary.json", "grd.summary.json", "preprocess.summary.json",
                 "ais_lookup.summary.json"):
        if (source / name).is_file():
            (run / name).symlink_to(source / name)
    return tagged


def detector_post_steps(scene, data, method, config_path=ROOT / "config.yaml"):
    """After remote detection, run just match → aisgaps → risk → alerts → app under a cap."""
    scene = canonical(scene)
    tagged = detector_data_root(data, method)
    run = tagged / "runs" / scene
    detected = read_summary(run / "detect.summary.json", scene)
    if not detected.get("method", "").startswith(method + ":"):
        raise ValueError("tagged detection method disagrees with requested detector")
    if (run / "run.summary.json").exists():
        raise FileExistsError(f"refusing to overwrite {run / 'run.summary.json'}")
    config_path = Path(config_path).resolve()
    settings = load_settings(config_path)
    wrapper, cap = memory_wrapper(settings)
    lock = run / ".run.lock"
    with lock.open("x") as output:
        output.write(str(os.getpid()))
    try:
        started = time.monotonic()
        start, stop = interval(scene)
        document = dict(scene_id=scene, product_name=scene, acquisition_time=start.isoformat(),
                        acquisition_end=stop.isoformat(), step="run", status="running",
                        detector=method, tag=method, steps=[], counts={"detections": detected["count"]},
                        thresholds=dict(settings, method=method),
                        input_files=[str(config_path), str(run / "detect.summary.json"),
                                     str(Path(data).resolve() / "runs" / scene / "run.summary.json")],
                        memory_cap={"wrapper": cap, "memory_max": settings["memory_max"]})
        publish_summary(run, document)
        for step in STEPS[4:]:
            tick = time.monotonic()
            record = dict(step=step.name, status="running")
            document["steps"].append(record)
            try:
                # Incomplete tagged runs require inspection, never replacement.
                for name in (*step.outputs, step.summary_name):
                    if (run / name).exists() or (run / name).is_symlink():
                        raise FileExistsError(f"refusing to overwrite {run / name}")
                command = step_command(step, scene, config_path, method)
                stdout, stderr = (run / f"run.{step.name}.{kind}.log" for kind in ("stdout", "stderr"))
                record.update(command=command, stdout=stdout.name, stderr=stderr.name)
                result, peak = execute(command, wrapper, dict(os.environ, MARIS_DATA=str(tagged)),
                                       stdout, stderr, run)
                record.update(returncode=result.returncode, peak_rss_mib=peak)
                if result.returncode:
                    raise RuntimeError(first_line(stderr) or first_line(stdout) or
                                       f"process exited {result.returncode}")
                summary = read_summary(run / step.summary_name, scene)
                record.update(status="ok", counts=key_counts(step, summary))
                document["counts"].update(record["counts"])
            except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
                record.update(status="failed", error=str(error).splitlines()[0][:1000])
                document.update(status="failed", failed_step=step.name)
            record["seconds"] = round(time.monotonic() - tick, 3)
            document["runtime_seconds"] = round(time.monotonic() - started, 3)
            publish_summary(run, document)
            if record["status"] == "failed":
                return 1
        document["status"] = "ok"
        publish_summary(run, document)
        return 0
    finally:
        lock.unlink()


def coverage_fraction(footprint, sea_bbox):
    """Intersection / configured box area, in the EPSG:6933 equal-area CRS."""
    from pyproj import Transformer
    from shapely.geometry import box, shape
    from shapely.ops import transform

    polygon = shape(footprint)
    if polygon.geom_type not in ("Polygon", "MultiPolygon") or not polygon.is_valid or polygon.is_empty:
        raise ValueError("scene footprint must be a valid nonempty Polygon or MultiPolygon")
    sea = box(*sea_bbox)
    project = Transformer.from_crs("EPSG:4326", "EPSG:6933", always_xy=True).transform
    return min(1.0, max(0.0, transform(project, polygon.intersection(sea)).area /
                        transform(project, sea).area))


def ais_ship_count(archive, scene, window_minutes):
    """Count distinct received MMSIs in the footprint; do not interpolate AIS."""
    from shapely.geometry import Point, shape
    from shapely.prepared import prep

    start, stop = scenes.utc(scene["start_time"]), scenes.utc(scene["stop_time"])
    target = start + (stop - start) / 2
    padding = timedelta(minutes=window_minutes)
    low, high = target - padding, target + padding
    polygon = prep(shape(scene["footprint"]))
    ships = set()
    with sqlite3.connect(Path(archive).resolve().as_uri() + "?mode=ro", uri=True) as reader:
        # Logger timestamps are UTC. Widen the indexed text range by a second,
        # then compare instants to include both Z and +00:00 spellings exactly.
        reports = reader.execute(
            "SELECT mmsi, timestamp_utc, lon, lat FROM positions "
            "WHERE timestamp_utc >= ? AND timestamp_utc < ?",
            ((low - timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S"),
             (high + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S")))
        for mmsi, timestamp, lon, lat in reports:
            if low <= scenes.utc(timestamp) <= high and polygon.covers(Point(lon, lat)):
                ships.add(mmsi)
    return len(ships)


def choose_scene(catalogue, data, settings, since, until, min_sea):
    """Newest runnable dual-pol scene inside the AIS archive's temporal bounds."""
    archive = Path(data) / "ais" / "ais.sqlite"
    bounds = scenes.ais_bounds(archive)
    for scene in sorted(catalogue, key=lambda row: (scenes.utc(row["start_time"]), row["product_name"]),
                        reverse=True):
        name = canonical(scene["product_name"])
        if name.split("_")[3] != "1SDV":
            continue  # grd requires both VV and VH.
        if not since <= scenes.utc(scene["start_time"]) < until:
            continue
        if not scenes.covered(scene, bounds, 0):
            continue
        fraction = coverage_fraction(scene["footprint"], settings["sea_bbox"])
        if fraction + 1e-12 < min_sea:
            continue
        return {"product_name": name, "acquisition_time": scene["start_time"],
                "sea_fraction": fraction, "min_sea": min_sea, "sea_bbox": settings["sea_bbox"],
                "coverage_method": "footprint intersection / box area; EPSG:6933 equal area",
                "ais_ships": ais_ship_count(archive, scene, settings["ais_window_minutes"]),
                "ais_window_minutes": settings["ais_window_minutes"], "ais_time_reference": "scene midpoint",
                "ais_archive": bounds,
                "ais_coverage_definition": "archive min/max covers scene start to stop; reception gaps not assessed",
                "since": scenes.iso(since), "until": scenes.iso(until)}
    return None


def refresh_catalogue(data, config_path, settings, since, min_sea, client):
    until = now_utc()
    since = since or until - timedelta(hours=settings["lookback_hours"])
    config = scenes.load_config(config_path)
    catalogue, summary = scenes.collect(config, since, until, data, config_path, client=client)
    choice = choose_scene(catalogue, data, settings, since, until, min_sea)
    return catalogue, summary, choice


def publish_catalogue(data, catalogue, summary):
    # The fixed-path AIS lookup CLI needs the refreshed list at this location.
    # Stage a complete valid pair before moving either existing file aside.
    data.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".run-catalogue-", dir=data) as temporary:
        staged = Path(temporary)
        scenes.write_outputs(staged, catalogue, summary)
        stamp = now_utc().strftime("%Y%m%dT%H%M%S.%fZ") + "-" + uuid4().hex[:8]
        for name in ("scenes.json", "scenes.summary.json"):
            preserve(data / name, stamp)
            os.link(staged / name, data / name)


def print_plan(scene, data, config_path, settings, method, force):
    print(f"dry-run scene {scene}; hard memory cap {settings['memory_max']}", flush=True)
    forcing = False
    for step in STEPS:
        if force is not None and force in (step.name, step.module):
            forcing = True
        summary_path = Path(data) / "runs" / scene / step.summary_name
        if not forcing and summary_path.exists():
            read_summary(summary_path, scene)
            print(f"skip {step.name}", flush=True)
        else:
            action = "preserve outputs and run" if forcing else "run"
            print(f"{action} {step.name}: {shlex.join(step_command(step, scene, config_path, method))}", flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--scene")
    mode.add_argument("--newest", action="store_true")
    mode.add_argument("--watch", action="store_true")
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    parser.add_argument("--method")
    parser.add_argument("--force", choices=[step.name for step in STEPS] + ["app_data"])
    parser.add_argument("--since", type=scenes.utc)
    parser.add_argument("--min-sea", type=float)
    parser.add_argument("--every", type=float)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.scene and (args.since is not None or args.min_sea is not None or args.every is not None):
        parser.error("--since/--min-sea/--every require --newest or --watch")
    if args.every is not None and not args.watch:
        parser.error("--every requires --watch")
    try:
        data, config_path = data_root().resolve(), args.config.resolve()
        settings = load_settings(config_path)
        min_sea = settings["min_sea"] if args.min_sea is None else args.min_sea
        every = settings["every_seconds"] if args.every is None else args.every
        if not math.isfinite(min_sea) or not 0 <= min_sea <= 1:
            raise ValueError("--min-sea must be between 0 and 1")
        if not math.isfinite(every) or every <= 0:
            raise ValueError("--every must be positive")
        method = args.method or settings["method"]
        choice = None
        if args.scene:
            scene = canonical(args.scene)
        else:
            # Share pacing and the request budget across all watch polls.
            client = scenes.Catalogue(scenes.load_config(config_path)["scenes"])
            while True:
                now = now_utc()
                if args.since is not None and args.since >= now:
                    print(f"window not open yet: since={scenes.iso(args.since)}", flush=True)
                    if not args.watch:
                        return 0
                    print(f"watch: next check {scenes.iso(now + timedelta(seconds=every))} "
                          f"(in {every:g} seconds)", flush=True)
                    time.sleep(every)
                    continue
                catalogue, catalogue_summary, choice = refresh_catalogue(
                    data, config_path, settings, args.since, min_sea, client)
                if choice:
                    scene = choice["product_name"]
                    print(f"choose {scene}: coverage={100 * choice['sea_fraction']:.1f}% "
                          f"of western Black Sea box; AIS ships within "
                          f"±{settings['ais_window_minutes']:g} min inside footprint={choice['ais_ships']}; "
                          "scene within AIS archive min/max (reception gaps not assessed)", flush=True)
                    break
                print(f"no qualifying scene: need coverage >= {min_sea:.1%} and AIS archive coverage", flush=True)
                if not args.watch:
                    return 1
                print(f"watch: retry in {every:g} seconds", flush=True)
                time.sleep(every)
            if not args.dry_run:
                publish_catalogue(data, catalogue, catalogue_summary)
        if args.dry_run:
            print_plan(scene, data, config_path, settings, method, args.force)
            return 0
        return run_scene(scene, data, config_path, method, args.force, selection=choice)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, sqlite3.Error, yaml.YAMLError) as error:
        print(f"run: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
