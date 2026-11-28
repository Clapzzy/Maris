import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import rasterio
import yaml

from maris import detect, xview3_trial as trial
from test_xview3_trial import FakeModel, tiny_scene, audit_reads
from test_xview3_detector import pipeline_scene

FIXTURE = json.loads((Path(__file__).parent / 'fixtures/xview3_trial/hybrid.json').read_text())


def test_ensemble_averages_heatmaps_before_decoding():
    # Hand calculation: means centre=110 (one below/one above threshold),
    # vessel=.5, fishing=.3, length=40. Post-decode averaging would miss this.
    class Constant:
        gpu_name = 'fake'
        def __init__(self, centre, vessel, fishing, length):
            self.values = dict(center_mask=centre, vessel_mask=vessel,
                               fishing_mask=fishing, length_mask=length)
        def predict(self, image, settings):
            return {key: np.full((32, 32), value) for key, value in self.values.items()}
    model = trial.EnsembleModel([Constant(40, .2, .1, 20), Constant(180, .8, .5, 60)])
    output = model.predict(np.zeros((2, 32, 32)), {})
    for key, expected in dict(center_mask=110, vessel_mask=.5, fishing_mask=.3, length_mask=40).items():
        np.testing.assert_allclose(output[key], expected)
    settings = trial.load_settings()
    assert len(list(trial.tile_detections(output, settings))) == 1
    assert model.gpu_name == 'fake'


def test_full_manifest_and_all_checksums_verified_before_loading(tmp_path, monkeypatch):
    scene, run, config, weights = tiny_scene(tmp_path)
    values = yaml.safe_load(config.read_text())
    models = values['xview3_trial']['ensemble_weights']
    assert len(models) == 6
    assert sum(x['size_bytes'] for x in models) == 1732291640
    target = tmp_path / 'models/xview3_trial'
    target.mkdir(parents=True)
    for item in models:
        payload = item['name'].encode()
        (target / item['name']).write_bytes(payload)
        item.update(sha256=hashlib.sha256(payload).hexdigest(), size_bytes=len(payload))
    config.write_text(yaml.safe_dump(values))
    calls = []
    def load(path, settings):
        calls.append((path.name, settings['encoder']))
        return FakeModel()
    monkeypatch.setattr(trial, 'GPUModel', load)
    audit_reads(monkeypatch)
    summary = detect.detect(scene, tmp_path, config, 'xview3', 'full')
    assert summary['ensemble'] == 'full' and summary['count'] == 2
    assert len(calls) == len(summary['weights']) == 6
    assert set(name for name, _ in calls) == {item['name'] for item in models}
    assert len({encoder for _, encoder in calls}) == 5
    assert all(item['name'] in summary['method'] for item in models)
    calls.clear()
    (target / models[-1]['name']).write_bytes(b'corrupt last checkpoint')
    with pytest.raises(ValueError, match='checksum'):
        trial.load_models(tmp_path, values['xview3_trial'], 'full')
    assert calls == []


def test_hybrid_rules_and_strict_thresholds():
    settings = trial.load_settings()
    proposals = [dict(row=row, col=col, confidence=20, length_m=30)
                 for row, col in FIXTURE['proposals']]
    kept, counts = trial.hybrid_detections(FIXTURE['learned'], proposals,
                                         FIXTURE['vessel_scores'], settings)
    assert {key: counts[key] for key in FIXTURE['expected_counts']} == FIXTURE['expected_counts']
    assert [item['source'] for item in kept] == FIXTURE['expected_sources']
    assert kept[0]['cfar_confidence_db'] == 20
    assert kept[0]['score'] == .9
    assert kept[0]['length_m'] == 30
    assert trial.hybrid_detections([], [], [], settings)[0] == []


def test_probes_use_raw_vessel_map_valid_sea_radius_and_tile_overlap(tmp_path):
    from rasterio.windows import Window
    from scipy.spatial import cKDTree
    settings = trial.load_settings()
    probes = np.array([[10, 10]])
    window = Window(0, 0, 32, 32)
    sea = np.ones((32, 32), dtype=bool)
    outputs = dict(vessel_mask=np.zeros((32, 32)))
    outputs['vessel_mask'][10, 20] = .6   # exactly 100m
    outputs['vessel_mask'][10, 21] = 1.   # 110m: excluded
    outputs['vessel_mask'][18, 18] = .99  # square corner: excluded
    outputs['vessel_mask'][10, 9] = .95
    sea[10, 9] = False                   # masked: excluded
    scores = np.zeros(1)
    trial.probe_vessels(outputs, sea, window, probes, cKDTree(probes), scores, 10)
    assert scores.tolist() == [.6]
    # Second overlapping tile can raise, never average down, the same probe.
    outputs['vessel_mask'][10, 10] = .8
    trial.probe_vessels(outputs, sea, window, probes, cKDTree(probes), scores, 10)
    assert scores.tolist() == [.8]


def test_hybrid_pipeline_scores_without_any_learned_centres(tmp_path, monkeypatch):
    scene, run, config = pipeline_scene(tmp_path, monkeypatch)
    proposals = [dict(pixel_row=12., pixel_col=20., length_m=30, confidence=20, pixel_count=3),
                 dict(pixel_row=20., pixel_col=36., length_m=30, confidence=20, pixel_count=3)]
    monkeypatch.setattr(detect, 'tiled_candidates', lambda *args: (proposals, dict(fixture=True)))
    class VesselOnly(FakeModel):
        def predict(self, image, settings):
            result = super().predict(image, settings)
            result['center_mask'][:] = 0
            result['vessel_mask'][:] = 0
            result['vessel_mask'][np.isclose(image[0], 8/3)] = .9
            return result
    monkeypatch.setattr(trial, 'GPUModel', lambda *args: VesselOnly())
    summary = detect.detect(scene, tmp_path, config, 'hybrid')
    assert summary['hybrid']['cfar_kept'] == 2
    assert summary['hybrid']['cfar_removed'] == 0
    assert summary['hybrid']['xview3_candidates'] == 0
    assert summary['count'] == 2 and summary['method'].startswith('hybrid:')
    props = [f['properties'] for f in json.loads((run / 'detect.geojson').read_text())['features']]
    assert all(p['source'] == 'cfar+xview3' and p['cfar_confidence_db'] == 20 for p in props)
    assert all(p['confidence'] == pytest.approx(.9) for p in props)
    assert all(p['length_m'] == 30 and p['pixel_count'] == 3 for p in props)


@pytest.mark.parametrize('key,value', [('hybrid_radius_m', 0), ('hybrid_keep_threshold', float('nan')),
                                     ('hybrid_add_threshold', .4)])
def test_invalid_hybrid_settings(tmp_path, key, value):
    values = yaml.safe_load((trial.ROOT / 'config.yaml').read_text())
    values['xview3_trial'][key] = value
    path = tmp_path / 'config.yaml'
    path.write_text(yaml.safe_dump(values))
    with pytest.raises(ValueError, match='hybrid'):
        trial.load_settings(path)
