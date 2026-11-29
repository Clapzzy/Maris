"""Normalise static WGS84 context; see data_sources/README.md for input fields."""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile
import time
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import yaml

from maris.scene_id import data_root

ROOT = Path(__file__).resolve().parents[1]
LAYERS = ("cables", "pipelines", "eez", "ports", "zones", "ignore")
FORMATS = {".geojson", ".json", ".kml", ".kmz", ".gpx", ".csv"}
GEOMETRIES = {
    "cables": {"LineString", "MultiLineString"},
    "pipelines": {"LineString", "MultiLineString"},
    "eez": {"Polygon", "MultiPolygon"},
    "ports": {"Point", "MultiPoint"},
    "zones": {"Polygon", "MultiPolygon"},
    "ignore": {"Point", "MultiPoint"},
}


def collection(features):
    return {"type": "FeatureCollection", "features": features}


def fields(properties):
    return {str(key).lower(): value for key, value in properties.items()}


def required(properties, key):
    value = properties.get(key)
    if value is None or not str(value).strip():
        raise ValueError(f"missing {key}")
    return str(value).strip()


def flag(value):
    if value in (None, "", False, "false", "False", "0", 0):
        return False
    if value in (True, "true", "True", "1", 1):
        return True
    raise ValueError(f"invalid boolean {value!r}")


def position(value):
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        raise ValueError("expected longitude, latitude")
    lon, lat = map(float, value[:2])
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError("coordinates must be finite WGS84 longitude, latitude")
    return [lon, lat]


def geometry(value):
    """Validate coordinate nesting and ring closure, and discard elevation."""
    if not isinstance(value, dict):
        raise ValueError("missing geometry")
    kind, coords = value.get("type"), value.get("coordinates")

    def line(points, ring=False):
        result = [position(point) for point in points]
        if len(result) < (4 if ring else 2):
            raise ValueError("too few coordinates")
        if ring and result[0] != result[-1]:
            raise ValueError("polygon ring must be closed")
        return result

    def polygon(rings):
        if not rings:
            raise ValueError("empty polygon")
        return [line(ring, True) for ring in rings]

    if not coords:
        raise ValueError("empty geometry")
    if kind == "Point":
        result = position(coords)
    elif kind == "MultiPoint":
        result = [position(point) for point in coords]
    elif kind == "LineString":
        result = line(coords)
    elif kind == "MultiLineString":
        result = [line(points) for points in coords]
    elif kind == "Polygon":
        result = polygon(coords)
    elif kind == "MultiPolygon":
        result = [polygon(rings) for rings in coords]
    else:
        raise ValueError(f"unsupported geometry {kind}")
    return {"type": kind, "coordinates": result}


def normalise(feature, layer, filename):
    properties = fields(feature.get("properties") or {})
    shape = geometry(feature.get("geometry"))
    if shape["type"] not in GEOMETRIES[layer]:
        raise ValueError(f"{layer} does not accept {shape['type']}")
    placeholder = flag(properties.get("placeholder")) or properties.get("source") == "placeholder"
    result = {
        "name": required(properties, "name"),
        "source": "placeholder" if placeholder else filename,
        "input_file": filename,
        "placeholder": placeholder,
        "approximate": flag(properties.get("approximate")) or placeholder,
    }
    if layer in ("cables", "pipelines"):
        result["owner"] = properties.get("owner") or None
        if not placeholder and properties.get("source_id"):
            result["source"] = required(properties, "source")
        for key in ("owners", "rfs_year", "is_planned", "operator", "substance", "osm_ids",
                    "source_url", "metadata_url", "source_id", "fetched_at", "raw_sha256",
                    "licence", "licence_url", "attribution", "clip_bbox", "simplify_m",
                    "source_tags", "fallback_reason", "aliases", "route_kind"):
            if key in properties:
                result[key] = properties[key]
    elif layer in ("ports", "eez"):
        country = required(properties, "country").upper()
        if len(country) != 3 or not country.isascii() or not country.isalpha():
            raise ValueError("country must be an ISO3 code")
        result["country"] = country
        if layer == "eez":
            # Retain redistribution terms and the source's overlapping claims.
            for key in ("source_url", "licence", "licence_url", "attribution", "mrgid",
                        "boundary_type", "sovereign_claims", "clip_bbox",
                        "simplify_tolerance_degrees", "retrieved_at_utc", "raw_sha256"):
                if key in properties:
                    result[key] = properties[key]
    elif layer in ("zones", "ignore"):
        kind = required(properties, "kind")
        allowed = ({"thin_ais", "war_affected"} if layer == "zones" else
                   {"platform", "buoy", "wind", "lighthouse", "light_vessel"})
        if kind not in allowed:
            raise ValueError(f"invalid {layer} kind {kind!r}")
        result["kind"] = kind
        if layer == "ignore":
            radius = float(required(properties, "radius_m"))
            if not math.isfinite(radius) or radius <= 0:
                raise ValueError("radius_m must be positive and finite")
            result["radius_m"] = radius
            # Unlike the other input layers, ignore records retain upstream identity.
            if not placeholder and properties.get("source_id"):
                result["source"] = required(properties, "source")
                result["source_id"] = required(properties, "source_id")
            for key in ("operator", "source_url", "licence", "licence_url", "attribution",
                        "fetched_at", "source_records", "aliases", "offshore_evidence",
                        "size_m", "position_method", "source_tags"):
                if key in properties:
                    result[key] = properties[key]
    return {"type": "Feature", "geometry": shape, "properties": result}


def local_name(element):
    return element.tag.rsplit("}", 1)[-1]


def xml_properties(element):
    properties = {}
    for child in element:
        if local_name(child) in {"name", "country", "owner", "kind", "radius_m", "source",
                                 "placeholder", "approximate"}:
            properties[local_name(child)] = child.text
    for child in element.iter():
        if local_name(child) == "Data":
            value = next((node.text for node in child if local_name(node) == "value"), None)
            properties[child.attrib["name"]] = value
        elif local_name(child) == "SimpleData":
            properties[child.attrib["name"]] = child.text
        elif local_name(child) == "extensions":
            for node in child.iter():
                if node is not child and len(node) == 0:
                    properties[local_name(node)] = node.text
    return properties


def kml_geometry(element):
    kind = local_name(element)
    if kind == "MultiGeometry":
        for child in element:
            yield from kml_geometry(child)
        return
    if kind not in {"Point", "LineString", "Polygon"}:
        return

    def coordinates(node):
        text = next((child.text for child in node.iter() if local_name(child) == "coordinates"), None)
        if not text:
            raise ValueError("missing KML coordinates")
        return [list(map(float, item.split(",")[:2])) for item in text.split()]

    if kind == "Polygon":
        outer = [coordinates(node) for node in element if local_name(node) == "outerBoundaryIs"]
        inner = [coordinates(node) for node in element if local_name(node) == "innerBoundaryIs"]
        coords = outer + inner
    else:
        coords = coordinates(element)
        if kind == "Point":
            if len(coords) != 1:
                raise ValueError("KML point needs one coordinate")
            coords = coords[0]
    yield {"type": kind, "coordinates": coords}


