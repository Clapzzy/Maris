"""Fetch a scene's linear VV/VH sigma0 from CDSE; cache every Process response."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

import numpy as np
from PIL import Image, PngImagePlugin
from pyproj import Geod, Transformer
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds
from rasterio.windows import Window, bounds as window_bounds
import yaml
from shapely.geometry import box, shape
from shapely.ops import transform, unary_union

from maris.scene_id import acquisition_in_interval, canonical, data_root, run_dir
from maris.scenes import NoRedirect, iso, utc, validate_box


ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "https://sh.dataspace.copernicus.eu"
TOKEN_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
PRODUCT = re.compile(
    r"S1[ABCD]_IW_GRDH_1SDV_(\d{8}T\d{6})_(\d{8}T\d{6})_"
    r"\d{6}_[0-9A-F]{6}_[0-9A-F]{4}(?:\.SAFE)?"
)


def load_config(path):
    config = yaml.safe_load(Path(path).read_text())
    settings = config["sentinelhub"]
    if settings["base_url"] != BASE_URL or settings["token_url"] != TOKEN_URL:
        raise ValueError("Sentinel Hub endpoints must be the CDSE endpoints")
    for key, limit in (("max_tile_pixels", 2500), ("max_requests", 40)):
        if type(settings[key]) is not int or not 1 <= settings[key] <= limit:
            raise ValueError(f"sentinelhub.{key} must be between 1 and {limit}")
    if settings["resolution_m"] != 10:
        raise ValueError("sentinelhub.resolution_m must be 10")
    if settings["time_padding_seconds"] != 1:
        raise ValueError("sentinelhub.time_padding_seconds must be 1")
    for key in ("timeout_seconds", "quicklook_max_pixels"):
        if type(settings[key]) is not int or settings[key] <= 0:
            raise ValueError(f"invalid sentinelhub.{key}")
    if not math.isfinite(settings["no_data_value"]) or settings["no_data_value"] >= 0:
        raise ValueError("sentinelhub.no_data_value must be a finite negative number")
    low, high = settings["quicklook_db_range"]
    if not all(math.isfinite(v) for v in (low, high)) or low >= high:
        raise ValueError("invalid sentinelhub.quicklook_db_range")
    if settings["dem_instance"] != "COPERNICUS_30":
        raise ValueError("sentinelhub.dem_instance must be COPERNICUS_30")
    for key, maximum in (("max_retries", 6), ("retry_initial_seconds", 30),
                         ("retry_max_seconds", 240)):
        if type(settings[key]) is not int or not 1 <= settings[key] <= maximum:
            raise ValueError(f"invalid sentinelhub.{key}")
    if settings["retry_initial_seconds"] > settings["retry_max_seconds"]:
        raise ValueError("initial retry delay must not exceed maximum")
    coverage = settings["min_scene_coverage_fraction"]
    if not isinstance(coverage, (int, float)) or not math.isfinite(coverage) or not 0 < coverage <= 1:
        raise ValueError("invalid sentinelhub.min_scene_coverage_fraction")
    return config


def resolve_scene(data_dir, product, explicit_time=None):
    """Use exact catalogue times, or the official product's encoded interval."""
    product = canonical(product)
    match = PRODUCT.fullmatch(product)
    if not match:
        raise ValueError("--scene must be an official Sentinel-1 IW GRDH dual-VV/VH product name")
    encoded = [datetime.strptime(v, "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
               for v in match.groups()]
    if encoded[0] >= encoded[1]:
        raise ValueError("product acquisition interval is invalid")
    catalogue = Path(data_dir) / "scenes.json"
    records = json.loads(catalogue.read_text()) if catalogue.exists() else []
    matches = [s for s in records if canonical(s["product_name"]) == product]
    if len(matches) > 1:
        raise ValueError("scene has duplicate catalogue records")
    if matches:
        start, stop = (utc(matches[0][key]) for key in ("start_time", "stop_time"))
        if [v.replace(microsecond=0) for v in (start, stop)] != encoded or start >= stop:
            raise ValueError("catalogue acquisition times disagree with product name")
        source = str(catalogue)
    else:
        start, stop = encoded
        source = "product_name"
    if explicit_time is not None:
        value = utc(explicit_time)
        if not start <= value <= stop:
            raise ValueError("--time must fall within the named scene's acquisition interval")
    return {"product_name": product, "start_time": iso(start), "stop_time": iso(stop),
            "acquisition_time_utc": iso(start + (stop - start) / 2), "source": source,
            "footprint": matches[0].get("footprint") if matches else None}


def check_coverage(scene, bbox, settings):
    """Fraction of the actual scene covered by the bbox, in equal-area metres."""
    validate_box(bbox)
    if not scene.get("footprint"):
        raise ValueError("scene footprint required in scenes.json to check bbox coverage")
    footprint = shape(scene["footprint"])
    if (footprint.geom_type not in {"Polygon", "MultiPolygon"} or
            footprint.is_empty or not footprint.is_valid or footprint.area <= 0):
        raise ValueError("scene footprint must be a valid nonempty polygon")
    project = Transformer.from_crs("EPSG:4326", "EPSG:6933", always_xy=True).transform
    area = transform(project, footprint).area
    intersection = footprint.intersection(box(*bbox))
    coverage = transform(project, intersection).area / area
    if not math.isfinite(coverage):
        raise ValueError("scene footprint coverage is not finite")
    minimum = settings["min_scene_coverage_fraction"]
    print(f"Scene footprint coverage: {coverage:.2%}; minimum: {minimum:.2%}", flush=True)
    if coverage + 1e-12 < minimum:
        raise ValueError(f"bbox covers {coverage:.2%} of scene footprint; minimum {minimum:.2%}")
    return coverage


@dataclass(frozen=True)
class Grid:
    bbox: tuple
    width: int
    height: int
    resolution_degrees: tuple

    @property
    def transform(self):
        return from_bounds(*self.bbox, self.width, self.height)

    @property
    def size(self):
        return [self.width, self.height]


def make_grid(bbox, resolution_m):
    validate_box(bbox)
    west, south, east, north = bbox
    if south <= -90 or north >= 90:
        raise ValueError("10 m geographic grids cannot include the poles")
    # WGS84 spherical approximation at the box centre; ceil keeps pixels <=10 m.
    metres_per_degree = math.pi * Geod(ellps="WGS84").a / 180
    dy = resolution_m / metres_per_degree
    dx = dy / math.cos(math.radians((south + north) / 2))
    return Grid(tuple(bbox), math.ceil((east - west) / dx),
                math.ceil((north - south) / dy), (dx, dy))


def split_grid(grid, limit):
    """North-west first, integer windows on one shared grid: no gaps/overlaps."""
    for row in range(0, grid.height, limit):
        for col in range(0, grid.width, limit):
            window = Window(col, row, min(limit, grid.width - col),
                            min(limit, grid.height - row))
            yield window, window_bounds(window, grid.transform)


def scene_window(scene, settings):
    # Catalog datetimes may be rounded to seconds unlike OData acquisition times.
    padding = timedelta(seconds=settings["time_padding_seconds"])
    return {"from": iso(utc(scene["start_time"]) - padding),
            "to": iso(utc(scene["stop_time"]) + padding)}


def request_payload(scene, bbox, width, height, settings):
    nodata = settings["no_data_value"]
    evalscript = """//VERSION=3
function setup() {
  return {input: [{bands: ["VV", "VH", "dataMask"], units: ["LINEAR_POWER", "LINEAR_POWER", "DN"]}],
          output: {bands: 3, sampleType: "FLOAT32", nodataValue: NODATA}};
}
function evaluatePixel(s) { return s.dataMask ? [s.VV, s.VH, s.dataMask] : [NODATA, NODATA, 0]; }
""".replace("NODATA", json.dumps(nodata))
    return {
        "input": {
            "bounds": {"bbox": list(bbox),
                       "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"}},
            "data": [{"type": "sentinel-1-grd", "dataFilter": {
                "timeRange": scene_window(scene, settings),
                "acquisitionMode": "IW", "polarization": "DV", "resolution": "HIGH",
            }, "processing": {"backCoeff": "SIGMA0_ELLIPSOID", "orthorectify": True,
                              "demInstance": settings["dem_instance"]}}],
        },
        "output": {"width": int(width), "height": int(height),
                   "responses": [{"identifier": "default", "format": {"type": "image/tiff"}}]},
        "evalscript": evalscript,
    }


