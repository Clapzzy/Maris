"""Export windowed radar crops for ArcGIS Pro and collect held-out labels."""

from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from datetime import timedelta
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import struct
import tempfile
import time
import zipfile

import numpy as np
import pyogrio.raw
from pyogrio.errors import DataLayerError, DataSourceError
from pyproj import CRS, Geod, Transformer
import rasterio
from rasterio.enums import Resampling
from rasterio.windows import Window, from_bounds
import shapely
from shapely.geometry import Point, box, mapping, shape
from shapely.ops import transform
import yaml

from maris.accuracy import SPLITS, publish, validate_provenance
from maris.landmask import read_land, sea_mask
from maris.match import utc_time
from maris.preprocess import ROOT, scene_metadata, validate_input, windows


def settings_at(path):
    settings = yaml.safe_load(Path(path).read_text())["labelkit"]
    if not math.isfinite(settings["duplicate_center_distance_m"]) or settings["duplicate_center_distance_m"] <= 0:
        raise ValueError("invalid labelkit.duplicate_center_distance_m")
    if not 0 < settings["duplicate_min_iou"] < 1:
        raise ValueError("invalid labelkit.duplicate_min_iou")
    for key in ("vv_db_range", "vh_db_range"):
        low, high = settings[key]
        if not (math.isfinite(low) and math.isfinite(high) and low < high):
            raise ValueError(f"invalid labelkit.{key}")
    for key in ("min_sea_fraction", "center_min_sea_fraction"):
        if not 0 <= settings[key] <= 1:
            raise ValueError(f"invalid labelkit.{key}")
    for key in ("ais_window_minutes", "block_size_px", "selection_sample_px"):
        if type(settings[key]) is not int or settings[key] <= 0:
            raise ValueError(f"invalid labelkit.{key}")
    if any(type(n) is not int or n < 2 for n in settings["overview_factors"]):
        raise ValueError("invalid labelkit.overview_factors")
    return settings


def project_for(geometry):
    centre = geometry.centroid
    return Transformer.from_crs(4326, f"+proj=aeqd +lat_0={centre.y} "
                                f"+lon_0={centre.x} +datum=WGS84 +units=m",
                                always_xy=True).transform


def stretch(power, limits):
    valid = np.isfinite(power) & (power > 0)
    low, high = limits
    db = 10 * np.log10(np.where(valid, power, 1).astype("float64"))
    return np.where(valid, 1 + np.rint((np.clip(db, low, high) - low) * 254 / (high - low)),
                    0).astype("uint8")


def ais_positions(data, metadata, settings):
    points, inputs = [], []
    target = utc_time(metadata["acquisition_time"])
    delta = timedelta(minutes=settings["ais_window_minutes"])
    # The logger's archives are SQLite files. Open read-only; an absent archive is fine.
    for path in sorted((Path(data) / "ais").glob("*.sqlite*")):
        if path.suffix not in (".sqlite", ".sqlite3"):
            continue
        inputs.append(str(path))
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            for lon, lat, when in db.execute(
                    "SELECT lon, lat, timestamp_utc FROM positions WHERE timestamp_utc >= ? "
                    "AND timestamp_utc <= ?", ((target - delta).isoformat(timespec="microseconds"),
                                               (target + delta).isoformat(timespec="microseconds"))):
                if abs(utc_time(when) - target) <= delta:
                    points.append(Point(lon, lat))
    return points, inputs


def area_properties(source, land, points, area, settings):
    """Measure sea conservatively using land geometry and a bounded radar sample."""
    window = from_bounds(*area.bounds, source.transform)
    sample = settings["selection_sample_px"]
    pixels = source.read(window=window, out_shape=(2, sample, sample))
    affine = rasterio.transform.from_bounds(*area.bounds, sample, sample)
    valid = np.all(np.isfinite(pixels) & (pixels > 0), axis=0)
    sampled = float(sea_mask(land, valid.shape, affine, valid).mean())
    project = project_for(area)
    covered = shapely.union_all([polygon.intersection(area) for polygon in land
                                if polygon.intersects(area)])
    sea_fraction = 1 - transform(project, covered).area / transform(project, area).area
    return dict(bounds=list(area.bounds), sea_fraction=min(sea_fraction, sampled),
                ais_positions=sum(area.covers(p) for p in points))