def xml_features(data, suffix, layer):
    root = ET.fromstring(data)
    if local_name(root) != ("kml" if suffix == ".kml" else "gpx"):
        raise ValueError(f"expected {suffix} root element")
    if suffix == ".kml":
        for placemark in root.iter():
            if local_name(placemark) == "Placemark":
                for child in placemark:
                    for shape in kml_geometry(child):
                        yield {"properties": xml_properties(placemark), "geometry": shape}
        return
    for node in root.iter():
        kind = local_name(node)
        if kind == "wpt":
            yield {"properties": xml_properties(node), "geometry": {
                "type": "Point", "coordinates": [node.attrib["lon"], node.attrib["lat"]]}}
        elif kind in {"rte", "trk"}:
            groups = [node] if kind == "rte" else [c for c in node if local_name(c) == "trkseg"]
            for group in groups:
                coords = [[point.attrib["lon"], point.attrib["lat"]] for point in group
                          if local_name(point) in {"rtept", "trkpt"}]
                shape = {"type": "LineString", "coordinates": coords}
                if layer in {"zones", "eez"}:
                    shape = {"type": "Polygon", "coordinates": [coords]}
                yield {"properties": xml_properties(node), "geometry": shape}


def csv_features(path, layer):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = [fields(row) for row in csv.DictReader(stream)]
    if layer in {"ports", "ignore"}:
        for row in rows:
            yield {"properties": row, "geometry": {"type": "Point", "coordinates": [
                required(row, "lon"), required(row, "lat")]}}
        return
    groups = {}
    for row in rows:
        groups.setdefault(required(row, "name"), []).append(row)
    for rows in groups.values():
        metadata = [{key: value for key, value in row.items() if key not in {"lon", "lat"}}
                    for row in rows]
        if any(value != metadata[0] for value in metadata):
            raise ValueError("CSV vertices of one name must have identical metadata")
        coords = [[required(row, "lon"), required(row, "lat")] for row in rows]
        shape = {"type": "LineString", "coordinates": coords}
        if layer in {"zones", "eez"}:
            shape = {"type": "Polygon", "coordinates": [coords]}
        yield {"properties": rows[0], "geometry": shape}


def load_layer(path, layer):
    """Read one file; errors name the input and never silently drop a feature."""
    path = Path(path)
    if layer not in LAYERS:
        raise ValueError(f"unknown layer {layer}")
    try:
        suffix = path.suffix.lower()
        if suffix in {".geojson", ".json"}:
            document = json.loads(path.read_text(encoding="utf-8-sig"))
            if document.get("crs", {}).get("properties", {}).get("name") not in (
                    None, "urn:ogc:def:crs:OGC:1.3:CRS84", "EPSG:4326",
                    "urn:ogc:def:crs:EPSG::4326"):
                raise ValueError("GeoJSON must use WGS84")
            if document.get("type") == "FeatureCollection":
                features = document["features"]
            elif document.get("type") == "Feature":
                features = [document]
            else:
                raise ValueError("expected GeoJSON FeatureCollection or Feature")
        elif suffix == ".csv":
            features = csv_features(path, layer)
        elif suffix in {".kml", ".gpx"}:
            features = xml_features(path.read_bytes(), suffix, layer)
        elif suffix == ".kmz":
            with zipfile.ZipFile(path) as archive:
                members = sorted(name for name in archive.namelist() if name.lower().endswith(".kml"))
                if not members:
                    raise ValueError("KMZ contains no KML")
                features = [feature for member in members
                            for feature in xml_features(archive.read(member), ".kml", layer)]
        else:
            raise ValueError(f"unsupported format {suffix}")
        return [normalise(feature, layer, path.name) for feature in features]
    except (ValueError, TypeError, KeyError, AttributeError, StopIteration, ET.ParseError,
            zipfile.BadZipFile) as error:
        raise ValueError(f"{path}: {error}") from error


def load_config(path):
    path = Path(path).resolve()
    config = yaml.safe_load(path.read_text())
    west, south, east, north = config["aoi"]["bbox"]
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("invalid AOI bbox")
    settings = config["context"]
    for key in ("map_width_inches", "map_height_inches", "map_dpi"):
        if not math.isfinite(settings[key]) or settings[key] <= 0:
            raise ValueError(f"invalid context.{key}")
    settings["placeholder_dir"] = str((path.parent / settings["placeholder_dir"]).resolve())
    return config


def route_geometry(value, config):
    """Clip in WGS84 and simplify in a local metric projection, then re-clip."""
    from pyproj import CRS, Transformer
    from shapely.geometry import box, mapping, shape
    from shapely.ops import transform

    tolerance = config["context"]["routes_simplify_m"]
    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError("routes_simplify_m must be positive and finite")
    geom = shape(geometry(value))
    if geom.geom_type not in GEOMETRIES["cables"] or not geom.is_valid:
        raise ValueError("route must be a valid line geometry")
    west, south, east, north = config["aoi"]["bbox"]
    extent = box(west, south, east, north)
    geom = geom.intersection(extent)
    if geom.is_empty or geom.length == 0:
        return None
    crs = CRS.from_proj4(f"+proj=aeqd +lat_0={(south+north)/2} "
                        f"+lon_0={(west+east)/2} +datum=WGS84 +units=m")
    forward = Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform
    inverse = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform
    geom = transform(inverse, transform(forward, geom).simplify(tolerance)).intersection(extent)

    def lines(item):
        if item.geom_type == "LineString" and item.length > 0:
            return [item]
        return [line for part in getattr(item, "geoms", []) for line in lines(part)]

    parts = lines(geom)
    if not parts:
        return None
    from shapely.geometry import MultiLineString
    return mapping(parts[0] if len(parts) == 1 else MultiLineString(parts))


def routes_settings(config):
    settings = config["context"]
    endpoints = settings["routes_overpass_url"]
    if isinstance(endpoints, str):
        endpoints = [endpoints]
    if not isinstance(endpoints, list) or not endpoints or any(
            not isinstance(url, str) or not url.strip() for url in endpoints):
        raise ValueError("routes_overpass_url must be a nonempty endpoint list or URL")
    for key in ("routes_simplify_m", "routes_dedup_m", "routes_max_features", "routes_max_bytes",
                "routes_timeout_seconds", "routes_max_response_bytes"):
        value = settings[key]
        if isinstance(value, bool) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"context.{key} must be positive and finite")
        if key not in {"routes_simplify_m", "routes_dedup_m"} and type(value) is not int:
            raise ValueError(f"context.{key} must be an integer")
    if set(settings["routes_wfs_layers"]) != {"cables", "pipelines"} or any(
            not isinstance(names, list) or not names for names in settings["routes_wfs_layers"].values()):
        raise ValueError("routes_wfs_layers must define nonempty cables and pipelines layer lists")
    return settings


