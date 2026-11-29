'use strict';

const steps = [
  ['The radar scene', 'A Sentinel-1 pass over the Black Sea, with its acquisition time and scene footprint.'],
  ['Radar detections', 'Radar echoes locate vessels within the scene. Select a vessel to inspect it.'],
  ['Compare with AIS', 'Compare radar evidence with received AIS broadcasts. Reception gaps are kept visible.'],
  ['Infrastructure and risk', 'Distance to cables and pipelines helps prioritise vessels for analyst review.'],
  ['Draft for review', 'Inspect the selected vessel, its radar chip and the recorded reasons behind its score.'],
];
const $ = id => document.getElementById(id);
const unavailable = 'not available';
const present = value => value !== null && value !== undefined && value !== '';
const number = value => typeof value === 'number' && Number.isFinite(value);
const valueText = value => present(value) ? String(value) : unavailable;
const fixed = (value, digits, unit = '') => number(value) ? `${value.toFixed(digits)}${unit}` : unavailable;
const lengthText = value => number(value) ? `${Math.round(value)} m` : unavailable;
const pointsText = value => number(value) ? `${value} ${value === 1 ? 'point' : 'points'}` : unavailable;
const distanceText = nearest => number(nearest?.distance_m) ? fixed(nearest.distance_m / 1000, 1, ' km') : unavailable;
const color = name => getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();
const node = (tag, text, className) => {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = valueText(text);
  if (className) element.className = className;
  return element;
};
const state = {scene: null, step: 1, ship: null, document: null, ships: [], labels: {}, generation: 0, basemap: null};
const map = L.map('map', {zoomControl: true, attributionControl: true, fadeAnimation: false}).setView([43.3, 33.5], 5);
map.attributionControl.setPrefix(false);
L.control.scale({imperial: false}).addTo(map);
map.createPane('fallback-land').style.zIndex = 190;
const landLayer = L.featureGroup().addTo(map);
const footprintLayer = L.featureGroup().addTo(map);
const routeLayer = L.featureGroup().addTo(map);
const distanceLayer = L.featureGroup().addTo(map);
const shipLayer = L.featureGroup().addTo(map);
const markers = new Map();

function renderLand(land) {
  landLayer.clearLayers();
  $('map').classList.toggle('with-land', Boolean(land));
  if (land) {
    L.geoJSON(land.collection, {pane: 'fallback-land', interactive: false,
      style: {fillColor: color('map-land'), color: color('map-coast'), weight: .7, fillOpacity: 1}}).addTo(landLayer);
  }
  if (!state.basemap) {
    $('basemap-note').textContent = land ? `Plain offline map · ${land.attribution}` : 'Plain offline map · no cached basemap imagery available.';
    $('basemap-credit').textContent = land ? ` · Basemap: ${land.attribution}` : '';
  }
}

async function read(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`Could not read cached file (${response.status}): ${url}`);
  return response.json();
}

function parseLocation() {
  const query = new URLSearchParams(location.search);
  const candidate = Number(query.get('step') || 1);
  return {scene: query.get('scene'), step: Number.isInteger(candidate) ? Math.max(1, Math.min(5, candidate)) : 1,
    ship: query.get('ship')};
}

function writeLocation(replace = false) {
  const query = new URLSearchParams({scene: state.scene, step: state.step});
  if (state.ship) query.set('ship', state.ship);
  history[replace ? 'replaceState' : 'pushState']({}, '', `?${query}`);
}

function aisText(ship) {
  if (ship.ais_status === 'matched') {
    return `${valueText(ship.ais?.name)} · ${fixed(ship.ais?.speed_knots, 1, ' kn')}`;
  }
  return ship.ais_status === 'no_ais_coverage' ? 'No AIS coverage' : 'No matching AIS broadcast';
}

function nearestText(ship) {
  const nearest = ship.nearest_infrastructure;
  if (!nearest) return unavailable;
  return `${valueText(nearest.name)} · ${distanceText(nearest)}${nearest.placeholder ? ' (approximate)' : ''}`;
}