def centered_areas(source, land, points, centers, size_km, settings):
    """Place geographic metric squares, translating edge crops into the raster."""
    geod = Geod(ellps="WGS84")
    west, south, east, north = source.bounds
    selected = {}
    for index, center in enumerate(centers, 1):
        if (len(center) != 2 or not all(math.isfinite(value) for value in center)
                or not (-180 <= center[0] <= 180 and -90 < center[1] < 90)):
            raise ValueError("center must be a finite WGS84 LON,LAT pair")
        lon, lat = center
        half = size_km * 500
        sizing_lat = min(max(lat, south), north)
        dy = geod.fwd(0, sizing_lat, 0, half)[1] - geod.fwd(0, sizing_lat, 180, half)[1]
        if not 0 < dy <= north - south:
            raise ValueError("size-km does not fit raster latitude span")
        bottom = min(max(lat - dy / 2, south), north - dy)
        middle = bottom + dy / 2
        dx = 2 * geod.fwd(0, middle, 90, half)[0]
        if not 0 < dx <= east - west:
            raise ValueError("size-km does not fit raster longitude span")
        left = min(max(lon - dx / 2, west), east - dx)
        area = area_properties(source, land, points, box(left, bottom, left + dx, bottom + dy), settings)
        if area["sea_fraction"] < settings["center_min_sea_fraction"]:
            raise ValueError(f"center {lon},{lat}: sea fraction {area['sea_fraction']:.3f} "
                             f"below {settings['center_min_sea_fraction']:.2f}")
        area.update(requested_center=list(center), size_km=size_km)
        selected[f"a{index:02d}"] = area
    return selected


def select_areas(source, land, points, count, size_km, settings):
    """Rank a deterministic non-overlapping geographic grid, preferring AIS.

    Each row is 25 km north/south and its longitude span is 25 km at the row
    midpoint (ellipsoidal geodesics). Check polygon sea area in a local metre
    projection, and conservatively cap it by sampled valid radar sea coverage.
    """
    geod = Geod(ellps="WGS84")
    west, south, east, north = source.bounds
    candidates = []
    y = south
    while True:
        top = geod.fwd(west, y, 0, size_km * 1000)[1]
        if top <= y:
            raise ValueError("size-km does not fit raster latitude span")
        if top > north + 1e-10:
            break
        middle = (y + top) / 2
        dx = geod.fwd(west, middle, 90, size_km * 1000)[0] - west
        if dx <= 0:
            raise ValueError("size-km does not fit raster longitude span")
        x = west
        while x + dx <= east + 1e-10:
            area = box(x, y, x + dx, top)
            item = area_properties(source, land, points, area, settings)
            if item["sea_fraction"] >= settings["min_sea_fraction"]:
                candidates.append(item)
            x += dx
        y = top
    # AIS is a preference among eligible sea areas; highest sea fraction wins within it.
    candidates.sort(key=lambda a: (-bool(a["ais_positions"]), -a["sea_fraction"],
                                   a["bounds"][1], a["bounds"][0]))
    if len(candidates) < count:
        raise ValueError(f"only {len(candidates)} eligible sea areas; requested {count}")
    return {f"a{i:02d}": item for i, item in enumerate(candidates[:count], 1)}


def write_shapes(path, geometries):
    pyogrio.raw.write(str(path), shapely.to_wkb(geometries),
                     [np.full(len(geometries), "", dtype=object)], ["class"],
                     driver="ESRI Shapefile", geometry_type="Polygon", crs="EPSG:4326")
    if not len(geometries):
        # GDAL defaults empty text columns to width 80. With no records, set the
        # DBF descriptor and record width directly to the requested class C(10).
        dbf = path.with_suffix(".dbf")
        header = bytearray(dbf.read_bytes())
        header[48] = 10
        struct.pack_into("<H", header, 10, 11)
        dbf.write_bytes(header)