def routes_requests(config):
    """Two WFS layer groups and one Overpass query with ordered endpoints."""
    settings = routes_settings(config)
    west, south, east, north = config["aoi"]["bbox"]
    requests = {}
    for layer, names in settings["routes_wfs_layers"].items():
        requests[layer] = (settings["routes_wfs_url"] + "?" + urlencode({
            "service": "WFS", "version": "1.0.0", "request": "GetFeature",
            "typeName": ",".join(names), "outputFormat": "application/json", "srsName": "EPSG:4326",
            "bbox": f"{west},{south},{east},{north},EPSG:4326",
            "maxFeatures": settings["routes_max_features"],
        }), None)
    selectors = ('["seamark:type"=cable_submarine]', '[power=cable][location=underwater]',
                 '[power=cable][submarine=yes]', '[communication=cable][location=underwater]',
                 '[communication=cable][submarine=yes]', '["seamark:type"=pipeline_submarine]',
                 '[man_made=pipeline][location=underwater]')
    extent = f"({south},{west},{north},{east})"
    query = (f'[out:json][timeout:{settings["routes_timeout_seconds"]}];('
             + "".join(f"wr{selector}{extent};" for selector in selectors) + ");out tags geom;")
    requests["osm"] = (settings["routes_overpass_url"], urlencode({"data": query}).encode())
    return requests


def routes_bytes(documents, config):
    result = {layer: (json.dumps(doc, separators=(",", ":"), ensure_ascii=False,
                                allow_nan=False) + "\n").encode()
              for layer, doc in documents.items()}
    if sum(map(len, result.values())) > routes_settings(config)["routes_max_bytes"]:
        raise ValueError("prepared routes exceed combined byte limit")
    return result


def refresh_routes(data_root, config):
    """Archive every reply, validate both layers, and refuse to replace curated inputs."""
    settings = routes_settings(config)
    requests = routes_requests(config)
    cache_root = Path(data_root) / "raw" / "context" / "routes"
    cache_root.mkdir(parents=True, exist_ok=True)
    cache = Path(tempfile.mkdtemp(prefix="fetch-", dir=cache_root))
    raw, urls = {}, {}
    for source, (endpoints, body) in requests.items():
        if isinstance(endpoints, str):
            endpoints = [endpoints]
        for index, url in enumerate(endpoints):
            request_text = url + "\n" + (body.decode() if body else "") + "\n"
            (cache / f"{source}.{index}.request.txt").write_text(request_text)
            request = Request(url, data=body, headers={"User-Agent": "Maris/043-real-routes"})
            try:
                with urlopen(request, timeout=settings["routes_timeout_seconds"]) as response:
                    content = response.read(settings["routes_max_response_bytes"] + 1)
            except OSError as error:
                (cache / f"{source}.{index}.error.txt").write_text(f"{type(error).__name__}: {error}\n")
                if index == len(endpoints) - 1:
                    raise
                continue
            break
        urls[source] = url
        requests[source] = (url, body)  # Provenance names the endpoint that actually answered.
        (cache / f"{source}.request.txt").write_text(request_text)
        (cache / f"{source}.json").write_bytes(content)
        if len(content) > settings["routes_max_response_bytes"]:
            raise ValueError(f"route response exceeds byte limit; partial response archived at {cache}")
        raw[source] = content
    fetched_at = datetime.now(timezone.utc).isoformat()
    fallback_dir = Path(settings["placeholder_dir"])
    fallbacks = {layer: json.loads((fallback_dir / f"{layer}-placeholders.geojson").read_bytes())["features"]
                 for layer in ("cables", "pipelines")}
    documents = prepare_routes({layer: raw[layer] for layer in ("cables", "pipelines")},
                               raw["osm"], config, fetched_at, urls, fallbacks)
    for layer, document in documents.items():
        document.update(fetched_at=fetched_at, source_requests={
            key: {"url": url, "body": body.decode() if body else None}
            for key, (url, body) in requests.items()},
            raw_sha256={key: hashlib.sha256(value).hexdigest() for key, value in raw.items()},
            coverage=routes_report(document["features"], layer, config))
    contents = routes_bytes(documents, config)
    outputs = {}
    for layer, content in contents.items():
        (cache / f"{layer}.prepared.geojson").write_bytes(content)
        outputs[layer] = Path(data_root) / "context" / "incoming" / layer / "sources.geojson"
    # Check both outputs before publishing either one.
    for layer, output in outputs.items():
        if output.exists() and output.read_bytes() != contents[layer]:
            raise ValueError(f"refusing to overwrite {output}; fresh routes cached at {cache}")
        incoming = output.parent
        if incoming.exists() and any(p.is_file() and p != output and not p.name.startswith(".")
                                     for p in incoming.iterdir()):
            raise ValueError(f"existing researcher inputs in {incoming}; fresh routes cached at {cache}")
    for layer, output in outputs.items():
        output.parent.mkdir(parents=True, exist_ok=True)
        if not output.exists():
            with output.open("xb") as stream:
                stream.write(contents[layer])
    print(json.dumps({layer: documents[layer]["coverage"] for layer in documents}, ensure_ascii=False))
    return outputs


def route_key(name, config):
    """Canonical identity for coverage only; original source names remain untouched."""
    def folded(value):
        return "".join(c for c in unicodedata.normalize("NFKD", value.casefold())
                       if c.isalnum() and not unicodedata.combining(c))

    key = folded(name)
    for canonical, aliases in config["context"]["routes_aliases"].items():
        if key in {folded(item) for item in [canonical, *aliases]}:
            return folded(canonical)
    return key


def route_osm_layer(tags):
    underwater = tags.get("location") == "underwater" or tags.get("submarine") == "yes"
    if tags.get("seamark:type") == "cable_submarine" or (underwater and (
            tags.get("power") == "cable" or tags.get("communication") == "cable")):
        return "cables"
    if (tags.get("seamark:type") == "pipeline_submarine" or (
            tags.get("man_made") == "pipeline" and tags.get("location") == "underwater")):
        if tags.get("substance") in {"gas", "oil"}:
            return "pipelines"
    return None


