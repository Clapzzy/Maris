"""Maris pitch replay. Run with: streamlit run app.py."""

from __future__ import annotations

import base64
from html import escape
import os
import re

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


def route_credits(context):
    """Credit each source once per displayed route layer."""
    def plain(value):
        return re.sub(r"([\\`*_\[\]<>])", r"\\\1", str(value))

    captions = []
    for layer in ("cables", "pipelines"):
        credits = set()
        for feature in context[layer]["features"]:
            props = feature["properties"]
            if props.get("placeholder"):
                credits.add("illustrative route")
                continue
            credit = props.get("attribution") or props.get("source")
            if not credit:
                continue
            if props.get("source") == "TeleGeography Submarine Cable Map":
                credits.add("Cable routes © TeleGeography Submarine Cable Map (CC BY-NC-SA 3.0), schematic")
                continue
            if credit == "© OpenStreetMap contributors":
                credit = f"[{credit}](https://www.openstreetmap.org/copyright)"
            else:
                credit = plain(credit)
            licence = props.get("licence")
            if licence:
                licence = plain(licence)
                url = props.get("licence_url")
                if url in ("https://opendatacommons.org/licenses/odbl/1-0/",
                           "https://creativecommons.org/licenses/by/4.0/"):
                    licence = f"[{licence}]({url})"
                credit += f" ({licence})"
            credits.add(credit)
        if credits:
            captions.append(f"{layer.title()} · " + ", ".join(sorted(credits)))
    return captions


