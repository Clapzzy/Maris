"""Maris thermal layer demo (constellr LSTprecision). Run: streamlit run app_thermal.py

Reads only precomputed files under $MARIS_DATA/thermal/ (build them with
`make thermal-demo`). Real constellr samples and SIMULATED coincident passes are
labelled on every screen.
"""

from __future__ import annotations

import base64
from html import escape
import json
import os
from pathlib import Path

import folium
import streamlit as st
from streamlit_folium import st_folium
import yaml

from maris import app_data

ROOT = Path(__file__).resolve().parent
CATEGORY_COLOURS = {"sar+thermal": "#c0392b", "sar_cold": "#2c6fbb", "sar_unobserved": "#888888",
                    "thermal_only": "#e67e22", "not_coincident": "#555555"}
CATEGORY_LABELS = {"sar+thermal": "Radar + heat (engine running)", "sar_cold": "Radar, no heat",
                   "sar_unobserved": "Radar, no thermal view", "thermal_only": "Heat only (no radar ship)",
                   "not_coincident": "Not paired (passes too far apart)"}


def settings():
    with (ROOT / "config.yaml").open() as source:
        return yaml.safe_load(source)


def products(data_dir, config):
    """Every thermal product with a summary, real samples first."""
    base = Path(data_dir) / config["thermal"]["output_dir"]
    found = []
    for path in sorted(base.glob("*/thermal.summary.json")):
        summary = json.loads(path.read_text())
        fuse = path.parent / "fuse.summary.json"
        found.append(dict(name=path.parent.name, directory=path.parent, summary=summary,
                          fuse=json.loads(fuse.read_text()) if fuse.is_file() else None))
    return sorted(found, key=lambda item: (item["summary"]["simulated"], item["name"]))


def label(item):
    summary = item["summary"]
    kind = "SIMULATED" if summary["simulated"] else "constellr sample"
    return f"{kind} · {item['name']} · {summary['day_or_night']} · {summary['cues']} cues"


def image_uri(path):
    return "data:image/png;base64," + base64.b64encode(Path(path).read_bytes()).decode("ascii")


def build_map(item, data_dir, config):
    summary = item["summary"]
    (south, west), (north, east) = summary["overlay_bounds"]
    chart = folium.Map(location=[(south + north) / 2, (west + east) / 2], tiles=None, crs="EPSG4326",
                       control_scale=True)
    assets = app_data.load_map_assets()
    chart.default_js, chart.default_css = assets["js"], assets["css"]
    chart.fit_bounds([[south, west], [north, east]])
    folium.raster_layers.ImageOverlay(image=image_uri(item["directory"] / "thermal_overlay.png"),
                                      bounds=summary["overlay_bounds"], opacity=0.85,
                                      name="Thermal anomaly (blue cooler · red warmer)").add_to(chart)
    context = app_data.load_context(data_dir, config)
    for name, colour in (("cables", "#167d9a"), ("pipelines", "#855925")):
        if context[name]["features"]:
            folium.GeoJson(context[name], name=name.title(), style_function=lambda f, c=colour: {
                "color": c, "weight": 3, "dashArray": "6 5" if f["properties"].get("placeholder") else None},
                tooltip=folium.GeoJsonTooltip(fields=["display_name"], labels=False)).add_to(chart)
    cues = json.loads((item["directory"] / "thermal.geojson").read_text())["features"]
    group = folium.FeatureGroup(name="Thermal cues").add_to(chart)
    for feature in cues:
        lon, lat = feature["geometry"]["coordinates"]
        props = feature["properties"]
        text = (f"{props['id']} · +{props['peak_anomaly_k']:.2f} K · {props['pixels']} px"
                + (" · cold trail nearby" if props.get("wake_hint") else "") + f" · {props['status']}")
        folium.CircleMarker([lat, lon], radius=11, color="#f1c40f", weight=3, fill=False,
                            tooltip=escape(text)).add_to(group)
    fused = item["directory"] / "fuse.geojson"
    if fused.is_file():
        ships = folium.FeatureGroup(name="Radar ships by thermal reading").add_to(chart)
        for feature in json.loads(fused.read_text())["features"]:
            props = feature["properties"]
            fusion = props.get("fusion", {})
            category = fusion.get("category")
            if category == "thermal_only":
                continue  # Already drawn as a cue.
            lon, lat = feature["geometry"]["coordinates"][:2]
            text = (f"{props.get('id', feature.get('id'))} · {props.get('category') or 'radar ship'}"
                    f" · {CATEGORY_LABELS.get(category, category)}")
            if fusion.get("thermal_anomaly_k") is not None:
                text += f" · {fusion['thermal_anomaly_k']:+.2f} K"
            folium.CircleMarker([lat, lon], radius=6, color=CATEGORY_COLOURS.get(category, "#333"), fill=True,
                                fill_opacity=0.95, tooltip=escape(text),
                                popup=folium.Popup(escape(fusion.get("note", "")), max_width=320)).add_to(ships)
    folium.LayerControl(collapsed=False).add_to(chart)
    return chart


def fusion_table(item):
    rows = []
    for feature in json.loads((item["directory"] / "fuse.geojson").read_text())["features"]:
        props = feature["properties"]
        fusion = props.get("fusion", {})
        rows.append({"ship": props.get("id", feature.get("id")), "radar category": props.get("category"),
                     "thermal reading": CATEGORY_LABELS.get(fusion.get("category"), fusion.get("category")),
                     "anomaly K": fusion.get("thermal_anomaly_k"), "story": props.get("story"),
                     "what it means": fusion.get("note")})
    return rows


