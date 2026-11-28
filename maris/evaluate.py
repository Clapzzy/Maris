"""Collect returned ship labels and compare saved detectors without replacing files."""

from __future__ import annotations

import argparse
import copy
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
import zipfile

from pyproj import Geod
from shapely import orient_polygons

from maris import accuracy, labelkit
from maris.preprocess import scene_metadata


ROOT = Path(__file__).resolve().parents[1]
RETURN_SUFFIXES = {".shp", ".shx", ".dbf", ".prj", ".cpg", ".sbn", ".sbx", ".geojson", ".json"}


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def unpack_incoming(incoming, destination):
    """Copy label files only; zip paths are checked before extracting anything."""
    incoming, destination = Path(incoming), Path(destination)
    if not incoming.is_dir():
        raise ValueError("--incoming must be a directory")
    sources = {}

    def save(relative, content, source):
        target = destination / relative
        if target.exists():
            raise ValueError(f"duplicate returned path: {source}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        sources[str(target)] = source

    for path in sorted(incoming.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(incoming)
        if path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path) as archive:
                for member in archive.infolist():
                    target = (destination / relative / member.filename).resolve()
                    if not target.is_relative_to(destination.resolve()) or ".." in Path(member.filename).parts:
                        raise ValueError(f"unsafe zip path: {path}!{member.filename}")
                for member in archive.infolist():
                    if not member.is_dir() and Path(member.filename).suffix.lower() in RETURN_SUFFIXES:
                        save(relative / member.filename, archive.read(member), f"{path}!{member.filename}")
        elif path.suffix.lower() in RETURN_SUFFIXES:
            save(relative, path.read_bytes(), str(path))
    return sources


def collect_incoming(incoming, workspace, kit_root=ROOT / "dist" / "labelkit", allow_empty=()):
    """Use kit manifests to partition returns; collect in a private data tree.

    An embedded manifest owns its subtree. Without one, a kit filename prefix
    identifies a manifest in kit_root (the original send kits need not be returned).
    Empty areas require an explicit area or scene/area selector to count as surveyed.
    """
    allow_empty = set(allow_empty)
    matched_overrides = set()
    workspace = Path(workspace)
    unpacked = workspace / "incoming"
    sources = unpack_incoming(incoming, unpacked)
    manifests = {}
    embedded, manifest_sources = {}, {}
    kit_root = Path(kit_root)
    kit_manifests = [path for path in sorted(kit_root.rglob("manifest.json"))
                     if not any(part.startswith("superseded-")
                                for part in path.relative_to(kit_root).parts[:-1])]
    for path in sorted(unpacked.rglob("manifest.json")) + kit_manifests:
        manifest = json.loads(path.read_text())
        scene = manifest["scene_id"]
        accuracy.validate_provenance(manifest, scene_metadata(scene), str(path))
        if not manifest.get("areas"):
            raise ValueError(f"{path}: manifest needs areas")
        manifest_sources.setdefault(scene, []).append(sources.get(str(path), str(path)))
        if scene in manifests:
            merged = manifests[scene]
            if merged.get("split") != manifest.get("split"):
                raise ValueError(f"conflicting manifest split for {scene}")
            for name, area in manifest["areas"].items():
                if name in merged["areas"] and merged["areas"][name] != area:
                    raise ValueError(f"conflicting manifest area {scene}/{name}")
                merged["areas"][name] = area
        else:
            manifests[scene] = dict(manifest, areas=dict(manifest["areas"]))
        if path.is_relative_to(unpacked):
            embedded[path.parent] = scene
    if not manifests:
        raise ValueError("no kit manifest.json found in incoming or --kits")
    groups, staged_sources = {}, {}
    for path in labelkit.return_files(unpacked):
        owners = {scene for scene, manifest in manifests.items()
                  if scene in path.stem or
                  any(path.stem.startswith(area["prefix"]) for area in manifest["areas"].values())}
        parent_scene = next((embedded[parent] for parent in path.parents if parent in embedded), None)
        if parent_scene is None:
            parent_scene = next((parent.name for parent in path.parents if parent.name in manifests), None)
        if parent_scene is not None:
            if owners and owners != {parent_scene}:
                raise ValueError(f"{sources[str(path)]}: filename scene disagrees with manifest")
            owners = {parent_scene}
        if len(owners) != 1:
            raise ValueError(f"{sources[str(path)]}: cannot identify exactly one scene; include its kit manifest")
        scene = owners.pop()
        group = workspace / "returns" / scene
        target = group / path.relative_to(unpacked)
        # ArcGIS exports may use the full official product instead of the short kit prefix.
        area_token = re.search(r"(?:^|_)(a\d+)(?=_|$)", path.stem, re.IGNORECASE)
        if path.stem.startswith(scene) and area_token:
            area = manifests[scene]["areas"].get(area_token.group(1).lower())
            if area:
                target = target.with_name(area["prefix"] + path.stem[area_token.end():] + path.suffix)
        if target.exists():
            raise ValueError(f"duplicate returned label path: {sources[str(path)]}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        staged_sources[str(target)] = sources[str(path)]
        if path.suffix.lower() == ".shp":
            for sidecar in path.parent.iterdir():
                if sidecar.stem == path.stem and sidecar.suffix.lower() in RETURN_SUFFIXES:
                    shutil.copyfile(sidecar, target.with_suffix(sidecar.suffix))
        groups.setdefault(scene, []).append(sources[str(path)])
    if not groups:
        raise ValueError("no returned area labels found")
    result = {}
    for scene, inputs in sorted(groups.items()):
        if manifests[scene].get("split") != "test":
            raise ValueError(f"{manifest_sources[scene]}: evaluation requires held-out test split")
        inputs = sorted(set(inputs + manifest_sources[scene]))
        group = workspace / "returns" / scene
        manifest_path = group / "manifest.json"
        write_json(manifest_path, manifests[scene])
        try:
            summary = labelkit.collect_labels(scene, workspace / "collected", group, manifest_path)
        except ValueError as error:
            # Replace ephemeral paths in rejection diagnostics with the returned source.
            message = str(error)
            for path, source in staged_sources.items():
                message = message.replace(path, source)
            raise ValueError(message) from error
        summary["input_files"] = inputs
        labels_path = workspace / "collected" / "labels" / f"{scene}.geojson"
        labels = accuracy.read_collection(labels_path)
        empty_areas = {name for name, counts in summary["counts_by_area"].items()
                       if not any(counts.values())}
        allowed_areas = set()
        for name in summary["counts_by_area"]:
            selectors = allow_empty & {name, f"{scene}/{name}"}
            if selectors:
                allowed_areas.add(name)
                matched_overrides.update(selectors)
        summary["allowed_empty_returns"] = [dict(scene_metadata(scene), area_id=name,
                                                  reason="explicit --allow-empty")
                                            for name in sorted(empty_areas & allowed_areas)]
        empty_areas -= allowed_areas
        summary["excluded_returns"] = [dict(scene_metadata(scene), area_id=name,
                                             reason="no features (unedited template?)")
                                       for name in sorted(empty_areas)]
        labels["labelled_areas"] = [area for area in labels["labelled_areas"]
                                    if area["properties"]["area_id"] not in empty_areas]
        write_json(labels_path, labels)
        result[scene] = dict(labels=labels, summary=summary,
                             labels_path=labels_path, input_files=inputs)
    if allow_empty - matched_overrides:
        raise ValueError("--allow-empty selectors do not identify returned areas: "
                         + ", ".join(sorted(allow_empty - matched_overrides)))
    return result


METHODS = ("cfar", "xview3", "hybrid", "yolo-ft")


def detector_family(method):
    return "yolo" if method == "yolo-ft" else method


def detection_artifacts(scene, data, method):
    """Return each saved variant separately, never choose the newest or pool tags."""
    run = Path(data) / "runs" / scene
    family = detector_family(method)
    paths = set(run.glob(f"detections_{family}*.geojson"))
    paths.update(run.glob("detect.*.geojson"))
    if (run / "detect.geojson").is_file():
        paths.add(run / "detect.geojson")
    result = []
    for path in sorted(paths):
        if method == "yolo-ft" and not re.fullmatch(
                r"detections_yolo[._-](?:ft|finetuned?)(?:[._-][A-Za-z0-9_-]+)?", path.stem):
            continue
        if method == "cfar" and path.name != "detect.geojson":
            continue
        collection = accuracy.read_collection(path)
        summary_path = path.with_suffix(".summary.json")
        summary = json.loads(summary_path.read_text()) if summary_path.is_file() else {}
        declared = [value for value in [collection.get("method"), summary.get("method")]
                    if value is not None]
        declared += [feature["properties"]["method"] for feature in collection["features"]
                     if "method" in feature["properties"]]
        if any(not isinstance(value, str) for value in declared):
            raise ValueError(f"{path}: invalid detector method")
        families = {value.split(":", 1)[0] for value in declared}
        if len(families) > 1:
            raise ValueError(f"{path}: conflicting detector methods")
        if families and families != {family}:
            # detect.geojson belongs to whichever detector produced that run.
            if path.stem == "detect" or path.stem.startswith("detect."):
                continue
            raise ValueError(f"{path}: detector method disagrees with filename")
        if not families and path.stem.startswith("detect") and not path.stem.startswith("detections_"):
            if method != "cfar":
                continue
        elif not families and not path.stem.startswith(f"detections_{family}"):
            continue
        if path.name == "detect.geojson":
            variant = method
        else:
            prefix = f"detections_{family}"
            tag = path.stem.removeprefix(prefix) if path.stem.startswith(prefix) else path.stem.removeprefix("detect")
            variant = method + "." + tag.lstrip("._-") if tag else method
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", variant):
            raise ValueError(f"unsafe detector variant: {path.name}")
        if any(item["variant"] == variant for item in result):
            raise ValueError(f"ambiguous detector variant {variant}: {path}")
        metadata = scene_metadata(scene)
        accuracy.validate_provenance(collection, metadata, str(path))
        for feature in collection["features"]:
            accuracy.validate_provenance(feature["properties"], metadata, str(path), required=False)
        if summary:
            accuracy.validate_provenance(summary, metadata, str(summary_path))
        result.append(dict(variant=variant, method=method, path=path, collection=collection,
                           summary_path=summary_path if summary_path.is_file() else None,
                           detector_methods=sorted(set(declared)) or [family],
                           method_inferred_from_filename=not bool(declared),
                           detector_provenance={key: summary[key] for key in
                               ("weights_sha256", "models", "ensemble", "tag", "thresholds", "input_files")
                               if key in summary}))
    return result


def score_artifact(scene, collected, artifact, workspace, output, config_path=ROOT / "config.yaml"):
    """Adapt saved method names to accuracy_scene's CFAR/YOLO input contract.

    Only the temporary method fields change. Positions, lengths, labels, matching
    rules and thresholds are scored by maris.accuracy. Published provenance points
    back to the original artifact and the persistent collected test set.
    """
    variant = artifact["variant"]
    private_data = Path(workspace) / "scoring" / scene / variant
    run = private_data / "runs" / scene
    compatible = "cfar" if artifact["method"] == "cfar" else "yolo"
    collection = copy.deepcopy(artifact["collection"])
    collection["method"] = compatible
    for feature in collection["features"]:
        feature["properties"]["method"] = compatible
    write_json(run / "detect.geojson", collection)
    report = accuracy.accuracy_scene(scene, collected["labels_path"], private_data,
                                     method=compatible, config_path=config_path)
    labels_file = Path(output) / "labels" / f"{scene}.geojson"
    names = [f"accuracy_{variant}.json", f"accuracy_{variant}.md", f"accuracy_{variant}.summary.json"]
    inputs = [str(artifact["path"]), str(labels_file)]
    if artifact["summary_path"] is not None:
        inputs.append(str(artifact["summary_path"]))
    report.update(method=variant, requested_method=artifact["method"], labels_file=str(labels_file),
                  input_files=inputs, detections_file=str(artifact["path"]), output_files=names,
                  detector_methods=artifact["detector_methods"],
                  detector_provenance=artifact["detector_provenance"],
                  method_inferred_from_filename=artifact["method_inferred_from_filename"],
                  scoring_adapter="Temporary method aliases only; original positions, lengths and label splits.")
    return report


def score_scenes(collected, data, methods, workspace, output, config_path=ROOT / "config.yaml"):
    reports, missing = [], []
    for scene, labels in collected.items():
        if not labels["labels"]["labelled_areas"]:
            continue
        for method in methods:
            artifacts = detection_artifacts(scene, data, method)
            if not artifacts:
                missing.append(dict(scene_id=scene, method=method, reason="no saved method output found"))
            for artifact in artifacts:
                reports.append(score_artifact(scene, labels, artifact, workspace, output, config_path))
    return reports, missing


def labelled_area_km2(collection):
    """Union survey polygons within an acquisition, then measure on WGS84."""
    if collection["labelled_areas"] == []:
        return 0.0
    region = orient_polygons(accuracy.labelled_region(collection["labelled_areas"]))
    polygons = region.geoms if region.geom_type == "MultiPolygon" else [region]
    geod = Geod(ellps="WGS84")
    return sum(abs(geod.geometry_area_perimeter(polygon)[0]) for polygon in polygons) / 1_000_000


def aggregate_reports(reports, collected, methods):
    groups = {}
    for report in reports:
        groups.setdefault(report["method"], []).append(report)
    # Include unavailable requested methods, with null counts rather than invented scores.
    for method in methods:
        if not any(report["requested_method"] == method for report in reports):
            groups[method] = []
    results = []
    for variant, items in groups.items():
        known_models = {tuple(item["detector_methods"]) for item in items
                        if not item["method_inferred_from_filename"]}
        if len(known_models) > 1:
            raise ValueError(f"{variant}: different model provenance across scenes; use distinct detector tags")
        for key in ("weights_sha256", "models", "ensemble", "thresholds"):
            values = {json.dumps(item["detector_provenance"][key], sort_keys=True) for item in items
                      if key in item["detector_provenance"]}
            if len(values) > 1:
                raise ValueError(f"{variant}: different {key} across scenes; use distinct detector tags")
        scene_ids = sorted({item["scene_id"] for item in items})

        def total(size=None):
            if not items:
                return dict.fromkeys(("tp", "fp", "fn", "misses", "precision", "recall", "f1"))
            counts = {key: sum((item["overall"] if size is None else item["by_size"][size])[key]
                               for item in items) for key in ("tp", "fp", "fn")}
            return accuracy.metrics(**counts)

        results.append(dict(method=variant, requested_method=items[0]["requested_method"] if items else variant,
                            available=bool(items), overall=total(),
                            by_size={size: total(size) for size in accuracy.SIZE_CLASSES},
                            scene_ids=scene_ids, scene_count=len(scene_ids),
                            labelled_ship_count=sum(item["label_count"] for item in items) if items else None,
                            labelled_area_km2=sum(labelled_area_km2(collected[scene]["labels"])
                                                 for scene in scene_ids) if items else None))
    return results


CAVEAT = ("What this does not show: scores cover only returned labelled areas, not the whole sea. "
          "Empty returns are excluded unless explicitly confirmed with --allow-empty. "
          "Labels are single-annotator judgments; inter-annotator agreement is unmeasured. "
          "Test split declarations do not verify model training history. Methods may cover different scenes.")


def comparison_markdown(report):
    settings = report["thresholds"]
    sizes = {"small": f"Small (<{settings['small_length_m']:g} m)",
             "medium": f"Medium ({settings['small_length_m']:g}–{settings['large_length_m']:g} m)",
             "large": f"Large (>{settings['large_length_m']:g} m)", "unknown": "Unknown length"}
    lines = ["# Detector comparison", "", CAVEAT, "",
             "| Method | Size | Precision | Recall | F1 | TP | FP | FN | Scenes | Labelled ships | Labelled area km² |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for method in report["methods"]:
        for size in (None, *accuracy.SIZE_CLASSES):
            metrics = method["overall"] if size is None else method["by_size"][size]
            values = ["—" if metrics[key] is None else f"{metrics[key]:.3f}"
                      for key in ("precision", "recall", "f1")]
            values += ["—" if metrics[key] is None else str(metrics[key]) for key in ("tp", "fp", "fn")]
            ships = (method["labelled_ship_count"] if size is None else
                     metrics["tp"] + metrics["fn"] if method["available"] else None)
            area = method["labelled_area_km2"]
            values += [str(method["scene_count"]), "—" if ships is None else str(ships),
                       "—" if area is None else f"{area:.3f}"]
            lines.append("| " + " | ".join([method["method"], "Overall" if size is None else sizes[size]] + values) + " |")
    lines += ["", "Micro metrics: sum TP/FP/FN across each variant's available scenes, then calculate rates. "
              "Tags remain separate. Undefined or unavailable values are — (JSON null).", "",
              "Area is the WGS84 union of returned survey areas within each scene, summed across acquisitions; "
              "the same location observed twice counts twice. Size rows share the same survey area. "
              "Ship counts exclude platform/unsure labels; their matched detections are neutral.", "",
              f"Matching gate: {settings['max_distance_m']:g} m. Size uses label length, otherwise detection length; "
              "FP size uses detection length. See the saved scene reports for assignments and source files.", ""]
    for method in report["methods"]:
        lines.append(f"Scenes for {method['method']}: " + (", ".join(method["scene_ids"]) or "none") + ".")
    if report["missing_outputs"]:
        lines += ["", "Missing method outputs (excluded from that method's scores):", ""]
        lines += [f"- {item['scene_id']} / {item['method']}: {item['reason']}" for item in report["missing_outputs"]]
    lines += ["", "## Excluded returns", ""]
    lines += [f"- {item['scene_id']} / {item['area_id']}: {item['reason']}"
              for item in report["excluded_returns"]] or ["None."]
    if report["allowed_empty_returns"]:
        lines += ["", "## Allowed empty returns", "",
                  "Explicitly confirmed as surveyed with no ship/platform/unsure features:", ""]
        lines += [f"- {item['scene_id']} / {item['area_id']}: {item['reason']}"
                  for item in report["allowed_empty_returns"]]
    return "\n".join(lines) + "\n"


def evaluate_incoming(incoming, data, methods=METHODS, output=ROOT / "dist" / "evaluation",
                      kit_root=ROOT / "dist" / "labelkit", config_path=ROOT / "config.yaml",
                      allow_empty=()):
    started = time.perf_counter()
    if not methods or len(set(methods)) != len(methods) or any(method not in METHODS for method in methods):
        raise ValueError("--methods must be a comma-separated subset of " + ",".join(METHODS))
    output = Path(output).absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"refusing to overwrite {output}; use --out with a fresh directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".evaluate-", dir=output.parent) as temporary:
        workspace = Path(temporary)
        collected = collect_incoming(Path(incoming).resolve(), workspace, kit_root, allow_empty)
        reports, missing = score_scenes(collected, Path(data).resolve(), methods, workspace, output, config_path)
        aggregate = aggregate_reports(reports, collected, methods)
        stage = workspace / "publish"
        scene_info, scene_reports = [], []
        for scene, item in collected.items():
            write_json(stage / "labels" / f"{scene}.geojson", item["labels"])
            write_json(stage / "labels" / f"{scene}.summary.json", item["summary"])
            scene_info.append(dict(scene_metadata(scene), labels_file=str(output / "labels" / f"{scene}.geojson"),
                                   labelled_ship_count=item["summary"]["counts_by_class"]["ship"],
                                   labelled_area_km2=labelled_area_km2(item["labels"]), input_files=item["input_files"]))
        for report in reports:
            relative = Path("scenes") / report["scene_id"]
            names = report["output_files"]
            write_json(stage / relative / names[0], report)
            (stage / relative / names[1]).write_text(accuracy.markdown_table(report))
            write_json(stage / relative / names[2], {key: value for key, value in report.items() if key != "assignments"})
            scene_reports.append(str(output / relative / names[0]))
        report = dict(step="evaluate", methods_requested=list(methods), methods=aggregate,
                      scenes=scene_info, scene_reports=scene_reports, missing_outputs=missing,
                      excluded_returns=[excluded for item in collected.values()
                                        for excluded in item["summary"]["excluded_returns"]],
                      allowed_empty_returns=[allowed for item in collected.values()
                                             for allowed in item["summary"]["allowed_empty_returns"]],
                      test_set_files=[item["labels_file"] for item in scene_info],
                      labelled_ship_count=sum(item["labelled_ship_count"] for item in scene_info),
                      labelled_area_km2=sum(item["labelled_area_km2"] for item in scene_info),
                      thresholds=accuracy.load_settings(config_path), split="test", caveat=CAVEAT,
                      input_files=sorted({str(Path(config_path).resolve())}
                                         | {path for item in scene_info for path in item["input_files"]}
                                         | {path for item in reports for path in item["input_files"]}),
                      output_files=["accuracy.json", "accuracy.md", "evaluate.summary.json"],
                      runtime_seconds=time.perf_counter() - started)
        write_json(stage / "accuracy.json", report)
        (stage / "accuracy.md").write_text(comparison_markdown(report))
        write_json(stage / "evaluate.summary.json", report)
        # copytree creates the destination exclusively; a concurrent/existing result is refused.
        shutil.copytree(stage, output)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--incoming", type=Path, required=True)
    parser.add_argument("--methods", default=",".join(METHODS))
    parser.add_argument("--out", type=Path, default=ROOT / "dist" / "evaluation",
                        help="fresh output directory (existing directories are refused)")
    parser.add_argument("--kits", type=Path, default=ROOT / "dist" / "labelkit",
                        help="original kit manifests, used when returns contain only label files")
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    parser.add_argument("--allow-empty", metavar="AREA[,AREA]",
                        help="confirm empty areas as surveyed; a02 applies across scenes, "
                             "SCENE_ID/a02 selects one scene")
    args = parser.parse_args(argv)
    try:
        if not os.environ.get("MARIS_DATA"):
            raise ValueError("set MARIS_DATA to the shared data directory")
        methods = tuple(method.strip() for method in args.methods.split(","))
        allow_empty = (tuple(area.strip() for area in args.allow_empty.split(","))
                       if args.allow_empty is not None else ())
        report = evaluate_incoming(args.incoming, os.environ["MARIS_DATA"], methods,
                                   args.out, args.kits, args.config, allow_empty=allow_empty)
        for missing in report["missing_outputs"]:
            print(f"Missing: {missing['scene_id']} / {missing['method']}: {missing['reason']}", file=sys.stderr)
        for excluded in report["excluded_returns"]:
            print(f"Excluded return: {excluded['scene_id']} / {excluded['area_id']}: {excluded['reason']}",
                  file=sys.stderr)
        print(json.dumps(dict(output=str(args.out.absolute()), scene_count=len(report["scenes"]),
                              labelled_ship_count=report["labelled_ship_count"],
                              excluded_returns=report["excluded_returns"],
                              allowed_empty_returns=report["allowed_empty_returns"],
                              missing_outputs=report["missing_outputs"]), allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError, zipfile.BadZipFile) as error:
        parser.exit(1, f"evaluate: {error}\n")


if __name__ == "__main__":
    main()