function renderStats() {
  const counts = state.document.counts || {};
  let values;
  if (state.step === 1) {
    values = [['Satellite', state.document.scene?.satellite],
      ['Acquisition (UTC)', state.document.acquisition_time],
      ['Sea area', fixed(state.document.scene?.sea_area_km2, 1, ' km²')]];
  } else if (state.step === 2) {
    values = [['Radar detections', counts.detections], ['Matched AIS', counts.matched], ['Radar only', counts.radar_only]];
  } else if (state.step === 3) {
    values = [['Matched AIS', counts.matched], ['No AIS coverage', counts.no_ais_coverage], ['AIS position mismatch', counts.ais_mismatch]];
  } else {
    // counts is the real-only aggregate produced offline; examples are never added.
    values = [['Low risk', counts.low], ['Medium risk', counts.medium], ['High risk', counts.high]];
  }
  $('stats').replaceChildren(...values.map(([label, value]) => {
    const item = node('div', undefined, 'stat');
    item.append(node('strong', value), node('span', label));
    return item;
  }));
}

function renderCards() {
  $('card-count').textContent = `(${state.ships.length})`;
  $('cards').replaceChildren(...state.ships.map(ship => {
    const card = node('button', undefined, 'vessel-card');
    card.type = 'button';
    card.dataset.shipId = ship.id;
    card.dataset.risk = ship.risk_level;
    card.setAttribute('aria-pressed', String(ship.id === state.ship));
    const heading = node('span', undefined, 'card-heading');
    heading.append(node('strong', `Vessel ${valueText(ship.display_number)}`),
      node('span', `${valueText(ship.risk_level)} risk`, 'risk-badge'));
    card.append(heading, node('p', nearestText(ship)), node('p', aisText(ship)),
      node('p', `${lengthText(ship.length_m)} · ${valueText(ship.type_label)}`, 'muted'));
    card.addEventListener('click', () => selectShip(ship.id));
    return card;
  }));
}

function renderMap() {
  footprintLayer.clearLayers(); routeLayer.clearLayers(); distanceLayer.clearLayers(); shipLayer.clearLayers(); markers.clear();
  if (state.document.scene?.footprint) {
    L.geoJSON(state.document.scene.footprint, {interactive: false, style: {
      color: color('footprint'), weight: 1.5, fillOpacity: .05, dashArray: '5 5',
    }}).addTo(footprintLayer);
  }
  const approximate = new Set();
  const labelled = new Set();
  for (const route of state.document.context_lines || []) {
    const approx = route.placeholder || route.approximate;
    if (approx) approximate.add(valueText(route.name));
    if (state.step < 4 || !route.geometry) continue;
    const name = `${valueText(route.name)}${approx ? ' (approximate)' : ''}`;
    const layer = L.geoJSON(route.geometry, {style: {color: color(route.kind === 'cable' ? 'cable' : 'pipeline'),
      weight: 2.5, dashArray: approx || route.kind === 'pipeline' ? '8 6' : undefined}}).addTo(routeLayer);
    layer.bindTooltip(node('span', name));
    if (!labelled.has(route.name)) {
      layer.bindTooltip(node('span', name), {permanent: true, className: 'route-label', direction: 'center'});
      labelled.add(route.name);
    }
  }
  $('route-note').textContent = state.step >= 4 && approximate.size ? `Approximate routes (dashed): ${[...approximate].join(', ')}. Distances follow the supplied routes.` : '';
  for (const [index, ship] of state.ships.entries()) {
    if (number(ship.lat) && number(ship.lon)) {
      const marker = L.circleMarker([ship.lat, ship.lon], {radius: ship.id === state.ship ? 9 : 6,
        color: ship.id === state.ship ? color('ink') : color(`risk-${ship.risk_level}`),
        fillColor: color(`risk-${ship.risk_level}`), weight: ship.id === state.ship ? 3 : 1.5,
        className: 'ship-dot'}).addTo(shipLayer);
      marker.bindTooltip(node('span', `Vessel ${valueText(ship.display_number)} · ${valueText(ship.risk_level)} risk`));
      marker.on('click', () => selectShip(ship.id));
      const element = marker.getElement();
      element.dataset.shipId = ship.id;
      element.setAttribute('role', 'button'); element.setAttribute('tabindex', '0');
      element.setAttribute('aria-label', `Select vessel ${valueText(ship.display_number)}`);
      element.addEventListener('keydown', event => {
        if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); selectShip(ship.id); }
      });
      markers.set(ship.id, marker);
    }
    const nearest = ship.nearest_infrastructure;
    if (state.step >= 4 && (state.step === 4 || ship.id === state.ship) && nearest?.line) {
      const line = L.polyline(nearest.line.map(([lon, lat]) => [lat, lon]), {
        color: color('distance'), weight: ship.id === state.ship ? 2.3 : 1.3, dashArray: nearest.placeholder ? '3 4' : undefined,
        className: 'distance-line',
      }).addTo(distanceLayer);
      // Spread labels along neighbouring connectors so clustered ships remain readable.
      const fraction = state.step === 5 ? .5 : .2 + .6 * ((index % 9) / Math.min(8, Math.max(1, state.ships.length - 1)));
      const [start, end] = line.getLatLngs().map(point => map.project(point));
      const position = map.unproject(start.multiplyBy(1 - fraction).add(end.multiplyBy(fraction)));
      L.tooltip({permanent: true, direction: 'center', className: `distance-label${ship.id === state.ship ? ' selected-distance' : ''}`})
        .setLatLng(position).setContent(node('span', distanceText(nearest))).addTo(distanceLayer);
      line.getElement().dataset.shipId = ship.id;
    }
  }
}

