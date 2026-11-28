from datetime import datetime, timezone
from pathlib import Path

from maris import fuse, thermal, thermal_sim
from thermal_helpers import lonlat, write_product

ROOT = Path(__file__).resolve().parents[1]
WHEN = datetime(2026, 11, 8, 11, 46, 5, tzinfo=timezone.utc)


def build(tmp_path):
    data = tmp_path / "data"
    background = write_product(tmp_path / "in" / "Test-Sea_LSTPRECISION_SBA02_20261108T114605")
    thermal.analyse(background, data_dir=data)
    ships = [{"type": "Feature", "id": "s1", "geometry": {"type": "Point", "coordinates": list(lonlat(45, 50))},
              "properties": {"id": "s1", "category": "dark", "length_m": 180, "engine": "running"}}]
    out, _ = thermal_sim.simulate(background, ships, WHEN, "app", "app.geojson", data_dir=data)
    thermal.analyse(out, data_dir=data)
    fuse.fuse(out.name, ships, WHEN, "app.geojson", data_dir=data, ships_simulated=True)
    return data


def test_app_labels_real_and_simulated_products(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("MARIS_DATA", str(build(tmp_path)))
    app = AppTest.from_file(str(ROOT / "app_thermal.py")).run(timeout=30)
    assert not app.exception and not app.error
    options = app.selectbox[0].options
    assert len(options) == 2 and options[0].startswith("constellr sample") and options[1].startswith("SIMULATED")
    assert any("no coincident AIS or radar" in info.value for info in app.info)
    app.selectbox[0].select_index(1).run(timeout=30)
    assert not app.exception and not app.error
    assert any(w.value.startswith("SIMULATED coincident pass") for w in app.warning)
    assert any(m.label == "Radar + heat (engine running)" and m.value == "1" for m in app.metric)