def request_hash(payload):
    canonical = json.dumps({"url": BASE_URL + "/api/v1/process", "body": payload},
                           sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def validate_tiff(content, payload):
    """Reject error bodies, wrong grids and corrupt responses before caching."""
    expected = payload["output"]
    transform = from_bounds(*payload["input"]["bounds"]["bbox"],
                            expected["width"], expected["height"])
    with MemoryFile(content) as memory, memory.open() as image:
        if (image.count != 3 or list(image.dtypes) != ["float32"] * 3 or
                (image.width, image.height) != (expected["width"], expected["height"]) or
                image.crs != rasterio.crs.CRS.from_epsg(4326) or
                not image.transform.almost_equals(transform, precision=1e-10)):
            raise ValueError("Process TIFF does not match the requested VV/VH/dataMask grid")
        pixels = image.read()  # Decode before caching, including compressed tiles.
        if not np.all(np.isin(pixels[2], [0, 1])):
            raise ValueError("Process TIFF dataMask must contain only 0 or 1")


class RateLimited(ValueError):
    def __init__(self, message, retry_after):
        super().__init__(message)
        self.retry_after = retry_after


def retry_delay(retry_after, fallback):
    """Retry-After supports either delay seconds or an HTTP-date."""
    if retry_after is not None:
        try:
            seconds = float(retry_after)
        except (TypeError, ValueError):
            try:
                seconds = (parsedate_to_datetime(retry_after) - datetime.now(timezone.utc)).total_seconds()
            except (TypeError, ValueError, OverflowError):
                seconds = float("nan")
        if math.isfinite(seconds):
            return max(0, seconds)
    return fallback


def post_process(payload, settings, session):
    return post_api(payload, settings, session, "/api/v1/process", "Process", "image/tiff")


def post_api(payload, settings, session, path, label, accept):
    try:
        headers = session.session_headers
    except Exception:
        raise ValueError("CDSE token refresh failed; check credentials and connectivity") from None
    request = Request(settings["base_url"] + path,
                      data=json.dumps(payload, allow_nan=False).encode(),
                      headers={**headers, "Content-Type": "application/json",
                               "Accept": accept}, method="POST")
    try:
        with build_opener(NoRedirect()).open(request, timeout=settings["timeout_seconds"]) as response:
            return response.read(), dict(response.headers)
    except HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        message = (f"CDSE {label} API HTTP {error.code}; response not cached; "
                   f"server response: {body}")
        if error.code == 429:
            header = next((value for key, value in (error.headers or {}).items()
                           if key.lower() == "retry-after"), None)
            raise RateLimited(message, header) from None
        raise ValueError(message) from None
    except URLError:
        raise ValueError(f"CDSE {label} API connection failed; response not cached") from None


def catalog_items(content, payload):
    """Validate search results by space/time, never by the OData product suffix."""
    result = json.loads(content)
    if result.get("type") != "FeatureCollection" or not isinstance(result.get("features"), list):
        raise ValueError("invalid CDSE Catalog response")
    start, stop = map(utc, payload["datetime"].split("/"))
    region = box(*payload["bbox"])
    features = []
    for feature in result["features"]:
        footprint = shape(feature["geometry"])
        if (not isinstance(feature.get("id"), str) or not feature["id"] or
                footprint.geom_type not in {"Polygon", "MultiPolygon"} or
                footprint.is_empty or not footprint.is_valid):
            raise ValueError("invalid CDSE Catalog item id/footprint")
        if (start <= utc(feature["properties"]["datetime"]) <= stop and
                footprint.intersection(region).area > 0):
            features.append(feature)
    if not features:
        raise ValueError("CDSE Catalog has no matching Sentinel-1 item for this bbox/time window; "
                         "no Process requests sent")
    return features


class ProcessClient:
    """Authenticate lazily through sentinelhub, only for validated cache misses."""

    def __init__(self, settings, cache_dir):
        self.settings, self.cache_dir = settings, Path(cache_dir)
        self.session = None
        self.requests = 0
        self.cache_hits = 0
        self.processing_units = []
        self.cache_files = []
        self.catalog_requests = 0
        self.catalog_cache_hits = 0
        self.catalog_cache_file = None

    def catalog(self, scene, bbox):
        interval = scene_window(scene, self.settings)
        payload = {"collections": ["sentinel-1-grd"], "bbox": list(bbox),
                   "datetime": interval["from"] + "/" + interval["to"],
                   "filter": "sar:instrument_mode='IW' AND s1:polarization='DV' AND s1:resolution='HIGH'",
                   "filter-lang": "cql2-text", "limit": 100}
        path = "/api/v1/catalog/1.0.0/search"
        digest = hashlib.sha256(json.dumps({"url": self.settings["base_url"] + path,
                                           "body": payload}, sort_keys=True).encode()).hexdigest()
        directory = self.cache_dir / "catalog" / digest
        target = directory / "response.json"
        if directory.exists():
            content = target.read_bytes()
            features = catalog_items(content, payload)
            self.catalog_cache_hits += 1
        else:
            if self.session is None:
                self.session = self.authenticate()
            self.catalog_requests += 1
            content, _ = post_api(payload, self.settings, self.session, path, "Catalog", "application/json")
            features = catalog_items(content, payload)
            directory.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".catalog-", dir=directory.parent) as temporary:
                staged = Path(temporary) / digest
                staged.mkdir()
                (staged / "response.json").write_bytes(content)
                (staged / "request.json").write_text(json.dumps(payload, indent=2) + "\n")
                try:
                    staged.rename(directory)
                except FileExistsError:
                    if target.read_bytes() != content:
                        raise ValueError("conflicting immutable cached Catalog response") from None
        self.catalog_cache_file = str(target)
        return features

    def authenticate(self):
        from sentinelhub import SHConfig, SentinelHubSession

        if not all(os.environ.get(key) for key in ("SH_CLIENT_ID", "SH_CLIENT_SECRET")):
            raise ValueError("SH_CLIENT_ID and SH_CLIENT_SECRET are required for uncached requests")
        # Never read .env or a user profile; secrets go straight into the SDK.
        config = SHConfig(use_defaults=True,
                          sh_client_id=os.environ["SH_CLIENT_ID"],
                          sh_client_secret=os.environ["SH_CLIENT_SECRET"],
                          sh_base_url=self.settings["base_url"],
                          sh_token_url=self.settings["token_url"],
                          download_timeout_seconds=self.settings["timeout_seconds"],
                          max_download_attempts=1)
        try:
            return SentinelHubSession(config=config)
        except Exception:
            raise ValueError("CDSE authentication failed; check SH_CLIENT_ID and SH_CLIENT_SECRET") from None

    def get(self, payload):
        digest = request_hash(payload)
        directory = self.cache_dir / digest
        tiff_path = directory / "response.tif"
        if directory.exists():
            content = tiff_path.read_bytes()
            validate_tiff(content, payload)
            self.cache_hits += 1
        else:
            if self.session is None:
                self.session = self.authenticate()
            for attempt in range(self.settings["max_retries"] + 1):
                self.requests += 1
                try:
                    content, headers = post_process(payload, self.settings, self.session)
                    break
                except RateLimited as error:
                    if attempt == self.settings["max_retries"]:
                        raise ValueError(f"{error}; exhausted {attempt} retries") from None
                    fallback = min(self.settings["retry_initial_seconds"] * 2 ** attempt,
                                   self.settings["retry_max_seconds"])
                    delay = retry_delay(error.retry_after, fallback)
                    print(f"HTTP 429: retry {attempt + 1}/{self.settings['max_retries']} "
                          f"in {delay:g} s", flush=True)
                    time.sleep(delay)
            validate_tiff(content, payload)
            units = next((value for key, value in headers.items()
                          if key.lower() == "x-processingunits-spent"), None)
            if units is not None:
                try:
                    units = float(units)
                    if not math.isfinite(units) or units < 0:
                        units = None
                except (ValueError, TypeError):
                    units = None
            self.processing_units.append(units)
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            # Publish one complete directory. Raw responses are never overwritten.
            with tempfile.TemporaryDirectory(prefix=".response-", dir=self.cache_dir) as temporary:
                staged = Path(temporary) / digest
                staged.mkdir()
                (staged / "response.tif").write_bytes(content)
                (staged / "request.json").write_text(json.dumps(payload, indent=2) + "\n")
                (staged / "response.json").write_text(json.dumps({
                    "processing_units": units, "sha256": hashlib.sha256(content).hexdigest(),
                    "received_at": iso(datetime.now(timezone.utc)),
                }, indent=2) + "\n")
                try:
                    staged.rename(directory)
                except FileExistsError:
                    if tiff_path.read_bytes() != content:
                        raise ValueError("conflicting immutable cached response") from None
        self.cache_files.append(str(tiff_path))
        return content