def prepare_routes(emodnet_raw, osm_raw, config, fetched_at, urls, fallbacks=None):
    """Admit source linework only; prefer EMODnet and retain OSM coverage gaps."""
    from pyproj import CRS, Transformer
    from shapely.geometry import mapping, shape
    from shapely.ops import transform, unary_union

    settings = routes_settings(config)
    result = {layer: [] for layer in ("cables", "pipelines")}
    excluded = {layer: [] for layer in result}
    skipped = {layer: [] for layer in result}

    def add(layer, value, tags, source_id, provider):
        status = str(tags.get("status", "")).casefold()
        if tags.get("construction") not in (None, "no") or tags.get("proposed") not in (None, "no"):
            status = "planned"
        if any(word in status for word in ("planned", "proposed", "construction", "abandoned",
                                           "disused", "not in use", "application")):
            excluded[layer].append(source_id)
            return
        geom = route_geometry(value, config)
        if geom is None:
            return
        osm = provider == "osm"
        name = tags.get("name:en") or tags.get("name") or f"{provider}:{source_id}"
        owner = tags.get("owner") or tags.get("owners")
        year = tags.get("rfs_year")  # Installation/start dates do not establish ready-for-service year.
        year_match = re.search(r"(?<![0-9])([12][0-9]{3})(?![0-9])", str(year or ""))
        raw = osm_raw if osm else emodnet_raw[layer]
        result[layer].append({"type": "Feature", "geometry": geom, "properties": {
            "name": name, "owner": owner, "owners": owner, "operator": tags.get("operator"),
            "rfs_year": int(year_match[1]) if year_match else None,
            "substance": tags.get("substance") or tags.get("medium"),
            "source": "OpenStreetMap" if osm else "EMODnet Human Activities",
            "source_id": source_id, "source_url": urls["osm" if osm else layer],
            "osm_ids": [source_id] if osm else [], "fetched_at": fetched_at,
            "raw_sha256": hashlib.sha256(raw).hexdigest(),
            "licence": "ODbL 1.0" if osm else "CC BY 4.0",
            "licence_url": "https://opendatacommons.org/licenses/odbl/1-0/" if osm else
                           "https://creativecommons.org/licenses/by/4.0/",
            "attribution": "© OpenStreetMap contributors" if osm else "EMODnet Human Activities",
            "placeholder": False, "approximate": True, "source_tags": tags,
            "route_kind": "source alignment; positional accuracy unspecified",
            "clip_bbox": config["aoi"]["bbox"], "simplify_m": settings["routes_simplify_m"],
        }})

    for layer, raw in emodnet_raw.items():
        doc = json.loads(raw)
        if doc.get("type") != "FeatureCollection":
            raise ValueError("expected EMODnet route FeatureCollection")
        features = doc["features"]
        if len(features) >= settings["routes_max_features"] or any(
                key in doc and int(doc[key]) != len(features)
                for key in ("numberMatched", "totalFeatures")):
            raise ValueError("incomplete EMODnet routes response")
        for feature in features:
            tags = fields(feature["properties"])
            if layer == "pipelines" and tags.get("medium", tags.get("substance")) not in {"gas", "oil"}:
                continue
            add(layer, feature["geometry"], tags, required(feature, "id"), "emodnet")
    osm = json.loads(osm_raw)
    if osm.get("remark") or not isinstance(osm.get("elements"), list):
        raise ValueError("incomplete Overpass routes response")
    if len(osm["elements"]) >= settings["routes_max_features"]:
        raise ValueError("Overpass routes feature limit reached")
    # Relation geometry retains disconnected member lines. Never join endpoints.
    relations = [item for item in osm["elements"] if item.get("type") == "relation"
                 and route_osm_layer(item.get("tags", {}))]
    members = {m["ref"] for item in relations for m in item.get("members", [])
               if m.get("type") == "way" and m.get("geometry")}
    for item in osm["elements"]:
        tags = item.get("tags", {})
        layer = route_osm_layer(tags)
        if not layer or item.get("type") not in {"way", "relation"}:
            continue
        if item["type"] == "way" and item["id"] in members:
            continue
        if item["type"] == "relation" and not item.get("members"):
            skipped[layer].append(f"relation/{item['id']}")
            continue
        if item["type"] == "relation" and any(
                member.get("type") == "way" and not member.get("geometry")
                for member in item.get("members", [])):
            raise ValueError("missing OSM relation member geometry")
        lines = [item["geometry"]] if item["type"] == "way" else [
            member["geometry"] for member in item.get("members", []) if member.get("type") == "way"
            and member.get("geometry")]
        if not lines:
            raise ValueError("missing OSM route geometry")
        coords = [[[point["lon"], point["lat"]] for point in line] for line in lines]
        add(layer, {"type": "MultiLineString", "coordinates": coords}, tags,
            f"{item['type']}/{item['id']}", "osm")

    west, south, east, north = config["aoi"]["bbox"]
    crs = CRS.from_proj4(f"+proj=aeqd +lat_0={(south+north)/2} "
                        f"+lon_0={(west+east)/2} +datum=WGS84 +units=m")
    forward = Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform
    inverse = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform
    for layer, features in result.items():
        preferred = {}
        for feature in features:
            p = feature["properties"]
            if p["source"] == "EMODnet Human Activities":
                preferred.setdefault(route_key(p["name"], config), []).append(shape(feature["geometry"]))
        kept = []
        for feature in features:
            p = feature["properties"]
            other = preferred.get(route_key(p["name"], config), [])
            if p["source"] == "OpenStreetMap" and other:
                mask = transform(forward, unary_union(other)).buffer(settings["routes_dedup_m"])
                geom = transform(forward, shape(feature["geometry"])).difference(mask)
                if geom.is_empty:
                    continue
                feature["geometry"] = route_geometry(mapping(transform(inverse, geom)), config)
                if feature["geometry"] is None:
                    continue
            kept.append(feature)
        present = {route_key(f["properties"]["name"], config) for f in kept}
        for feature in (fallbacks or {}).get(layer, []):
            if route_key(feature["properties"]["name"], config) not in present:
                geom = route_geometry(feature["geometry"], config)
                if geom:
                    props = dict(feature["properties"], source="placeholder", placeholder=True,
                                 approximate=True, fallback_reason="No named route in complete EMODnet/OSM AOI responses")
                    kept.append(dict(feature, geometry=geom, properties=props))
        result[layer] = collection(sorted(kept, key=lambda f: (
            f["properties"]["name"], f["properties"].get("source_id", ""))))
        result[layer]["excluded_source_ids"] = sorted(set(excluded[layer]))
        result[layer]["skipped_source_ids"] = sorted(set(skipped[layer]))
    return result


def routes_report(features, layer, config):
    real = [f["properties"] for f in features if not f["properties"].get("placeholder")]
    names = sorted({p["name"] for p in real})
    keys = {route_key(name, config) for name in names}
    return {"names": names, "counts_by_source": {source: sum(p["source"] == source for p in real)
                for source in sorted({p["source"] for p in real})},
            "missing_expected_names": [name for name in config["context"]["routes_expected_names"][layer]
                                       if route_key(name, config) not in keys],
            "placeholder_names": sorted({f["properties"]["name"] for f in features
                                         if f["properties"].get("placeholder")})}


def prepare_telegeography(raw, config, fetched_at):
    """Clip source segments and record reviewed geographic exclusions by source ID."""
    settings = routes_settings(config)
    document = json.loads(raw)
    if document.get("type") != "FeatureCollection":
        raise ValueError("expected TeleGeography FeatureCollection")
    features = document["features"]
    if len(features) >= settings["routes_max_features"]:
        raise ValueError("TeleGeography feature limit reached")
    digest = hashlib.sha256(raw).hexdigest()
    url = settings["cables_telegeography_url"]
    exclusions = settings.get("cables_telegeography_exclusions", {})
    if not isinstance(exclusions, dict) or any(
            not isinstance(key, str) or not isinstance(reason, str) or not reason.strip()
            for key, reason in exclusions.items()):
        raise ValueError("cables_telegeography_exclusions must map source IDs to nonempty reasons")
    result, excluded = [], []
    for feature in features:
        geom = route_geometry(feature["geometry"], config)
        if geom is None:
            continue
        props = fields(feature.get("properties") or {})
        source_id, name = required(props, "id"), required(props, "name")
        if source_id in exclusions:
            excluded.append({"source_id": source_id, "name": name,
                             "reason": exclusions[source_id], "clipped_geometry": geom})
            continue
        result.append({"type": "Feature", "geometry": geom, "properties": {
            "name": name, "source_id": source_id,
            "source": "TeleGeography Submarine Cable Map", "source_url": url,
            "fetched_at": fetched_at, "raw_sha256": digest,
            "licence": "CC BY-NC-SA 3.0",
            "licence_url": "https://creativecommons.org/licenses/by-nc-sa/3.0/",
            "attribution": "© TeleGeography Submarine Cable Map",
            "placeholder": False, "approximate": True, "route_kind": "schematic",
            "clip_bbox": config["aoi"]["bbox"], "simplify_m": settings["routes_simplify_m"],
        }})
    prepared = collection(sorted(result, key=lambda f: f["properties"]["name"]))
    prepared.update(fetched_at=fetched_at,
                    source_requests={"telegeography": {"url": url, "body": None}},
                    raw_sha256={"telegeography": digest},
                    excluded_routes=sorted(excluded, key=lambda item: item["name"]),
                    coverage=routes_report(prepared["features"], "cables", config))
    return prepared