function fitMap() {
  let bounds;
  if (state.step === 1 && footprintLayer.getBounds().isValid()) bounds = footprintLayer.getBounds();
  else if (shipLayer.getBounds().isValid()) bounds = shipLayer.getBounds();
  else if (footprintLayer.getBounds().isValid()) bounds = footprintLayer.getBounds();
  if (state.step === 4 && distanceLayer.getBounds().isValid()) bounds = bounds ? bounds.extend(distanceLayer.getBounds()) : distanceLayer.getBounds();
  if (bounds) map.fitBounds(bounds, {padding: [35, 35], maxZoom: state.step === 1 ? 9 : 12, animate: false});
}

function renderDetail() {
  const detail = $('detail'); detail.hidden = state.step !== 5;
  detail.replaceChildren();
  if (state.step !== 5) return;
  const ship = state.ships.find(item => item.id === state.ship);
  if (!ship) { detail.append(node('p', unavailable)); return; }
  const position = number(ship.lat) && number(ship.lon) ? `${ship.lat.toFixed(5)}°, ${ship.lon.toFixed(5)}°` : unavailable;
  const heading = `Vessel ${valueText(ship.display_number)} · ${valueText(ship.risk_level)} risk · ${nearestText(ship)}`;
  detail.append(node('p', pointsText(ship.total_points), 'eyebrow'), node('h2', heading));
  const grid = node('div', undefined, 'detail-grid');
  const facts = node('section'); facts.append(node('h3', 'Facts'));
  const table = node('table');
  const matched = ship.ais_status === 'matched';
  for (const [label, value] of [['Position (lat, lon)', position], ['Seen (UTC)', ship.acquisition_time || state.document.acquisition_time],
    ['Length', lengthText(ship.length_m)], ['Type', ship.type_label], ['AIS', aisText(ship)],
    ['MMSI', matched ? ship.ais?.mmsi : null], ['Course', matched ? fixed(ship.ais?.course_degrees, 1, '°') : null],
    ['Nearest infrastructure', nearestText(ship)]]) {
    const row = node('tr'); const header = node('th', label); header.scope = 'row';
    row.append(header, node('td', value)); table.append(row);
  }
  facts.append(table);
  const reasons = node('section');
  const rank = state.ships.indexOf(ship) + 1;
  reasons.append(node('h3', rank === 1 ? 'Why it ranks first' : `Why it ranks #${rank}`));
  const terms = [...(ship.reasons || []), ...(ship.context || [])];
  if (!terms.length) reasons.append(node('p', unavailable));
  for (const term of terms) {
    const row = node('div', undefined, 'reason-row');
    row.append(node('span', state.labels[term.label] || term.label),
      node('strong', number(term.points) ? `${term.points > 0 ? '+' : ''}${term.points}` : unavailable));
    reasons.append(row);
  }
  const total = node('div', undefined, 'reason-row total');
  total.append(node('span', 'Total'), node('strong', pointsText(ship.total_points))); reasons.append(total);
  const chip = node('section'); chip.append(node('h3', 'Radar chip'));
  if (ship.chip_image_path) {
    const image = node('img', undefined, 'chip'); image.alt = `Radar chip for vessel ${valueText(ship.display_number)}`;
    image.src = `/data/runs/${encodeURIComponent(state.scene)}/${ship.chip_image_path.split('/').map(encodeURIComponent).join('/')}`;
    image.addEventListener('error', () => image.replaceWith(node('p', unavailable)), {once: true});
    chip.append(image);
  } else chip.append(node('p', unavailable));
  grid.append(facts, reasons, chip); detail.append(grid);
}