def detail_html(detail):
    def text(value):
        return escape(str(value))

    length = f"{detail['length_m']:.0f} m" if detail["length_m"] is not None else "unknown"
    reasons = app_data.display_measurements(detail["reasons"])
    if isinstance(reasons, list):
        reasons = "; ".join(map(str, reasons))
    html = (f"<b>{text(detail['id'])}</b><br>Category: {text('Unverified (no AIS coverage)' if detail['category'] == 'no_ais_coverage' else detail['category'])}"
            f"<br>MMSI: {text(detail['mmsi'])}<br>Length: {text(length)}"
            f"<p>{text(reasons)}</p>")
    html += (f'<img alt="Radar chip" width="160" src="{image_uri(detail["chip"])}">'
             if detail["chip"] else "<p>Radar chip unavailable</p>")
    html += "<h4>Draft alerts</h4>" + ("".join(f"<p>{text(app_data.display_measurements(alert))}</p>" for alert in detail["alerts"])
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
    palette = view["settings"]["demo"]["palette"]
    west, south, east, north = view["settings"]["aoi"]["bbox"]
    bounds = [[south, west], [north, east]]
    if step["key"] != "scene":
        bounds = view["focus_bounds"]
    chart = folium.Map(location=[(south + north) / 2, (west + east) / 2],
                       tiles=None, crs="EPSG4326", attribution_control=False)
    chart.default_js, chart.default_css = view["assets"]["js"], view["assets"]["css"]
    chart.fit_bounds(bounds)
    if view["land"]:
        folium.GeoJson(view["land"]["collection"], name="Cached land",
                       style_function=lambda _: {"color": palette["muted"], "weight": 1,
                                                 "fillColor": palette["land"], "fillOpacity": 1}).add_to(chart)
    folium.Marker([(south + north) / 2, (west + east) / 2],
                  icon=folium.DivIcon(html=f'<span style="white-space:nowrap;color:{palette["muted"]}">Black Sea</span>')).add_to(chart)
    if view["footprint"] and step["key"] == "scene":
        footprint = view["footprint"]
        folium.GeoJson(footprint["geometry"], name=footprint["label"],
                       style_function=lambda _: {"color": palette["ink"], "weight": 2, "fillOpacity": 0.08},
                       tooltip=escape(f"{footprint['label']} · {footprint['source']}")).add_to(chart)
    if step["radar"] and view["overlay"]:
        folium.raster_layers.ImageOverlay(image=image_uri(view["overlay"]["image"]),
                                         bounds=view["overlay"]["bounds"], name="Radar quicklook",
                                         opacity=0.8).add_to(chart)
    if step["infrastructure"]:
        for name, color in (("cables", palette["ink"]), ("pipelines", palette["muted"])):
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
        color = (palette.get(str(props.get("level", "")).lower(), palette["muted"]) if step["key"] == "risk" else
                 palette.get(category, palette["ink"]) if step["key"] == "ais" else palette["ink"])
        label = "Unverified (no AIS coverage)" if category == "no_ais_coverage" else category
        tooltip = f"{label} · {step['ship_source']}"
        folium.CircleMarker([lat, lon], radius=7, color=color, fill=True, fill_opacity=0.9,
                            tooltip=escape(tooltip)).add_to(chart)
    if step["show_ais"]:
        for row in view["ais"]:
            label = "Matched AIS" if row["matched"] else "Unmatched AIS" if row["matched"] is False else "Matching unavailable"
            folium.CircleMarker([row["lat"], row["lon"]], radius=5, color=palette["muted"],
                                fill=row["matched"] is not False, fill_opacity=0.6,
                                tooltip=f"{label} · ais_at_scene.parquet").add_to(chart)
    return chart


def radar_chip_html(alert, width=320):
    """Explicit dimensions override the browser's native-size image styling."""
    markup = (f'<div style="width:{width}px;max-width:100%">'
              f'<img alt="Radar chip" title="{escape(alert["chip_source"] or "Cached radar chip")}" '
              f'width="{width}" height="{width}" '
              f'style="display:block;width:{width}px!important;height:{width}px!important;'
              'image-rendering:crisp-edges;image-rendering:pixelated" '
              f'src="{image_uri(alert.get("display_chip") or alert["chip"])}">')
    scale = alert["chip_display"]
    if scale and not scale["embedded_scale"]:
        markup += (f'<div style="width:{scale["scale_fraction"] * 100:g}%;border-bottom:3px solid;'
                   'border-left:1px solid;border-right:1px solid;margin-top:8px;white-space:nowrap">'
                   f'{scale["scale_bar_m"]:g} m</div>')
    elif scale:
        markup += f'<small>{scale["scale_bar_m"]:g} m scale embedded in chip</small>'
    else:
        markup += '<small>Scale unavailable in cached chip metadata</small>'
    return markup + '</div>'


def alert_position_text(alert):
    position = alert["position"]
    location = (f"{position[1]:.5f}° latitude, {position[0]:.5f}° longitude"
                if position else "Position unavailable in cached record")
    return f"{alert['id']} · {alert['position_source']} · {location} · {alert['acquisition_time']}"


def demo_style(palette):
    st.html(f"""<style>
    [data-testid="stAppViewContainer"], [data-testid="stHeader"] {{background:{palette['paper']};color:{palette['ink']};}}
    .block-container {{max-width:1200px;padding-top:2.5rem;padding-bottom:2rem;}}
    h1,h2,h3 {{font-family:Georgia,'Times New Roman',serif;font-weight:500;letter-spacing:-.025em;}}
    h1 {{border-top:3px solid {palette['ink']};padding-top:1rem;}}
    [data-testid="stMetric"] {{border-top:1px solid {palette['land']};padding-top:.5rem;}}
    [data-testid="stMetricLabel"] p {{white-space:normal;overflow:visible;text-overflow:clip;}}
    [data-testid="stCaptionContainer"] {{color:{palette['muted']};}}
    .stButton button {{border-radius:2px;border-color:{palette['muted']};color:{palette['ink']};}}
    .stButton button:hover {{border-color:{palette['high']};color:{palette['high']};}}
    </style>""")


def set_demo_step(index):
    st.session_state.demo_step = index


def show_summary_only(root, scene):
    st.subheader("Cached summary only")
    try:
        counts = app_data.replay_summary_counts(root, scene)
    except (OSError, ValueError):
        counts = {}
    if all(value is None for value in counts.values()):
        st.info("Verified aggregate counts are unavailable for this scene.")
        return
    for column, (label, value) in zip(st.columns(len(counts)), counts.items()):
        source = "alerts.summary.json" if label == "Drafted alerts" else "match.summary.json"
        column.metric(label, value if value is not None else "Unavailable", help=source)


def demo_main(options):
    st.title("Maris · From radar to review")
    root = os.environ.get("MARIS_DATA")
    if not root:
        st.info("Set MARIS_DATA to the prepared shared data directory.")
        return
    scene_root = None
    try:
        choices = [item["scene_id"] for item in app_data.discover_scenes(root)]
        if not choices:
            st.info("No cached scene runs available.")
            return
        if options.scene and options.scene not in choices:
            st.error("Requested scene has no cached run. Prepare it before the pitch.")
            return
        scene = st.selectbox("Scene", choices, index=choices.index(options.scene) if options.scene else 0)
        scene_root = app_data.select_detector(root, scene)
        view = app_data.load_demo_view(scene_root, scene)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        st.error(f"Cannot read cached demo: {error}")
        if scene_root is not None:
            show_summary_only(scene_root, scene)
        return
    if st.session_state.get("demo_scene") != scene:
        st.session_state.demo_scene = scene
        st.session_state.demo_step = 0
    demo_style(view["settings"]["demo"]["palette"])
    index = st.session_state.demo_step
    step = view["steps"][index]
    title, caption = step["title"], step["caption"]
    captions = view["settings"]["demo"]["captions"]
    coverage = view["summaries"].get("match", {}).get("coverage") or {}
    no_reception = coverage.get("archive_present") is True and coverage.get("reports") == 0
    if step["key"] == "ais" and no_reception:
        caption = captions["ais_no_reception"]
    if step["key"] == "alert" and (step["alert"] is None or step["alert"]["fallback"]):
        title = "Candidate for review" if step["alert"] else "Review evidence"
        confirmed_empty = view["summaries"].get("alerts", {}).get("count") == 0
        caption = captions["alert_none" if confirmed_empty else "alert_unavailable"]
    st.subheader(f"{index + 1} / {len(view['steps'])} · {title}")
    st.caption(caption)
    if view["metadata_source"]:
        st.markdown(f'<span title="{escape(view["metadata_source"])}">{escape(view["scene_label"])}</span>', unsafe_allow_html=True)
    else:
        st.info("Scene time and source summary unavailable.")
    for offset in range(0, len(step["metrics"]), 3):
        metrics = step["metrics"][offset:offset + 3]
        for column, metric in zip(st.columns(len(metrics)), metrics):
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
        st.caption("Radar categories use the matching colours; grey circles show received AIS, hollow when unmatched.")
        if not view["ais"] and not no_reception:
            st.info("No cached AIS positions available.")
    if step["infrastructure"]:
        st.caption("Ships: charcoal low · warm medium · rust high · grey unscored.")
        for credit in route_credits(view["context"]):
            st.caption(credit)
        for name in ("cables", "pipelines"):
            if not view["context"][name]["features"]:
                st.info(f"No cached {name} features.")
            elif any(f["properties"].get("placeholder") for f in view["context"][name]["features"]):
                st.warning(f"{name.title()}: placeholder routes.")
    if step["key"] == "alert":
        alert = step["alert"]
        if alert:
            st.markdown("**Top risk candidate · reasons fallback**" if alert["fallback"] else "**Top drafted review alert**")
            st.caption(alert_position_text(alert))
            text = app_data.display_measurements(alert["text"])
            if isinstance(text, list):
                text = "; ".join(map(str, text))
            st.markdown(f'<div title="{escape(alert["text_source"])}" style="white-space:pre-wrap">{escape(str(text))}</div>', unsafe_allow_html=True)
            if alert["chip"]:
                st.markdown(radar_chip_html(alert), unsafe_allow_html=True)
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
    scene_root = None
    try:
        scenes = app_data.discover_scenes(root)
        if not scenes:
            st.info("No cached scene runs available.")
            return
        choices = [item["scene_id"] for item in scenes]
        risk_scenes = {item["scene_id"] for item in scenes if item["has_risk"]}
        scene = st.selectbox("Scene", choices, format_func=lambda value: value + (" · risk ready" if value in risk_scenes else " · partial"))
        scene_root = app_data.select_detector(root, scene)
        view = app_data.load_view(scene_root, scene)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        st.error(f"Cannot read cached scene: {error}")
        if scene_root is not None:
            show_summary_only(scene_root, scene)
        return
    st.markdown(f"**{view['utc']}** · {view['local']} ({view['timezone']})")
    counts = view["category_counts"]
    if counts:
        columns = st.columns(len(counts))
        for column, (category, count) in zip(columns, counts.items()):
            column.metric("Unverified (no AIS coverage)" if category == "no_ais_coverage" else category.replace("_", " "), count)
        st.caption("Category counts: match.summary.json")
    else:
        st.info("Category counts unavailable: no category counts in match.summary.json.")
    st.caption(f"Ships: {view['source'] or 'no cached ship file'} · Missing steps: {', '.join(view['missing']) or 'none'}")
    for warning in view["warnings"]:
        st.warning(warning)
    if view["overlay"] is None:
        st.info("Radar overlay unavailable; prepare it before the replay.")
    st.caption("Empty EEZ layers contain no invented boundaries. AIS hollow circles are unmatched; click a ship for its chip, reasons and draft alerts.")
    st_folium(build_map(view), key=scene, height=650, use_container_width=True, returned_objects=[])
    for credit in route_credits(view["context"]):
        st.caption(credit)


if __name__ == "__main__":
    main()
