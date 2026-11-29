"""Plan and sequentially scan additional Sentinel-1 passes without retaining raw data."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import shlex
import shutil
import sqlite3
import sys
import time
from uuid import uuid4

from pyproj import Transformer
from shapely.geometry import box, shape
from shapely.ops import transform, unary_union

from maris import run as runner, scenes
from maris.scene_id import ROOT, acquisition_in_interval, canonical, data_root


PROTECTED_SUFFIXES = {"A1F4", "0FF7"}
SCAN_STEPS = (*runner.STEPS[:7], runner.Step("shiptype", ("shiptype.geojson",)),
              *runner.STEPS[7:])


def protected(scene):
    return scene.startswith("xv3_") or scene.removesuffix(".SAFE").split("_")[-1] in PROTECTED_SUFFIXES


def load_config(path):
    config = scenes.load_config(path)
    settings = config["scan"]
    if scenes.utc(settings["pipeline_since"]) > scenes.utc(settings["recent_since"]):
        raise ValueError("scan.pipeline_since must precede recent_since")
    for key in ("pipeline_distance_m", "ais_window_minutes", "reserve_bytes", "intermediate_max_bytes"):
        if not math.isfinite(settings[key]) or settings[key] <= 0:
            raise ValueError(f"scan.{key} must be positive and finite")
    for key in ("reserve_bytes", "intermediate_max_bytes"):
        if type(settings[key]) is not int:
            raise ValueError(f"scan.{key} must be an integer")
    return config


def write_json(path, document):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("x") as output:
        json.dump(document, output, indent=2, allow_nan=False)
        output.write("\n")
    temporary.replace(path)


def context_geometry(data, config):
    from maris.risk import load_land

    pipeline_file = data / "context/pipelines.geojson"
    land_file = data / "context/land.gpkg"
    features = json.loads(pipeline_file.read_text())["features"]
    pipelines = [shape(f["geometry"]) for f in features
                 if f["properties"].get("source") == "OpenStreetMap"
                 and not f["properties"].get("placeholder", False)]
    land = load_land(land_file)
    if land is None:
        raise ValueError("scan requires the local land polygons to measure sea fraction")
    west, south, east, north = config["aoi"]["bbox"]
    metric = Transformer.from_crs(
        "EPSG:4326", f"+proj=aeqd +lat_0={(south+north)/2} +lon_0={(west+east)/2} "
        "+datum=WGS84 +units=m", always_xy=True).transform
    equal_area = Transformer.from_crs("EPSG:4326", "EPSG:6933", always_xy=True).transform
    return dict(aoi=box(west, south, east, north), land=land,
                pipelines=transform(metric, unary_union(pipelines)), metric=metric, equal_area=equal_area)


def existing_scene(data, name):
    runs = data / "runs"
    return any((runs / spelling).exists() or (runs / spelling).is_symlink()
               for spelling in (name, name + ".SAFE"))


def ais_report_count(archive, scene, window_minutes):
    """Temporal presence only; a received report elsewhere is not coverage here."""
    if not archive.is_file():
        return 0
    start, stop = scenes.utc(scene["start_time"]), scenes.utc(scene["stop_time"])
    midpoint = start + (stop - start) / 2
    low, high = midpoint - timedelta(minutes=window_minutes), midpoint + timedelta(minutes=window_minutes)
    with sqlite3.connect(archive.resolve().as_uri() + "?mode=ro", uri=True) as reader:
        rows = reader.execute("SELECT timestamp_utc FROM positions WHERE timestamp_utc >= ? AND timestamp_utc < ?",
                              ((low - timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S"),
                               (high + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S")))
        return sum(low <= scenes.utc(row[0]) <= high for row in rows)


def plan_candidates(products, data, config, geometry, until):
    settings = config["scan"]
    recent = scenes.utc(settings["recent_since"])
    since = scenes.utc(settings["pipeline_since"])
    result = {}
    for product in products:
        scene = scenes.normalize(product, config["hotspots"])
        name = scene["product_name"]
        if protected(name) or existing_scene(data, name):
            continue
        if not name.startswith(("S1A_IW_GRDH_", "S1B_IW_GRDH_", "S1C_IW_GRDH_", "S1D_IW_GRDH_")):
            continue
        acquired = scenes.utc(scene["start_time"])
        if not since <= acquired < until:
            continue
        if not acquisition_in_interval(scene["start_time"], name):
            raise ValueError(f"catalogue acquisition disagrees with product name: {name}")
        footprint = shape(scene["footprint"])
        if footprint.is_empty or not footprint.is_valid or footprint.geom_type not in {"Polygon", "MultiPolygon"}:
            raise ValueError(f"invalid footprint: {name}")
        clipped = footprint.intersection(geometry["aoi"])
        if clipped.area == 0:
            continue
        metric_footprint = transform(geometry["metric"], footprint)
        pipelines = geometry["pipelines"]
        distance = metric_footprint.distance(pipelines) if not pipelines.is_empty else None
        if acquired < recent and (distance is None or distance > settings["pipeline_distance_m"]):
            continue
        size = product.get("ContentLength")
        if type(size) is not int or size <= 0:
            raise ValueError(f"catalogue lacks a positive ContentLength: {name}")
        sea_area = transform(geometry["equal_area"], clipped.difference(geometry["land"])).area
        area = transform(geometry["equal_area"], clipped).area
        archive = data / "ais/ais.sqlite"
        ais_count = (runner.ais_ship_count(archive, scene, settings["ais_window_minutes"])
                     if archive.is_file() else 0)
        reports = ais_report_count(archive, scene, settings["ais_window_minutes"])
        scene.update(scene_id=name, acquisition_time=scene["start_time"], size_bytes=size,
                     sea_fraction=min(1.0, max(0.0, sea_area / area)),
                     pipeline_km=metric_footprint.intersection(pipelines).length / 1000,
                     pipeline_distance_m=distance, ais_ships=ais_count,
                     ais_reports=reports, has_ais_reports=reports > 0,
                     group="recent" if acquired >= recent else "pipeline",
                     runnable=name.split("_")[3] == "1SDV")
        if name in result and result[name] != scene:
            raise ValueError(f"conflicting catalogue records: {name}")
        result[name] = scene
    return sorted(result.values(), key=lambda s: (s["group"] != "recent", -s["pipeline_km"]
                  if s["group"] == "pipeline" else -scenes.utc(s["start_time"]).timestamp(), s["product_name"]))


def make_plan(data, config_path, out, client=None):
    started = time.monotonic()
    if out.exists() or out.is_symlink():
        raise FileExistsError(f"refusing to overwrite {out}; choose a new plan path")
    config = load_config(config_path)
    geometry = context_geometry(data, config)
    until = datetime.now(timezone.utc)
    since = scenes.utc(config["scan"]["pipeline_since"])
    client = client or scenes.Catalogue(config["scenes"])
    query = scenes.query_url(config, since, until)
    candidates = plan_candidates(client.products(query), data, config, geometry, until)
    document = dict(step="scan_plan", generated_at=scenes.iso(until), candidates=candidates,
                    count=len(candidates), data_root=str(data.resolve()), config_file=str(config_path.resolve()),
                    thresholds=config["scan"], query_url=query, catalogue_requests=client.requests,
                    input_files=[str(config_path), str(data / "context/pipelines.geojson"),
                                 str(data / "context/land.gpkg"), str(data / "ais/ais.sqlite")],
                    sea_fraction_definition="sea area / footprint area, both clipped to AOI; EPSG:6933",
                    pipeline_definition="union of non-placeholder OpenStreetMap context lines; AOI-centred WGS84 AEQD",
                    ais_definition="has_ais_reports/ais_reports: temporal presence anywhere within configured "
                                   "±minutes of midpoint; ais_ships: distinct MMSIs inside footprint in that window; "
                                   "neither establishes continuous AIS reception",
                    runtime_seconds=round(time.monotonic() - started, 3))
    write_json(out, document)
    return document


def disk_guard(data, size_bytes, reserve_bytes):
    if type(size_bytes) is not int or size_bytes <= 0:
        raise ValueError("scene size must be a positive integer")
    free = shutil.disk_usage(data).free
    required = reserve_bytes + size_bytes
    if free < required:
        raise RuntimeError(f"disk guard: {free} bytes free; need {required} "
                           f"({reserve_bytes} reserve + {size_bytes} scene)")
    return dict(free_bytes=free, required_bytes=required)


def plain_path(root, path):
    """Reject symlinks in every owned path component, including dangling links."""
    path.relative_to(root)
    for component in (path, *path.parents):
        if component.is_symlink():
            raise ValueError(f"scan refuses symlink: {component}")
        if component == root:
            break
    return path


def pending_a5000(scene, data, config_path, plan_path):
    return dict(reason="Remote A5000 deferred; scan does not probe SSH. Rasters must be rebuilt after cleanup.",
                command=shlex.join(["env", f"PYTHON={sys.executable}", str(ROOT / "scripts/a5000_scan.sh"),
                                    "--scene", scene, "--data", str(data), "--config", str(config_path),
                                    "--plan", str(plan_path)]),
                methods=["hybrid", "xview3"], rebuild_required=True)


def process_scene(candidate, data, config_path, catalogue, plan_path, settings, wrapper, cap, *, method="cfar"):
    """Use the existing step CLIs; no detection, matching or risk logic lives here."""
    scene = canonical(candidate["product_name"])
    run = plain_path(data, data / "runs" / scene)
    run.mkdir(parents=True, exist_ok=False)
    lock = run / ".run.lock"
    with lock.open("x"):
        pass
    try:
        return _process_scene(candidate, data, run, config_path, catalogue, plan_path,
                              settings, wrapper, cap, method)
    finally:
        lock.unlink()


def _process_scene(candidate, data, run, config_path, catalogue, plan_path, settings, wrapper, cap, method):
    scene = canonical(candidate["product_name"])
    metadata = dict(scene_id=scene, product_name=scene, acquisition_time=candidate["start_time"])
    document = dict(metadata, step="run", status="running", steps=[], counts={},
                    thresholds=dict(runner.load_settings(config_path), method=method),
                    memory_cap=dict(wrapper=cap), input_files=[str(plan_path), str(config_path), str(catalogue)],
                    pending_a5000=pending_a5000(scene, data, config_path, plan_path) if method == "cfar" else None)
    ownership = dict(metadata, step="scan", status="running", plan_file=str(plan_path),
                     thresholds=settings, input_files=[str(plan_path), str(config_path)],
                     config_file=str(config_path),
                     raw_directory=str(data / "raw/grd" / (scene + ".SAFE")))
    write_json(run / "scan.summary.json", ownership)
    started = time.monotonic()
    runner.publish_summary(run, document)
    try:
        steps = SCAN_STEPS if method == "cfar" else (
            *SCAN_STEPS[:2], SCAN_STEPS[3], SCAN_STEPS[2], *SCAN_STEPS[4:])
        for step in steps:
            tick = time.monotonic()
            record = dict(step=step.name, status="running")
            document["steps"].append(record)
            runner.publish_summary(run, document)
            command = runner.step_command(step, scene, config_path, method)
            if step.name == "grd":
                command.remove("--delete-raw")  # Scan journals its own authorized deletion after all steps.
                command.extend(("--catalogue", str(catalogue)))
            elif step.name == "detect" and method != "cfar":
                command = [str(ROOT / "scripts/a5000.sh"), scene, "--method", method,
                           "--ensemble", "full", "--data", str(data), "--config", str(config_path)]
            record["command"] = command
            stdout, stderr = (run / f"run.{step.name}.{kind}.log" for kind in ("stdout", "stderr"))
            result, peak = runner.execute(command, wrapper, dict(os.environ, MARIS_DATA=str(data), PYTHON=sys.executable),
                                          stdout, stderr, run)
            record.update(returncode=result.returncode, peak_rss_mib=peak,
                          stdout=stdout.name, stderr=stderr.name)
            if result.returncode:
                raise RuntimeError(runner.first_line(stderr) or runner.first_line(stdout) or
                                   f"{step.name} exited {result.returncode}")
            summary = runner.read_summary(run / step.summary_name, scene)
            record.update(status="ok", seconds=round(time.monotonic() - tick, 3))
            document["counts"].update(runner.key_counts(step, summary))
            runner.publish_summary(run, document)
        document["status"] = "ok"
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        record.update(status="failed", error=str(error).splitlines()[0][:1000])
        document.update(status="failed", failed_step=record["step"], error=record["error"])
    document["runtime_seconds"] = round(time.monotonic() - started, 3)
    runner.publish_summary(run, document)
    ownership.update(status=document["status"], runtime_seconds=document["runtime_seconds"])
    write_json(run / "scan.summary.json", ownership)
    return document


def sha256(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def journal_event(log, event):
    """Append logically, atomically publishing the complete JSON journal each time."""
    document = json.loads(log.read_text()) if log.exists() else dict(step="scan_log", events=[])
    document["events"].append(dict(event, timestamp=scenes.iso(datetime.now(timezone.utc))))
    write_json(log, document)


def tree_files(data, path):
    """Preflight the whole deletion set before removing anything; never follow links."""
    plain_path(data, path)
    if not path.exists():
        return []
    if path.is_file():
        return [path]
    files = []
    for child in sorted(path.iterdir()):
        files.extend(tree_files(data, child))
    return files


def cleanup_scene(data, scene, settings, log):
    """Delete only raw and named intermediates belonging to this completed scan."""
    scene = canonical(scene)
    if protected(scene):
        raise ValueError("refusing cleanup of protected scene")
    run = plain_path(data, data / "runs" / scene)
    lock = run / ".run.lock"
    with lock.open("x"):
        pass
    try:
        return _cleanup_scene(data, scene, run, settings, log)
    finally:
        lock.unlink()


def _cleanup_scene(data, scene, run, settings, log):
    from maris import app_data

    owner = runner.read_summary(run / "scan.summary.json", scene)
    outcome = runner.read_summary(run / "run.summary.json", scene)
    if owner.get("step") != "scan" or owner.get("status") not in {"ok", "failed"}:
        raise ValueError("cleanup requires a completed scan-owned run")
    if outcome.get("status") != owner["status"]:
        raise ValueError("cleanup run/scan status mismatch")
    raw = plain_path(data, data / "raw/grd" / (scene + ".SAFE"))
    if owner.get("raw_directory") != str(raw):
        raise ValueError("cleanup raw ownership mismatch")
    manifest = run / "scan-cleanup.summary.json"
    if manifest.exists():
        previous = runner.read_summary(manifest, scene)
        if previous.get("status") == "ok":
            return previous
        raise ValueError("incomplete cleanup manifest; inspect the deletion journal before retrying")
    groups = []
    for path in (raw, raw.with_suffix(".zip")):
        files = tree_files(data, path)
        if path.exists():
            groups.append((path, files))
    # Tiles are preprocessing intermediates; chips and app caches are never traversed.
    for name in ("sigma0.tif", "prep.tif", "mask.tif", "tiles"):
        path = run / name
        files = tree_files(data, path)
        if sum(f.stat().st_size for f in files) > settings["intermediate_max_bytes"]:
            groups.append((path, files))
    retired = {}
    for path, _ in groups:
        if path.name in {"prep.tif", "mask.tif"}:
            info = path.stat()
            retired[path.name] = dict(source_size=info.st_size, source_mtime_ns=info.st_mtime_ns)
    assets = {}
    # Validate retained results and both overlays before authorizing successful-run cleanup.
    if outcome["status"] == "ok":
        for name in ("detect.geojson", "match.geojson", "risk.geojson"):
            app_data.load_collection(run / name, scene)
        for demo in (False, True):
            if app_data.load_overlay(data, scene, demo=demo, settings=app_data.load_settings(
                    Path(owner["config_file"]))) is None:
                raise ValueError("cleanup requires both prepared radar overlays")
        if retired:
            for name in ("app.summary.json", "demo-radar-focus.summary.json", "app.png", "demo-radar-focus.png"):
                path = plain_path(data, run / name)
                assets[name] = sha256(path)
    document = dict(scene_id=scene, product_name=scene, acquisition_time=owner["acquisition_time"],
                    step="scan-cleanup", status="running", run_status=outcome["status"],
                    input_files=[str(run / "scan.summary.json"), str(run / "run.summary.json")],
                    thresholds=settings, retired_sources=retired, assets_sha256=assets,
                    deleted=[], bytes_deleted=0)
    write_json(manifest, document)
    started = time.monotonic()

    def remove(path, kind):
        plain_path(data, path)
        count = path.stat().st_size if kind == "file" else 0
        event = dict(scene_id=scene, path=str(path), bytes=count, kind=kind)
        journal_event(log, dict(event, phase="planned"))
        if kind == "file":
            path.unlink()
        else:
            path.rmdir()  # Empty only; no recursive deletion primitive.
        journal_event(log, dict(event, phase="deleted"))
        document["deleted"].append(event)
        document["bytes_deleted"] += count
        write_json(manifest, document)

    for path, files in groups:
        directories = sorted((p for p in path.rglob("*") if p.is_dir()),
                             key=lambda p: len(p.parts), reverse=True) if path.is_dir() else []
        for file in files:
            if not file.name.endswith((".geojson", ".summary.json")):
                remove(file, "file")
        for directory in directories:
            if not any(directory.iterdir()):
                remove(directory, "directory")
        if path.is_dir() and not any(path.iterdir()):
            remove(path, "directory")
    document.update(status="ok", runtime_seconds=round(time.monotonic() - started, 3))
    write_json(manifest, document)
    return document


def write_report(data, records, output):
    """Summarize saved artifacts, with missing evidence shown as missing."""
    from maris.app_data import load_collection

    def cell(value):
        return str(value).replace("|", "\\|").replace("\n", " ").replace("\r", " ")

    rows = ["# Overnight scene scan", "", "Counts are saved pipeline outputs; missing AIS coverage is not dark. "
            "Candidates require human review. GPU runs remain pending in run.summary.json.", "",
            "| Scene | UTC acquisition | Status | Detections | Matched | Dark | No coverage | LOW | MEDIUM | HIGH | Top candidate and reasons |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |"]
    for record in records:
        scene = record["scene_id"]
        run = data / "runs" / scene
        inspect = record["status"] not in {"skipped", "disk_refused"}
        summaries = {step: runner.read_summary(run / f"{step}.summary.json", scene)
                     for step in ("detect", "match", "risk") if inspect and (run / f"{step}.summary.json").is_file()}
        categories = summaries.get("match", {}).get("counts_by_category", {})
        levels = summaries.get("risk", {}).get("counts_by_level", {})
        top = record.get("error") or record.get("reason") or "—"
        if inspect and (run / "risk.geojson").is_file():
            features = load_collection(run / "risk.geojson", scene)["features"]
            if features:
                best = max(features, key=lambda f: (f["properties"].get("points", 0), str(f.get("id", ""))))
                props = best["properties"]
                top = f"{best.get('id', props.get('detection_id', 'ship'))}: {props.get('reasons', 'Reasons unavailable')}"
        values = [scene, record["acquisition_time"], record["status"], summaries.get("detect", {}).get("count", "—"),
                  *[categories.get(k, "—") for k in ("matched", "dark", "no_ais_coverage")],
                  *[levels.get(k, "—") for k in ("low", "medium", "high")], top]
        rows.append("| " + " | ".join(cell(v) for v in values) + " |")
    temporary = output.with_name(output.name + ".tmp")
    with temporary.open("x") as target:
        target.write("\n".join(rows) + "\n")
    temporary.replace(output)


def run_plan(data, config_path, plan_path, limit=None):
    if limit is not None and limit <= 0:
        raise ValueError("--limit must be positive")
    config = load_config(config_path)
    plan = json.loads(plan_path.read_text())
    if plan["step"] != "scan_plan" or Path(plan["data_root"]).resolve() != data:
        raise ValueError("plan does not belong to this data root")
    candidates = plan["candidates"]
    names = [canonical(c["product_name"]) for c in candidates]
    if len(names) != len(set(names)):
        raise ValueError("duplicate scene in scan plan")
    # Validate identity before creating anything or running a child; GRD checks S3/date below.
    from maris.grd import load_scene
    for c in candidates:
        if canonical(c["scene_id"]) != canonical(c["product_name"]):
            raise ValueError("plan scene identities disagree")
        if not acquisition_in_interval(c["start_time"], c["product_name"]):
            raise ValueError("plan acquisition time disagrees")
    wrapper, cap = runner.memory_wrapper(runner.load_settings(config_path))
    out = plan_path.parent
    records = []
    lock = plain_path(data, data / ".scan.lock")
    with lock.open("x"):
        pass
    try:
        previous = {}
        if (out / "scan.summary.json").is_file():
            saved = json.loads((out / "scan.summary.json").read_text())
            if saved.get("plan_file") != str(plan_path):
                raise ValueError("output directory belongs to a different scan plan")
            previous = {r["scene_id"]: r for r in saved["records"]}
        if not (out / "scan.log.json").exists():
            write_json(out / "scan.log.json", dict(step="scan_log", events=[]))
        catalogue = data / f"scenes.scan-{uuid4().hex}.json"
        write_json(catalogue, candidates)
        attempted = 0
        for candidate in candidates:
            scene = canonical(candidate["product_name"])
            record = dict(scene_id=scene, acquisition_time=candidate["start_time"])
            reason = None
            if protected(scene):
                reason = "protected scene"
            elif existing_scene(data, scene):
                if scene in previous and previous[scene]["status"] in {"ok", "failed", "cleanup_failed"}:
                    records.append(previous[scene])
                    if previous[scene]["status"] == "cleanup_failed":
                        break
                    continue
                reason = "existing run preserved"
            elif not candidate.get("runnable", False):
                reason = "GRD pipeline requires dual-polarisation 1SDV"
            raw = plain_path(data, data / "raw/grd" / (scene + ".SAFE"))
            if raw.exists() or (raw.with_suffix(".zip")).exists():
                reason = "pre-existing raw data preserved"
            if reason:
                records.append(dict(record, status="skipped", reason=reason))
                continue
            if limit is not None and attempted >= limit:
                break
            load_scene(catalogue, scene)
            try:
                record["disk"] = disk_guard(data, candidate["size_bytes"], config["scan"]["reserve_bytes"])
            except RuntimeError as error:
                records.append(dict(record, status="disk_refused", error=str(error)))
                break  # Later scenes cannot free space without first consuming it.
            attempted += 1
            document = process_scene(candidate, data, config_path, catalogue, plan_path,
                                     config["scan"], wrapper, cap)
            record.update(status=document["status"], counts=document["counts"],
                          error=document.get("error"), pending_a5000=document["pending_a5000"])
            # Cleanup errors stop the batch: continuing could consume the disk reserve.
            try:
                cleaned = cleanup_scene(data, scene, config["scan"], out / "scan.log.json")
                record["bytes_deleted"] = cleaned["bytes_deleted"]
            except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
                record.update(status="cleanup_failed", error=str(error))
            records.append(record)
            write_json(out / "scan.summary.json", dict(step="scan_batch", plan_file=str(plan_path), records=records))
            write_report(data, records, out / "results.md")
            if record["status"] == "cleanup_failed":
                break
        result = dict(step="scan_batch", plan_file=str(plan_path), records=records,
                      attempted=attempted, thresholds=config["scan"])
        write_json(out / "scan.summary.json", result)
        write_report(data, records, out / "results.md")
        return result
    finally:
        lock.unlink()


def a5000_rebuild(data, config_path, plan_path, scene):
    """Explicit deferred job: reconstruct isolated rasters, then invoke the existing GPU launcher."""
    scene = canonical(scene)
    if protected(scene):
        raise ValueError("protected scene cannot be rebuilt by scan")
    source = runner.read_summary(data / "runs" / scene / "scan.summary.json", scene)
    original = runner.read_summary(data / "runs" / scene / "run.summary.json", scene)
    if (source.get("step") != "scan" or source.get("status") != "ok"
            or original.get("status") != "ok" or original.get("thresholds", {}).get("method") != "cfar"):
        raise ValueError("A5000 handoff requires a successful scan-owned scene")
    plan = json.loads(plan_path.read_text())
    if Path(plan["data_root"]).resolve() != data:
        raise ValueError("plan does not belong to this data root")
    candidates = [c for c in plan["candidates"] if canonical(c["product_name"]) == scene]
    if len(candidates) != 1:
        raise ValueError("scene must occur exactly once in plan")
    config = load_config(config_path)
    wrapper, cap = runner.memory_wrapper(runner.load_settings(config_path))
    outcomes = []
    lock = plain_path(data, data / ".scan.lock")
    with lock.open("x"):
        pass
    try:
        # A private catalogue supplies the precise footprint without replacing scenes.json.
        catalogue = data / f"scenes.scan-{uuid4().hex}.json"
        write_json(catalogue, candidates)
        from maris.grd import load_scene
        load_scene(catalogue, scene)
        for method in ("hybrid", "xview3"):
            tagged = plain_path(data, runner.detector_data_root(data, method))
            tagged.mkdir(parents=True, exist_ok=True)
            if existing_scene(tagged, scene):
                raise FileExistsError(f"refusing existing {method} run for {scene}")
            raw = plain_path(tagged, tagged / "raw/grd" / (scene + ".SAFE"))
            if raw.exists() or raw.with_suffix(".zip").exists():
                raise FileExistsError(f"refusing existing raw scene {raw}")
            disk_guard(data, candidates[0]["size_bytes"], config["scan"]["reserve_bytes"])
            for name in ("ais", "context", "gfw", "models"):
                target = tagged / name
                if target.exists() or target.is_symlink():
                    if not target.is_symlink() or target.resolve() != (data / name).resolve():
                        raise FileExistsError(f"unrelated shared input {target}")
                else:
                    target.symlink_to(data / name)
            # resolve_scene searches archived catalogues after scenes.json.
            (tagged / catalogue.name).symlink_to(catalogue)
            outcome = process_scene(candidates[0], tagged, config_path, catalogue, plan_path,
                                    config["scan"], wrapper, cap, method=method)
            cleanup_scene(tagged, scene, config["scan"], plan_path.parent / "scan.log.json")
            outcomes.append(dict(method=method, status=outcome["status"]))
        return dict(scene_id=scene, outcomes=outcomes)
    finally:
        lock.unlink()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="catalogue only; no downloads")
    plan.add_argument("--out", type=Path, required=True)
    run = commands.add_parser("run", help="sequential CFAR scan; start through hk job")
    run.add_argument("--plan", type=Path, required=True)
    run.add_argument("--limit", type=int)
    gpu = commands.add_parser("a5000", help="deferred command-center job; rebuild isolated inputs then run GPU")
    gpu.add_argument("--scene", required=True)
    gpu.add_argument("--data", type=Path)
    gpu.add_argument("--plan", type=Path, required=True)
    for command in (plan, run, gpu):
        command.add_argument("--config", type=Path, default=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        data = data_root().resolve()
        if args.command == "plan":
            document = make_plan(data, args.config.resolve(), args.out.resolve())
            print(f"Candidates={document['count']} output={args.out}")
            return 0
        if args.command == "a5000":
            document = a5000_rebuild(args.data.resolve() if args.data else data, args.config.resolve(),
                                      args.plan.resolve(), args.scene)
            print(json.dumps(document, allow_nan=False))
            return int(any(r["status"] != "ok" for r in document["outcomes"]))
        document = run_plan(data, args.config.resolve(), args.plan.resolve(), args.limit)
        print(json.dumps(document, allow_nan=False))
        return int(any(r["status"] in {"failed", "disk_refused", "cleanup_failed"} for r in document["records"]))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, sqlite3.Error) as error:
        print(f"scan: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
