"""Maris pitch replay. Run with: streamlit run app.py."""

from __future__ import annotations

import base64
from html import escape
import os

import folium
from branca.element import MacroElement
from jinja2 import Template
import streamlit as st
from streamlit_folium import st_folium

from maris import app_data


class LocalPopup(MacroElement):
    """Native Leaflet popup, with no jQuery or remote dependency."""

    _template = Template("""
    {% macro script(this, kwargs) %}
    {{this._parent.get_name()}}.bindPopup({{this.content|tojson}}, {maxWidth: 380});
    {% endmacro %}
    """)

    def __init__(self, content):
        super().__init__()
        self._name = "LocalPopup"
        self.content = content


def image_uri(content):
    return "data:image/png;base64," + base64.b64encode(content).decode("ascii")


def detail_html(detail):
    def text(value):
        return escape(str(value))

    length = f"{detail['length_m']} m" if detail["length_m"] is not None else "unknown"
    reasons = detail["reasons"]
    if isinstance(reasons, list):
        reasons = "; ".join(map(str, reasons))
    html = (f"<b>{text(detail['id'])}</b><br>Category: {text(detail['category'])}"
            f"<br>MMSI: {text(detail['mmsi'])}<br>Length: {text(length)}"
            f"<p>{text(reasons)}</p>")
    html += (f'<img alt="Radar chip" width="160" src="{image_uri(detail["chip"])}">'
             if detail["chip"] else "<p>Radar chip unavailable</p>")
    html += "<h4>Draft alerts</h4>" + ("".join(f"<p>{text(alert)}</p>" for alert in detail["alerts"])
                                         if detail["alerts"] else "<p>No cached draft for this ship</p>")
    return html


def build_map(view):
    west, south, east, north = view["settings"]["aoi"]["bbox"]
    # EPSG4326 preserves the geographic raster's pixel placement without warping.
    chart = folium.Map(location=[(south + north) / 2, (west + east) / 2],
                       tiles=None, crs="EPSG4326", control_scale=True)
    chart.default_js = view["assets"]["js"]
    chart.default_css = view["assets"]["css"]
    chart.fit_bounds([[south, west], [north, east]])
    radar = folium.FeatureGroup(name="Radar quicklook", show=True).add_to(chart)
    if view["overlay"]:
        folium.raster_layers.ImageOverlay(image=image_uri(view["overlay"]["image"]),
                                         bounds=view["overlay"]["bounds"], opacity=0.8).add_to(radar)
    for name, color in (("cables", "#167d9a"), ("pipelines", "#855925"), ("eez", "#777777")):
        collection = view["context"][name]
        label = "EEZs" if name == "eez" else name.title()
        if any(f["properties"].get("placeholder") for f in collection["features"]):
            label += " [placeholder]"
        if not collection["features"]:
            label += " [no cached features]"
        group = folium.FeatureGroup(name=label).add_to(chart)
        if collection["features"]:
            folium.GeoJson(collection, style_function=lambda feature, color=color: {
                "color": color, "weight": 2, "fillOpacity": 0.03,
                "dashArray": "6 5" if feature["properties"].get("placeholder") else None},
                tooltip=folium.GeoJsonTooltip(fields=["display_name"], labels=False)).add_to(group)
    ships = folium.FeatureGroup(name="Ships by risk").add_to(chart)
    for feature in view["ships"]["features"]:
        if not feature.get("geometry") or feature["geometry"]["type"] != "Point":
            continue
        lon, lat = feature["geometry"]["coordinates"][:2]
        color = app_data.ship_color(feature["properties"], view["has_risk"])
        marker = folium.CircleMarker([lat, lon], radius=7, color=color, fill=True,
                                     fill_color=color, fill_opacity=0.9,
                                     tooltip=escape(app_data.ship_id(feature))).add_to(ships)
        LocalPopup(detail_html(view["details"][app_data.ship_id(feature)])).add_to(marker)
    ais_group = folium.FeatureGroup(name="AIS positions at scene time").add_to(chart)
    unmatched_group = folium.FeatureGroup(name="Unmatched AIS (hollow)").add_to(chart)
    for row in view["ais"]:
        unmatched = row["matched"] is False
        group = unmatched_group if unmatched else ais_group
        marker = folium.CircleMarker([row["lat"], row["lon"]], radius=5, color="#325cbd",
                                     fill=not unmatched, fill_opacity=0.65,
                                     tooltip=escape(f"AIS {row['mmsi']}")).add_to(group)
        LocalPopup(f"AIS MMSI {escape(str(row['mmsi']))}<br>"
                   + ("Unmatched" if unmatched else "Matched" if row["matched"] else "Matching unavailable")).add_to(marker)
    folium.LayerControl(collapsed=False).add_to(chart)
    return chart


