Synthetic successful Sunday CFAR run. Identity and acquisition time are copied
from the official-format fixture product name. Post-step expectations are the
explicit hand counts in ../run/fake_step.py: three detections, two matched, one
dark, one high risk. Dummy shared files in unit tests are never interpreted as
real raster or AIS data. Integration tests use the tiny xView3 raster fixture
and filesystem-backed fake SSH, with no network or model execution.

detectors.json assigns distinct hand-chosen summary counts to cached variants
of the app fixture, so tests can distinguish each selected data root. As in
the existing app fixture, summary counts intentionally differ from map features.