def crop_band(source, path, bounds, band, limits, metadata, settings):
    native = from_bounds(*bounds, source.transform)
    width, height = max(1, round(native.width)), max(1, round(native.height))
    affine = rasterio.transform.from_bounds(*bounds, width, height)
    with rasterio.open(path, "w", driver="GTiff", width=width, height=height,
                       count=1, dtype="uint8", crs="EPSG:4326", transform=affine,
                       nodata=0, compress="deflate", tiled=True) as output:
        for block in windows(width, height, settings["block_size_px"]):
            read = Window(native.col_off + block.col_off * native.width / width,
                          native.row_off + block.row_off * native.height / height,
                          block.width * native.width / width, block.height * native.height / height)
            pixels = source.read(band, window=read, out_shape=(int(block.height), int(block.width)))
            output.write(stretch(pixels, limits), 1, window=block)
        output.update_tags(**metadata, polarization=("VV", "VH")[band - 1],
                           stretch_db=json.dumps(limits))
        output.build_overviews([n for n in settings["overview_factors"] if min(width, height) // n >= 1],
                               Resampling.average)


def annotator_readme(prefix):
    return f"""# ArcGIS Pro ship labelling

1. Unzip. Map tab → Add Data: `{prefix}_vv.tif`, `{prefix}_vh.tif`,
   `{prefix}_area.shp`, `{prefix}_ships.shp`. If black or flat: Symbology →
   Stretch type "None" (already stretched).
2. Label EVERY ship inside the area outline. Set scale to 1:25,000 and sweep in rows.
3. Edit → Create → `{prefix}_ships` → Rectangle. Draw a tight rectangle around
   the bright body only (not cross-shaped glare or streaks). In Attributes set
   `class`: `ship`, `platform` (fixed structures, gas platforms), or `unsure`.
4. Check doubtful targets on VH (sea is almost black; ships stay bright).
5. Do NOT label faint ghost copies of a bright ship or port shifted along the
   flight direction, wave/wind patterns, rain cells, piers, breakwaters, coast,
   or tiny buoys.
6. Edit → Save. Return the whole `{prefix}_ships.*` set (zip .shp, .shx, .dbf,
   .prj), or Geoprocessing → Features To JSON with "Output to GeoJSON" and
   "Project to WGS_1984" ticked; send the .geojson.
"""


@contextmanager
def kit_manifest(out, metadata, split, append):
    """Lock an existing kit while checking provenance and extending its manifest."""
    if out.is_symlink() or (out.exists() and (not append or not out.is_dir())):
        raise FileExistsError(f"refusing to overwrite {out}")
    if not out.exists():
        yield {}
        return
    lock = out / ".labelkit.lock"
    with lock.open("x"):
        try:
            path = out / "manifest.json"
            if not path.is_file() or path.is_symlink():
                raise ValueError("existing output needs a regular manifest.json")
            manifest = json.loads(path.read_text())
            validate_provenance(manifest, metadata, "manifest")
            if manifest.get("split") != split:
                raise ValueError("split disagrees with existing manifest")
            areas = manifest.get("areas")
            if (not isinstance(areas, dict) or not areas
                    or any(not re.fullmatch(r"a\d+", name) for name in areas)):
                raise ValueError("invalid existing manifest areas")
            yield manifest
        finally:
            lock.unlink()


def append_kit(stage, out, selected):
    """Publish new files exclusively; roll back additions if publication fails."""
    names = ("labelkit.summary.json", "manifest.json")
    previous = {}
    for name in names:
        path = out / name
        if path.is_symlink():
            raise FileExistsError(f"refusing to overwrite symlink {path}")
        previous[name] = path.read_bytes() if path.exists() else None
    folders, zips, replaced = [], [], []
    try:
        for area_id in selected:
            folder = out / area_id
            folder.mkdir()  # Exclusive: never replace an existing area directory.
            folders.append(folder)
            publish(stage / area_id, folder, [p.name for p in (stage / area_id).iterdir()])
        zip_names = [f"{area['prefix']}.zip" for area in selected.values()]
        publish(stage, out, zip_names)
        zips = [out / name for name in zip_names]
        for name in names:
            (stage / name).replace(out / name)
            replaced.append(name)
    except OSError:
        for name in reversed(replaced):
            if previous[name] is None:
                (out / name).unlink()
            else:
                (stage / name).write_bytes(previous[name])
                (stage / name).replace(out / name)
        for path in zips:
            path.unlink()
        for folder in folders:
            shutil.rmtree(folder)
        raise


def make_kit(scene, data, out, areas=None, size_km=25, split="test", config_path=ROOT / "config.yaml",
             centers=None):
    started = time.perf_counter()
    metadata, settings = scene_metadata(scene), settings_at(config_path)
    if not math.isfinite(size_km) or size_km <= 0:
        raise ValueError("areas and size-km must be positive")
    if centers is not None:
        if not centers or areas is not None:
            raise ValueError("provide centers or areas, exclusively")
    elif type(areas) is not int or areas <= 0:
        raise ValueError("areas and size-km must be positive")
    if split not in SPLITS:
        raise ValueError("invalid split")
    out = Path(out)
    source_path = Path(data) / "runs" / scene / "sigma0.tif"
    land_path = Path(data) / "context" / "land.gpkg"
    points, ais_inputs = ais_positions(data, metadata, settings)
    out.parent.mkdir(parents=True, exist_ok=True)
    with kit_manifest(out, metadata, split, centers is not None) as previous, \
            tempfile.TemporaryDirectory(prefix=".labelkit-", dir=out.parent) as temporary:
        stage = Path(temporary) / "kit"
        stage.mkdir()
        with rasterio.Env(GDAL_CACHEMAX=settings["block_size_px"] ** 2 * 32), rasterio.open(source_path) as source:
            validate_input(source, metadata)
            if source.transform.b or source.transform.d or source.transform.a <= 0 or source.transform.e >= 0:
                raise ValueError("sigma0.tif must use a north-up grid")
            land = read_land(land_path, source.bounds)
            selected = (centered_areas(source, land, points, centers, size_km, settings)
                        if centers is not None else select_areas(source, land, points, areas, size_km, settings))
            used = [int(name[1:]) for name in previous.get("areas", {})]
            if previous:
                for path in out.iterdir():
                    token = re.search(r"(?:^|_)(a\d+)(?=_|\.|$)", path.name, re.IGNORECASE)
                    if token:
                        used.append(int(token.group(1)[1:]))
            offset = max(used, default=0)
            selected = {f"a{i:02d}": area for i, area in enumerate(selected.values(), offset + 1)}
            short = f"{scene[:3]}_{scene.split('_')[4]}"
            for area_id, area in selected.items():
                folder = stage / area_id
                folder.mkdir()
                prefix = f"{short}_{area_id}"
                area.update(prefix=prefix, size_km=size_km)
                for band, name in enumerate(("vv", "vh"), 1):
                    crop_band(source, folder / f"{prefix}_{name}.tif", area["bounds"], band,
                              settings[f"{name}_db_range"], dict(metadata, area_id=area_id), settings)
                write_shapes(folder / f"{prefix}_area.shp", [box(*area["bounds"])])
                write_shapes(folder / f"{prefix}_ships.shp", [])
                (folder / "README_ARCGIS.md").write_text(annotator_readme(prefix))
                with zipfile.ZipFile(stage / f"{prefix}.zip", "w", zipfile.ZIP_DEFLATED) as archive:
                    for path in sorted(folder.iterdir()):
                        archive.write(path, path.name)
        merged = {**previous.get("areas", {}), **selected}
        sizes = {area.get("size_km", previous.get("size_km")) for area in merged.values()}
        manifest = dict(previous, type="labelkit", **metadata, split=split,
                        size_km=next(iter(sizes)) if len(sizes) == 1 else None, areas=merged)
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        summary = dict(manifest, step="labelkit", area_count=len(merged), added_area_ids=list(selected), thresholds=settings,
                       input_files=[str(source_path), str(land_path), *ais_inputs],
                       selection_rule=(("Requested centers clamped inside raster bounds. " if centers is not None
                                        else "Non-overlapping geodesic row grid; AIS presence then sea fraction. ") +
                                       "Metric land area capped by sampled valid radar sea coverage."),
                       runtime_seconds=time.perf_counter() - started)
        (stage / "labelkit.summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        if previous:
            append_kit(stage, out, selected)
        else:
            stage.rename(out)
    return manifest


def rectangle_length(polygon):
    rectangle = transform(project_for(polygon), polygon).minimum_rotated_rectangle
    corners = list(rectangle.exterior.coords)
    return max(math.dist(a, b) for a, b in zip(corners, corners[1:]))


def validate_split(item, split):
    if "split" in item and item["split"] != split:
        raise ValueError("split disagrees with manifest")


def read_return(path, metadata, split):
    if path.suffix.lower() in (".json", ".geojson"):
        collection = json.loads(path.read_text())
        if (not isinstance(collection, dict) or collection.get("type") != "FeatureCollection"
                or not isinstance(collection.get("features"), list)):
            raise ValueError("expected GeoJSON FeatureCollection (ArcGIS: Output to GeoJSON)")
        validate_provenance(collection, metadata, str(path), required=False)
        validate_split(collection, split)
        declared_crs = collection.get("crs")
        if declared_crs is not None and (not isinstance(declared_crs, dict)
                                        or not isinstance(declared_crs.get("properties"), dict)):
            raise ValueError("invalid GeoJSON CRS declaration")
        crs = declared_crs["properties"]["name"] if declared_crs is not None else "EPSG:4326"
        return collection["features"], CRS(crs)
    info, _, geometries, columns = pyogrio.raw.read(str(path))
    if not info["crs"]:
        raise ValueError("shapefile needs a CRS (.prj)")
    features = [dict(type="Feature", geometry=mapping(geometry) if geometry is not None else None,
                     properties={name: column[index] for name, column in zip(info["fields"], columns)})
                for index, geometry in enumerate(shapely.from_wkb(geometries))]
    return features, CRS(info["crs"])


def return_files(directory):
    for path in sorted(directory.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in (".shp", ".geojson", ".json", ".zip"):
            continue
        if path.name in ("manifest.json", "labelkit.summary.json") or path.stem.lower().endswith("_area"):
            continue
        yield path


def collect_labels(scene, data, directory, manifest_path=None):
    started = time.perf_counter()
    metadata = scene_metadata(scene)
    settings = settings_at(ROOT / "config.yaml")
    geod = Geod(ellps="WGS84")
    directory = Path(directory)
    if not directory.is_dir():
        raise ValueError("--in must be a directory containing returned labels")
    if manifest_path is None:
        candidates = [directory / "manifest.json", directory.parent / "manifest.json",
                      ROOT / "dist" / "labelkit" / scene / "manifest.json"]
        manifest_path = next((path for path in candidates if path.is_file()), None)
    if manifest_path is None:
        raise ValueError("manifest.json not found; copy it into --in or pass --manifest")
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text())
    validate_provenance(manifest, metadata, "manifest")
    split = manifest["split"]
    if split not in SPLITS:
        raise ValueError("invalid manifest split")
    areas = {}
    for name, item in manifest["areas"].items():
        west, south, east, north = item["bounds"]
        if (not re.fullmatch(r"a\d+", name) or not (-180 <= west < east <= 180 and -90 <= south < north <= 90)):
            raise ValueError("invalid manifest areas")
        areas[name] = box(west, south, east, north)
    if not areas:
        raise ValueError("manifest needs areas")
    destination = Path(data) / "labels"
    names = (f"{scene}.geojson", f"{scene}.summary.json")
    for name in names:
        if (destination / name).exists() or (destination / name).is_symlink():
            raise FileExistsError(f"refusing to overwrite {destination / name}")
    accepted, rejected, counts, inputs, seen = [], [], {}, [str(manifest_path)], []

    def consume(path, source):
        inputs.append(source)
        token = re.search(r"(?:^|_)(a\d+)(?=_|$)", path.stem, re.IGNORECASE)
        named = token.group(1).lower() if token else None
        if named is not None and named not in areas:
            rejected.append(dict(file=source, reason=f"unknown area {named}"))
            return
        if named and path.stem.startswith("S1") and not path.stem.startswith(manifest["areas"][named]["prefix"]):
            rejected.append(dict(file=source, reason="filename scene disagrees with manifest"))
            return
        try:
            features, crs = read_return(path, metadata, split)
        except (ValueError, OSError, TypeError, KeyError, DataSourceError, DataLayerError,
                shapely.errors.GEOSException) as error:
            rejected.append(dict(file=source, reason=str(error)))
            return
        if named:
            counts.setdefault(named, dict(ship=0, platform=0, unsure=0))
        if not features and not named:
            rejected.append(dict(file=source, reason="empty file needs an area filename"))
        reproject = Transformer.from_crs(crs, 4326, always_xy=True).transform
        for index, feature in enumerate(features):
            try:
                if (not isinstance(feature, dict) or feature.get("type") != "Feature"
                        or not isinstance(feature.get("properties"), dict)):
                    raise ValueError("expected Feature with properties")
                validate_provenance(feature["properties"], metadata, source, required=False)
                validate_split(feature["properties"], split)
                polygon = shape(feature["geometry"])
                if crs != CRS.from_epsg(4326):
                    polygon = transform(reproject, polygon)
                if polygon.geom_type != "Polygon" or polygon.is_empty or not polygon.is_valid or polygon.area <= 0:
                    raise ValueError("expected valid nonempty Polygon")
                west, south, east, north = polygon.bounds
                if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
                    raise ValueError("coordinates must be WGS84 longitude/latitude")
                category = feature["properties"].get("class", "")
                if not isinstance(category, str) or category.strip().lower() not in ("ship", "platform", "unsure"):
                    raise ValueError("class must be ship, platform or unsure")
                category = category.strip().lower()
                matching = [name for name, area in areas.items() if area.covers(polygon)]
                if named:
                    if named not in matching:
                        raise ValueError(f"polygon is outside its area {named}")
                    area_id = named
                elif len(matching) == 1:
                    area_id = matching[0]
                else:
                    raise ValueError("polygon must be inside exactly one manifest area")
                centre = polygon.centroid
                for other, other_centre in seen:
                    distance = geod.inv(centre.x, centre.y, other_centre.x, other_centre.y)[2]
                    if distance <= settings["duplicate_center_distance_m"]:
                        project = project_for(polygon)
                        left, right = transform(project, polygon), transform(project, other)
                        iou = left.intersection(right).area / left.union(right).area
                        if iou > settings["duplicate_min_iou"]:
                            raise ValueError(f"duplicate polygon (centres {distance:.3f} m apart; "
                                             f"IoU {iou:.3f}; return only one copy of each label)")
                seen.append((polygon, centre))
                counts.setdefault(area_id, dict(ship=0, platform=0, unsure=0))[category] += 1
                accepted.append(dict(type="Feature", id=f"{area_id}-{counts[area_id][category]}-{category}",
                                     geometry=mapping(polygon), properties=dict(
                                         metadata, split=split, area_id=area_id, **{"class": category},
                                         length_m=rectangle_length(polygon))))
            except (ValueError, TypeError, KeyError, AttributeError, shapely.errors.GEOSException) as error:
                rejected.append(dict(file=source, feature_index=index, reason=str(error)))

    files = list(return_files(directory))
    for path in files:
        if path.suffix.lower() != ".zip":
            consume(path, str(path))
            continue
        with zipfile.ZipFile(path) as archive, tempfile.TemporaryDirectory(prefix="labelkit-return-") as temporary:
            root = Path(temporary).resolve()
            for member in archive.infolist():
                target = (root / member.filename).resolve()
                if not target.is_relative_to(root) or member.filename.startswith("/"):
                    raise ValueError(f"unsafe zip path: {member.filename}")
            archive.extractall(root)
            for member_path in return_files(root):
                if member_path.suffix.lower() != ".zip":
                    consume(member_path, f"{path}!{member_path.relative_to(root)}")
    if not inputs[1:] or not counts:
        rejected.append(dict(file=str(directory), reason="no returned area labels found"))
    summary = dict(metadata, step="labelkit_collect", split=split, counts_by_area=counts,
                   thresholds={key: settings[key] for key in ("duplicate_center_distance_m", "duplicate_min_iou")},
                   counts_by_class={category: sum(area[category] for area in counts.values())
                                    for category in ("ship", "platform", "unsure")},
                   rejected_features=rejected, input_files=inputs, label_count=len(accepted),
                   output_files=list(names),
                   length_rule="Long side of minimum rotated rectangle in a local WGS84 azimuthal equidistant metre CRS.",
                   runtime_seconds=time.perf_counter() - started)
    if rejected:
        raise ValueError("rejected features; no labels published: " + json.dumps(summary, allow_nan=False))
    collection = dict(type="FeatureCollection", **metadata, split=split, features=accepted,
                      labelled_areas=[dict(type="Feature", id=name, properties=dict(area_id=name),
                                           geometry=mapping(areas[name])) for name in sorted(counts)])
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".labelkit-collect-", dir=destination) as temporary:
        stage = Path(temporary)
        (stage / names[0]).write_text(json.dumps(collection, indent=2, allow_nan=False) + "\n")
        (stage / names[1]).write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n")
        publish(stage, destination, names)
    return summary


def parse_center(value):
    try:
        lon, lat = (float(part) for part in value.split(","))
        if math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 < lat < 90:
            return [lon, lat]
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("center must be a finite WGS84 LON,LAT pair")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("make")
    make.add_argument("--scene", required=True)
    selection = make.add_mutually_exclusive_group(required=True)
    selection.add_argument("--areas", type=int, help="choose this many automatic sea areas")
    selection.add_argument("--center", dest="centers", action="append", type=parse_center,
                           metavar="LON,LAT", help="place one area per point; repeat to add more; append to existing kits")
    make.add_argument("--size-km", type=float, default=25)
    make.add_argument("--split", choices=SPLITS, default="test")
    make.add_argument("--out", required=True, type=Path)
    make.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    collect = sub.add_parser("collect")
    collect.add_argument("--scene", required=True)
    collect.add_argument("--in", dest="directory", required=True, type=Path)
    collect.add_argument("--manifest", type=Path)
    args = parser.parse_args(argv)
    try:
        if not os.environ.get("MARIS_DATA"):
            raise ValueError("set MARIS_DATA to the shared data directory")
        if args.command == "make":
            result = make_kit(args.scene, os.environ["MARIS_DATA"], args.out, args.areas,
                              args.size_km, args.split, args.config, centers=args.centers)
        else:
            result = collect_labels(args.scene, os.environ["MARIS_DATA"], args.directory, args.manifest)
        print(json.dumps(result, allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError, zipfile.BadZipFile, DataSourceError, DataLayerError) as error:
        parser.exit(1, f"labelkit: {error}\n")


if __name__ == "__main__":
    main()