def build_demo_map(view, step):
    """Local Leaflet assets and only the evidence introduced at this step."""
    west, south, east, north = view["settings"]["aoi"]["bbox"]
    bounds = [[south, west], [north, east]]
    if step["key"] != "scene" and view["overlay"]:
        bounds = view["overlay"]["bounds"]
    chart = folium.Map(location=[(south + north) / 2, (west + east) / 2],
                       tiles=None, crs="EPSG4326")
    chart.default_js, chart.default_css = view["assets"]["js"], view["assets"]["css"]
    chart.fit_bounds(bounds)
    if view["land"]:
        folium.GeoJson(view["land"]["collection"], name="Cached land",
                       style_function=lambda _: {"color": "#a6aca3", "weight": 1,
                                                 "fillColor": "#d9dfd4", "fillOpacity": 1}).add_to(chart)
    folium.Marker([(south + north) / 2, (west + east) / 2],
                  icon=folium.DivIcon(html='<span style="white-space:nowrap;color:#386078">Black Sea</span>')).add_to(chart)
    if view["footprint"] and step["key"] == "scene":
        footprint = view["footprint"]
        folium.GeoJson(footprint["geometry"], name=footprint["label"],
                       style_function=lambda _: {"color": "#167d9a", "weight": 3, "fillOpacity": 0.12},
                       tooltip=escape(f"{footprint['label']} · {footprint['source']}")).add_to(chart)
    if step["radar"] and view["overlay"]:
        folium.raster_layers.ImageOverlay(image=image_uri(view["overlay"]["image"]),
                                         bounds=view["overlay"]["bounds"], name="Radar quicklook",
                                         opacity=0.8).add_to(chart)
    if step["infrastructure"]:
        for name, color in (("cables", "#167d9a"), ("pipelines", "#855925")):
            collection = view["context"][name]
            if collection["features"]:
                folium.GeoJson(collection, name=name.title(),
                               style_function=lambda feature, color=color: {
                                   "color": color, "weight": 3, "fillOpacity": 0,
                                   "dashArray": "6 5" if feature["properties"].get("placeholder") else None},
                               tooltip=folium.GeoJsonTooltip(fields=["display_name"], labels=False)).add_to(chart)
    for feature in step["ships"]["features"]:
        if not feature.get("geometry") or feature["geometry"]["type"] != "Point":
            continue
        props = feature.get("properties") or {}
        lon, lat = feature["geometry"]["coordinates"][:2]
        category = props.get("category", "vessel candidate")
        color = (app_data.ship_color(props, True) if step["key"] == "risk" else
                 view["settings"]["match"]["colours"].get(category, "#e7b340") if step["key"] == "ais" else "#e7b340")
        tooltip = f"{category} · {step['ship_source']}"
        folium.CircleMarker([lat, lon], radius=7, color=color, fill=True, fill_opacity=0.9,
                            tooltip=escape(tooltip)).add_to(chart)
    if step["show_ais"]:
        for row in view["ais"]:
            label = "Matched AIS" if row["matched"] else "Unmatched AIS" if row["matched"] is False else "Matching unavailable"
            folium.CircleMarker([row["lat"], row["lon"]], radius=5, color="#325cbd",
                                fill=row["matched"] is not False, fill_opacity=0.6,
                                tooltip=f"{label} · ais_at_scene.parquet").add_to(chart)
    return chart


def set_demo_step(index):
    st.session_state.demo_step = index