function renderStep(fit = true) {
  const [title, description] = steps[state.step - 1];
  $('step-number').textContent = `${state.step} / 5`; $('step-title').textContent = title;
  $('step-description').textContent = description;
  document.querySelectorAll('.step-dot').forEach((dot, index) => {
    if (index + 1 === state.step) dot.setAttribute('aria-current', 'step'); else dot.removeAttribute('aria-current');
  });
  $('back').disabled = state.step === 1; $('next').disabled = state.step === 5;
  const workspace = document.querySelector('.workspace');
  // Keep the evidence visible immediately when the analyst reaches step five.
  if (state.step === 5) workspace.before($('detail')); else workspace.after($('detail'));
  renderStats(); renderMap(); renderDetail();
  if (fit) fitMap();
}

function selectShip(id, navigate = true) {
  const ship = state.ships.find(item => item.id === id);
  if (!ship) return;
  state.ship = ship.id;
  document.querySelectorAll('.vessel-card').forEach(card => card.setAttribute('aria-pressed', String(card.dataset.shipId === id)));
  for (const [ident, marker] of markers) marker.setStyle({radius: ident === id ? 9 : 6,
    color: ident === id ? color('ink') : color(`risk-${state.ships.find(s => s.id === ident).risk_level}`), weight: ident === id ? 3 : 1.5});
  if (state.step >= 4) renderMap();
  if (state.step === 5) renderDetail();
  if (number(ship.lat) && number(ship.lon)) map.panTo([ship.lat, ship.lon], {animate: false});
  const card = $('cards').querySelector(`[data-ship-id="${CSS.escape(id)}"]`);
  if (card) {
    const bounds = card.getBoundingClientRect(); const list = $('cards').getBoundingClientRect();
    if (bounds.top < list.top) $('cards').scrollTop += bounds.top - list.top;
    else if (bounds.bottom > list.bottom) $('cards').scrollTop += bounds.bottom - list.bottom;
  }
  if (navigate) writeLocation();
}

async function loadScene(scene, step, requestedShip, navigate = true) {
  const generation = ++state.generation;
  $('message').hidden = false; $('message').textContent = 'Loading cached scene…';
  const [document, land] = await Promise.all([read(`/data/runs/${encodeURIComponent(scene)}/ships.json`),
    read(`/api/land?scene=${encodeURIComponent(scene)}`)]);
  if (generation !== state.generation) return;
  if (document.scene_id !== scene) throw new Error('The cached scene identity does not match the selected scene.');
  state.scene = scene; state.step = step; state.document = document;
  state.ships = [...(document.ships || [])].sort((a, b) =>
    (b.total_points ?? -Infinity) - (a.total_points ?? -Infinity) || (a.display_number ?? Infinity) - (b.display_number ?? Infinity));
  state.ship = state.ships.find(s => s.id === requestedShip || String(s.display_number) === requestedShip)?.id || state.ships[0]?.id || null;
  renderLand(land);
  $('scene-picker').value = scene;
  $('scene-time').textContent = `${valueText(document.scene?.satellite)} · ${valueText(document.acquisition_time)} (UTC)`;
  $('provenance').textContent = `Product: ${valueText(document.product_name || document.scene_id)} · Acquisition: ${valueText(document.acquisition_time)}`;
  $('message').hidden = state.ships.length > 0;
  $('message').textContent = 'No vessel cards are available for this scene.';
  renderCards(); renderStep();
  if (requestedShip || step === 5) selectShip(state.ship, false);
  if (navigate) writeLocation(true);
}

