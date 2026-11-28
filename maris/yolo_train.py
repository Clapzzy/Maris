"""Isolated YOLO fine-tuning on public data; never consume Maris test labels.

The downloaded LS-SSDD derivative is uint8 with an undocumented stretch, not
calibrated sigma0. Its published train/valid/test chip splits are preserved.
Torch and Ultralytics are imported only by the training adapter.
"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import re
from zipfile import ZipFile

import numpy as np
from PIL import Image

MIRROR = {
    "dataset": "LS_SSDD_small_single (LS-SSDD derivative, not the full release)",
    "url": "https://huggingface.co/datasets/MyAuroralPlace/LS_SSDD_small_single",
    "revision": "5478a3f287fdee0ca80897931af2af9a614d26bf",
    "archive_bytes": 365618696,
    "archive_sha256": "92d7582b2f3c50b1f6df2950f5bb1b39598abe696a5ff6ca3f2d02db4e192a36",
    "upstream": "https://github.com/TianwenZhang0825/LS-SSDD-v1.0-OPEN",
    "licence": "mirror data.yaml declares CC BY 4.0; upstream repository Apache-2.0",
    "radiometry": "uint8; original stretch not documented; not calibrated sigma0",
    "sensor": "Sentinel-1 per LS-SSDD publication; filenames identify VV/VH",
    "limitations": ["subset lacks the full release's background coverage",
                    "chip splits share parent scenes; validation is not scene-independent",
                    "official product names/acquisition times are not supplied by mirror"],
}
SPLITS = {"train": "train", "val": "valid", "test": "test"}
CHIP = re.compile(r"(?P<scene>\d{2})_\d+_\d+_(?P<band>VV|VH)")


def beneath(path, root):
    path, root = Path(path).resolve(), Path(root).resolve()
    if not path.is_relative_to(root) or path == root:
        raise ValueError(f"path must be beneath {root}: {path}")
    return path


def training_path(path, data_dir):
    """Whitelist train/, resolving symlinks so held-out data cannot sneak in."""
    return beneath(path, Path(data_dir) / "train")


def unpack_source(archive, output, data_dir):
    """Extract images/labels only; exclude caches, scripts and download helpers."""
    archive = training_path(archive, data_dir)
    output = training_path(output, data_dir)
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"refusing to overwrite {output}")
    with ZipFile(archive) as source:
        selected = []
        for item in source.infolist():
            parts = Path(item.filename).parts
            if (len(parts) == 3 and parts[0] in SPLITS.values()
                    and ((parts[1] == "images" and Path(parts[2]).suffix.lower() in (".jpg", ".png", ".tif"))
                         or (parts[1] == "labels" and Path(parts[2]).suffix == ".txt"))):
                beneath(output / item.filename, output)
                selected.append(item)
        if not selected or sum(item.file_size for item in selected) >= 10_000_000_000:
            raise ValueError("empty or oversized dataset archive")
        output.mkdir(parents=True)
        for item in selected:
            target = output / item.filename
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.open(item) as src, target.open("xb") as dst:
                import shutil
                shutil.copyfileobj(src, dst)
    return output


def inventory(source, data_dir):
    source = training_path(source, data_dir)
    records, seen = [], set()
    for split, folder in SPLITS.items():
        images = sorted((source / folder / "images").glob("*"))
        for image in images:
            match = CHIP.fullmatch(image.stem)
            if not match or match["band"] != "VV":
                continue
            training_path(image, data_dir)
            label = source / folder / "labels" / (image.stem + ".txt")
            training_path(label, data_dir)
            if not label.is_file():
                raise ValueError(f"missing label (empty file required for negatives): {label}")
            if image.stem in seen:
                raise ValueError(f"chip appears in multiple splits: {image.stem}")
            seen.add(image.stem)
            records.append(dict(split=split, image=image, label=label, scene=match["scene"]))
        if not any(r["split"] == split for r in records):
            raise ValueError(f"missing VV images for source split {folder}")
    return records


def inspect_source(source, data_dir):
    records = inventory(source, data_dir)
    scenes = {s: sorted({r["scene"] for r in records if r["split"] == s}) for s in SPLITS}
    known_source = Path(data_dir) / "train/ls_ssdd_small_single/source"
    provenance = MIRROR if Path(source).resolve() == known_source.resolve() else dict(
        dataset="custom VV chips; caller must document calibration/licence",
        sensor="not independently verified; VV filename marker required")
    return dict(provenance=provenance, source=str(Path(source).resolve()),
                images=dict(Counter(r["split"] for r in records)), parent_scenes=scenes,
                shared_train_val_scenes=sorted(set(scenes["train"]) & set(scenes["val"])))


def load_settings(config=None):
    import yaml
    config = Path(config) if config else Path(__file__).resolve().parents[1] / "config.yaml"
    document = yaml.safe_load(config.read_text())
    settings = document["yolo_train"].copy()
    if settings["vv_db_range"] != document["yolo_trial"]["db_range"]:
        raise ValueError("yolo_train VV rendering must match yolo_trial.db_range")
    for key in ("tile_size_px", "max_source_pixels", "batch", "epochs"):
        if type(settings[key]) is not int or settings[key] <= 0:
            raise ValueError(f"invalid yolo_train.{key}")
    low, high = settings["vv_db_range"]
    if not np.isfinite([low, high]).all() or low >= high:
        raise ValueError("invalid VV dB range")
    if not 0 <= settings["box_rounding_tolerance"] < 1:
        raise ValueError("invalid box rounding tolerance")
    if not np.isfinite(settings["min_box_size_px"]) or settings["min_box_size_px"] <= 0:
        raise ValueError("invalid minimum box size")
    return settings


def read_gray(path, radiometry, settings):
    if radiometry == "sigma0":
        import rasterio
        from maris.yolo_trial import render_tile
        with rasterio.open(path) as source:
            if source.count != 1 or source.width * source.height > settings["max_source_pixels"]:
                raise ValueError("sigma0 source must be a bounded single VV band")
            if source.dtypes[0] not in ("float32", "float64"):
                raise ValueError("sigma0 source must be floating point calibrated VV power")
            power = source.read(1, masked=True).filled(np.nan)
        return render_tile(power, settings["vv_db_range"])[0][:, :, 0]
    if radiometry != "uint8":
        raise ValueError("radiometry must be uint8 or sigma0")
    if Path(path).suffix.lower() in (".tif", ".tiff"):
        import rasterio
        with rasterio.open(path) as source:
            if (source.count != 1 or source.dtypes[0] != "uint8"
                    or source.width * source.height > settings["max_source_pixels"]):
                raise ValueError("uint8 source must be a bounded single grayscale band")
            return source.read(1)
    with Image.open(path) as source:
        if source.width * source.height > settings["max_source_pixels"]:
            raise ValueError("source image exceeds max_source_pixels")
        pixels = np.array(source)
    if pixels.dtype != np.uint8:
        raise ValueError("uint8 source required; do not silently stretch calibrated data")
    if pixels.ndim == 3:
        if pixels.shape[2] != 3 or not np.all(pixels == pixels[:, :, :1]):
            raise ValueError("source must be grayscale or identical RGB channels")
        pixels = pixels[:, :, 0]
    if pixels.ndim != 2:
        raise ValueError("source must be grayscale")
    return pixels


def read_boxes(path, width, height, tolerance, min_size):
    boxes, rounded, dropped = [], 0, 0
    for row in path.read_text().splitlines():
        if not row.strip():
            continue
        values = np.array([float(value) for value in row.split()])
        if len(values) != 5 or not np.isfinite(values).all() or values[0] != 0:
            raise ValueError(f"expected class 0 and four finite normalized values: {path}")
        _, x, y, w, h = values
        if not (0 <= x <= 1 and 0 <= y <= 1 and 0 <= w <= 1 and 0 <= h <= 1):
            raise ValueError(f"invalid normalized box: {path}")
        bounds = np.array([x-w/2, y-h/2, x+w/2, y+h/2])
        if np.any(bounds < -tolerance) or np.any(bounds > 1+tolerance):
            raise ValueError(f"box outside image beyond rounding tolerance: {path}")
        rounded += int(np.any((bounds < 0) | (bounds > 1)))
        clipped = np.clip(bounds, 0, 1) * [width, height, width, height]
        if np.any(clipped[2:] - clipped[:2] < min_size):
            dropped += 1
            continue
        boxes.append(clipped)
    return boxes, rounded, dropped


def match_histogram(gray, reference_counts):
    """Match empirical grayscale CDFs; one fixed training-only target histogram."""
    counts = np.asarray(reference_counts, dtype=float)
    if (counts.shape != (256,) or not np.isfinite(counts).all()
            or np.any(counts < 0) or counts.sum() <= 0):
        raise ValueError("histogram reference needs 256 finite nonnegative counts, nonzero total")
    _, inverse, frequencies = np.unique(gray, return_inverse=True, return_counts=True)
    source_cdf = np.cumsum(frequencies) / gray.size
    target_values = np.flatnonzero(counts)
    target_cdf = np.cumsum(counts[target_values]) / counts.sum()
    # Discrete inverse CDF: choose the first target level reaching the quantile.
    # This preserves actual target levels rather than inventing intermediate ones.
    mapped = target_values[np.searchsorted(target_cdf, source_cdf, side="left")].astype("uint8")
    return mapped[inverse].reshape(gray.shape)


def tile_labels(boxes, col, row, size, width, height, min_size):
    labels, dropped = [], 0
    for x1, y1, x2, y2 in boxes:
        left, top = max(x1, col), max(y1, row)
        right, bottom = min(x2, col+size, width), min(y2, row+size, height)
        if right > left and bottom > top:
            if right-left < min_size or bottom-top < min_size:
                dropped += 1
                continue
            labels.append("0 " + " ".join(f"{value:.9g}" for value in (
                ((left+right)/2-col)/size, ((top+bottom)/2-row)/size,
                (right-left)/size, (bottom-top)/size)))
    return labels, dropped


def write_json(path, value):
    with Path(path).open("x") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write("\n")


def prepare(source, output, data_dir, config=None, radiometry="uint8", histogram_reference=None):
    import hashlib
    import time
    import yaml
    started = time.monotonic()
    settings = load_settings(config)
    source, output = training_path(source, data_dir), training_path(output, data_dir)
    if source == output or source.is_relative_to(output) or output.is_relative_to(source):
        raise ValueError("source and prepared output must be separate trees")
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"refusing to overwrite {output}")
    records = inventory(source, data_dir)
    reference, reference_metadata = None, None
    if histogram_reference:
        if radiometry != "uint8":
            raise ValueError("histogram matching is only for already-rendered uint8 input")
        reference_path = training_path(histogram_reference, data_dir)
        if reference_path.suffix != ".json":
            raise ValueError("histogram reference must be a JSON file")
        if any(reference_path.is_relative_to(source / folder) for folder in ("valid", "test")):
            raise ValueError("histogram reference must not use validation/test data")
        reference_bytes = reference_path.read_bytes()
        reference = json.loads(reference_bytes)["counts"]
        match_histogram(np.zeros((1, 1), dtype="uint8"), reference)  # Validate before output.
        reference_metadata = dict(file=str(reference_path), sha256=hashlib.sha256(reference_bytes).hexdigest(),
            requirement="fixed target from training/unlabelled VV rendered with yolo_trial; never Maris held-out labels")
    output.mkdir(parents=True)
    manifest, counts, rounded = [], Counter(), 0
    dropped_source, dropped_tiles = Counter(), Counter()
    size = settings["tile_size_px"]
    for record in records:
        gray = read_gray(record["image"], radiometry, settings)
        height, width = gray.shape
        boxes, adjusted, dropped = read_boxes(record["label"], width, height,
            settings["box_rounding_tolerance"], settings["min_box_size_px"])
        source_label = str(record["label"].relative_to(source))
        if dropped:
            dropped_source[source_label] += dropped
        rounded += adjusted
        if reference is not None:
            gray = match_histogram(gray, reference)
        for row in range(0, height, size):
            for col in range(0, width, size):
                name = f"{record['image'].stem}_{row}_{col}"
                image = output / "images" / record["split"] / (name + ".png")
                label = output / "labels" / record["split"] / (name + ".txt")
                image.parent.mkdir(parents=True, exist_ok=True)
                label.parent.mkdir(parents=True, exist_ok=True)
                tile = np.zeros((size, size), dtype="uint8")
                window = gray[row:row+size, col:col+size]
                tile[:window.shape[0], :window.shape[1]] = window
                rgb = np.repeat(tile[:, :, None], 3, axis=2)
                Image.fromarray(rgb).save(image)
                labels, dropped = tile_labels(boxes, col, row, size, width, height,
                    settings["min_box_size_px"])
                if dropped:
                    dropped_tiles[source_label] += dropped
                label.write_text("\n".join(labels) + ("\n" if labels else ""))
                counts[record["split"]] += 1
                counts[record["split"] + "_boxes"] += len(labels)
                counts[record["split"] + "_backgrounds"] += int(not labels)
                manifest.append(dict(split=record["split"], image=str(image.relative_to(output)),
                    label=str(label.relative_to(output)), source_image=str(record["image"]),
                    source_label=str(record["label"]), parent_scene=record["scene"],
                    source_image_sha256=hashlib.sha256(record["image"].read_bytes()).hexdigest(),
                    source_label_sha256=hashlib.sha256(record["label"].read_bytes()).hexdigest(),
                    window_xywh=[col, row, window.shape[1], window.shape[0]]))
    # No upstream YAML is executed or forwarded (it may include a download hook).
    dataset = dict(path=str(output), train="images/train", val="images/val", test="images/test", names={0: "ship"})
    (output / "dataset.yaml").write_text(yaml.safe_dump(dataset, sort_keys=False))
    write_json(output / "manifest.json", manifest)
    summary = dict(inspect_source(source, data_dir), counts=dict(counts), settings=settings,
        radiometry=radiometry, rendering=("yolo_trial.render_tile: VV 10*log10 fixed clip and round"
             if radiometry == "sigma0" else "uint8 passthrough; source stretch unknown, domain mismatch remains"),
        histogram_reference=reference_metadata, rounded_source_boxes_clipped=rounded,
        dropped_source_boxes=sum(dropped_source.values()), dropped_source_boxes_by_file=dict(dropped_source),
        dropped_tile_boxes=sum(dropped_tiles.values()), dropped_tile_boxes_by_file=dict(dropped_tiles),
        manifest="manifest.json", dataset=str(output / "dataset.yaml"),
        runtime_seconds=round(time.monotonic()-started, 3), status="complete",
        metrics_scope="dataset validation only; not Maris held-out test accuracy")
    write_json(output / "prepare.summary.json", summary)
    return summary


def validate_prepared(dataset, data_dir, settings):
    """Accept our manifest/layout only, with no executable YAML download hooks."""
    import yaml
    dataset = training_path(dataset, data_dir)
    if dataset.name != "dataset.yaml":
        raise ValueError("expected a prepared dataset.yaml")
    prepared = dataset.parent
    document = yaml.safe_load(dataset.read_text())
    expected = dict(path=str(prepared), train="images/train", val="images/val",
                    test="images/test", names={0: "ship"})
    if document != expected:
        raise ValueError("dataset YAML must preserve the prepared train/val/test layout")
    summary = json.loads(training_path(prepared / "prepare.summary.json", data_dir).read_text())
    if summary["status"] != "complete" or summary["settings"]["tile_size_px"] != settings["tile_size_px"]:
        raise ValueError("incomplete preparation or training tile size mismatch")
    manifest_path = training_path(prepared / "manifest.json", data_dir)
    manifest = json.loads(manifest_path.read_text())
    originals = {(str(r["image"]), str(r["label"])): r["split"]
                 for r in inventory(summary["source"], data_dir)}
    files = {(kind, split): set() for kind in ("image", "label") for split in SPLITS}
    for entry in manifest:
        split = entry["split"]
        if split not in SPLITS or originals.get((entry["source_image"], entry["source_label"])) != split:
            raise ValueError("manifest source split disagrees with public dataset inventory")
        for kind, folder in (("image", "images"), ("label", "labels")):
            path = training_path(prepared / entry[kind], data_dir)
            beneath(path, prepared / folder / split)
            if not path.is_file() or path in files[kind, split]:
                raise ValueError("missing or duplicate prepared file")
            files[kind, split].add(path)
    for (kind, split), paths in files.items():
        folder = "images" if kind == "image" else "labels"
        actual = {p.resolve() for p in (prepared / folder / split).iterdir()}
        if not paths or paths != actual:
            raise ValueError("prepared files differ from manifest; refuse added/held-out data")
    return dataset, summary


class GPUTrainer:
    """Real adapter, callable only from the isolated .venv-yolo interpreter."""

    def run(self, model, dataset, run, settings):
        import csv
        import os
        import shutil
        import sys
        import time
        if Path(sys.prefix).name != ".venv-yolo":
            raise RuntimeError("training requires .venv-yolo; never install torch in the main .venv")
        os.environ["YOLO_OFFLINE"] = "true"
        os.environ["YOLO_AUTOINSTALL"] = "false"
        os.environ["YOLO_CONFIG_DIR"] = str(run / ".ultralytics")
        # check_det_dataset checks Arial even with plots=False and may download it.
        # Supply Matplotlib's bundled fallback locally; no external font request.
        from matplotlib import get_data_path
        font = run / ".ultralytics/Arial.ttf"
        font.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(get_data_path()) / "fonts/ttf/DejaVuSans.ttf", font)
        import torch
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA unavailable; run the command-center GPU job")
        device = int(settings["device"])
        if device >= torch.cuda.device_count():
            raise ValueError("requested CUDA device does not exist")
        torch.cuda.set_device(device)
        total = torch.cuda.get_device_properties(device).total_memory / 1024**3
        torch.cuda.set_per_process_memory_fraction(min(1.0, settings["vram_budget_gib"] / total), device)
        torch.cuda.reset_peak_memory_stats(device)
        from ultralytics import YOLO, settings as yolo_settings
        # Disable optional integrations without assuming every version has every key.
        integrations = {"sync", "hub", "wandb", "clearml", "comet", "mlflow", "neptune", "raytune", "tensorboard"}
        yolo_settings.update({key: False for key in integrations if key in yolo_settings})
        started = time.monotonic()
        network = YOLO(str(model), task="detect")
        def cap_epochs(trainer):
            # Ultralytics time mode otherwise re-estimates and overrides epochs.
            if trainer.epoch + 1 >= settings["epochs"]:
                trainer.stop = True
        network.add_callback("on_train_epoch_end", cap_epochs)
        arguments = {key: settings[key] for key in (
            "batch", "epochs", "device", "workers", "seed", "amp", "cache", "plots",
            "optimizer", "lr0", "mosaic", "hsv_h", "hsv_s", "hsv_v", "deterministic")}
        network.train(data=str(dataset), imgsz=settings["tile_size_px"],
            time=settings["minutes"]/60, project=str(run), name="fit", exist_ok=False,
            save=True, val=True, resume=False, **arguments)
        training_seconds = time.monotonic() - started
        checkpoint = run / "fit/weights/best.pt"
        if not checkpoint.is_file():
            raise RuntimeError("trainer produced no best.pt; no checkpoint published")
        with (run / "fit/results.csv").open() as stream:
            epochs_completed = len(list(csv.DictReader(stream)))
        # Explicitly validate the saved BEST weights, never last.pt or the test split.
        best = YOLO(str(checkpoint), task="detect")
        metrics = best.val(data=str(dataset), split="val", device=settings["device"],
            imgsz=settings["tile_size_px"], batch=settings["batch"], workers=settings["workers"],
            half=False, plots=False, save_json=False, project=str(run), name="validation", exist_ok=False)
        return dict(checkpoint=checkpoint, map50=float(metrics.box.map50),
            epochs_completed=epochs_completed, training_seconds=training_seconds,
            gpu=torch.cuda.get_device_name(device), gpu_total_gib=total,
            peak_vram_reserved_gib=torch.cuda.max_memory_reserved(device)/1024**3)


def train_run(model, dataset, data_dir, run_name, config=None, epochs=None, minutes=None,
              batch=None, device=None, trainer=None):
    import hashlib
    import shutil
    import time
    started = time.monotonic()
    settings = load_settings(config)
    for key, value in dict(epochs=epochs, minutes=minutes, batch=batch, device=device).items():
        if value is not None:
            settings[key] = value
    for key in ("epochs", "batch"):
        if type(settings[key]) is not int or settings[key] <= 0:
            raise ValueError(f"{key} must be a positive integer")
    if not np.isfinite(settings["minutes"]) or settings["minutes"] <= 0:
        raise ValueError("minutes must be finite and positive")
    if not np.isfinite(settings["vram_budget_gib"]) or settings["vram_budget_gib"] <= 0:
        raise ValueError("VRAM budget must be finite and positive")
    settings["device"] = str(settings["device"])
    if not re.fullmatch(r"\d+", settings["device"]):
        raise ValueError("device must be one explicit CUDA index, e.g. 0 or 1")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", run_name):
        raise ValueError("unsafe run name")
    model = Path(model).resolve()
    if model.suffix != ".pt" or not model.is_file():
        raise FileNotFoundError("local .pt model required: yolov8s.pt or MeWan best.pt; no automatic downloads")
    dataset, prepared = validate_prepared(dataset, data_dir, settings)
    run = beneath(Path(data_dir) / "models/yolo_ft" / run_name, Path(data_dir) / "models/yolo_ft")
    run.mkdir(parents=True, exist_ok=False)
    try:
        result = (GPUTrainer() if trainer is None else trainer).run(model, dataset, run, settings)
        checkpoint = beneath(result["checkpoint"], run)
        if not checkpoint.is_file() or checkpoint.suffix != ".pt":
            raise ValueError("trainer must produce a local best checkpoint inside this run")
        if (not np.isfinite(result["map50"]) or not 0 <= result["map50"] <= 1
                or type(result["epochs_completed"]) is not int or result["epochs_completed"] <= 0
                or not np.isfinite(result["training_seconds"]) or result["training_seconds"] < 0):
            raise ValueError("trainer returned invalid metrics; no checkpoint published")
        summary = dict(status="complete", model=str(model),
            model_sha256=hashlib.sha256(model.read_bytes()).hexdigest(),
            best_checkpoint=str(run / "best.pt"), best_sha256=hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
            map50=result["map50"], epochs=result["epochs_completed"], epochs_requested=settings["epochs"],
            minutes=result["training_seconds"]/60, minutes_requested=settings["minutes"],
            total_minutes=(time.monotonic()-started)/60, gpu=result["gpu"],
            gpu_total_gib=result.get("gpu_total_gib"), peak_vram_reserved_gib=result.get("peak_vram_reserved_gib"),
            settings=settings, dataset=str(dataset), validation_split="val (mirror valid/)",
            validation_set_file=str(dataset.parent / "manifest.json"), validation_manifest_filter={"split": "val"},
            dataset_yaml_sha256=hashlib.sha256(dataset.read_bytes()).hexdigest(),
            manifest_sha256=hashlib.sha256((dataset.parent / "manifest.json").read_bytes()).hexdigest(),
            provenance=prepared["provenance"], rendering=prepared["rendering"],
            histogram_reference=prepared["histogram_reference"], counts=prepared["counts"],
            shared_train_val_scenes=prepared["shared_train_val_scenes"],
            metrics_scope="dataset validation only; not Maris held-out test accuracy",
            timing_note="Training time budget is soft; epoch completion and final validation add time")
        with checkpoint.open("rb") as src, (run / "best.pt").open("xb") as dst:
            shutil.copyfileobj(src, dst)
        write_json(run / "train.summary.json", summary)
        return summary
    except Exception as error:
        write_json(run / "train.failure.json", dict(status="failed", error_type=type(error).__name__, error=str(error)))
        raise


def main(argv=None):
    import argparse
    from maris.scene_id import data_root
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--source", type=Path)
    prep.add_argument("--output", type=Path)
    prep.add_argument("--config", type=Path)
    prep.add_argument("--radiometry", choices=("uint8", "sigma0"), default="uint8")
    prep.add_argument("--histogram-reference", type=Path, help="JSON counts[256] from training-only, fixed-dB rendered VV")
    training = sub.add_parser("train")
    training.add_argument("--model", type=Path, required=True, help="local yolov8s.pt or MeWan best.pt")
    training.add_argument("--dataset", type=Path)
    training.add_argument("--config", type=Path)
    training.add_argument("--epochs", type=int)
    training.add_argument("--minutes", type=float)
    training.add_argument("--batch", type=int)
    training.add_argument("--device", help="explicit CUDA index, e.g. 0 or 1")
    training.add_argument("--run", default="ls-ssdd-vv-30m")
    args = parser.parse_args(argv)
    root = data_root()
    base = root / "train/ls_ssdd_small_single"
    if args.command == "prepare":
        result = prepare(args.source or base / "source", args.output or base / "prepared-vv", root,
                         args.config, args.radiometry, args.histogram_reference)
    else:
        result = train_run(args.model, args.dataset or base / "prepared-vv/dataset.yaml", root,
            args.run, args.config, args.epochs, args.minutes, args.batch, args.device)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