def refresh_cables(data_root, config):
    """Cache one public response and archive the previous bundle before replacement."""
    settings = routes_settings(config)
    url = settings["cables_telegeography_url"]
    cache = Path(data_root) / "raw" / "context" / "telegeography" / hashlib.sha256(url.encode()).hexdigest()
    raw_path, metadata_path = cache / "response.geojson", cache / "fetch.json"
    if not raw_path.exists():
        cache.mkdir(parents=True, exist_ok=True)
        (cache / "request.txt").write_text(url + "\n")
        request = Request(url, headers={"User-Agent": "Maris/055-real-cables"})
        with urlopen(request, timeout=settings["routes_timeout_seconds"]) as response:
            raw = response.read(settings["routes_max_response_bytes"] + 1)
        if len(raw) > settings["routes_max_response_bytes"]:
            (cache / "response.partial").write_bytes(raw)
            raise ValueError("TeleGeography response exceeds byte limit")
        metadata = {"url": url, "fetched_at": datetime.now(timezone.utc).isoformat(),
                    "sha256": hashlib.sha256(raw).hexdigest()}
        raw_path.write_bytes(raw)
        metadata_path.write_text(json.dumps(metadata, indent=2) + "\n")
    raw = raw_path.read_bytes()
    metadata = json.loads(metadata_path.read_text())
    if metadata["url"] != url or metadata["sha256"] != hashlib.sha256(raw).hexdigest():
        raise ValueError("TeleGeography raw cache provenance mismatch")
    document = prepare_telegeography(raw, config, metadata["fetched_at"])
    if document["coverage"]["missing_expected_names"] or not document["features"]:
        raise ValueError(f"incomplete TeleGeography AOI coverage: {document['coverage']}")
    content = routes_bytes({"cables": document}, config)["cables"]
    (cache / "cables.prepared.geojson").write_bytes(content)
    incoming = Path(data_root) / "context" / "incoming" / "cables"
    if incoming.is_dir() and any(p.is_file() and not p.name.startswith(".") for p in incoming.iterdir()):
        raise ValueError(f"existing researcher inputs in {incoming}; fresh cables cached at {cache}")
    output = Path(settings["placeholder_dir"]) / "cables.geojson"
    if output.exists() and output.read_bytes() == content:
        return output
    if output.exists():
        previous = output.read_bytes()
        archive = output.with_name(f"cables-before-telegeography-{hashlib.sha256(previous).hexdigest()}.geojson")
        if archive.exists() and archive.read_bytes() != previous:
            raise ValueError(f"archive content mismatch: {archive}")
        if not archive.exists():
            with archive.open("xb") as stream:
                stream.write(previous)
    with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".cables-", delete=False) as stream:
        staging = Path(stream.name)
        stream.write(content)
    try:
        os.replace(staging, output)
    finally:
        staging.unlink(missing_ok=True)
    return output


def eez_request_url(config):
    settings = config["context"]
    countries = settings["eez_countries"]
    if not countries or any(len(code) != 3 or not code.isascii() or not code.isalpha()
                            or code != code.upper() for code in countries):
        raise ValueError("eez_countries must contain uppercase ISO3 codes")
    bbox = ",".join(map(str, config["aoi"]["bbox"]))
    codes = ",".join(f"'{code}'" for code in countries)
    return settings["eez_wfs_url"] + "?" + urlencode({
        "service": "WFS", "version": "1.0.0", "request": "GetFeature",
        "typeName": settings["eez_wfs_layer"], "outputFormat": "application/json",
        "srsName": "EPSG:4326", "maxFeatures": settings["eez_max_features"],
        "CQL_FILTER": f"BBOX(the_geom,{bbox},'EPSG:4326') AND iso_ter1 IN ({codes})",
    })


def prepare_eez(raw, config, source_url):
    """Clip a complete Marine Regions response without inventing country borders."""
    from shapely.geometry import box, mapping, shape

    document = json.loads(raw)
    if document.get("type") != "FeatureCollection":
        raise ValueError("expected an EEZ FeatureCollection")
    features = document["features"]
    for key in ("numberMatched", "totalFeatures"):
        if key in document and int(document[key]) != len(features):
            raise ValueError("incomplete EEZ response; refusing truncated boundaries")
    settings = config["context"]
    if len(features) >= settings["eez_max_features"]:
        raise ValueError("EEZ response reached feature limit")
    tolerance = settings["eez_simplify_tolerance_degrees"]
    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError("EEZ simplification tolerance must be positive and finite")
    extent = box(*config["aoi"]["bbox"])
    countries = set(settings["eez_countries"])
    result = []
    for feature in features:
        props = fields(feature["properties"])
        country = required(props, "iso_ter1")
        if country not in countries:
            continue
        geom = shape(geometry(feature["geometry"]))
        if not geom.is_valid or geom.geom_type not in GEOMETRIES["eez"]:
            raise ValueError("invalid source EEZ polygon")
        # Clip first: the Russian and Turkish features extend far beyond the AOI.
        geom = geom.intersection(extent)
        if geom.is_empty or geom.area == 0:
            continue
        geom = geom.simplify(tolerance, preserve_topology=True)
        if not geom.is_valid or geom.geom_type not in GEOMETRIES["eez"]:
            raise ValueError("invalid clipped EEZ polygon")
        result.append({"type": "Feature", "geometry": mapping(geom), "properties": {
            "country": country, "name": required(props, "geoname"),
            "source": "Marine Regions EEZ (Flanders Marine Institute)",
            "source_url": source_url,
            "licence": "CC BY 4.0", "licence_url": "https://creativecommons.org/licenses/by/4.0/",
            "attribution": "Flanders Marine Institute (VLIZ), Marine Regions, World EEZs",
            "placeholder": False, "approximate": True,
            "mrgid": props.get("mrgid"), "boundary_type": props.get("pol_type"),
            "sovereign_claims": sorted({props[key] for key in ("iso_sov1", "iso_sov2", "iso_sov3")
                                        if props.get(key)}),
            "clip_bbox": config["aoi"]["bbox"], "simplify_tolerance_degrees": tolerance,
            "retrieved_at_utc": document.get("timeStamp"),
            "raw_sha256": hashlib.sha256(raw).hexdigest(),
        }})
    if {f["properties"]["country"] for f in result} != countries:
        raise ValueError("EEZ response does not cover every configured country in the AOI")
    return collection(sorted(result, key=lambda f: (f["properties"]["country"],
                                                   f["properties"]["name"])))


