# AIS reception and history fixtures

`coverage.json` places radar points at 0 and 1 degrees longitude on the equator,
with raw reports at 0.1 degrees. The task supplies the 20-report minimum and
20 km radius. One equatorial degree is about 111.195 km: only the first radar
point has reception nearby. The 19/20 boundary expectations are hand specified.

History fixtures added here use UTC hours, a rectangular coast ending at 0
longitude and a cable at 0.1 degrees; durations are simple timestamp differences.
