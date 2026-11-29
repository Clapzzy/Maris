"""Prove independent audit primitives with hand-authored values, no real data."""
import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from shapely.geometry import shape
from test_viewmodel import scene_files, GEOMETRY, SCENE

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("ships_audit", ROOT / "scripts/audit_shipsjson.py")
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)
FIXTURE = json.loads((ROOT / "tests/fixtures/viewmodel/audit.json").read_text())
CASE = json.loads((ROOT / "tests/fixtures/viewmodel/ships.json").read_text())


def test_independent_geodesic_segment_minimum():
    assert audit.line_distance(FIXTURE['point'], FIXTURE['line']) == pytest.approx(FIXTURE['distance_m'], abs=.001)
    assert audit.line_distance([0, 0], FIXTURE['line']) == pytest.approx(0, abs=.001)
    multiline = dict(type="MultiLineString", coordinates=[[[3, 0], [4, 0]], FIXTURE['line']['coordinates']])
    assert audit.line_distance(FIXTURE['point'], multiline) == pytest.approx(FIXTURE['distance_m'], abs=.001)


def test_independent_all_counts_match_hand_fixture():
    def features(rows):
        return [dict(properties=row) for row in rows]
    # The audit uses level from risk.geojson; the tiny fixture already carries it.
    assert audit.expected_counts(features(CASE['ships'] + CASE['excluded']), features(CASE['ships']), []) == CASE['expected_counts']


def test_independent_ais_window_and_boundary():
    target = datetime(2026, 11, 29, tzinfo=timezone.utc)
    row = dict(scene_id="fixture", acquisition_time_utc=target, lon=0, lat=0)
    polygon = shape(FIXTURE['footprint'])
    for seconds, expected in zip(FIXTURE['seconds_to_nearest_report'], FIXTURE['eligible']):
        row['seconds_to_nearest_report'] = seconds
        assert audit.eligible_ais(row, "fixture", target, polygon, FIXTURE['window_seconds']) is expected
    row.update(seconds_to_nearest_report=0, lon=1)
    assert audit.eligible_ais(row, "fixture", target, polygon, 1800)
    row['lon'] = 1.01
    assert not audit.eligible_ais(row, "fixture", target, polygon, 1800)
    row.update(lon=0, scene_id="other")
    assert not audit.eligible_ais(row, "fixture", target, polygon, 1800)


@pytest.fixture
def audited_scene(scene_files):
    """Shared tiny scene uses hand-authored sources/counts, not real data."""
    from datetime import timedelta
    import pyarrow as pa
    import pyarrow.parquet as pq
    import yaml
    from maris import viewmodel as vm

    data, run = scene_files
    target = datetime.fromisoformat(CASE['acquisition_time'])
    source = next(r for r in CASE['ships'] if r['id'] == 'a')
    row = dict(source['ais'], lon=source['lon'], lat=source['lat'], scene_id=SCENE,
               acquisition_time_utc=target, seconds_to_nearest_report=0.)
    table = pa.Table.from_pylist([row]).replace_schema_metadata(
        {b'scene_id': SCENE.encode(), b'acquisition_time_utc': target.isoformat().encode()})
    pq.write_table(table, run / 'ais_at_scene.parquet')
    (run / 'ais_lookup.summary.json').write_text(json.dumps(dict(
        footprint=GEOMETRY['footprint'], window_end_utc=(target + timedelta(minutes=30)).isoformat())))
    (data / 'context/eez.geojson').write_text(json.dumps(dict(type='FeatureCollection', features=[dict(
        type='Feature', geometry=GEOMETRY['footprint'], properties=dict(name='Fixture waters'))])))
    vm.viewmodel(SCENE, data)
    settings = yaml.safe_load((ROOT / 'config.yaml').read_text())
    assert audit.audit_scene(data, run, settings)['mismatches'] == []
    return data, run, settings


@pytest.mark.parametrize('field,value', [
    ('lat', 42), ('lon', 42), ('risk_level', 'high'), ('total_points', 99),
    ('ais_status', 'dark'), ('length_m', 1), ('waters', 'Wrong waters'),
    ('ais.name', 'Wrong name'), ('ais.mmsi', 999), ('ais.speed_knots', 99),
    ('ais.course_degrees', 359), ('nearest_infrastructure.name', 'Wrong route'),
    ('nearest_infrastructure.kind', 'pipeline'), ('nearest_infrastructure.distance_m', 99999),
    ('nearest_ship.distance_m', 99999), ('nearest_ship.display_number', 999),
])
def test_independent_audit_detects_corrupted_ship_fields(audited_scene, field, value):
    data, run, settings = audited_scene
    document = audit.read(run / 'ships.json')
    ship = next(s for s in document['ships'] if s['id'] == 'a')
    parent = ship
    parts = field.split('.')
    for part in parts[:-1]:
        parent = parent[part]
    parent[parts[-1]] = value
    (run / 'ships.json').write_text(json.dumps(document))
    mismatches = audit.audit_scene(data, run, settings)['mismatches']
    assert any(m['subject'] == 'a' and m['field'] == field for m in mismatches)


def test_independent_audit_detects_every_corrupted_count(audited_scene):
    from copy import deepcopy

    data, run, settings = audited_scene
    original = audit.read(run / 'ships.json')
    for field, value in CASE['expected_counts'].items():
        for sub in value if isinstance(value, dict) else [None]:
            document = deepcopy(original)
            if sub is None:
                document['counts'][field] += 1
            else:
                document['counts'][field][sub] += 1
            (run / 'ships.json').write_text(json.dumps(document))
            expected_field = field if sub is None else f'{field}.{sub}'
            mismatches = audit.audit_scene(data, run, settings)['mismatches']
            assert any(m['subject'] == 'counts' and m['field'] == expected_field for m in mismatches)


def test_independent_audit_detects_wrong_ais_flag_membership_and_time(audited_scene):
    from copy import deepcopy
    import pyarrow as pa
    import pyarrow.parquet as pq

    data, run, settings = audited_scene
    original = audit.read(run / 'ships.json')
    document = deepcopy(original)
    document['ais_positions'][0]['matched'] = False
    (run / 'ships.json').write_text(json.dumps(document))
    assert any(m['field'] == 'matched' for m in audit.audit_scene(data, run, settings)['mismatches'])
    document = deepcopy(original)
    document['ais_positions'].append(deepcopy(document['ais_positions'][0]))
    (run / 'ships.json').write_text(json.dumps(document))
    assert any(m['subject'] == 'ais_positions' and m['field'] == 'count'
               for m in audit.audit_scene(data, run, settings)['mismatches'])
    (run / 'ships.json').write_text(json.dumps(original))
    table = pq.read_table(run / 'ais_at_scene.parquet')
    rows = table.to_pylist()
    rows[0]['seconds_to_nearest_report'] = 1800.01
    pq.write_table(pa.Table.from_pylist(rows).replace_schema_metadata(table.schema.metadata),
                   run / 'ais_at_scene.parquet')
    assert any(m['field'] == 'eligible' for m in audit.audit_scene(data, run, settings)['mismatches'])