def main():
    st.set_page_config(page_title="Maris · Thermal layer", layout="wide")
    st.title("Maris · Thermal layer (constellr 30 m)")
    st.caption("Radar sees the hull. Thermal infrared sees the engine heat, by day and by night.")
    config = settings()
    data_dir = os.environ.get("MARIS_DATA") or str(ROOT / "data")
    items = products(data_dir, config)
    if not items:
        st.info("No thermal products yet. Build them with `make thermal-demo`.")
        return
    item = items[st.selectbox("Product", range(len(items)), format_func=lambda i: label(items[i]))]
    summary = item["summary"]
    if summary["simulated"]:
        st.warning("SIMULATED coincident pass. Real sea texture from a constellr sample; the ships and their heat "
                 "are a model. This shows the capability funding would buy, not a measurement.")
    else:
        st.info(summary["caveat"])
    columns = st.columns(5)
    columns[0].metric("Pass", f"{summary['day_or_night']}", f"sun {summary['sun_elevation_deg']:+.0f}°",
                      delta_color="off", help=summary["sun_elevation_source"])
    columns[1].metric("Clear sea", f"{summary['fractions']['valid_sea']:.0%}")
    columns[2].metric("Sea noise (robust σ)", f"{summary['robust_sigma_k']:.3f} K"
                      if summary["fractions"]["valid_sea"] > 0 else "—")
    columns[3].metric("Cue threshold", f"{summary['threshold_k']:.2f} K")
    columns[4].metric("Thermal cues", summary["cues"], f"{summary['wake_hints']} with cold trail",
                      delta_color="off")
    st.caption(f"{summary['acquisition_time']} UTC · {summary['crs']} · {summary['pixel_size_m']:g} m pixels · "
               f"source: {item['name']}/thermal.summary.json")
    tabs = st.tabs(["Map", "Quicklook", "Cues", "Radar + thermal", "How it works"])
    with tabs[0]:
        st_folium(build_map(item, data_dir, config), key=f"thermal-{item['name']}", height=560,
                  use_container_width=True, returned_objects=[])
        st.caption("Yellow rings: thermal cues. Filled dots: radar ships coloured by thermal reading "
                   "(red heat · blue no heat · grey no view). Dashed routes are placeholders.")
    with tabs[1]:
        st.image(str(item["directory"] / "thermal.png"), caption="thermal.png")
    with tabs[2]:
        cues = json.loads((item["directory"] / "thermal.geojson").read_text())["features"]
        if cues:
            st.dataframe([{k: f["properties"][k] for k in ("id", "peak_anomaly_k", "peak_sigma", "pixels",
                                                           "extent_m", "coast_distance_m", "wake_hint",
                                                           "lat", "lon", "status")} for f in cues],
                         width="stretch")
        else:
            st.write("No cue passed the threshold.")
        texture = summary.get("sea_texture_without_floor") or {}
        if texture:
            st.caption("Why an absolute floor: without it, natural sea-surface texture alone gives "
                       + ", ".join(f"{v} clusters above {k.split('_')[0]} σ" for k, v in texture.items())
                       + f" offshore. With the {summary['thresholds']['min_anomaly_k']:g} K floor: {summary['cues']}.")
    with tabs[3]:
        fuse = item["fuse"]
        if fuse is None:
            st.info("No radar pass coincides with this constellr sample, so nothing is paired. "
                    "Pick the SIMULATED product to see the coincident-pass scenario.")
        else:
            if fuse["simulated"]:
                st.warning("SIMULATED: radar ships from the illustrative scenario, heat modelled.")
            if not fuse["coincident"]:
                st.warning(fuse["caveat"])
            counts = fuse["counts"]
            columns = st.columns(4)
            for column, key in zip(columns, ("sar+thermal", "sar_cold", "sar_unobserved", "thermal_only")):
                column.metric(CATEGORY_LABELS[key], counts[key])
            st.dataframe(fusion_table(item), width="stretch")
            st.caption(f"Time gap {fuse['time_gap_minutes']:g} min · pairing radius {fuse['match_radius_m'] or '—'} m · "
                       f"rule: {fuse['rule']}")
    with tabs[4]:
        st.markdown(
            "1. **Mask**: keep static-water, cloud-free pixels at least "
            f"{summary['thresholds']['coast_buffer_m']:g} m from land.\n"
            f"2. **Background**: median of 3×3 blocks of {summary['thresholds']['block_px']}×"
            f"{summary['thresholds']['block_px']} px around each pixel.\n"
            f"3. **Cue**: warmer than background by more than {summary['thresholds']['anomaly_sigma']:g} robust σ "
            f"and {summary['thresholds']['min_anomaly_k']:g} K, cluster of "
            f"{summary['thresholds']['min_cluster_px']}–{summary['thresholds']['max_cluster_px']} px.\n"
            "4. **Wake hint**: a cold trail within "
            f"{summary['thresholds']['wake_radius_m']:g} m (churned cooler water behind a ship).\n"
            "5. **Fusion** (only for passes within "
            f"{config['fuse']['max_time_gap_minutes']} min of a radar pass): each radar ship reads heat / no heat / "
            "no view; heat without a radar ship is flagged for review.\n\n"
            "**What funding buys**: constellr tasking timed to Sentinel-1 passes over the Black Sea, so every "
            "dark ship gets a second, independent sensor reading, plus night passes between radar passes.")


if __name__ == "__main__":
    main()