def plan_requests(scene, grid, settings, force=False):
    count = math.ceil(grid.width / settings["max_tile_pixels"]) * math.ceil(
        grid.height / settings["max_tile_pixels"])
    print(f"Estimated Process requests: {count}; budget: {settings['max_requests']}", flush=True)
    if count > settings["max_requests"] and not force:
        raise ValueError(f"estimated {count} requests exceeds budget {settings['max_requests']}; "
                         "use a smaller --bbox or --force")
    return [(window, request_payload(scene, bbox, window.width, window.height, settings))
            for window, bbox in split_grid(grid, settings["max_tile_pixels"])]


OUTPUTS = ("sigma0.tif", "fetch.summary.json", "fetch.png")


def output_identity(scene, grid, settings):
    return {"product_name": scene["product_name"], "scene_id": scene["product_name"],
            "acquisition_time_utc": scene["acquisition_time_utc"],
            "start_time": scene["start_time"], "stop_time": scene["stop_time"],
            "bbox": list(grid.bbox), "size": grid.size, "thresholds": dict(settings)}


def check_existing(directory, identity):
    """A complete identical rerun is read-only; partial/different runs are refused."""
    present = [name for name in OUTPUTS if (directory / name).exists() or
               (directory / name).is_symlink()]
    if not present:
        return None
    if len(present) != len(OUTPUTS) or any((directory / name).is_symlink() for name in OUTPUTS):
        raise FileExistsError("refusing to overwrite partial or linked fetch outputs; "
                              "preserve them or choose another MARIS_DATA")
    summary = json.loads((directory / "fetch.summary.json").read_text())
    for key in ("product_name", "scene_id"):
        if key in summary:
            summary[key] = canonical(summary[key])
    for key in ("start_time", "stop_time", "acquisition_time_utc"):
        if key in summary:
            summary[key] = iso(utc(summary[key]))
    if any(summary.get(key) != value for key, value in identity.items()):
        raise FileExistsError("refusing to overwrite fetch outputs with different scene/grid/settings")
    with rasterio.open(directory / "sigma0.tif") as image:
        if (canonical(image.tags().get("product_name")) != identity["product_name"] or
                not acquisition_in_interval(image.tags().get("acquisition_time_utc"), identity["scene_id"]) or
                image.count != 2 or image.dtypes != ("float32", "float32") or
                image.crs != rasterio.crs.CRS.from_epsg(4326) or
                [image.width, image.height] != identity["size"] or
                not image.transform.almost_equals(from_bounds(*identity["bbox"], *identity["size"]),
                                                  precision=1e-10) or
                image.nodata is None or not math.isnan(image.nodata)):
            raise ValueError("existing sigma0.tif disagrees with its fetch summary")
        positive = np.zeros(2, dtype=bool)
        for _, window in image.block_windows(1):
            pixels = image.read(window=window)
            positive |= np.any(np.isfinite(pixels) & (pixels > 0), axis=(1, 2))
            if positive.all():
                break
        if not positive.all():
            raise ValueError("existing sigma0.tif has no positive radar samples in one or both bands; "
                             "preserve this run and choose another MARIS_DATA")
    with Image.open(directory / "fetch.png") as preview:
        preview.verify()
    return summary