def eez_bytes(document, config):
    data = (json.dumps(document, separators=(",", ":"), allow_nan=False) + "\n").encode()
    if len(data) > config["context"]["eez_max_bytes"]:
        raise ValueError("simplified EEZ exceeds configured byte limit")
    return data


def download_eez(data_root, config):
    """One request, no retries or pagination; replay the immutable raw cache offline."""
    url = eez_request_url(config)
    cache = Path(data_root) / "raw" / "context" / hashlib.sha256(url.encode()).hexdigest()
    raw_path = cache / "response.geojson"
    if not raw_path.exists():
        cache.mkdir(parents=True, exist_ok=True)
        with urlopen(url, timeout=config["context"]["eez_timeout_seconds"]) as response:
            raw = response.read()
        raw_path.write_bytes(raw)
        (cache / "request.txt").write_text(url + "\n")
    raw = raw_path.read_bytes()
    document = prepare_eez(raw, config, url)
    content = eez_bytes(document, config)
    output = Path(data_root) / "context" / "incoming" / "eez" / "marine_regions.geojson"
    output.parent.mkdir(parents=True, exist_ok=True)
    # A refresh must never replace an existing researcher or curated file.
    if output.exists():
        if output.read_bytes() != content:
            raise ValueError(f"refusing to overwrite {output}")
    else:
        with output.open("xb") as stream:
            stream.write(content)
    return output


def ignore_osm_kind(tags, settings):
    """Only admit ordinary buoys with explicit horizontal size, and offshore lights."""
    seamark = tags.get("seamark:type", "")
    if tags.get("man_made") == "offshore_platform" or seamark == "platform":
        return "platform"
    if seamark == "light_vessel":
        return "light_vessel"
    if tags.get("man_made") == "lighthouse":
        if tags.get("location") == "offshore" or tags.get("offshore") == "yes":
            return "lighthouse"
        return None
    if seamark.startswith("buoy_"):
        # Height is not evidence that a buoy is >10 m across. Reject ambiguous units.
        sizes = []
        for key in ("length", "width", "diameter", "seamark:buoy:length",
                    "seamark:buoy:width", "seamark:buoy:diameter"):
            match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(?:m)?\s*", str(tags.get(key, "")))
            if match:
                sizes.append(float(match[1]))
        if sizes and max(sizes) > settings["ignore_min_buoy_size_m"]:
            return "buoy"
    return None


def ignore_mobile(properties):
    """Reject explicit mobile drilling-unit names, including the source's СПБУ prefix."""
    names = " ".join(str(value) for key, value in properties.items()
                     if "name" in key or key in {"category", "function"})
    return bool(re.search(r"\bMODU\b|\bjack[- ]up\b|СПБУ", names, flags=re.IGNORECASE))


def ignore_settings(config):
    settings = config["context"]
    for key in ("ignore_dedup_m", "ignore_radius_m", "ignore_min_buoy_size_m",
                "ignore_max_features", "ignore_max_bytes", "ignore_timeout_seconds"):
        if not math.isfinite(settings[key]) or settings[key] <= 0:
            raise ValueError(f"context.{key} must be positive and finite")
    for key in ("ignore_max_features", "ignore_max_bytes", "ignore_timeout_seconds"):
        if type(settings[key]) is not int:
            raise ValueError(f"context.{key} must be an integer")
    return settings


def ignore_requests(config):
    """One bounded AOI request per source, with explicit WGS84 axis order."""
    settings = ignore_settings(config)
    west, south, east, north = config["aoi"]["bbox"]
    emodnet_url = settings["ignore_wfs_url"] + "?" + urlencode({
        "service": "WFS", "version": "1.0.0", "request": "GetFeature",
        "typeName": settings["ignore_wfs_layer"], "outputFormat": "application/json",
        "srsName": "EPSG:4326", "bbox": f"{west},{south},{east},{north},EPSG:4326",
        "maxFeatures": settings["ignore_max_features"],
    })
    extent = f"({south},{west},{north},{east})"
    selectors = ('[man_made=offshore_platform]', '["seamark:type"=platform]',
                 '["seamark:type"=light_vessel]', '[man_made=lighthouse]',
                 '["seamark:type"~"^buoy_"]')
    query = (f'[out:json][timeout:{settings["ignore_timeout_seconds"]}];('
             + "".join(f"nwr{selector}{extent};" for selector in selectors)
             + ");out center tags;")
    return {"emodnet": (emodnet_url, None),
            "osm": (settings["ignore_overpass_url"], urlencode({"data": query}).encode())}


