"""Labels follow the non-coder's configured threshold, without changing scores."""

import json

from maris import viewmodel
from scripts.serve_web import WebApp


def test_length_label_from_config(tmp_path):
    assert viewmodel.REASON_LABELS["long_ship"] == "Long ship (over 100 m)"
    config = tmp_path / "config.yaml"
    config.write_text("risk:\n  thresholds:\n    long_ship_m: 125\n")
    app = WebApp(tmp_path, config=config)
    assert json.loads(app.get('/api/labels')[2]) == {
        "Ship length exceeds the configured threshold": "Long ship (over 125 m)"}
