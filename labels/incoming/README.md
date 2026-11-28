# Returned ship labels

Put your labelled area here, one file per area, keeping the original names:

- the zip of your `…_ships.shp/.shx/.dbf/.prj`, **or**
- the `.geojson` from ArcGIS "Features To JSON" (Output to GeoJSON + Project to WGS_1984).

Easiest: on GitHub open `labels/incoming/` → **Add file → Upload files** → drop your file → **Commit changes** (to `main`).

The command center then runs `python -m maris.evaluate --incoming labels/incoming`.
