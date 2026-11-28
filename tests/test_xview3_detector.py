import hashlib
import json
from pathlib import Path

from PIL import Image
import pytest
import yaml

from maris import detect, run as runner
from maris import xview3_trial as trial
from test_xview3_trial import FakeModel, tiny_scene, audit_reads, FIXTURE


def pipeline_scene(tmp_path, monkeypatch):
    scene, run, config, weights = tiny_scene(tmp_path)
    values = yaml.safe_load(config.read_text())
    values['xview3_trial']['weights_sha256'] = hashlib.sha256(weights.read_bytes()).hexdigest()
    config.write_text(yaml.safe_dump(values))
    target = tmp_path / 'models/xview3_trial' / values['xview3_trial']['model']
    target.parent.mkdir(parents=True)
    target.write_bytes(weights.read_bytes())
    monkeypatch.setattr(trial, 'GPUModel', lambda *args: FakeModel())
    audit_reads(monkeypatch)
    return scene, run, config


def test_pipeline_contract_cli_and_runner(tmp_path, monkeypatch, capsys):
    scene, run, config = pipeline_scene(tmp_path, monkeypatch)
    monkeypatch.setenv('MARIS_DATA', str(tmp_path))
    detect.main(['--scene', scene, '--method', 'xview3', '--config', str(config)])
    summary = json.loads(capsys.readouterr().out)
    assert summary['count'] == 2
    assert summary['step'] == 'detect'
    assert summary['ensemble'] == 'r34'
    assert summary['method'].startswith('xview3:val_only_TimmUnet_resnet34')
    assert summary['length_histogram']['counts'] == [0, 0, 2, 0, 0, 0]
    features = json.loads((run / 'detect.geojson').read_text())['features']
    for feature, (row, col) in zip(features, FIXTURE['bright_vv_pixels']):
        props = feature['properties']
        assert props['pixel_row'] == pytest.approx(row)
        assert props['pixel_col'] == pytest.approx(col)
        assert props['is_vessel'] is True and props['length_m'] == 55
        assert props['confidence'] == props['score'] == pytest.approx(200/255)
        assert props['scene_id'] == scene
        with Image.open(run / props['chip_path']) as image:
            assert image.size == (64, 64)
            assert image.info['method'] == summary['method']
    with Image.open(run / 'detect.png') as image:
        assert image.info['method'] == summary['method']
    assert not list(run.glob('detections_xview3*'))
    command = runner.step_command(runner.STEPS[2], scene, config, 'xview3')
    assert command[-2:] == ['--method', 'xview3']
    before = (run / 'detect.geojson').read_bytes()
    with pytest.raises(FileExistsError):
        detect.detect(scene, tmp_path, config, 'xview3')
    assert (run / 'detect.geojson').read_bytes() == before


def test_inference_failure_never_publishes(tmp_path, monkeypatch):
    scene, run, config = pipeline_scene(tmp_path, monkeypatch)
    class Bad(FakeModel):
        def predict(self, image, settings):
            raise RuntimeError('fixture failure')
    monkeypatch.setattr(trial, 'GPUModel', lambda *args: Bad())
    with pytest.raises(RuntimeError, match='fixture failure'):
        detect.detect(scene, tmp_path, config, 'xview3')
    assert all(not (run / name).exists() for name in detect.OUTPUTS)


def test_xview3_artifacts_flow_through_match_risk_alerts_app(tmp_path, monkeypatch):
    from datetime import datetime
    import pyarrow as pa
    import pyarrow.parquet as pq
    from maris import match, risk, alerts, app_data
    from maris.ais_lookup import OUTPUT_SCHEMA

    scene, run, config = pipeline_scene(tmp_path, monkeypatch)
    detect.detect(scene, tmp_path, config, 'xview3')
    features = json.loads((run / 'detect.geojson').read_text())['features']
    instant = datetime.fromisoformat(trial.scene_metadata(scene)['acquisition_time'])
    lon, lat = features[0]['geometry']['coordinates']
    table = pa.Table.from_pylist([dict(mmsi=271000001, lon=lon, lat=lat, length=55,
        scene_id=scene, acquisition_time_utc=instant, method='fixture',
        seconds_to_nearest_report=0, report_count=1, sog=0, cog=0, name='fixture', ship_type=80)],
        schema=OUTPUT_SCHEMA).replace_schema_metadata({
            b'scene_id': scene.encode(), b'acquisition_time_utc': instant.isoformat().encode()})
    pq.write_table(table, run / 'ais_at_scene.parquet')
    context = tmp_path / 'context'
    context.mkdir()
    for name in ('cables', 'pipelines', 'zones'):
        (context / f'{name}.geojson').write_text(json.dumps(dict(type='FeatureCollection', features=[])))
    values = yaml.safe_load(config.read_text())
    values["match"]["max_distance_m"] = 50  # The second target is >150m away.
    config.write_text(yaml.safe_dump(values))
    matched = match.match_scene(scene, tmp_path, config)
    assert matched['counts_by_category']['matched'] == 1
    assert matched['counts_by_category']['dark'] == 0
    assert matched['counts_by_category']['no_ais_coverage'] == 1
    risk.risk(scene, tmp_path, config)
    alerts.alerts(scene, tmp_path, 'LOW', config)
    view = app_data.load_scene(tmp_path, scene)
    assert view['has_risk'] is True
    assert len(view['ships']['features']) == 2
