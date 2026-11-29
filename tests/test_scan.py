from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

import numpy as np
import pytest
from shapely.geometry import LineString, box, mapping
import yaml

from maris import scan


FIXTURE = json.loads((Path(__file__).parent / "fixtures/scan/cases.json").read_text())
UNTIL = datetime(2026, 11, 29, tzinfo=timezone.utc)


def product(case):
    day = case["day"]
    name = f"S1C_IW_GRDH_1SDV_{day}T120000_{day}T120024_010532_0150E8_{case['suffix']}"
    date = f"{day[:4]}-{day[4:6]}-{day[6:]}"
    return dict(Name=name + ".SAFE", Id=case["suffix"], ContentLength=3_000_000_000,
                ContentDate=dict(Start=date + "T12:00:00Z", End=date + "T12:00:24Z"),
                GeoFootprint=json.loads(json.dumps(mapping(box(*case["bounds"])))), Attributes=[],
                S3Path=f"/eodata/Sentinel-1/SAR/IW_GRDH_1S/{day[:4]}/{day[4:6]}/{day[6:]}/{name}.SAFE")


@pytest.fixture
def planning(tmp_path):
    config = scan.load_config(scan.ROOT / "config.yaml")
    geometry = dict(aoi=box(-5, -5, 5, 5), land=box(-5, -5, 0, 5),
                    pipelines=LineString([(0, 1000), (0, 4000)]),
                    metric=lambda x, y: (np.asarray(x) * 1000, np.asarray(y) * 1000),
                    equal_area=lambda x, y: (x, y))
    archive = tmp_path / "ais/ais.sqlite"
    archive.parent.mkdir()
    with sqlite3.connect(archive) as writer:
        writer.execute("CREATE TABLE positions(mmsi TEXT, timestamp_utc TEXT, lon REAL, lat REAL)")
        writer.executemany("INSERT INTO positions VALUES (?, ?, ?, ?)", FIXTURE["ais"])
    products = [product(c) for c in FIXTURE["older"] + FIXTURE["recent"]]
    return tmp_path, config, geometry, products


def test_plan_sorting_geometry_ais_and_exclusions(planning):
    data, config, geometry, products = planning
    for suffix in ("A1F4", "0FF7", "0007"):
        products.append(product(dict(FIXTURE["recent"][0], suffix=suffix)))
    (data / "runs" / products[-1]["Name"]).mkdir(parents=True)
    result = scan.plan_candidates(reversed(products), data, config, geometry, UNTIL)
    assert [r["product_name"].split("_")[-1] for r in result] == FIXTURE["expected_suffixes"]
    assert [r["pipeline_km"] for r in result] == FIXTURE["expected_pipeline_km"]
    assert result[0]["sea_fraction"] == 0.5
    assert result[0]["ais_ships"] == 2 and result[0]["has_ais_reports"] is True
    assert result[0]["ais_reports"] == 4
    assert result[1]["has_ais_reports"] is False
    assert result[-1]["pipeline_distance_m"] == 1000
    assert all(r["size_bytes"] == 3_000_000_000 and r["runnable"] for r in result)
    assert all(not r["product_name"].endswith(".SAFE") for r in result)


def test_temporal_ais_presence_is_separate_from_footprint_coverage(planning):
    data, config, geometry, _ = planning
    products = [product(dict(FIXTURE["recent"][0], bounds=[3, 0, 4, 4]))]
    result = scan.plan_candidates(products, data, config, geometry, UNTIL)
    assert result[0]["has_ais_reports"] is True and result[0]["ais_reports"] == 4
    assert result[0]["ais_ships"] == 0


def test_plan_rejects_unknown_size_and_inconsistent_time(planning):
    data, config, geometry, products = planning
    products[-1].pop("ContentLength")
    with pytest.raises(ValueError, match="ContentLength"):
        scan.plan_candidates(products, data, config, geometry, UNTIL)
    products[-1]["ContentLength"] = 1
    products[-1]["ContentDate"]["Start"] = "2026-11-27T13:00:00Z"
    products[-1]["ContentDate"]["End"] = "2026-11-27T13:00:24Z"
    with pytest.raises(ValueError, match="acquisition"):
        scan.plan_candidates(products, data, config, geometry, UNTIL)


def test_make_plan_only_uses_catalogue_and_preserves_existing(planning, monkeypatch):
    data, config, geometry, products = planning
    config_path = data / "config.yaml"
    config_path.write_text(yaml.safe_dump(config))
    monkeypatch.setattr(scan, "context_geometry", lambda *args: geometry)
    class Catalogue:
        requests = 1

        def products(self, query):
            assert "catalogue.dataspace.copernicus.eu" in query
            return products

    out = data / "plan.json"
    result = scan.make_plan(data, config_path, out, client=Catalogue())
    assert result["count"] == 5
    assert result["catalogue_requests"] == 1
    assert json.loads(out.read_text()) == result
    assert not (data / "raw").exists() and not (data / "runs").exists()
    before = out.read_bytes()
    with pytest.raises(FileExistsError):
        scan.make_plan(data, config_path, out, client=Catalogue())
    assert out.read_bytes() == before


def test_empty_ais_and_single_pol_still_listed(planning):
    data, config, geometry, products = planning
    (data / "ais/ais.sqlite").unlink()
    products = [dict(products[-1], Name=products[-1]["Name"].replace("1SDV", "1SSV"))]
    result = scan.plan_candidates(products, data, config, geometry, UNTIL)
    assert len(result) == 1 and result[0]["runnable"] is False
    assert result[0]["has_ais_reports"] is False