def demo_main(options):
    st.title("Maris · From radar to review")
    root = os.environ.get("MARIS_DATA")
    if not root:
        st.info("Set MARIS_DATA to the prepared shared data directory.")
        return
    try:
        choices = [item["scene_id"] for item in app_data.discover_scenes(root)]
        if not choices:
            st.info("No cached scene runs available.")
            return
        if options.scene and options.scene not in choices:
            st.error("Requested scene has no cached run. Prepare it before the pitch.")
            return
        scene = st.selectbox("Scene", choices, index=choices.index(options.scene) if options.scene else 0)
        view = app_data.load_demo_view(root, scene)
    except (OSError, ValueError, KeyError) as error:
        st.error(f"Cannot read cached demo: {error}")
        return
    if st.session_state.get("demo_scene") != scene:
        st.session_state.demo_scene = scene
        st.session_state.demo_step = 0
    index = st.session_state.demo_step
    step = view["steps"][index]
    st.subheader(f"{index + 1} / {len(view['steps'])} · {step['title']}")
    st.caption(step["caption"])
    if view["metadata_source"]:
        st.markdown(f'<span title="{escape(view["metadata_source"])}">{escape(view["scene_label"])}</span>', unsafe_allow_html=True)
    else:
        st.info("Scene time and source summary unavailable.")
    columns = st.columns(len(step["metrics"])) if step["metrics"] else []
    for column, metric in zip(columns, step["metrics"]):
        column.metric(metric["label"], metric["value"], help=metric["source"])
    if step["key"] != "scene" and not step["metrics"]:
        st.info("Summary counts unavailable for this step.")
    if not step["available"]:
        st.warning("Cached evidence unavailable for this step; prepare the complete run before the pitch.")
    for warning in view["warnings"]:
        st.warning(warning)
    if step["radar"] and view["overlay"] is None:
        st.info("Radar quicklook unavailable; run the preparation command before the pitch.")
    if step["key"] == "ais":
        st.caption("Radar categories use the matching colours; blue circles show received AIS, hollow when unmatched.")
        if not view["ais"]:
            st.info("No cached AIS positions available.")
    if step["infrastructure"]:
        st.caption("Ships: green low · amber medium · red high · grey unscored. Routes labelled placeholder are illustrative.")
        for name in ("cables", "pipelines"):
            if not view["context"][name]["features"]:
                st.info(f"No cached {name} features.")
            elif any(f["properties"].get("placeholder") for f in view["context"][name]["features"]):
                st.warning(f"{name.title()}: placeholder routes.")
    if step["key"] == "alert":
        alert = step["alert"]
        if alert:
            st.markdown("**Top risk candidate · reasons fallback**" if alert["fallback"] else "**Top drafted review alert**")
            text = alert["text"]
            if isinstance(text, list):
                text = "; ".join(map(str, text))
            st.markdown(f'<div title="{escape(alert["text_source"])}" style="white-space:pre-wrap">{escape(str(text))}</div>', unsafe_allow_html=True)
            if alert["chip"]:
                st.markdown(f'<img alt="Radar chip" title="{escape(alert["chip_source"])}" style="width:256px;image-rendering:pixelated" src="{image_uri(alert["chip"])}">', unsafe_allow_html=True)
            else:
                st.info("Radar chip unavailable in the cached alert.")
            st.caption(f"Evidence: {alert['source']} · Candidate for human review.")
    else:
        st_folium(build_demo_map(view, step), key=f"demo-{scene}-{step['key']}", height=480,
                  use_container_width=True, returned_objects=[])
        st.caption(view["land"]["attribution"] if view["land"] else "Plain offline map · cached land basemap unavailable.")
        if step["key"] == "scene" and view["footprint"]:
            st.caption(f"{view['footprint']['label']} · {view['footprint']['source']}")
    back, next_button = st.columns(2)
    back.button("Back", disabled=index == 0, on_click=set_demo_step, args=(index - 1,))
    next_button.button("Next", disabled=index == len(view["steps"]) - 1, on_click=set_demo_step, args=(index + 1,))


def main(argv=None):
    st.set_page_config(page_title="Maris · Black Sea replay", layout="wide")
    options = app_data.demo_options(argv)
    if options.demo:
        demo_main(options)
        return
    st.title("Maris · Black Sea replay")
    st.caption("Cached satellite and AIS observations · green low / amber medium / red high / grey unscored")
    root = os.environ.get("MARIS_DATA")
    if not root:
        st.info("Set MARIS_DATA to the prepared shared data directory.")
        return
    try:
        scenes = app_data.discover_scenes(root)
        if not scenes:
            st.info("No cached scene runs available.")
            return
        choices = [item["scene_id"] for item in scenes]
        risk_scenes = {item["scene_id"] for item in scenes if item["has_risk"]}
        scene = st.selectbox("Scene", choices, format_func=lambda value: value + (" · risk ready" if value in risk_scenes else " · partial"))
        view = app_data.load_view(root, scene)
    except (OSError, ValueError, KeyError) as error:
        st.error(f"Cannot read cached scene: {error}")
        return
    st.markdown(f"**{view['utc']}** · {view['local']} ({view['timezone']})")
    counts = view["category_counts"]
    if counts:
        columns = st.columns(len(counts))
        for column, (category, count) in zip(columns, counts.items()):
            column.metric(category.replace("_", " "), count)
        st.caption("Category counts: match.summary.json")
    else:
        st.info("Category counts unavailable: no category counts in match.summary.json.")
    st.caption(f"Ships: {view['source'] or 'no cached ship file'} · Missing steps: {', '.join(view['missing']) or 'none'}")
    for warning in view["warnings"]:
        st.warning(warning)
    if view["overlay"] is None:
        st.info("Radar overlay unavailable; prepare it before the replay.")
    st.caption("Context routes labelled placeholder are illustrative. Empty EEZ layers contain no invented boundaries. AIS hollow circles are unmatched; click a ship for its chip, reasons and draft alerts.")
    st_folium(build_map(view), key=scene, height=650, use_container_width=True, returned_objects=[])


if __name__ == "__main__":
    main()
