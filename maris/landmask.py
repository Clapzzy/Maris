"""AOI land polygons and a metric coastal exclusion buffer.

The one-request OSM download is a command-center job, never needed by preprocessing
once context/land.gpkg exists. Source: https://osmdata.openstreetmap.de/data/land-polygons.html
© OpenStreetMap contributors, ODbL.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request
import zipfile

import numpy as np
from pyproj import CRS, Transformer
import pyogrio.raw
from rasterio.features import rasterize
import shapely
from shapely.geometry import box, mapping
from shapely.ops import transform

from maris.preprocess import ROOT, load_config


def polygon_parts(geometry):
    """Repair invalid coastline polygons, keeping polygonal parts only."""
    if geometry is None or geometry.is_empty:
        return []
    geometry = shapely.make_valid(geometry)
    if geometry.geom_type == "Polygon":
        return [geometry]
    if geometry.geom_type in ("MultiPolygon", "GeometryCollection"):
        return [part for child in geometry.geoms for part in polygon_parts(child)]
    return []


def read_land(path, bounds):
    info, _, geometries, _ = pyogrio.raw.read(str(path), bbox=tuple(bounds), columns=[])
    if not info["crs"] or CRS(info["crs"]) != CRS.from_epsg(4326):
        raise ValueError("land polygons must be EPSG:4326")
    region = box(*bounds)
    return [part for geom in shapely.from_wkb(geometries)
            for valid in polygon_parts(geom)
            for part in polygon_parts(valid.intersection(region))]


def buffered_land(path, bounds, buffer_m):
    """Buffer in a local azimuthal equidistant CRS, then return WGS84 polygons.

    Fetch land beyond the scene edge so nearby shores also mask scene pixels.
    Distances are metres, not degrees; the local CRS is recorded in the summary.
    """
    west, south, east, north = bounds
    metric = CRS.from_proj4(f"+proj=aeqd +lat_0={(south + north) / 2} "
                           f"+lon_0={(west + east) / 2} +datum=WGS84 +units=m +no_defs")
    forward = Transformer.from_crs(4326, metric, always_xy=True).transform
    backward = Transformer.from_crs(metric, 4326, always_xy=True).transform
    # Densify geographic edges before projecting a large scene's footprint.
    footprint = shapely.segmentize(box(*bounds), max((east - west), (north - south)) / 100)
    query = transform(backward, transform(forward, footprint).buffer(buffer_m)).bounds
    polygons = read_land(path, query)
    if not polygons:
        return [], metric.to_string()
    land = shapely.union_all([transform(forward, geom) for geom in polygons])
    buffered = land.buffer(buffer_m) if buffer_m else land
    return polygon_parts(transform(backward, buffered)), metric.to_string()


def sea_mask(polygons, shape, affine, valid=None):
    """Pixel centres in buffered land are excluded; nodata is never sea."""
    if polygons:
        land = rasterize([(mapping(geom), 1) for geom in polygons], out_shape=shape,
                         transform=affine, fill=0, dtype="uint8", all_touched=False)
        sea = land == 0
    else:
        sea = np.ones(shape, dtype=bool)
    if valid is not None:
        sea &= valid
    return sea.astype("uint8")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("land download redirects are disabled (one request, named host only)")


def cached_archive(raw_dir, settings):
    """At most one HTTP GET; a cached source is never modified."""
    url = settings["land_download_url"]
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != "osmdata.openstreetmap.de"
            or parsed.path != "/download/land-polygons-split-4326.zip"
            or parsed.query or parsed.fragment):
        raise ValueError("only the OSM split WGS84 land archive is allowed")
    raw_dir = Path(raw_dir)
    archive = raw_dir / "land-polygons-split-4326.zip"
    if archive.exists():
        return archive
    raw_dir.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix="land-", suffix=".part", dir=raw_dir)
    try:
        with os.fdopen(descriptor, "wb") as target:
            request = Request(url, headers={"User-Agent": "Maris/005-preprocess"})
            with build_opener(NoRedirect()).open(
                    request, timeout=settings["download_timeout_seconds"]) as source:
                shutil.copyfileobj(source, target)
        if not zipfile.is_zipfile(temporary):
            raise ValueError("land response is not a ZIP archive")
        # Hard-link publication refuses a concurrent writer instead of replacing raw data.
        os.link(temporary, archive)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return archive


def clip_archive(archive, output, bounds, source_url):
    """Read the cached ZIP directly through GDAL; never extract or alter raw files."""
    output = Path(output)
    if output.exists():
        raise FileExistsError(f"refusing to overwrite {output}")
    with zipfile.ZipFile(archive) as source:
        names = [name for name in source.namelist() if name.lower().endswith(".shp")]
    if len(names) != 1:
        raise ValueError("expected exactly one shapefile in land archive")
    polygons = read_land(f"/vsizip/{Path(archive).resolve()}/{names[0]}", bounds)
    output.parent.mkdir(parents=True, exist_ok=True)
    pyogrio.raw.write(str(output), shapely.to_wkb(np.array(polygons, dtype=object)),
                     [np.array([source_url] * len(polygons), dtype=object)], ["source"],
                     driver="GPKG", layer="land", geometry_type="MultiPolygon",
                     promote_to_multi=True, crs="EPSG:4326",
                     layer_metadata={"source": source_url, "license": "ODbL",
                                     "attribution": "© OpenStreetMap contributors",
                                     "aoi_bbox": json.dumps(list(bounds))})
    return len(polygons)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", required=True)
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    args = parser.parse_args(argv)
    started = time.perf_counter()
    try:
        config = load_config(args.config)
        if not os.environ.get("MARIS_DATA"):
            raise ValueError("set MARIS_DATA to the shared data directory")
        data = Path(os.environ["MARIS_DATA"])
        output = data / "context" / "land.gpkg"
        summary_path = output.with_name("landmask.summary.json")
        if output.exists() or summary_path.exists():
            raise FileExistsError("landmask outputs exist; refusing to overwrite")
        settings = config["preprocess"]
        archive = cached_archive(data / "raw", settings)
        count = clip_archive(archive, output, config["aoi"]["bbox"], settings["land_download_url"])
        summary = {"step": "landmask", "land_polygons": count,
                   "input_files": [str(archive)], "output_files": [str(output)],
                   "source": settings["land_download_url"], "aoi_bbox": config["aoi"]["bbox"],
                   "attribution": "© OpenStreetMap contributors, ODbL",
                   "runtime_seconds": time.perf_counter() - started}
        with summary_path.open("x") as target:
            json.dump(summary, target, indent=2, allow_nan=False)
        print(json.dumps(summary, allow_nan=False))
    except (ValueError, OSError, pyogrio.errors.DataSourceError) as error:
        parser.exit(1, f"landmask: {error}\n")


if __name__ == "__main__":
    main()