function changeStep(step) {
  if (!state.document) return;
  state.step = Math.max(1, Math.min(5, step)); renderStep(); writeLocation(); window.scrollTo(0, 0);
}

function showError(error) {
  $('message').hidden = false; $('message').textContent = error.message;
}

let swRegistration = null;

function updateAlertButton() {
  const btn = $('enable-alerts');
  if (!btn) return;
  if (!('Notification' in window)) {
    btn.textContent = 'Alerts Unsupported';
    btn.disabled = true;
    return;
  }
  if (Notification.permission === 'granted') {
    btn.textContent = 'Alerts Active';
  } else if (Notification.permission === 'denied') {
    btn.textContent = 'Alerts Blocked';
  } else {
    btn.textContent = 'Enable Alerts';
  }
}

function showBrowserPush(alert) {
  if (!('Notification' in window) || Notification.permission !== 'granted') return;
  if (swRegistration && swRegistration.active) {
    swRegistration.active.postMessage({type: 'SHOW_NOTIFICATION', notification: alert});
    return;
  }
  if (swRegistration && typeof swRegistration.showNotification === 'function') {
    swRegistration.showNotification(alert.title || 'Maris Maritime Alert', {
      body: alert.body || '',
      tag: alert.tag || alert.alert_id || 'maris-alert',
      requireInteraction: Boolean(alert.requireInteraction),
      silent: Boolean(alert.silent),
      data: {action_url: alert.action_url || '/'},
    }).catch(() => {});
    return;
  }
  try {
    const n = new Notification(alert.title || 'Maris Maritime Alert', {
      body: alert.body || '',
      tag: alert.tag || alert.alert_id || 'maris-alert',
      silent: Boolean(alert.silent),
    });
    n.onclick = () => { window.focus(); n.close(); };
  } catch {
    // Ignore when Notification constructor is restricted (e.g. headless/SW-only).
  }
}

function renderInAppAlert(alert) {
  const tray = $('alert-tray');
  if (!tray) return;
  tray.hidden = false;
  const risk = alert.tier_num === 3 ? 'high' : (alert.tier_num === 2 ? 'medium' : 'low');
  const toast = node('article', undefined, 'alert-toast');
  toast.dataset.risk = risk;

  const head = node('div', undefined, 'alert-toast-head');
  const titleWrap = node('div', undefined, 'alert-toast-title');
  const badge = node('span', alert.tier || 'ALERT', 'risk-badge');
  const title = node('strong', alert.title || 'Maris Maritime Alert');
  titleWrap.append(badge, title);

  const actions = node('div', undefined, 'alert-toast-actions');
  const detailsBtn = node('button', 'Details', 'alert-details-btn');
  detailsBtn.type = 'button';
  const closeBtn = node('button', 'Dismiss', 'alert-dismiss-btn');
  closeBtn.type = 'button';
  actions.append(detailsBtn, closeBtn);
  head.append(titleWrap, actions);

  const body = node('p', alert.body || '', 'alert-toast-body');
  const meta = node('p', `${valueText(alert.alert_id)} · ${valueText(alert.timestamp_utc)} · ${valueText(alert.jurisdiction)}`, 'muted alert-toast-meta');
  const details = node('pre', alert.formatted_text || JSON.stringify(alert.webhook_payload || alert, null, 2), 'code-preview alert-toast-details');
  details.hidden = true;

  detailsBtn.addEventListener('click', () => {
    details.hidden = !details.hidden;
    detailsBtn.textContent = details.hidden ? 'Details' : 'Hide';
  });
  closeBtn.addEventListener('click', () => {
    toast.remove();
    if (!tray.children.length) tray.hidden = true;
  });

  toast.append(head, body, meta, details);
  tray.prepend(toast);
}

