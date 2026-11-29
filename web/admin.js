'use strict';

(function () {
  const DATA = window.MARIS_ALERTS_DATA;
  const $ = id => document.getElementById(id);

  let customTitleEdited = false;
  let customBodyEdited = false;

  function selectedSignals() {
    const checked = new Set(
      Array.from(document.querySelectorAll('input[name="signal"]:checked')).map(el => el.value)
    );
    return DATA.signals.filter(s => checked.has(s.id));
  }

  function computeRisk(signals) {
    const score = Math.min(16, signals.reduce((sum, s) => sum + s.points, 0));
    const hasProximity = signals.some(s => s.proximity);
    let tierNum = 1;
    if (score >= 7 || (score >= 5 && hasProximity)) {
      tierNum = 3;
    } else if (score >= 4) {
      tierNum = 2;
    }
    const escalated = score >= 5 && score < 7 && hasProximity;
    return {score, tierNum, tier: DATA.tiers[tierNum], escalated};
  }

  function currentJurisdiction() {
    const id = $('jurisdiction-select').value;
    return DATA.jurisdictions.find(j => j.id === id) || DATA.jurisdictions[0];
  }

  function selectedRecipients() {
    return Array.from(document.querySelectorAll('input[name="recipient"]:checked')).map(el => el.value);
  }

  function selectedMultinational() {
    return Array.from(document.querySelectorAll('input[name="multinational"]:checked')).map(el => el.value);
  }

  function readVessel() {
    return {
      name: $('vessel-name').value.trim() || 'UNKNOWN VESSEL',
      mmsi: $('vessel-mmsi').value.trim() || '000000000',
      imo: $('vessel-imo').value.trim() || '0000000',
      flag: $('vessel-flag').value.trim() || 'XX',
      type: $('vessel-type').value.trim() || 'Unknown',
      length_m: Number($('vessel-length').value) || 0,
      lat: Number($('vessel-lat').value) || 0,
      lon: Number($('vessel-lon').value) || 0,
      sog: Number($('vessel-sog').value) || 0,
      cog: Number($('vessel-cog').value) || 0,
      source: $('vessel-source').value,
      infrastructure: $('vessel-infra').value.trim() || 'Subsea cable corridor',
      dist_km: Number($('vessel-dist-km').value) || 0,
      operator: $('vessel-operator').value.trim() || 'Infrastructure Operator',
      radius_nm: Number($('advisory-radius').value) || 10,
      cpa_nm: Number($('advisory-cpa').value) || 2.0,
    };
  }

  function buildFormattedAlert(templateId, risk, jur, vessel, signals, recipients) {
    const now = new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
    const sigLines = signals.length
      ? signals.map(s => `• [+${s.points}] ${s.label}: ${s.rationale}`).join('\n')
      : '• No risk signals selected.';

    if (templateId === 'D') {
      return [
        `SECURITE — NAVIGATIONAL WARNING (${jur.srr})`,
        `ISSUED BY: ${jur.navtex_station} AT ${now}`,
        `1. UNIDENTIFIED / ERRATIC VESSEL & SUBSEA INFRASTRUCTURE HAZARD`,
        `• Position: ${vessel.lat.toFixed(4)}, ${vessel.lon.toFixed(4)} (vicinity of ${vessel.infrastructure})`,
        `• Details: Vessel ${vessel.name} operating at ${vessel.sog.toFixed(1)} kn near subsea corridor. GNSS/AIS anomaly reported within ${vessel.radius_nm} NM.`,
        `2. ACTION REQUIRED: Maintain minimum safe passing distance of ${vessel.cpa_nm.toFixed(1)} NM. Report hazards to ${jur.vts_sector} on VHF Ch. 16 / Ch. ${jur.working_ch}.`,
      ].join('\n');
    }

    if (templateId === 'E') {
      return [
        `[PROXIMITY & NAVIGATION ALERT] Vessel Anomaly Within ${vessel.dist_km.toFixed(1)} km / ${vessel.radius_nm} NM`,
        `Time (UTC): ${now} | Target: ${vessel.name} (MMSI: ${vessel.mmsi}, ${vessel.length_m} m)`,
        `Position: ${vessel.lat.toFixed(4)}, ${vessel.lon.toFixed(4)} (${vessel.sog.toFixed(1)} kn / ${vessel.cog}°)`,
        `Hazard: ${signals[0]?.label || 'Anomalous vessel behavior'} near ${vessel.infrastructure}.`,
        `Bridge Precautions: Confirm true position on radar; maintain >= ${vessel.cpa_nm.toFixed(1)} NM CPA and avoid anchoring.`,
      ].join('\n');
    }

    const headerMap = {
      A: `[CRITICAL MARITIME ALERT — SCORE: ${risk.score}/16] Suspicious Vessel Activity in ${jur.srr}`,
      B: `[MARITIME ADVISORY — SCORE: ${risk.score}/16] Anomalous Vessel Behavior Detected`,
      C: `[WATCHLIST LOG — TIER 1 | SCORE: ${risk.score}/16] Minor Vessel Anomaly`,
    };

    return [
      headerMap[templateId] || headerMap.A,
      `Timestamp (UTC): ${now} | Jurisdiction: ${jur.country} (${jur.srr})`,
      `Recipients: ${recipients.join(', ') || risk.tier.recipients}`,
      `Vessel: ${vessel.name} (${vessel.flag}) | MMSI: ${vessel.mmsi} | IMO: ${vessel.imo} | ${vessel.type} (${vessel.length_m} m)`,
      `Position: ${vessel.lat.toFixed(4)}, ${vessel.lon.toFixed(4)} | ${vessel.sog.toFixed(1)} kn / ${vessel.cog}° (${vessel.source})`,
      `Nearest Asset: ${vessel.infrastructure} (${vessel.dist_km.toFixed(1)} km, Operator: ${vessel.operator})`,
      `Triggered Signals (${risk.score} pts):`,
      sigLines,
      `Action: ${risk.tier.action}`,
    ].join('\n');
  }

  function buildDefaultPushText(templateId, risk, jur, vessel, signals) {
    const topSignal = signals[0]?.label || 'Maritime anomaly';
    if (templateId === 'D') {
      return {
        title: `NAVTEX SECURITE · ${jur.country} (${jur.vts_sector})`,
        body: `Hazard near ${vessel.infrastructure} (${vessel.lat.toFixed(3)}, ${vessel.lon.toFixed(3)}). Keep ${vessel.cpa_nm} NM CPA · VHF Ch. 16/${jur.working_ch}.`,
      };
    }
    if (templateId === 'E') {
      return {
        title: `Proximity Alert · ${vessel.name} (${vessel.dist_km.toFixed(1)} km from ${vessel.infrastructure})`,
        body: `${topSignal}. Confirm target on radar, maintain ${vessel.cpa_nm} NM CPA and avoid anchoring.`,
      };
    }
    const prefix = risk.tierNum === 3 ? 'CRITICAL' : (risk.tierNum === 2 ? 'ADVISORY' : 'WATCHLIST');
    return {
      title: `[${prefix} ${risk.score}/16] ${vessel.name} · ${jur.country}`,
      body: `${topSignal} · ${vessel.dist_km.toFixed(1)} km from ${vessel.infrastructure} · ${vessel.sog.toFixed(1)} kn (${jur.srr}).`,
    };
  }

  function buildWebhookPayload(risk, jur, vessel, signals, recipients, multinational) {
    const now = new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
    return {
      alert_id: `BS-${now.slice(0, 10).replace(/-/g, '')}-DEMO`,
      severity: risk.tier.code,
      risk_score: risk.score,
      max_score: 16,
      auto_escalated: risk.escalated,
      timestamp_utc: now,
      jurisdiction: {
        country: jur.country,
        srr: jur.srr,
        recipients,
        multinational_coordination: multinational,
      },
      vessel: {
        name: vessel.name,
        mmsi: vessel.mmsi,
        imo: vessel.imo,
        flag: vessel.flag,
        type: vessel.type,
        length_m: vessel.length_m,
        detection_source: vessel.source,
        position: {lat: vessel.lat, lon: vessel.lon},
        sog_knots: vessel.sog,
        cog_deg: vessel.cog,
      },
      nearest_infrastructure: {
        name: vessel.infrastructure,
        distance_km: vessel.dist_km,
        operator: vessel.operator,
      },
      triggered_signals: signals.map(s => ({
        signal: s.id,
        points: s.points,
        detail: s.rationale,
      })),
      nearby_vessel_advisory: {
        broadcast_radius_nm: vessel.radius_nm,
        recommended_cpa_nm: vessel.cpa_nm,
        navtex_draft_required: risk.tierNum === 3,
      },
    };
  }

  function renderRecipients() {
    const jur = currentJurisdiction();
    const list = $('recipient-list');
    list.innerHTML = '';
    jur.layers.forEach((item, idx) => {
      const label = document.createElement('label');
      label.className = 'check-item';
      const input = document.createElement('input');
      input.type = 'checkbox';
      input.name = 'recipient';
      input.value = item.institution;
      input.checked = idx < 4;
      input.addEventListener('change', updatePreviews);
      const span = document.createElement('span');
      span.innerHTML = `<strong>${item.layer}:</strong> ${item.institution}`;
      label.append(input, span);
      list.append(label);
    });
    const note = $('compliance-note');
    if (jur.compliance_note) {
      note.hidden = false;
      note.textContent = jur.compliance_note;
    } else {
      note.hidden = true;
      note.textContent = '';
    }
  }

  function updatePreviews() {
    const templateId = $('template-select').value;
    const signals = selectedSignals();
    const risk = computeRisk(signals);
    const jur = currentJurisdiction();
    const vessel = readVessel();
    const recipients = selectedRecipients();
    const multinational = selectedMultinational();

    $('live-score').textContent = `${risk.score} / 16`;
    const tierBadge = $('live-tier');
    tierBadge.textContent = risk.escalated ? `${risk.tier.label} (AUTO-ESCALATED)` : risk.tier.label;
    const riskLevel = risk.tierNum === 3 ? 'high' : (risk.tierNum === 2 ? 'medium' : 'low');
    $('live-score-pill').dataset.risk = riskLevel;
    $('push-preview').dataset.risk = riskLevel;
    $('preview-tier-badge').textContent = risk.tier.label;

    const defaults = buildDefaultPushText(templateId, risk, jur, vessel, signals);
    if (!customTitleEdited) $('notif-title').value = defaults.title;
    if (!customBodyEdited) $('notif-body').value = defaults.body;

    $('preview-title').textContent = $('notif-title').value || defaults.title;
    $('preview-body').textContent = $('notif-body').value || defaults.body;
    $('preview-meta').textContent = `${recipients.length} institutional recipient(s) · Template ${templateId} · ${jur.country}`;

    $('formatted-alert-preview').textContent = buildFormattedAlert(templateId, risk, jur, vessel, signals, recipients);
    $('json-payload-preview').textContent = JSON.stringify(
      buildWebhookPayload(risk, jur, vessel, signals, recipients, multinational),
      null,
      2
    );
  }

  function applyPreset(preset) {
    customTitleEdited = false;
    customBodyEdited = false;
    $('template-select').value = preset.template;
    $('jurisdiction-select').value = preset.jurisdiction;
    renderRecipients();
    const active = new Set(preset.signals);
    document.querySelectorAll('input[name="signal"]').forEach(el => {
      el.checked = active.has(el.value);
    });
    const v = preset.vessel;
    $('vessel-name').value = v.name;
    $('vessel-mmsi').value = v.mmsi;
    $('vessel-imo').value = v.imo;
    $('vessel-flag').value = v.flag;
    $('vessel-type').value = v.type;
    $('vessel-length').value = v.length_m;
    $('vessel-lat').value = v.lat;
    $('vessel-lon').value = v.lon;
    $('vessel-sog').value = v.sog;
    $('vessel-cog').value = v.cog;
    $('vessel-source').value = v.source;
    $('vessel-infra').value = v.infrastructure;
    $('vessel-dist-km').value = v.dist_km;
    $('vessel-operator').value = v.operator;
    $('advisory-radius').value = v.radius_nm;
    $('advisory-cpa').value = v.cpa_nm;
    updatePreviews();
  }

  function renderHistory(data) {
    const list = $('history-list');
    $('admin-status').textContent = `${data.subscribers} connected client listener(s)`;
    if (!data.notifications.length) {
      list.innerHTML = '<p class="muted">No notifications dispatched in this session yet.</p>';
      return;
    }
    list.innerHTML = '';
    data.notifications.forEach(item => {
      const card = document.createElement('div');
      card.className = 'history-item';
      card.dataset.risk = item.tier_num === 3 ? 'high' : (item.tier_num === 2 ? 'medium' : 'low');
      const title = document.createElement('strong');
      title.textContent = item.title;
      const meta = document.createElement('p');
      meta.className = 'muted';
      meta.textContent = `${item.alert_id} · ${item.timestamp_utc} · ${item.jurisdiction || ''}`;
      const body = document.createElement('p');
      body.textContent = item.body;
      card.append(title, meta, body);
      list.append(card);
    });
  }

  async function refreshHistory() {
    const res = await fetch('/api/notifications/history');
    if (res.ok) renderHistory(await res.json());
  }

  function updatePermissionButton() {
    const btn = $('admin-enable-alerts');
    if (!('Notification' in window)) {
      btn.textContent = 'Notifications Unsupported';
      btn.disabled = true;
      return;
    }
    if (Notification.permission === 'granted') {
      btn.textContent = 'Browser Alerts Active';
    } else if (Notification.permission === 'denied') {
      btn.textContent = 'Browser Alerts Blocked';
    } else {
      btn.textContent = 'Enable Browser Alerts';
    }
  }

  function init() {
    DATA.templates.forEach(t => {
      const opt = document.createElement('option');
      opt.value = t.id;
      opt.textContent = t.label;
      $('template-select').append(opt);
    });

    DATA.jurisdictions.forEach(j => {
      const opt = document.createElement('option');
      opt.value = j.id;
      opt.textContent = `${j.country} — ${j.srr}`;
      $('jurisdiction-select').append(opt);
    });

    DATA.multinational.forEach(m => {
      const label = document.createElement('label');
      label.className = 'check-item';
      const input = document.createElement('input');
      input.type = 'checkbox';
      input.name = 'multinational';
      input.value = m.name;
      input.addEventListener('change', updatePreviews);
      const span = document.createElement('span');
      span.textContent = m.name;
      label.append(input, span);
      $('multinational-list').append(label);
    });

    DATA.signals.forEach(s => {
      const label = document.createElement('label');
      label.className = 'signal-item';
      const input = document.createElement('input');
      input.type = 'checkbox';
      input.name = 'signal';
      input.value = s.id;
      input.addEventListener('change', () => {
        if (input.checked && s.group) {
          DATA.signals.filter(other => other.group === s.group && other.id !== s.id).forEach(other => {
            const otherEl = document.querySelector(`input[name="signal"][value="${other.id}"]`);
            if (otherEl) otherEl.checked = false;
          });
        }
        updatePreviews();
      });
      const text = document.createElement('span');
      text.innerHTML = `<strong>[+${s.points}] ${s.label}</strong><small>${s.rationale}</small>`;
      label.append(input, text);
      $('signals-list').append(label);
    });

    DATA.presets.forEach(p => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.textContent = p.label;
      btn.addEventListener('click', () => applyPreset(p));
      $('preset-buttons').append(btn);
    });

    $('template-select').addEventListener('change', updatePreviews);
    $('jurisdiction-select').addEventListener('change', () => {
      renderRecipients();
      updatePreviews();
    });
    $('notif-title').addEventListener('input', () => { customTitleEdited = true; updatePreviews(); });
    $('notif-body').addEventListener('input', () => { customBodyEdited = true; updatePreviews(); });
    $('reset-text-btn').addEventListener('click', () => {
      customTitleEdited = false;
      customBodyEdited = false;
      updatePreviews();
    });

    document.querySelectorAll('#alert-form input, #alert-form select').forEach(el => {
      if (el.id !== 'notif-title' && el.id !== 'notif-body' && el.id !== 'jurisdiction-select') {
        el.addEventListener('input', updatePreviews);
        el.addEventListener('change', updatePreviews);
      }
    });

    $('admin-enable-alerts').addEventListener('click', async () => {
      const btn = $('admin-enable-alerts');
      if (!('Notification' in window) || Notification.permission !== 'default') {
        updatePermissionButton();
        return;
      }
      btn.disabled = true;
      try {
        await Notification.requestPermission();
      } finally {
        btn.disabled = false;
        updatePermissionButton();
      }
    });

    $('clear-history-btn').addEventListener('click', async () => {
      await fetch('/api/notifications/clear', {method: 'POST'});
      await refreshHistory();
    });

    $('alert-form').addEventListener('submit', async event => {
      event.preventDefault();
      const templateId = $('template-select').value;
      const signals = selectedSignals();
      const risk = computeRisk(signals);
      const jur = currentJurisdiction();
      const vessel = readVessel();
      const recipients = selectedRecipients();
      const multinational = selectedMultinational();

      const payload = {
        template: templateId,
        title: $('notif-title').value.trim(),
        body: $('notif-body').value.trim(),
        tag: $('notif-tag').value.trim() || `maris-${templateId.toLowerCase()}`,
        requireInteraction: $('notif-require-interaction').checked,
        silent: $('notif-silent').checked,
        tier_num: risk.tierNum,
        tier: risk.tier.label,
        score: risk.score,
        jurisdiction: `${jur.country} (${jur.srr})`,
        recipients,
        formatted_text: buildFormattedAlert(templateId, risk, jur, vessel, signals, recipients),
        webhook_payload: buildWebhookPayload(risk, jur, vessel, signals, recipients, multinational),
        action_url: '/',
      };

      const btn = $('launch-btn');
      btn.disabled = true;
      try {
        const res = await fetch('/api/notifications/push', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify(payload),
        });
        const result = await res.json();
        if (!res.ok) throw new Error(result.error || 'Failed to push notification');
        $('launch-feedback').textContent = `Dispatched ${result.notification.alert_id} to ${result.delivered_to} connected client listener(s) at ${result.notification.timestamp_utc}.`;
        await refreshHistory();
      } catch (err) {
        $('launch-feedback').textContent = `Error: ${err.message}`;
      } finally {
        btn.disabled = false;
      }
    });

    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('/sw.js').catch(() => {});
    }
    updatePermissionButton();
    applyPreset(DATA.presets[0]);
    refreshHistory().catch(() => {});
  }

  init();
})();