def prepare_ignore(emodnet_raw, osm_raw, config, fetched_at, source_urls):
    """Clip and merge source points; coordinates always come from one real record."""
    from pyproj import Geod

    settings = ignore_settings(config)
    west, south, east, north = config["aoi"]["bbox"]
    emodnet, osm = json.loads(emodnet_raw), json.loads(osm_raw)
    if emodnet.get("type") != "FeatureCollection" or "elements" not in osm:
        raise ValueError("expected EMODnet FeatureCollection and Overpass elements")
    if osm.get("remark"):
        raise ValueError(f"incomplete Overpass response: {osm['remark']}")
    features = emodnet["features"]
    if len(features) >= settings["ignore_max_features"] or any(
            key in emodnet and int(emodnet[key]) != len(features)
            for key in ("numberMatched", "totalFeatures", "numberReturned")):
        raise ValueError("incomplete EMODnet installations response")
    candidates, mobile_positions = [], []
    excluded_mobile = []
    geod = Geod(ellps="WGS84")

    def add(coords, props):
        lon, lat = position(coords)
        if west <= lon <= east and south <= lat <= north:
            candidates.append({"type": "Feature", "geometry": {
                "type": "Point", "coordinates": [lon, lat]}, "properties": dict(
                    props, radius_m=settings["ignore_radius_m"], fetched_at=fetched_at,
                    placeholder=False, approximate=props["position_method"] == "bbox_center")})

    for feature in features:
        props = fields(feature["properties"])
        geom = geometry(feature["geometry"])
        if geom["type"] != "Point":
            raise ValueError("EMODnet installation must be a Point")
        source_id = str(feature.get("id") or required(props, "platformid"))
        if ignore_mobile(props):
            mobile_positions.append(geom["coordinates"])
            excluded_mobile.append({"source": "EMODnet Human Activities", "source_id": source_id})
            continue
        add(geom["coordinates"], {
            "name": props.get("name") or f"EMODnet {source_id}", "kind": "platform",
            "operator": props.get("operator"), "source": "EMODnet Human Activities",
            "source_id": source_id, "source_url": source_urls["emodnet"],
            "licence": "CC BY 4.0", "licence_url": "https://creativecommons.org/licenses/by/4.0/",
            "attribution": "EMODnet Human Activities; data originator Cogea Srl",
            "position_method": "source_point", "source_tags": props,
        })
    for element in osm["elements"]:
        tags = element.get("tags", {})
        kind = ignore_osm_kind(tags, settings)
        if kind is None:
            continue
        point = element if element["type"] == "node" else element.get("center", {})
        if "lon" not in point or "lat" not in point:
            raise ValueError("OSM structure is missing its point/center")
        source_id = f"{element['type']}/{element['id']}"
        coords = position([point["lon"], point["lat"]])
        if kind == "platform" and (ignore_mobile(tags) or any(
                geod.inv(*coords, *p)[2] <= settings["ignore_dedup_m"] for p in mobile_positions)):
            excluded_mobile.append({"source": "OpenStreetMap", "source_id": source_id})
            continue
        add([point["lon"], point["lat"]], {
            "name": tags.get("name") or tags.get("name:en") or f"OSM {source_id}",
            "operator": tags.get("operator"), "kind": kind, "source": "OpenStreetMap",
            "source_id": source_id, "source_url": source_urls["osm"],
            "licence": "ODbL 1.0", "licence_url": "https://opendatacommons.org/licenses/odbl/1-0/",
            "attribution": "© OpenStreetMap contributors",
            "position_method": "source_point" if element["type"] == "node" else "bbox_center",
            "source_tags": tags,
        })
    # Prefer real names over ID fallbacks, then OSM points; retain every source record.
    candidates.sort(key=lambda f: (f["properties"]["name"].startswith(("OSM ", "EMODnet ")),
                                   f["properties"]["source"] != "OpenStreetMap",
                                   f["properties"]["position_method"] != "source_point",
                                   f["properties"]["source_id"]))
    groups = []
    for feature in candidates:
        coords = feature["geometry"]["coordinates"]
        # Each member is within the threshold of the retained source coordinate.
        target = next((group for group in groups if geod.inv(
            *coords, *group[0]["geometry"]["coordinates"])[2] <= settings["ignore_dedup_m"]), None)
        if target is None:
            groups.append([feature])
        else:
            target.append(feature)
    result = []
    for group in groups:
        feature = group[0]
        records = [dict(item["properties"], coordinates=item["geometry"]["coordinates"])
                   for item in group]
        props = feature["properties"]
        props["source_records"] = records
        aliases = {item["name"] for item in records}
        for item in records:
            aliases.update(value for key, value in item["source_tags"].items()
                           if value and (key in {"alt_name", "seamark:name"} or key.startswith("name:")))
        props["aliases"] = sorted(aliases)
        props["operator"] = next((item["operator"] for item in records if item["operator"]), None)
        result.append(feature)
    document = collection(sorted(result, key=lambda f: (f["properties"]["kind"],
                                                       f["properties"]["name"])))
    document.update(fetched_at=fetched_at, bbox=config["aoi"]["bbox"],
                    dedup_m=settings["ignore_dedup_m"], licence="ODbL 1.0; EMODnet CC BY 4.0",
                    source_urls=source_urls)
    document["excluded_mobile"] = excluded_mobile
    return document