def write_quicklook(tiff, target, scene, settings):
    with rasterio.open(tiff) as image:
        scale = min(1, settings["quicklook_max_pixels"] / max(image.width, image.height))
        height, width = max(1, round(image.height * scale)), max(1, round(image.width * scale))
        vv = image.read(1, out_shape=(height, width), masked=True).filled(np.nan)
    low, high = settings["quicklook_db_range"]
    valid = np.isfinite(vv) & (vv > 0)
    grey = np.zeros(vv.shape, dtype="uint8")
    grey[valid] = np.rint(255 * np.clip((10 * np.log10(vv[valid]) - low) / (high - low), 0, 1)).astype("uint8")
    # Alpha distinguishes missing radar data from valid dark pixels.
    preview = Image.fromarray(np.stack((grey, valid.astype("uint8") * 255), axis=-1))
    info = PngImagePlugin.PngInfo()
    for key in ("product_name", "acquisition_time_utc", "start_time", "stop_time"):
        info.add_text(key, scene[key])
    info.add_text("description", f"VV sigma0; fixed {low}..{high} dB; transparent where missing or zero")
    preview.save(target, pnginfo=info)


def fetch_scene(data_dir, product, bbox, settings, config_path, *, explicit_time=None,
                hotspot=None, force=False):
    started = time.monotonic()
    data_dir = Path(data_dir)
    scene = resolve_scene(data_dir, product, explicit_time)
    product = scene["product_name"]
    coverage = check_coverage(scene, bbox, settings)
    grid = make_grid(bbox, settings["resolution_m"])
    identity = output_identity(scene, grid, settings)
    directory = run_dir(product, data_dir)
    existing = check_existing(directory, identity)
    if existing is not None:
        print("Identical fetch outputs already exist; no network requests or writes", flush=True)
        return existing
    # The budget is checked before authentication, output creation or any API call.
    plan = plan_requests(scene, grid, settings, force)
    client = ProcessClient(settings, data_dir / "raw" / "sh")
    items = client.catalog(scene, bbox)
    catalog_footprint = unary_union([shape(item["geometry"]) for item in items])
    directory.mkdir(parents=True, exist_ok=True)
    published = []
    with tempfile.TemporaryDirectory(prefix=".fetch-", dir=directory) as temporary:
        stage = Path(temporary)
        valid_counts = [0, 0]
        positive_counts = np.zeros(2, dtype="int64")
        with rasterio.open(stage / "sigma0.tif", "w", driver="GTiff", width=grid.width,
                           height=grid.height, count=2, dtype="float32", crs="EPSG:4326",
                           transform=grid.transform, nodata=np.nan, tiled=True,
                           compress="deflate", predictor=3, BIGTIFF="IF_SAFER") as mosaic:
            mosaic.descriptions = ("VV", "VH")
            mosaic.update_tags(product_name=product, scene_id=product,
                               acquisition_time_utc=scene["acquisition_time_utc"],
                               start_time=scene["start_time"], stop_time=scene["stop_time"],
                               backscatter="sigma0_ellipsoid", units="linear",
                               resolution_m=settings["resolution_m"], scene_source=scene["source"])
            for band, name in enumerate(("VV", "VH"), 1):
                mosaic.update_tags(band, polarization=name, units="linear sigma0")
            for index, (window, payload) in enumerate(plan, 1):
                content = client.get(payload)
                with MemoryFile(content) as memory, memory.open() as image:
                    pixels = image.read([1, 2], masked=True).filled(np.nan)
                    pixels[:, image.read(3) == 0] = np.nan
                # Also handle services omitting the nodata tag despite the evalscript.
                pixels[pixels == settings["no_data_value"]] = np.nan
                if np.any(np.isinf(pixels)) or np.any(pixels[np.isfinite(pixels)] < 0):
                    raise ValueError("Process TIFF contains invalid linear sigma0 values")
                tile_positive = np.sum(np.isfinite(pixels) & (pixels > 0), axis=(1, 2))
                if (np.any(tile_positive == 0) and
                        catalog_footprint.covers(box(*payload["input"]["bounds"]["bbox"]))):
                    raise ValueError(f"Catalog-covered tile has no positive radar samples in one or both "
                                     f"bands (tile {index}/{len(plan)}); no fetch outputs published; "
                                     f"cached response: {client.cache_files[-1]}")
                positive_counts += tile_positive
                mosaic.write(pixels, window=window)
                for band in range(2):
                    valid_counts[band] += int(np.isfinite(pixels[band]).sum())
                print(f"Tile {index}/{len(plan)}; Process requests={client.requests}; "
                      f"cache hits={client.cache_hits}", flush=True)
        if np.any(positive_counts == 0):
            raise ValueError("Process mosaic has no positive radar samples in one or both bands; "
                             "no fetch outputs published; raw responses preserved")
        write_quicklook(stage / "sigma0.tif", stage / "fetch.png", scene, settings)
        known_units = [value for value in client.processing_units if value is not None]
        summary = {
            **identity, "scene_source": scene["source"], "hotspot": hotspot,
            "scene_coverage_fraction": coverage,
            "sentinelhub_catalog_item_ids": [item["id"] for item in items],
            "catalog_requests_made": client.catalog_requests,
            "catalog_cache_hits": client.catalog_cache_hits,
            "coverage_method": "bbox intersection / footprint in equal-area EPSG:6933",
            "bands": ["VV", "VH"], "dtype": "float32", "crs": "EPSG:4326",
            "backscatter": "sigma0_ellipsoid", "units": "linear", "nodata": "NaN",
            "resolution_degrees_requested": list(grid.resolution_degrees),
            "resolution_degrees_actual": [grid.transform.a, -grid.transform.e],
            "resolution_method": "10 m / WGS84 equatorial metres-per-degree; longitude / cos(box-centre latitude); ceil dimensions",
            "requests_estimated": len(plan), "requests_made": client.requests,
            "request_count_definition": "Process API POSTs only; excludes OAuth token requests",
            "cache_hits": client.cache_hits, "request_hashes": [request_hash(p) for _, p in plan],
            "processing_units_reported": sum(known_units) if known_units else None,
            "processing_units_requests_reported": len(known_units),
            "processing_units_complete": len(known_units) == client.requests,
            "processing_units_this_run": (sum(known_units) if len(known_units) == client.requests else None),
            "valid_pixel_counts": dict(zip(("VV", "VH"), valid_counts)),
            "positive_pixel_counts": dict(zip(("VV", "VH"), map(int, positive_counts))),
            "total_pixels": grid.width * grid.height,
            "inputs": {"config": str(config_path), "scene": scene["source"],
                       "cached_catalog": client.catalog_cache_file,
                       "cached_responses": client.cache_files},
            "outputs": list(OUTPUTS), "force": force,
            "generated_at": iso(datetime.now(timezone.utc)),
            "runtime_seconds": round(time.monotonic() - started, 3),
        }
        (stage / "fetch.summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n")
        try:
            for name in OUTPUTS:
                target = directory / name
                os.link(stage / name, target)
                published.append(target)
        except OSError:
            for target in published:
                target.unlink()
            raise
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", required=True, help="official Sentinel-1 product name")
    region = parser.add_mutually_exclusive_group(required=True)
    region.add_argument("--hotspot", help="hotspot key from config.yaml")
    region.add_argument("--bbox", nargs=4, type=float, metavar=("W", "S", "E", "N"))
    parser.add_argument("--time", help="timezone-aware ISO time inside the scene (with --bbox)")
    parser.add_argument("--force", action="store_true", help="allow more than the configured Process request budget")
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    args = parser.parse_args(argv)
    if args.bbox is not None and args.time is None:
        parser.error("--bbox requires --time ISO inside the named scene")
    if args.time is not None and args.bbox is None:
        parser.error("--time requires --bbox")
    try:
        config = load_config(args.config)
        if args.hotspot is not None and args.hotspot not in config["hotspots"]:
            raise ValueError(f"unknown hotspot: {args.hotspot}")
        bbox = config["hotspots"][args.hotspot] if args.hotspot is not None else args.bbox
        data_dir = data_root()
        summary = fetch_scene(data_dir, args.scene, bbox, config["sentinelhub"], args.config,
                              explicit_time=args.time, hotspot=args.hotspot, force=args.force)
    except (OSError, ValueError, KeyError, TypeError, rasterio.errors.RasterioError) as error:
        parser.error(str(error))
    print(f"Fetched {summary['product_name']}; size={summary['size']}; "
          f"output={run_dir(args.scene, data_dir) / 'sigma0.tif'}")


if __name__ == "__main__":
    main()