function initNotifications() {
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js').then(reg => {
      swRegistration = reg;
    }).catch(() => {});
  }
  updateAlertButton();
  const btn = $('enable-alerts');
  if (btn) {
    btn.addEventListener('click', async () => {
      if (!('Notification' in window) || Notification.permission !== 'default') {
        updateAlertButton();
        return;
      }
      btn.disabled = true;
      try {
        await Notification.requestPermission();
      } finally {
        btn.disabled = false;
        updateAlertButton();
      }
    });
  }
  if ('EventSource' in window) {
    const stream = new EventSource('/api/notifications/stream');
    stream.addEventListener('alert', event => {
      try {
        const alert = JSON.parse(event.data);
        renderInAppAlert(alert);
        showBrowserPush(alert);
      } catch {
        // Ignore malformed event data.
      }
    });
  }
}

async function initialise() {
  initNotifications();
  steps.forEach(([title], index) => {
    const dot = node('button', undefined, 'step-dot'); dot.type = 'button';
    dot.setAttribute('aria-label', `Step ${index + 1}: ${title}`);
    dot.addEventListener('click', () => changeStep(index + 1)); $('step-dots').append(dot);
  });
  $('back').addEventListener('click', () => changeStep(state.step - 1));
  $('next').addEventListener('click', () => changeStep(state.step + 1));
  const [scenes, basemap, labels] = await Promise.all([read('/api/scenes'), read('/api/basemap'), read('/api/labels')]);
  state.labels = labels; state.basemap = basemap;
  if (basemap) {
    L.tileLayer(basemap.url, {minNativeZoom: basemap.min_zoom, maxNativeZoom: basemap.max_zoom,
      minZoom: 2, maxZoom: 18, noWrap: true, attribution: node('span', basemap.attribution).outerHTML}).addTo(map);
    $('basemap-note').textContent = `Cached basemap${present(basemap.acquisition_year) ? ` · imagery from ${basemap.acquisition_year}` : ''}; missing tiles use the plain grid.`;
    $('basemap-credit').textContent = ` · Basemap: ${basemap.attribution}${basemap.licence ? ` (${basemap.licence})` : ''}`;
  } else {
    map.attributionControl.addAttribution('Plain offline grid · © OpenStreetMap contributors (ODbL)');
    $('basemap-note').textContent = 'Plain offline map · no cached basemap imagery available.';
  }
  for (const scene of scenes) {
    const option = node('option', `${scene.scene_id.slice(-4)} · ${valueText(scene.acquisition_time)}`);
    option.value = scene.scene_id; option.title = scene.scene_id; $('scene-picker').append(option);
  }
  $('scene-picker').addEventListener('change', () => loadScene($('scene-picker').value, 1, null).catch(showError));
  if (!scenes.length) throw new Error('No cached scenes with ships.json are available.');
  const initial = parseLocation();
  if (initial.scene && !scenes.some(s => s.scene_id === initial.scene)) throw new Error('The requested scene is not available. Choose a cached scene above.');
  await loadScene(initial.scene || scenes[0].scene_id, initial.step, initial.ship);
  addEventListener('popstate', () => {
    const query = parseLocation();
    if (!scenes.some(s => s.scene_id === query.scene)) { showError(new Error('The requested scene is not available.')); return; }
    if (query.scene !== state.scene) loadScene(query.scene, query.step, query.ship, false).catch(showError);
    else {
      state.step = query.step; renderStep(); selectShip(query.ship || state.ships[0]?.id, false);
    }
  });
}

initialise().catch(showError);