def ignore_bytes(document, config):
    content = (json.dumps(document, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()
    if len(content) > config["context"]["ignore_max_bytes"]:
        raise ValueError("ignore dataset exceeds configured byte limit")
    return content


def ignore_report(features, config):
    def folded(value):
        return "".join(c for c in unicodedata.normalize("NFKD", value.casefold())
                       if not unicodedata.combining(c))

    counts = {}
    names = set()
    for feature in features:
        props = feature["properties"]
        counts[props["kind"]] = counts.get(props["kind"], 0) + 1
        names.add(props["name"])
        names.update(props.get("aliases", []))
    return {"counts_by_kind": dict(sorted(counts.items())), "names": sorted(names),
            "missing_expected_names": [name for name in config["context"]["ignore_expected_names"]
                                       if not any(folded(name) in folded(item) for item in names)]}


def refresh_ignore(data_root, config):
    """Fetch two fresh responses, archive each, then stage without replacing inputs."""
    requests = ignore_requests(config)
    cache_root = Path(data_root) / "raw" / "context" / "ignore"
    cache_root.mkdir(parents=True, exist_ok=True)
    cache = Path(tempfile.mkdtemp(prefix="fetch-", dir=cache_root))
    raw, urls, hashes = {}, {}, {}
    for source, (url, body) in requests.items():
        urls[source] = url
        (cache / f"{source}.request.txt").write_text(
            url + "\n" + (body.decode() if body else "") + "\n")
        request = Request(url, data=body, headers={"User-Agent": "Maris/029-ignore-list"})
        with urlopen(request, timeout=config["context"]["ignore_timeout_seconds"]) as response:
            raw[source] = response.read()
        (cache / f"{source}.json").write_bytes(raw[source])
        hashes[source] = hashlib.sha256(raw[source]).hexdigest()
    fetched_at = datetime.now(timezone.utc).isoformat()
    document = prepare_ignore(raw["emodnet"], raw["osm"], config, fetched_at, urls)
    document["raw_sha256"] = hashes
    document["overpass_query"] = requests["osm"][1].decode()
    content = ignore_bytes(document, config)
    (cache / "prepared.geojson").write_bytes(content)
    output = Path(data_root) / "context" / "incoming" / "ignore" / "sources.geojson"
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        if output.read_bytes() != content:
            raise ValueError(f"refusing to overwrite {output}; fresh dataset cached at {cache}")
    else:
        with output.open("xb") as stream:
            stream.write(content)
    print(json.dumps(ignore_report(document["features"], config), ensure_ascii=False))
    return output


def draw_map(layers, config, path):
    # Keep the backend and its cache local; no display or tile service is needed.
    os.environ.setdefault("MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "maris-matplotlib"))
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D

    settings = config["context"]
    figure = Figure(figsize=(settings["map_width_inches"], settings["map_height_inches"]),
                    dpi=settings["map_dpi"])
    FigureCanvasAgg(figure)
    ax = figure.subplots()
    colors = dict(zip(LAYERS, ("#147c8b", "#a65b00", "#737373", "#1743b1", "#a00054", "#72451c")))

    def plot(shape, color, placeholder):
        kind, coords = shape["type"], shape["coordinates"]
        if kind == "Point":
            ax.plot(*coords, marker="x" if placeholder else "o", color=color, markersize=5)
            return coords
        if kind in {"MultiPoint", "MultiLineString", "MultiPolygon"}:
            single = {"MultiPoint": "Point", "MultiLineString": "LineString", "MultiPolygon": "Polygon"}[kind]
            anchors = [plot({"type": single, "coordinates": part}, color, placeholder) for part in coords]
            return anchors[0]
        rings = coords if kind == "Polygon" else [coords]
        for ring in rings:
            ax.plot(*zip(*ring), color=color, linewidth=1.3,
                    linestyle="--" if placeholder else "-")
        return rings[0][len(rings[0]) // 2]

    for layer, features in layers.items():
        for feature in features:
            props = feature["properties"]
            lon, lat = plot(feature["geometry"], colors[layer], props["placeholder"])
            label = props["name"]
            if props["placeholder"]:
                label += " [placeholder]"
            elif props["approximate"]:
                label += " [approximate]"
            ax.annotate(label, (lon, lat), xytext=(4, 4), textcoords="offset points",
                        fontsize=6, clip_on=True)
    west, south, east, north = config["aoi"]["bbox"]
    ax.set(xlim=(west, east), ylim=(south, north), xlabel="Longitude (WGS84)", ylabel="Latitude (WGS84)")
    ax.set_aspect(1 / math.cos(math.radians((south + north) / 2)))
    has_placeholder = any(f["properties"]["placeholder"] for items in layers.values() for f in items)
    ax.set_title("Black Sea context — " + ("placeholder routes and positions" if has_placeholder else "source layers"))
    handles = [Line2D([], [], color=colors[layer], label=f"{layer}: {len(layers[layer])}") for layer in LAYERS]
    ax.legend(handles=handles, loc="upper right", fontsize=7)
    ax.grid(alpha=0.2)
    empty = ", ".join(layer for layer in LAYERS if not layers[layer])
    figure.text(0.02, 0.02, f"Static context; no acquisition time. Empty layers: {empty or 'none'}. "
                "Dashed / x = placeholder; outlines show supplied borders only.", fontsize=7)
    figure.subplots_adjust(left=0.08, right=0.98, top=0.9, bottom=0.13)
    figure.savefig(path, metadata={"Description": "placeholder context" if has_placeholder else "static context"})
    figure.clear()


def build(data_root, config):
    started = time.monotonic()
    output = Path(data_root) / "context"
    placeholders = Path(config["context"]["placeholder_dir"])
    layers, inputs, summaries = {}, [], {}
    for layer in LAYERS:
        incoming = output / "incoming" / layer
        files = sorted(path for path in incoming.iterdir() if path.is_file() and not path.name.startswith(".")) if incoming.is_dir() else []
        unsupported = [path.name for path in files if path.suffix.lower() not in FORMATS]
        if unsupported:
            raise ValueError(f"{incoming}: unsupported input files {unsupported}")
        mode = "incoming" if files else "placeholder"
        if not files:
            files = [placeholders / f"{layer}.geojson"]
        features = [feature for path in files for feature in load_layer(path, layer)]
        if layer in ("cables", "pipelines"):
            clipped = []
            for feature in features:
                geom = route_geometry(feature["geometry"], config)
                if geom:
                    clipped.append(dict(feature, geometry=geom))
            features = clipped
        if layer == "ignore":
            # A smaller configured AOI also applies to the offline bundled dataset.
            west, south, east, north = config["aoi"]["bbox"]
            clipped = []
            for feature in features:
                geom = feature["geometry"]
                points = [geom["coordinates"]] if geom["type"] == "Point" else geom["coordinates"]
                points = [p for p in points if west <= p[0] <= east and south <= p[1] <= north]
                if points:
                    clipped.append(dict(feature, geometry={"type": geom["type"], "coordinates":
                                                           points[0] if geom["type"] == "Point" else points}))
            features = clipped
        if mode == "placeholder" and features:
            flags = [f["properties"]["placeholder"] for f in features]
            if not any(flags) or (layer in ("cables", "pipelines") and not all(flags)):
                mode = "bundled"
        layers[layer] = features
        inputs.extend(str(path) for path in files)
        summaries[layer] = {
            "feature_count": len(features),
            "sources": sorted({f["properties"]["source"] for f in features}),
            "input_files": [str(path) for path in files],
            "input_mode": mode,
            "placeholder_count": sum(f["properties"]["placeholder"] for f in features),
            "approximate_count": sum(f["properties"]["approximate"] for f in features),
        }
        if layer in ("cables", "pipelines"):
            summaries[layer].update(routes_report(features, layer, config))
            summaries[layer]["simplify_m"] = config["context"]["routes_simplify_m"]
            summaries[layer]["source_provenance"] = []
            summaries[layer]["excluded_routes"] = []
            for path in files:
                if path.suffix.lower() not in {".geojson", ".json"}:
                    continue
                document = json.loads(path.read_text())
                provenance = {key: document[key] for key in
                              ("fetched_at", "source_requests", "raw_sha256") if key in document}
                if provenance:
                    summaries[layer]["source_provenance"].append(dict(input_file=str(path), **provenance))
                summaries[layer]["excluded_routes"].extend(document.get("excluded_routes", []))
        if layer == "ignore":
            summaries[layer].update(ignore_report(features, config))
            summaries[layer]["dedup_m"] = config["context"]["ignore_dedup_m"]
            summaries[layer]["configured_radius_m"] = config["context"]["ignore_radius_m"]
    summary = {
        "context_type": "static",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "layers": summaries,
        "input_files": inputs,
        "thresholds": {"bbox": config["aoi"]["bbox"]},
    }
    # Prepare every artifact before publishing: malformed researcher data leaves
    # the previous build intact, including its summary and map.
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".build-", dir=output) as staging:
        staging = Path(staging)
        for layer, features in layers.items():
            (staging / f"{layer}.geojson").write_text(json.dumps(collection(features), allow_nan=False) + "\n")
        draw_map(layers, config, staging / "context.png")
        summary["runtime_seconds"] = round(time.monotonic() - started, 4)
        (staging / "context.summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n")
        for path in sorted(staging.iterdir()):
            os.replace(path, output / path.name)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    parser.add_argument("--build", action="store_true", help="normalise all six layers and write the context map")
    parser.add_argument("--download-eez", action="store_true",
                        help="cache one AOI WFS response and stage EEZs in context/incoming/eez")
    parser.add_argument("--refresh-ignore", action="store_true",
                        help="fetch EMODnet and Overpass and stage context/incoming/ignore/sources.geojson")
    parser.add_argument("--refresh-routes", action="store_true",
                        help="fetch EMODnet/OSM and stage cables and pipelines without overwriting inputs")
    parser.add_argument("--refresh-cables", action="store_true",
                        help="cache TeleGeography, archive and replace the bundled schematic cables only")
    args = parser.parse_args()
    if not (args.build or args.download_eez or args.refresh_ignore or args.refresh_routes or args.refresh_cables):
        parser.error("choose --build, --download-eez, --refresh-ignore, --refresh-routes or --refresh-cables")
    data = data_root()
    try:
        config = load_config(args.config)
        if args.download_eez:
            print(download_eez(data, config))
        if args.refresh_ignore:
            print(refresh_ignore(data, config))
        if args.refresh_routes:
            print(refresh_routes(data, config))
        if args.refresh_cables:
            print(refresh_cables(data, config))
        if args.build:
            summary = build(data, config)
            print(json.dumps({layer: item["feature_count"] for layer, item in summary["layers"].items()}))
            for layer in ("cables", "pipelines"):
                if layer in summary["layers"]:
                    print(json.dumps({layer: {key: summary["layers"][layer][key] for key in
                        ("names", "counts_by_source", "missing_expected_names", "placeholder_names")}},
                        ensure_ascii=False))
            if "ignore" in summary["layers"]:
                print(json.dumps({key: summary["layers"]["ignore"][key] for key in
                                  ("counts_by_kind", "names", "missing_expected_names")}, ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"context: {error}\n")


if __name__ == "__main__":
    main()
