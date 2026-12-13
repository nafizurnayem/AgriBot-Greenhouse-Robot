/* Agribot web app: one page, hash routes, existing JSON APIs only. */
(function () {
  'use strict';

  // ------------------------------------------------------------------ icons
  const ICONS = {
    home: '<path d="M3 11 12 4l9 7"/><path d="M5 10v10h14V10"/><path d="M10 20v-6h4v6"/>',
    drive: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3"/><path d="M12 3v6M12 15v6M3 12h6M15 12h6"/>',
    patrol: '<path d="M4 19c4 0 4-6 8-6s4 6 8 6"/><circle cx="4" cy="19" r="2"/><circle cx="20" cy="19" r="2"/><path d="M12 13V4m0 0 3 3m-3-3L9 7"/>',
    leaf: '<path d="M5 19c0-9 6-15 15-15 0 9-6 15-15 15Z"/><path d="M5 19 14 10"/>',
    chat: '<path d="M4 5h16v11H9l-5 4Z"/><path d="M8 9h8M8 12h5"/>',
    gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1Z"/>',
    stop: '<path d="M8 3h8l5 5v8l-5 5H8l-5-5V8Z"/><path d="M9 9h6v6H9z"/>',
    camera: '<path d="M4 8h3l2-3h6l2 3h3v11H4Z"/><circle cx="12" cy="13" r="3.5"/>',
    up: '<path d="m6 15 6-6 6 6"/>', down: '<path d="m6 9 6 6 6-6"/>',
    left: '<path d="m15 6-6 6 6 6"/>', right: '<path d="m9 6 6 6-6 6"/>',
    square: '<rect x="7" y="7" width="10" height="10" rx="2"/>',
    upload: '<path d="M12 16V4m0 0-4 4m4-4 4 4"/><path d="M4 16v4h16v-4"/>',
    play: '<path d="M7 5v14l12-7Z"/>', bell: '<path d="M6 16V11a6 6 0 1 1 12 0v5l2 2H4Z"/><path d="M10 20a2 2 0 0 0 4 0"/>',
    back: '<path d="M15 6 9 12l6 6"/>', send: '<path d="m4 12 16-8-6 16-2-6Z"/>',
    refresh: '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/>',
    trash: '<path d="M4 7h16"/><path d="M9 7V4h6v3"/><path d="M6 7l1 13h10l1-13"/><path d="M10 11v6M14 11v6"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    farmer: '<circle cx="12" cy="8" r="3.5"/><path d="M6 5.5h12"/><path d="M5 21c0-4 3-7 7-7s7 3 7 7"/>',
  };
  function icon(name) {
    const span = document.createElement('span');
    span.className = 'i';
    span.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true">' + (ICONS[name] || '') + '</svg>'; // constant markup only
    return span;
  }
  document.querySelectorAll('[data-icon]').forEach(el => el.replaceWith(icon(el.dataset.icon)));

  // --------------------------------------------------------------- language
  // One preference shared with /farmer through the agribot_lang cookie.
  const BN = window.AGRIBOT_BN || {};
  function savedLang() {
    const m = document.cookie.match(/(?:^|;\s*)agribot_lang=(en|bn)/);
    if (m) return m[1];
    return (navigator.languages || [navigator.language || '']).some(l => /^bn\b/i.test(l)) ? 'bn' : 'en';
  }
  let LANG = savedLang();
  // t(text) gives the interface text in the chosen language; {name} marks are filled from vars.
  function t(text, vars) {
    if (typeof text !== 'string') return text;
    let out = LANG === 'bn' && Object.prototype.hasOwnProperty.call(BN, text) ? BN[text] : text;
    if (vars) out = out.replace(/\{(\w+)\}/g, (all, k) => (vars[k] ?? all));
    return out;
  }

  // ---------------------------------------------------------------- helpers
  const $ = id => document.getElementById(id);
  const TEXT_ATTRS = new Set(['placeholder', 'aria-label', 'title', 'alt']);
  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === false || value == null) continue;
      if (key === 'class') el.className = value;
      else if (key === 'text') el.textContent = t(value);
      else if (key.startsWith('on')) el.addEventListener(key.slice(2), value);
      else if (key === 'style') el.style.cssText = value;
      else el.setAttribute(key, value === true ? '' : (TEXT_ATTRS.has(key) ? t(value) : value));
    }
    for (const child of children.flat()) {
      if (child == null || child === false) continue;
      el.appendChild(typeof child === 'string' ? document.createTextNode(t(child)) : typeof child === 'number' ? document.createTextNode(String(child)) : child);
    }
    return el;
  }
  function fill(el, ...kids) { el.replaceChildren(...kids.flat().filter(k => k != null && k !== false)); return el; }
  const pct = v => Math.round((Number(v) || 0) * 100) + '%';
  function when(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    if (isNaN(d)) return iso;
    const today = new Date().toDateString() === d.toDateString();
    const loc = LANG === 'bn' ? 'bn-BD' : [];
    return today ? (LANG === 'bn' ? 'আজ ' : 'Today ') + d.toLocaleTimeString(loc, {hour: '2-digit', minute: '2-digit'})
      : d.toLocaleString(loc, {month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'});
  }
  function kind(row) {
    const route = row.route || (row.workflow || {}).route;
    if (route === 'healthy_monitor') return 'healthy';
    if (row.disease_detected || (row.workflow || {}).disease_detected) return 'disease';
    return 'review';
  }
  const KIND = {healthy: 'Healthy', disease: 'Possible disease', review: 'Retake / review'};
  const ROUTE = {
    healthy_monitor: ['Looks healthy', 'Keep monitoring this plant.'],
    accepted_disease_rag_required: ['Possible disease', 'Confirm with a crop expert before any treatment.'],
    expert_review: ['Not sure', 'The model is not confident. Retake the photo or ask an expert.'],
    gemini_draft_review: ['Not sure', 'The model is not confident. Retake the photo or ask an expert.'],
    recapture_bad_image: ['Photo not clear enough', 'Too dark, blurred or low in detail. Take another photo.'],
    recapture_no_leaf: ['No leaf found', 'Bring one leaf closer to the camera and try again.'],
  };
  const MISSION = {running: 'Running', completed_limit: 'Completed', stopped: 'Stopped', interrupted: 'Interrupted', emergency_stopped: 'Emergency stop'};
  const missionTag = s => s === 'completed_limit' ? 'healthy' : s === 'running' ? 'neutral' : s === 'stopped' ? 'neutral' : 'review';
  const TOUR_MODES = ['following', 'driving', 'positioning', 'inspecting'];
  const BUSY_MODES = TOUR_MODES.concat(['manual_capture']);

  function toast(message, type) {
    const el = h('div', {class: 'toast ' + (type || ''), text: message});
    $('toasts').appendChild(el);
    setTimeout(() => el.remove(), type === 'bad' ? 6000 : 3500);
  }

  async function api(path, body, control) {
    const options = {cache: 'no-store'};
    if (body !== undefined) {
      options.method = 'POST';
      if (body instanceof FormData) options.body = body;
      else { options.headers = {'Content-Type': 'application/json'}; options.body = JSON.stringify(body); }
      if (control) options.headers = Object.assign(options.headers || {}, {'X-Greenhouse-Control': '1'});
    }
    const response = await fetch(path, options);
    let data = {};
    try { data = await response.json(); } catch (_) { /* non-JSON error page */ }
    if (!response.ok) {
      const error = new Error(data.error || (t('Request failed') + ' (' + response.status + ')'));
      error.data = data;
      throw error;
    }
    return data;
  }

  // ------------------------------------------------------------ robot state
  const client = Array.from(crypto.getRandomValues(new Uint32Array(4)), x => x.toString(16)).join('');
  const S = {robot: null, ownControl: false, held: null, seq: 0, failures: 0, lastInspection: undefined, view: null,
    chat: {inspection: '', language: LANG === 'bn' ? 'bn' : 'auto', messages: [], history: [], busy: false}};

  async function command(action) {
    const data = await api('/api/robot/command', {action, client_id: client, sequence: ++S.seq}, true);
    if (!['buzzer_test'].includes(action)) S.ownControl = !['stop', 'emergency_stop'].includes(action);
    applyRobot(data);
    return data;
  }
  async function stopRobot(action) {
    S.held = null;
    document.querySelectorAll('.pad .held').forEach(b => b.classList.remove('held'));
    S.ownControl = false;
    try { await command(action || 'stop'); } catch (error) { toast(error.message, 'bad'); }
  }

  function headline(s) {
    if (!s) return {text: 'Connecting…', sub: '', dot: ''};
    if (s.emergency_stopped) return {text: 'Emergency stop', sub: 'Check the robot, then press Reset.', dot: 'bad'};
    if (TOUR_MODES.includes(s.mode) && s.mission_id) return {text: t('On patrol · stop {n}', {n: s.station}), sub: modeText(s), dot: 'busy'};
    if (s.mode === 'manual_capture') return {text: 'Taking a photo', sub: 'Checking the leaf…', dot: 'busy'};
    if (s.mode === 'manual' && s.moving) return {text: t('Driving') + ' ' + t(s.motion || ''), sub: 'Release the button to stop.', dot: 'busy'};
    if (!s.hardware_ready) return {text: 'Wheels locked', sub: s.configuration_message || 'Motor drivers are not ready.', dot: 'warn'};
    return {text: 'Ready', sub: 'Wheels, camera and buzzer are ready.', dot: 'ok'};
  }
  const gpioOk = s => !!(s && s.gpio && s.gpio.factory && !s.gpio.error);
  function gpioText(g) {
    if (!g) return '—';
    if (g.error) return g.error;
    if (g.chip != null) return 'OK · ' + g.label + ' (gpiochip' + g.chip + ')';
    return g.factory ? 'OK · ' + g.factory : 'Not opened';
  }
  function modeText(s) {
    return {following: 'Following the line', driving: 'Driving to the next plant', positioning: 'Getting into position',
      inspecting: 'Photographing a leaf', manual_capture: 'Taking a photo', manual: 'Manual driving', idle: 'Idle',
      stopped: 'Stopped', emergency_stop: 'Emergency stop'}[s.mode] || s.mode;
  }

  function applyRobot(s) {
    if (!s || !s.mode) return;
    const previous = S.robot;
    S.robot = s;
    const head = headline(s);
    const chip = $('robot-chip');
    chip.querySelector('.dot').className = 'dot ' + head.dot;
    chip.querySelector('.label').textContent = t(head.text);
    chip.title = t(head.sub);
    $('estop').classList.toggle('latched', !!s.emergency_stopped);
    if (s.emergency_stopped) showBanner('Emergency stop is on. Check the robot is safe, then reset it.', 'Reset', () => command('reset').then(() => toast('Emergency stop reset.', 'ok')).catch(e => toast(e.message, 'bad')));
    else if (S.failures < 2) hideBanner();
    if (S.view && S.view.onRobot) S.view.onRobot(s, previous);
    if (S.lastInspection !== undefined && s.latest_inspection_id && s.latest_inspection_id !== S.lastInspection && S.view && S.view.onInspection) S.view.onInspection(s.latest_inspection_id);
    S.lastInspection = s.latest_inspection_id || null;
  }

  function showBanner(text, actionLabel, action) {
    const banner = $('banner');
    fill(banner, h('span', {text}), actionLabel ? h('button', {class: 'btn small danger', onclick: action, text: actionLabel}) : null);
    banner.hidden = false;
  }
  function hideBanner() { $('banner').hidden = true; }

  let polling = false;
  async function poll() {
    if (polling) return;
    polling = true;
    try {
      if (S.ownControl) {
        try { await api('/api/robot/heartbeat', {client_id: client}, true); }
        catch (error) { S.ownControl = false; S.held = null; }
      }
      applyRobot(await api('/api/robot/status'));
      S.failures = 0;
    } catch (error) {
      S.failures += 1;
      S.held = null;
      if (S.failures >= 2) {
        showBanner('Lost connection to the robot. Any movement stops by itself within a second.');
        const chip = $('robot-chip');
        chip.querySelector('.dot').className = 'dot bad';
        chip.querySelector('.label').textContent = t('Offline');
      }
    } finally { polling = false; }
  }

  $('estop').addEventListener('click', () => stopRobot('emergency_stop').then(() => toast('Emergency stop pressed. Wheels are stopped.', 'bad')));
  window.addEventListener('blur', () => { if (S.held || S.ownControl) stopRobot(); });
  document.addEventListener('visibilitychange', () => { if (document.hidden && (S.held || S.ownControl)) stopRobot(); });
  window.addEventListener('pagehide', () => {
    if (S.held || S.ownControl) fetch('/api/robot/command', {method: 'POST', keepalive: true, headers: {'Content-Type': 'application/json', 'X-Greenhouse-Control': '1'}, body: JSON.stringify({action: 'stop', client_id: client, sequence: ++S.seq})}).catch(() => {});
  });
  $('switcher-link').href = location.protocol + '//' + location.hostname + ':8000/';

  // ----------------------------------------------------------- shared parts
  function leafCard(row, label) {
    const k = kind(row);
    return h('a', {class: 'leaf-card', href: '#/leaf/' + encodeURIComponent(row.id)},
      h('div', {class: 'ph'}, row.image_url ? h('img', {src: row.image_url, alt: 'Leaf photo', loading: 'lazy'}) : h('span', {class: 'small', text: 'No photo saved'})),
      h('div', {class: 'body'},
        h('div', {class: 'row'}, h('span', {class: 'tag ' + k, text: KIND[k]}), label ? h('span', {class: 'chip', text: label}) : null),
        h('span', {class: 'name', text: row.display_name}),
        h('span', {class: 'meta', text: [pct(row.confidence), row.sample_id, when(row.created_at_utc)].filter(Boolean).join(' · ')})));
  }
  function leafItem(row) {
    const k = kind(row);
    return h('a', {class: 'list-item', href: '#/leaf/' + encodeURIComponent(row.id)},
      row.image_url ? h('img', {class: 'thumb', src: row.image_url, alt: '', loading: 'lazy'}) : h('span', {class: 'thumb'}),
      h('div', {class: 'grow'}, h('div', {class: 'title', text: row.display_name}), h('div', {class: 'sub', text: [row.sample_id, when(row.created_at_utc)].filter(Boolean).join(' · ')})),
      h('span', {class: 'tag ' + k, text: KIND[k]}));
  }
  function card(title, ...children) {
    const head = typeof title === 'string' ? h('h2', {text: title}) : title;
    return h('section', {class: 'card'}, head, ...children);
  }
  function statTile(value, label, cls) { return h('div', {class: 'card stat ' + (cls || '')}, h('strong', {text: String(value)}), h('span', {text: label})); }
  function skeleton(n) { return Array.from({length: n || 3}, () => h('div', {class: 'skeleton'})); }

  async function checkPhoto(file, sampleId) {
    const form = new FormData();
    form.append('image', file);
    form.append('sample_id', sampleId || '');
    return api('/api/predict', form);
  }
  function uploadButton(label, onDone) {
    const input = h('input', {type: 'file', accept: 'image/jpeg,image/png,image/webp', hidden: true});
    const button = h('button', {class: 'btn secondary', type: 'button', onclick: () => input.click()}, icon('upload'), label);
    input.addEventListener('change', async () => {
      const file = input.files[0];
      if (!file) return;
      button.disabled = true; button.lastChild.textContent = t('Checking…');
      try { const result = await checkPhoto(file, file.name.replace(/\.[^.]+$/, '')); onDone(result); }
      catch (error) { toast(error.message, 'bad'); }
      finally { button.disabled = false; button.lastChild.textContent = t(label); input.value = ''; }
    });
    return h('span', {}, button, input);
  }

  // ================================================================ HOME
  const Home = {
    title: 'Home', nav: 'home',
    render(root) {
      const hero = h('section', {class: 'hero'});
      const stats = h('div', {class: 'grid stats'}, skeleton(4));
      const attention = h('div', {}, skeleton(1));
      const latest = h('div', {class: 'list'}, skeleton(2));
      const patrol = h('div', {}, skeleton(1));
      const env = h('div', {}, skeleton(1));
      root.append(hero, h('div', {style: 'height:.6rem'}), stats,
        h('div', {class: 'grid cols-3', style: 'margin-top:.6rem'},
          h('section', {class: 'card span-2'}, h('h2', {}, 'Needs attention', h('span', {class: 'sp'}), h('a', {class: 'card-link', href: '#/leaves', text: 'All leaves →'})), attention),
          h('div', {class: 'stack'}, card(h('h2', {}, 'Latest patrol', h('span', {class: 'sp'}), h('a', {class: 'card-link', href: '#/patrol', text: 'Patrols →'})), patrol), card('Greenhouse', env))),
        h('section', {class: 'card', style: 'margin-top:.6rem'}, h('h2', {}, 'Latest checks', h('span', {class: 'sp'}), uploadButton('Check a photo', r => { location.hash = '#/leaf/' + r.inspection_id; })), latest));

      let heroSig = null;
      function drawHero(s) {
        const head = headline(s);
        const sig = s ? [head.text, head.sub, s.hardware_ready, (s.buzzer || {}).enabled, s.navigation_mode, s.physical_estop, s.mode].join('|') : '';
        if (sig === heroSig) return;
        heroSig = sig;
        const busy = s && TOUR_MODES.includes(s.mode);
        fill(hero, 
          h('div', {}, h('h2', {text: head.text}), h('p', {text: head.sub}),
            s ? h('div', {class: 'chips'},
              h('span', {class: 'chip', text: s.hardware_ready ? 'Wheels ready' : 'Wheels locked'}),
              s.gpio && s.gpio.factory ? h('span', {class: 'chip', text: s.gpio.error ? 'GPIO error' : 'GPIO pins OK'}) : null,
              h('span', {class: 'chip', text: (s.buzzer || {}).enabled ? 'Buzzer on' : 'Buzzer off'}),
              h('span', {class: 'chip', text: s.navigation_mode === 'line_follow' ? 'Line-follow patrol' : 'Timed-stop patrol'}),
              s.physical_estop ? h('span', {class: 'chip', text: 'Stop switch fitted'}) : null) : null),
          h('div', {class: 'row'},
            h('a', {class: 'btn light', href: '#/drive'}, icon('camera'), 'Capture a leaf'),
            h('a', {class: 'btn light', href: '#/patrol'}, icon(busy ? 'patrol' : 'play'), busy ? 'View patrol' : 'Patrol')));
      }
      async function load() {
        try {
          const [history, missions, sensors] = await Promise.all([api('/api/history?limit=60'), api('/api/missions'), api('/api/sensors')]);
          const sm = history.summary;
          const healthy = history.inspections.filter(r => kind(r) === 'healthy').length;
          fill(stats, statTile(sm.total, 'Leaves checked'), statTile(sm.disease, 'Possible disease', 'disease'),
            statTile(Math.max(0, sm.accepted - sm.disease), 'Healthy', 'healthy'), statTile(sm.review, 'Retake / review', 'review'));
          const sick = history.inspections.filter(r => kind(r) === 'disease').slice(0, 6);
          fill(attention, sick.length ? h('div', {class: 'leaf-grid'}, sick.map(r => leafCard(r)))
            : h('div', {class: 'empty'}, history.inspections.length ? 'No possible disease in the latest checks. 🌱' : 'No leaves checked yet. Capture a leaf or start a patrol.'));
          fill(latest, ...(history.inspections.length ? history.inspections.slice(0, 6).map(leafItem) : [h('div', {class: 'empty', text: 'Nothing yet.'})]));
          const m = missions.missions[0];
          fill(patrol, m ? h('a', {class: 'list-item', href: '#/patrol/' + encodeURIComponent(m.id)},
            h('div', {class: 'grow'}, h('div', {class: 'title', text: when(m.created_at_utc)}), h('div', {class: 'sub', text: t('{n} leaves · {d} possible disease', {n: m.inspections, d: m.disease})})),
            h('span', {class: 'tag ' + missionTag(m.status), text: MISSION[m.status] || m.status})) : h('p', {class: 'muted', text: 'No patrols yet.'}));
          const c = sensors.current || {};
          fill(env, c.status === 'not_configured' || !c.status
            ? h('div', {class: 'stack'}, h('p', {class: 'muted small', text: 'No greenhouse sensors connected.'}), c.device_temperature_c != null ? h('div', {class: 'chip', text: t('Pi {v} °C', {v: c.device_temperature_c})}) : null)
            : h('dl', {class: 'kv'}, h('dt', {text: 'Air'}), h('dd', {text: (c.temperature_c ?? '–') + ' °C'}), h('dt', {text: 'Humidity'}), h('dd', {text: (c.humidity_percent ?? '–') + ' %'}),
              h('dt', {text: 'Soil'}), h('dd', {text: (c.soil_moisture_percent ?? '–') + ' %'}), h('dt', {text: 'pH'}), h('dd', {text: String(c.ph_value ?? '–')}), h('dt', {text: 'Pi'}), h('dd', {text: (c.device_temperature_c ?? '–') + ' °C'})));
        } catch (error) { toast(error.message, 'bad'); }
      }
      drawHero(S.robot);
      load();
      return {onRobot: drawHero, onInspection: load};
    },
  };

  // ================================================================ DRIVE
  const Drive = {
    title: 'Drive & camera', nav: 'drive',
    render(root) {
      let captureBusy = false, cameraTimer = null;
      const img = h('img', {alt: 'Live camera'});
      const placeholder = h('div', {class: 'placeholder'}, h('p', {text: 'Starting camera…'}));
      const badge = h('span', {class: 'badge'}, h('span', {class: 'dot busy'}), h('span', {text: 'Camera'}));
      const shutter = h('button', {class: 'shutter', type: 'button', 'aria-label': 'Capture and check leaf', onclick: () => capture()}, icon('camera'));
      const videoResult = h('a', {class: 'video-result', hidden: true});
      const video = h('div', {class: 'video drive-video'}, placeholder, badge, videoResult, h('div', {class: 'overlay'}, h('span'), shutter));
      const sample = h('input', {maxlength: '80', placeholder: 'Row 2, plant 4', 'aria-label': 'Plant or location name'});
      const result = h('div', {class: 'stack'});
      const notice = h('div', {class: 'notice warn', hidden: true});
      const modeLine = h('span', {class: 'small muted'});
      const pad = h('div', {class: 'pad'});
      const dirs = [null, ['forward', 'up', 'Forward'], null, ['left', 'left', 'Turn left'], 'stop', ['right', 'right', 'Turn right'], null, ['backward', 'down', 'Backward'], null];
      dirs.forEach(d => {
        if (d === null) return pad.appendChild(h('span'));
        if (d === 'stop') return pad.appendChild(h('button', {class: 'stopbtn', type: 'button', 'aria-label': 'Stop', onclick: () => stopRobot()}, icon('square')));
        const [action, ic, label] = d;
        const b = h('button', {type: 'button', 'data-drive': action, 'aria-label': label}, icon(ic));
        b.addEventListener('pointerdown', e => { e.preventDefault(); if (b.disabled || S.held) return; b.setPointerCapture(e.pointerId); hold(action, b); });
        ['pointerup', 'pointercancel', 'lostpointercapture'].forEach(n => b.addEventListener(n, () => { if (S.held) stopRobot(); }));
        b.addEventListener('contextmenu', e => e.preventDefault());
        pad.appendChild(b);
      });
      const pan = h('div', {class: 'row', hidden: true},
        h('button', {class: 'btn secondary small', onclick: () => command('camera_left').catch(e => toast(e.message, 'bad'))}, icon('left'), 'Camera left'),
        h('button', {class: 'btn secondary small', onclick: () => command('camera_center').catch(e => toast(e.message, 'bad')), text: 'Set centre'}),
        h('button', {class: 'btn secondary small', onclick: () => command('camera_right').catch(e => toast(e.message, 'bad'))}, 'Camera right', icon('right')));

      root.append(h('div', {class: 'drive-layout'},
        h('div', {class: 'stack'}, video,
          h('section', {class: 'card drive-check'}, h('h2', {text: 'Check a leaf'}),
            h('div', {class: 'row'}, h('label', {class: 'field', style: 'flex:1;min-width:180px'}, 'Plant or place (optional)', sample)),
            h('div', {class: 'row', style: 'margin-top:.5rem'},
              h('button', {class: 'btn', type: 'button', onclick: () => capture()}, icon('camera'), 'Capture & check'),
              uploadButton('Upload a photo', r => showResult(r, r.inspection_id, null))),
            result)),
        h('div', {class: 'stack'},
          h('section', {class: 'card drive-pad-card'}, h('h2', {class: 'drive-h', text: 'Drive'}), notice, pad,
            h('p', {class: 'touch-hint', text: 'Hold an arrow to move · release to stop'}),
            h('p', {class: 'keys'}, 'Hold to move, release to stop. Keyboard: ', h('kbd', {text: 'W'}), h('kbd', {text: 'A'}), h('kbd', {text: 'S'}), h('kbd', {text: 'D'}), ' or arrows, ', h('kbd', {text: 'Space'}), ' stops.'),
            h('div', {class: 'row'}, modeLine)),
          h('section', {class: 'card drive-pan'}, h('h2', {text: 'Camera turn'}), pan, h('p', {class: 'small muted', id: 'pan-note', text: 'Needs the optional camera stepper motor.'})),
          h('section', {class: 'card drive-robot'}, h('h2', {text: 'Robot'}),
            h('div', {class: 'row'},
              h('button', {class: 'btn secondary', onclick: () => command('buzzer_test').then(() => toast('Beep!')).catch(e => toast(e.message, 'bad'))}, icon('bell'), 'Beep test'),
              h('button', {class: 'btn secondary', onclick: () => command('reset').then(() => toast('Ready again.', 'ok')).catch(e => toast(e.message, 'bad'))}, 'Reset stop'))))));

      function hold(action, button) {
        S.held = action;
        button.classList.add('held');
        (async function loop() {
          if (S.held !== action) { button.classList.remove('held'); return; }
          try { await command(action); }
          catch (error) { S.held = null; S.ownControl = false; button.classList.remove('held'); toast(error.message, 'bad'); return; }
          if (S.held === action) setTimeout(loop, 180); else button.classList.remove('held');
        })();
      }
      const keyMap = {w: 'forward', arrowup: 'forward', s: 'backward', arrowdown: 'backward', a: 'left', arrowleft: 'left', d: 'right', arrowright: 'right'};
      const typing = t => ['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName) || t.isContentEditable;
      function keydown(e) {
        if (typing(e.target) || e.repeat) return;
        const key = e.key.toLowerCase();
        if (key === ' ') { e.preventDefault(); stopRobot(); return; }
        const button = keyMap[key] && pad.querySelector('[data-drive="' + keyMap[key] + '"]');
        if (!button || button.disabled || S.held) return;
        e.preventDefault(); hold(keyMap[key], button);
      }
      function keyup(e) { if (!typing(e.target) && keyMap[e.key.toLowerCase()] === S.held && S.held) stopRobot(); }
      document.addEventListener('keydown', keydown);
      document.addEventListener('keyup', keyup);

      async function startCamera() {
        try {
          await api('/api/camera/start', {});
          img.src = '/camera/stream?t=' + Date.now();
        } catch (error) { cameraFailed(error.message); }
      }
      function cameraFailed(message) {
        img.removeAttribute('src');
        fill(placeholder, h('p', {text: message || 'Camera is not available.'}), h('button', {class: 'btn small secondary', onclick: () => { fill(placeholder, h('p', {text: 'Starting camera…'})); startCamera(); }, text: 'Try again'}));
        if (!placeholder.isConnected) video.prepend(placeholder);
        img.remove();
      }
      img.addEventListener('load', () => { if (!img.isConnected) { placeholder.replaceWith(img); } }, {once: false});
      img.addEventListener('error', () => cameraFailed('Could not load the video. Check the camera, then try again.'));
      // MJPEG streams fire "load" late or never in some browsers, so swap in the <img> as soon as frames are ready.
      async function cameraStatus() {
        try {
          const c = await api('/api/camera/status');
          badge.lastChild.textContent = t(c.frame_ready ? 'Live' : c.error ? 'Camera error' : 'Starting…');
          badge.firstChild.className = 'dot ' + (c.frame_ready ? 'ok' : c.error ? 'bad' : 'busy');
          if (c.frame_ready && img.getAttribute('src') && !img.isConnected) placeholder.replaceWith(img);
          if (c.error && !c.frame_ready && img.getAttribute('src')) cameraFailed(c.error);
        } catch (_) { /* robot poll shows offline */ }
      }
      startCamera();
      cameraStatus();
      cameraTimer = setInterval(cameraStatus, 2000);

      async function capture() {
        if (captureBusy) return;
        captureBusy = true; shutter.disabled = true;
        fill(result, h('div', {class: 'notice', text: 'Taking the photo and checking the leaf…'}));
        try {
          const data = await api('/api/camera/capture', {sample_id: sample.value});
          showResult(data, data.inspection_id, data.preview || data.image_url);
        } catch (error) { fill(result, h('div', {class: 'notice bad', text: error.message})); }
        finally { captureBusy = false; update(S.robot); }
      }
      function showResult(data, id, photo) {
        const wf = data.workflow || data;
        const k = kind(wf);
        const pred = wf.prediction || {};
        const [title, sub] = ROUTE[wf.route] || [KIND[k], ''];
        videoResult.className = 'video-result ' + k;
        videoResult.href = '#/leaf/' + encodeURIComponent(id);
        videoResult.textContent = t(pred.display_name || title) + ' · ' + t(title) + ' ›';
        videoResult.hidden = false;
        fill(result, h('div', {class: 'result-card', style: 'margin-top:.6rem'},
          photo ? h('img', {src: photo, alt: 'Captured leaf'}) : h('span'),
          h('div', {class: 'stack', style: 'gap:.35rem'},
            h('span', {class: 'tag ' + k, text: title}),
            h('strong', {text: pred.display_name ? t(pred.display_name) + ' · ' + pct(pred.confidence) : 'No clear leaf'}),
            h('span', {class: 'small muted', text: sub}),
            h('div', {class: 'row'}, h('a', {class: 'btn small', href: '#/leaf/' + encodeURIComponent(id), text: 'Open report'}),
              h('a', {class: 'btn small secondary', href: '#/assistant/' + encodeURIComponent(id), text: k === 'disease' ? 'What should I do?' : 'Ask assistant'})))));
        toast('Report saved.', 'ok');
      }

      function update(s) {
        if (!s) return;
        const blocked = s.emergency_stopped || BUSY_MODES.includes(s.mode);
        pad.querySelectorAll('[data-drive]').forEach(b => { b.disabled = !s.hardware_ready || blocked; });
        notice.hidden = s.hardware_ready;
        notice.textContent = s.hardware_ready ? '' : (gpioOk(s) ? t('The Pi can reach the motor driver pins.') + ' ' : '') + t('Wheels locked:') + ' ' + t(s.configuration_message || 'motor drivers not ready.');
        pan.hidden = !s.camera_pan_ready;
        const note = root.querySelector('#pan-note');
        if (note) note.textContent = s.camera_pan_ready ? t('Steps from centre:') + ' ' + t(String(s.camera_position_steps ?? 'not set')) : t('Needs the optional camera stepper motor.');
        shutter.disabled = captureBusy || TOUR_MODES.includes(s.mode);
        modeLine.textContent = t('Mode:') + ' ' + t(modeText(s)) + (s.motion ? ' · ' + t(s.motion) : '') + ((s.buzzer || {}).last ? ' · ' + t('last beep:') + ' ' + s.buzzer.last.replace('_', ' ') : '');
      }
      update(S.robot);
      return {
        onRobot: update,
        destroy() {
          if (S.held) stopRobot();
          clearInterval(cameraTimer);
          img.removeAttribute('src'); // closes the MJPEG connection
          document.removeEventListener('keydown', keydown);
          document.removeEventListener('keyup', keyup);
        },
      };
    },
  };

  // =============================================================== PATROL
  const Patrol = {
    title: 'Patrol', nav: 'patrol',
    render(root, id) {
      if (id) return PatrolDetail(root, id);
      const status = h('section', {class: 'card'});
      const settings = h('section', {class: 'card'});
      const history = h('div', {class: 'list'}, skeleton(2));
      const live = h('div', {class: 'leaf-grid', style: 'margin-top:.6rem'});
      root.append(h('div', {class: 'grid cols-3'}, h('div', {class: 'span-2 stack'}, status, live), settings),
        h('section', {class: 'card', style: 'margin-top:.6rem'}, h('h2', {text: 'Past patrols'}), history));
      let current = null;

      async function start() {
        try {
          const data = await api('/api/robot/tour/start', {client_id: client}, true);
          S.ownControl = !data.unattended;
          applyRobot(data);
          toast('Patrol started.', 'ok');
          loadHistory();
        } catch (error) { toast(error.message, 'bad'); }
      }
      async function end() {
        try { applyRobot(await api('/api/robot/tour/stop', {client_id: client}, true)); S.ownControl = false; toast('Patrol ended.'); }
        catch (error) { toast(error.message, 'bad'); }
      }
      let signature = '';
      function draw(s) {
        if (!s) return;
        const sig = [s.mode, s.station, s.hardware_ready, s.autopilot_ready, s.emergency_stopped, s.mission_id, (s.line || {}).reason, s.unattended, s.configuration_message].join('|');
        if (sig === signature) return;
        signature = sig;
        const p = s.patrol || {};
        const running = TOUR_MODES.includes(s.mode) && s.mission_id;
        let reason = '';
        if (!s.hardware_ready) reason = t('Wheels are locked:') + ' ' + t(s.configuration_message || 'motor drivers not ready.');
        else if (!p.calibrated) reason = 'Measure travel_seconds for your plant spacing, then set autopilot.calibrated to true in robot_config.json.';
        else if (!s.autopilot_ready) reason = 'Calibrate the camera positions and floor line before a line-follow patrol.';
        if (s.emergency_stopped) reason = 'Emergency stop is on. Reset it first.';
        const max = p.max_stations || 0;
        fill(status, 
          h('h2', {}, running ? 'Patrol running' : 'Start a patrol', h('span', {class: 'sp'}), running ? h('span', {class: 'tag neutral', text: modeText(s)}) : null),
          running ? h('div', {class: 'stack'},
            h('div', {class: 'row'}, h('strong', {style: 'font-size:1.6rem', text: t('Stop {n}', {n: s.station})}), h('span', {class: 'muted', text: t('of up to {n}', {n: max})})),
            h('div', {class: 'progress'}, h('span', {style: 'width:' + Math.min(100, max ? s.station / max * 100 : 0) + '%'})),
            s.line && s.line.reason && s.navigation_mode === 'line_follow' ? h('p', {class: 'small muted', text: t('Line:') + ' ' + s.line.reason}) : null,
            h('p', {class: 'small muted', text: s.unattended ? 'Unattended patrol: it continues if you close this page.' : 'Keep this page open. Closing or hiding it stops the patrol.'}))
            : h('p', {class: 'muted', text: s.navigation_mode === 'line_follow'
              ? 'The robot follows the black floor line, stops, turns the camera to the leaves, photographs and checks each leaf, then continues.'
              : t('The robot drives along the plant row, stops every {s} s, photographs and checks a leaf, beeps the result, and continues.', {s: p.travel_seconds ?? '?'})}),
          reason && !running ? h('div', {class: 'notice warn', text: reason}) : null,
          h('div', {class: 'row', style: 'margin-top:.5rem'},
            running ? h('button', {class: 'btn danger', onclick: end}, icon('square'), 'End patrol')
              : h('button', {class: 'btn', onclick: start, disabled: !s.autopilot_ready || s.emergency_stopped || BUSY_MODES.includes(s.mode)}, icon('play'), 'Start patrol'),
            s.mission_id ? h('a', {class: 'btn secondary', href: '#/patrol/' + encodeURIComponent(s.mission_id), text: running ? 'Live report' : 'Last patrol report'}) : null));
        fill(settings, h('h2', {text: 'Patrol settings'}),
          h('dl', {class: 'kv'},
            h('dt', {text: 'Method'}), h('dd', {text: s.navigation_mode === 'line_follow' ? 'Follow floor line' : 'Timed stops'}),
            h('dt', {text: 'Speed'}), h('dd', {text: p.speed != null ? Math.round(p.speed * 100) + '%' : '–'}),
            h('dt', {text: 'Drive between stops'}), h('dd', {text: (p.travel_seconds ?? '–') + ' s'}),
            h('dt', {text: 'Wait before photo'}), h('dd', {text: (p.settle_seconds ?? '–') + ' s'}),
            h('dt', {text: 'Max stops'}), h('dd', {text: String(p.max_stations ?? '–')}),
            h('dt', {text: 'Time limit'}), h('dd', {text: p.max_duration_seconds ? t('{n} min', {n: Math.round(p.max_duration_seconds / 60)}) : '–'}),
            h('dt', {text: 'Supervision'}), h('dd', {text: s.unattended ? 'Unattended allowed' : 'Page must stay open'}),
            h('dt', {text: 'Calibrated'}), h('dd', {text: p.calibrated ? 'Yes' : 'Not yet'})),
          h('p', {class: 'small muted', style: 'margin-top:.5rem', text: 'Change these in robot_config.json on the Pi. Time is not distance: re-check after charging the battery.'}));
        if (running && current !== s.mission_id) { current = s.mission_id; loadLive(); }
      }
      async function loadLive() {
        if (!current) return;
        try {
          const m = await api('/api/missions/' + encodeURIComponent(current));
          fill(live, ...m.inspections.slice().reverse().slice(0, 8).map(r => leafCard(r, t('Stop {n}', {n: r.station_index}))));
        } catch (_) { /* next poll */ }
      }
      async function loadHistory() {
        try {
          const data = await api('/api/missions');
          fill(history, ...(data.missions.length ? data.missions.slice(0, 30).map(m => h('a', {class: 'list-item', href: '#/patrol/' + encodeURIComponent(m.id)},
            h('div', {class: 'grow'}, h('div', {class: 'title', text: when(m.created_at_utc)}), h('div', {class: 'sub', text: t('{n} leaves checked · {d} possible disease', {n: m.inspections, d: m.disease}) + (m.note ? ' · ' + m.note : '')})),
            h('span', {class: 'tag ' + missionTag(m.status), text: MISSION[m.status] || m.status}))) : [h('div', {class: 'empty', text: 'No patrols yet.'})]));
        } catch (error) { toast(error.message, 'bad'); }
      }
      draw(S.robot);
      loadHistory();
      return {
        onRobot(s, prev) { draw(s); if (prev && TOUR_MODES.includes(prev.mode) && !TOUR_MODES.includes(s.mode)) { loadHistory(); loadLive(); } },
        onInspection: loadLive,
      };
    },
  };

  function PatrolDetail(root, id) {
    root.append(h('a', {class: 'back', href: '#/patrol'}, icon('back'), 'All patrols'));
    const body = h('div', {}, skeleton(2));
    root.append(body);
    async function load() {
      try {
        const m = await api('/api/missions/' + encodeURIComponent(id));
        setTitle(t('Patrol') + ' ' + when(m.created_at_utc));
        fill(body, 
          h('section', {class: 'card'},
            h('h2', {}, t('Patrol') + ' ' + when(m.created_at_utc), h('span', {class: 'sp'}), h('span', {class: 'tag ' + missionTag(m.status), text: MISSION[m.status] || m.status})),
            m.note ? h('p', {class: 'muted', text: m.note}) : null,
            h('p', {class: 'small muted', text: t('Finished {t}. Stops are numbered in capture order; plant positions and full coverage are not measured.', {t: m.finished_at_utc ? when(m.finished_at_utc) : '—'})}),
            h('div', {class: 'row'}, h('a', {class: 'btn secondary small', href: '/api/missions/' + encodeURIComponent(id) + '/csv', text: 'Download CSV'}),
              h('a', {class: 'btn secondary small', href: '/missions/' + encodeURIComponent(id), target: '_blank', text: 'Printable report'}))),
          h('div', {class: 'grid stats', style: 'margin:.6rem 0'}, statTile(m.counts.total, 'Leaves checked'), statTile(m.counts.disease, 'Possible disease', 'disease'),
            statTile(m.counts.healthy, 'Healthy', 'healthy'), statTile(m.counts.review, 'Retake / review', 'review')),
          m.inspections.length ? h('div', {class: 'leaf-grid'}, m.inspections.map(r => leafCard(r, t('Stop {n}', {n: r.station_index})))) : h('div', {class: 'empty card', text: 'No leaves were checked in this patrol.'}));
      } catch (error) { fill(body, h('div', {class: 'notice bad', text: error.message})); }
    }
    load();
    return {onInspection: load};
  }

  // =============================================================== LEAVES
  const Leaves = {
    title: 'Leaf reports', nav: 'leaves',
    render(root, id) {
      if (id) return LeafDetail(root, id);
      let filter = 'all', rows = [];
      const filters = h('div', {class: 'filters'});
      const grid = h('div', {class: 'leaf-grid'}, skeleton(4));
      const count = h('span', {class: 'muted small'});
      [['all', 'All'], ['disease', 'Possible disease'], ['healthy', 'Healthy'], ['review', 'Retake / review']].forEach(([key, label]) =>
        filters.appendChild(h('button', {type: 'button', 'data-f': key, class: key === filter ? 'active' : '', onclick: () => { filter = key; draw(); }, text: label})));
      root.append(h('div', {class: 'row', style: 'margin-bottom:.6rem'}, count, h('span', {class: 'spacer'}),
        uploadButton('Check a photo', r => { location.hash = '#/leaf/' + r.inspection_id; }),
        h('a', {class: 'btn secondary', href: '/history.csv', text: 'Download CSV'})), filters, AutoDelete(() => load()), grid);
      function draw() {
        filters.querySelectorAll('button').forEach(b => b.classList.toggle('active', b.dataset.f === filter));
        const shown = rows.filter(r => filter === 'all' || kind(r) === filter);
        count.textContent = t('{a} of {b} recent checks', {a: shown.length, b: rows.length});
        fill(grid, ...(shown.length ? shown.map(r => leafCard(r)) : [h('div', {class: 'empty', text: rows.length ? 'Nothing in this group.' : 'No leaves checked yet.'})]));
      }
      async function load() {
        try { rows = (await api('/api/history?limit=200')).inspections; draw(); }
        catch (error) { toast(error.message, 'bad'); }
      }
      load();
      return {onInspection: load};
    },
  };

  // Auto-delete setting: Off, 7 days, 30 days or a custom number of days. Off by default.
  function AutoDelete(onDeleted) {
    const box = h('div', {class: 'retention'});
    const select = h('select', {'aria-label': 'Auto delete'},
      [['0', 'Off'], ['7', 'After 7 days'], ['30', 'After 30 days'], ['custom', 'Custom…']].map(([v, l]) => h('option', {value: v, text: l})));
    const days = h('input', {type: 'number', min: '1', max: '3650', step: '1', inputmode: 'numeric', 'aria-label': 'Days to keep reports', placeholder: 'Days'});
    const save = h('button', {class: 'btn small', type: 'button', text: 'Save'});
    const custom = h('span', {class: 'retention-custom'}, days, h('span', {class: 'muted small', text: 'days'}), save);
    const note = h('span', {class: 'muted small retention-note'});
    let current = 0;
    box.append(h('label', {class: 'retention-label'}, icon('clock'), h('span', {text: 'Auto delete'}), select), custom, note);
    function show(d) {
      current = d;
      select.value = [0, 7, 30].includes(d) ? String(d) : 'custom';
      custom.hidden = select.value !== 'custom';
      if (select.value === 'custom') days.value = d || '';
      note.textContent = d ? t('Reports older than {d} days are deleted automatically.', {d}) : t('Off: reports are kept until you delete them.');
    }
    async function apply(d) {
      try {
        if (d > 0) {
          const preview = await api('/api/retention?preview=' + d);
          if (!confirm(t('Turn on auto delete? Leaf reports and their photos older than {d} days will be deleted now and every hour. {n} reports would be deleted now. This cannot be undone.', {d, n: preview.would_delete ?? 0}))) { show(current); return; }
        }
        const r = await api('/api/retention', {days: d}, true);
        show(r.days);
        toast(r.deleted_now ? t('Auto delete saved. {n} old reports deleted.', {n: r.deleted_now}) : t('Auto delete saved.'), 'ok');
        if (r.deleted_now && onDeleted) onDeleted();
      } catch (error) { toast(error.message, 'bad'); show(current); }
    }
    select.addEventListener('change', () => {
      if (select.value === 'custom') { custom.hidden = false; days.value = current && ![7, 30].includes(current) ? current : ''; days.focus(); return; }
      apply(Number(select.value));
    });
    save.addEventListener('click', () => {
      const d = Math.round(Number(days.value));
      if (!(d >= 1 && d <= 3650)) { toast(t('Enter between 1 and 3650 days.'), 'bad'); return; }
      apply(d);
    });
    custom.hidden = true;
    api('/api/retention').then(r => show(r.days)).catch(() => { note.textContent = ''; });
    return box;
  }

  function LeafDetail(root, id) {
    root.append(h('a', {class: 'back', href: '#/leaves'}, icon('back'), 'All leaves'));
    const body = h('div', {}, skeleton(2));
    root.append(body);
    (async () => {
      try {
        const row = await api('/api/inspections/' + encodeURIComponent(id));
        const wf = row.workflow || {};
        const pred = wf.prediction || {};
        const q = pred.quality || {};
        const k = kind(row);
        const [title, sub] = ROUTE[wf.route] || [KIND[k], ''];
        setTitle(pred.display_name || 'Leaf report');
        const treat = wf.treatment;
        fill(body, h('div', {class: 'detail'},
          h('div', {class: 'stack'},
            h('div', {class: 'photo'}, row.image_url ? h('img', {src: row.image_url, alt: 'Analysed leaf photo with detected leaf box'}) : h('div', {class: 'empty', text: 'No photo was saved for this check.'})),
            card('Details', h('dl', {class: 'kv'},
              h('dt', {text: 'Checked'}), h('dd', {text: when(row.created_at_utc)}),
              h('dt', {text: 'Plant / place'}), h('dd', {text: row.sample_id || '—'}),
              h('dt', {text: 'Source'}), h('dd', {text: ({camera_capture: 'Camera', autopilot_camera: 'Patrol camera', browser_upload: 'Uploaded photo', api_upload: 'Uploaded photo'})[row.source] || row.source}),
              row.mission_id ? h('dt', {text: 'Patrol'}) : null, row.mission_id ? h('dd', {}, h('a', {href: '#/patrol/' + encodeURIComponent(row.mission_id), text: t('Stop {n}', {n: row.station_index}) + ' →'})) : null,
              h('dt', {text: 'Leaf found'}), h('dd', {text: (wf.leaf || {}).detected ? t('Yes') + ' (' + pct((wf.leaf || {}).confidence) + ')' : 'No'}),
              h('dt', {text: 'Model time'}), h('dd', {text: pred.inference_ms != null ? pred.inference_ms.toFixed(1) + ' ms' : '—'}),
              h('dt', {text: 'Report ID'}), h('dd', {class: 'small', text: row.id})))),
          h('div', {class: 'stack'},
            h('div', {class: 'verdict ' + k}, h('div', {}, title, h('small', {text: sub}))),
            pred.display_name ? card('What the model sees',
              h('p', {style: 'margin:.1rem 0 .5rem'}, h('strong', {text: pred.display_name}), ' · ' + t('{p} confidence', {p: pct(pred.confidence)})),
              h('div', {class: 'stack'}, (pred.top_k || []).map(item => h('div', {class: 'bar-row'},
                h('span', {text: String(item.class).replace('___', ' — ').replace(/_/g, ' ')}), h('strong', {text: pct(item.confidence)}),
                h('div', {class: 'progress'}, h('span', {style: 'width:' + Math.round(item.confidence * 100) + '%'})))))) : null,
            pred.display_name ? card('Photo quality',
              h('div', {class: 'notice ' + (q.accepted ? 'ok' : 'warn'), text: q.accepted ? 'Good enough to judge.' : t('Problem:') + ' ' + ((q.reasons || []).join(', ') || t('low quality'))}),
              h('dl', {class: 'kv', style: 'margin-top:.5rem'},
                ['brightness', 'contrast', 'colorfulness', 'edge_strength'].flatMap(key => q[key] != null ? [h('dt', {text: key.replace('_', ' ')}), h('dd', {text: Number(q[key]).toFixed(1)})] : []))) : null,
            treat && treat.source === 'rag_required' ? h('section', {class: 'card guidance'}, h('h2', {text: 'What to do now'}),
              h('ul', {}, h('li', {text: 'Mark this plant and look at the leaves on nearby plants.'}),
                h('li', {text: 'Remove badly affected leaves only if an expert agrees, and keep tools clean.'}),
                h('li', {text: 'Do not spray anything until a crop expert confirms the disease.'})),
              h('p', {class: 'small muted', style: 'margin-top:.6rem', text: 'গাছটি চিহ্নিত করুন। বিশেষজ্ঞ নিশ্চিত না করা পর্যন্ত স্প্রে করবেন না। Ask the assistant for approved guidance.'})) :
            treat ? h('section', {class: 'card guidance'}, h('h2', {text: treat.title || 'Guidance'}),
              (treat.organic || []).length ? [h('h3', {text: 'Cultural and organic steps'}), h('ul', {}, treat.organic.map(x => h('li', {text: x})))] : null,
              (treat.chemical || []).length ? [h('h3', {text: 'Chemical options (only with expert approval)'}), h('ul', {}, treat.chemical.map(x => h('li', {text: x})))] : null,
              (treat.monitoring || []).length ? [h('h3', {text: 'Keep watching'}), h('ul', {}, treat.monitoring.map(x => h('li', {text: x})))] : null,
              treat.warning ? h('p', {class: 'notice warn', style: 'margin-top:.5rem', text: treat.warning}) : null) : null,
            h('div', {class: 'row'},
              h('a', {class: 'btn', href: '#/assistant/' + encodeURIComponent(row.id)}, icon('chat'), k === 'disease' ? 'Ask what to do' : 'Ask the assistant'),
              h('a', {class: 'btn secondary', href: '/report/' + encodeURIComponent(row.id), target: '_blank', text: 'Printable report'}),
              h('button', {class: 'btn danger-ghost', type: 'button', onclick: async e => {
                const button = e.currentTarget;
                if (!confirm(t('Delete this leaf report and its photo? This cannot be undone.'))) return;
                button.disabled = true;
                try { await api('/api/inspections/' + encodeURIComponent(row.id) + '/delete', {}, true); toast(t('Report deleted.'), 'ok'); location.hash = '#/leaves'; }
                catch (error) { toast(error.message, 'bad'); button.disabled = false; }
              }}, icon('trash'), 'Delete report')))));
      } catch (error) { fill(body, h('div', {class: 'notice bad', text: error.message})); }
    })();
    return {};
  }

  // ============================================================ ASSISTANT
  const Assistant = {
    title: 'Assistant', nav: 'assistant',
    render(root, id) {
      const C = S.chat;
      if (id && id !== C.inspection) { C.inspection = id; C.messages = []; C.history = []; }
      const select = h('select', {'aria-label': 'What to talk about'}, h('option', {value: '', text: 'General chat'}));
      const lang = h('select', {'aria-label': 'Reply language'},
        [['auto', 'Auto'], ['en', 'English'], ['bn', 'বাংলা'], ['bn-Latn', 'Banglish']].map(([v, l]) => h('option', {value: v, text: l})));
      lang.value = C.language;
      const leafBox = h('div', {});
      const messages = h('div', {class: 'messages', role: 'log', 'aria-live': 'polite'});
      const input = h('input', {maxlength: '700', autocomplete: 'off', placeholder: 'Type a message… / আপনার প্রশ্ন লিখুন…', 'aria-label': 'Message'});
      const send = h('button', {class: 'btn', type: 'submit', 'aria-label': 'Send'}, icon('send'));
      const PROMPTS = {
        en: {hello: 'Hi!', explain: 'Explain this result simply and tell me what to do now.', prevent: 'What should I do now to reduce the risk of spread?', help: 'What can you do?'},
        bn: {hello: 'হ্যালো', explain: 'এই ফলটি সহজভাবে বুঝিয়ে বলুন এবং এখন কী করব?', prevent: 'রোগ ছড়ানো বন্ধ করতে এখন কী কী করব?', help: 'সাহায্য করুন'},
        'bn-Latn': {hello: 'Kemon achen?', explain: 'Amar gacher report ta sohoj kore bujhiye bolen', prevent: 'Rog chhorano kivabe thamabo?', help: 'Ki korte paro?'},
      };
      const prompts = h('div', {class: 'prompts'}, [['explain', 'Explain this leaf'], ['prevent', 'Stop the spread'], ['help', 'What can you do?'], ['hello', 'Say hello']]
        .map(([key, label]) => h('button', {type: 'button', 'data-p': key, onclick: () => quick(key), text: label})));
      const form = h('form', {class: 'composer', onsubmit: e => { e.preventDefault(); ask(input.value); }}, input, send);
      root.append(h('div', {class: 'chat'},
        h('section', {class: 'card stack'}, h('h2', {text: 'Talk about'}), select, leafBox,
          h('label', {class: 'field'}, 'Reply language', lang),
          h('button', {class: 'btn secondary', type: 'button', onclick: () => { C.messages = []; C.history = []; draw(); input.focus(); }}, icon('refresh'), 'New conversation'),
          h('p', {class: 'small muted', text: 'Plant advice uses only approved local sources and the saved report. Always confirm treatment with a crop expert.'})),
        h('section', {class: 'card chat-box'}, messages, prompts, form)));

      function bubble(m) {
        const b = h('div', {class: 'bubble ' + (m.role === 'user' ? 'user' : 'bot') + (m.error ? ' err' : '')});
        if (m.typing) { b.append(h('span', {class: 'typing'}, h('span'), h('span'), h('span')), m.text ? h('small', {text: m.text}) : null); return b; }
        b.appendChild(document.createTextNode(m.text));
        if (m.source) {
          let url = null; try { url = new URL(m.source.url); } catch (_) { url = null; }
          b.appendChild(h('small', {}, 'Source: ', url && /^https?:$/.test(url.protocol) ? h('a', {href: url.href, target: '_blank', rel: 'noopener noreferrer', text: m.source.title}) : m.source.title));
        }
        return b;
      }
      function greeting() {
        return {role: 'bot', text: t(C.inspection ? "Let's talk about this leaf. What would you like to know? / এই পাতা নিয়ে কী জানতে চান?" : 'Hi! Ask me about your plants, or pick a leaf report on the left. / হ্যালো! কী জানতে চান?')};
      }
      function draw() {
        fill(messages, ...[greeting()].concat(C.messages).map(bubble));
        messages.scrollTop = messages.scrollHeight;
        send.disabled = select.disabled = lang.disabled = C.busy;
        prompts.querySelectorAll('button').forEach(b => { b.disabled = C.busy || (['explain', 'prevent'].includes(b.dataset.p) && !C.inspection); });
      }
      async function drawLeaf() {
        fill(leafBox, );
        if (!C.inspection) return;
        try {
          const row = await api('/api/inspections/' + encodeURIComponent(C.inspection));
          const k = kind(row);
          fill(leafBox, h('a', {class: 'context-leaf', href: '#/leaf/' + encodeURIComponent(row.id), style: 'color:inherit;text-decoration:none'},
            row.image_url ? h('img', {src: row.image_url, alt: ''}) : null,
            h('div', {}, h('div', {}, h('strong', {text: row.display_name})), h('span', {class: 'tag ' + k, text: t(KIND[k]) + ' · ' + pct(row.confidence)}))));
        } catch (_) { fill(leafBox, h('p', {class: 'notice warn', text: 'That report is no longer available.'})); }
      }
      function quick(key) { const set = PROMPTS[C.language] || PROMPTS.en; ask(set[key]); }
      async function ask(text) {
        text = (text || '').trim();
        if (!text || C.busy) return;
        input.value = '';
        C.messages.push({role: 'user', text});
        const pending = {role: 'bot', typing: true, text: ''};
        C.messages.push(pending);
        C.busy = true; draw();
        const slow = setTimeout(() => { pending.text = 'Still thinking. Longer answers take a moment on the Pi…'; if (S.view && S.view.chatDraw) S.view.chatDraw(); }, 6000);
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 130000);
        try {
          const response = await fetch('/api/chat', {method: 'POST', signal: controller.signal, headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({inspection_id: C.inspection, language: C.language, message: text, history: C.history.slice(-6)})});
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || 'The assistant could not answer.');
          C.messages.splice(C.messages.indexOf(pending), 1, {role: 'bot', text: data.reply, source: ((data.rag || {}).sources || [])[0]});
          C.history.push({role: 'user', content: text}, {role: 'assistant', content: data.reply});
          if (C.history.length > 12) C.history.splice(0, C.history.length - 12);
        } catch (error) {
          C.messages.splice(C.messages.indexOf(pending), 1, {role: 'bot', error: true, text: error.name === 'AbortError' ? 'That took too long. Try a shorter question.' : error.message});
          if (!input.value) input.value = text;
        } finally {
          clearTimeout(slow); clearTimeout(timeout);
          C.busy = false;
          if (S.view && S.view.chatDraw) S.view.chatDraw();
          if (input.isConnected) input.focus();
        }
      }
      select.addEventListener('change', () => { C.inspection = select.value; C.messages = []; C.history = []; draw(); drawLeaf(); });
      lang.addEventListener('change', () => { C.language = lang.value; C.messages = []; C.history = []; draw(); });
      (async () => {
        try {
          const data = await api('/api/history?limit=40');
          data.inspections.forEach(r => select.appendChild(h('option', {value: r.id, text: t(r.display_name) + ' · ' + (r.sample_id || when(r.created_at_utc))})));
          if (C.inspection && !data.inspections.some(r => r.id === C.inspection)) select.appendChild(h('option', {value: C.inspection, text: 'Selected report'}));
          select.value = C.inspection;
        } catch (_) { /* general chat still works */ }
      })();
      draw(); drawLeaf();
      setTimeout(() => input.focus(), 50);
      return {chatDraw: draw};
    },
  };

  // =============================================================== SYSTEM
  const System = {
    title: 'System', nav: 'system',
    render(root) {
      const body = h('div', {class: 'grid cols-2'}, skeleton(4));
      root.append(body);
      (async () => {
        try {
          const d = await api('/health');
          const r = d.robot || {}, b = r.buzzer || {}, c = d.camera || {}, chat = d.chat || {}, rag = chat.treatment_rag || {}, sens = d.sensors || {};
          const yes = v => v ? 'Yes' : 'No';
          fill(body, 
            card('Robot',
              h('div', {class: 'notice ' + (r.hardware_ready ? 'ok' : 'warn'), text: r.hardware_ready ? 'Motor drivers ready.' : (r.configuration_message || 'Motor drivers not ready.')}),
              h('dl', {class: 'kv', style: 'margin-top:.5rem'},
                h('dt', {text: 'Drive'}), h('dd', {text: '2 × L298N, 4-wheel skid steer'}),
                h('dt', {text: 'GPIO header'}), h('dd', {text: gpioText(r.gpio)}),
                h('dt', {text: 'Patrol method'}), h('dd', {text: r.navigation_mode === 'line_follow' ? 'Follow floor line' : 'Timed stops'}),
                h('dt', {text: 'Stop switch'}), h('dd', {text: r.physical_estop ? 'Fitted' : 'Not fitted (use the main power switch)'}),
                h('dt', {text: 'Buzzer'}), h('dd', {text: b.enabled ? t('{type} on GPIO{pin}', {type: b.type, pin: b.pin}) : t('Off') + (b.message ? ' · ' + b.message : '')}),
                h('dt', {text: 'Camera turn motor'}), h('dd', {text: yes(r.camera_pan_ready)}),
                h('dt', {text: 'Automatic spraying'}), h('dd', {text: 'Never (not built in)'})),
              h('div', {class: 'row', style: 'margin-top:.6rem'},
                h('button', {class: 'btn secondary small', onclick: () => command('buzzer_test').then(() => toast('Beep!')).catch(e => toast(e.message, 'bad'))}, icon('bell'), 'Beep test'),
                h('button', {class: 'btn secondary small', onclick: () => command('reset').then(() => toast('Ready again.', 'ok')).catch(e => toast(e.message, 'bad')), text: 'Reset stop'}))),
            card('Camera', h('dl', {class: 'kv'},
              h('dt', {text: 'Running'}), h('dd', {text: yes(c.running)}), h('dt', {text: 'Frame'}), h('dd', {text: (c.frame_size || []).join(' × ') || '—'}),
              h('dt', {text: 'Fresh image'}), h('dd', {text: yes(c.frame_ready)}), c.error ? h('dt', {text: 'Error'}) : null, c.error ? h('dd', {text: c.error}) : null)),
            card('Leaf model', h('dl', {class: 'kv'},
              h('dt', {text: 'Model'}), h('dd', {text: 'MobileNetV3-Small FP16'}), h('dt', {text: 'Runtime'}), h('dd', {text: d.runtime}),
              h('dt', {text: 'Classes'}), h('dd', {text: String(d.classes)}), h('dt', {text: 'Leaves checked'}), h('dd', {text: String(d.inspections)}),
              h('dt', {text: 'Model hash'}), h('dd', {class: 'small', text: (d.model_sha256 || '').slice(0, 16) + '…'})),
              h('p', {class: 'small muted', style: 'margin-top:.5rem', text: 'Tested on PlantVillage images. Greenhouse accuracy is still being measured, so confirm findings in the field.'})),
            card('Assistant', h('dl', {class: 'kv'},
              h('dt', {text: 'Local model'}), h('dd', {text: chat.ollama_model || chat.local_model || 'Local LLM'}),
              h('dt', {text: 'Approved sources'}), h('dd', {text: t('{n} documents', {n: rag.approved_documents ?? '–'})}),
              h('dt', {text: 'Cloud helper'}), h('dd', {text: d.gemini_enabled ? 'Gemini on (no photos sent)' : 'Off'}))),
            card('Greenhouse sensors', h('p', {class: 'muted', text: sens.status === 'not_configured' ? 'No sensors connected yet.' : t('Status:') + ' ' + sens.status}),
              sens.device_temperature_c != null ? h('span', {class: 'chip', text: t('Pi temperature {v} °C', {v: sens.device_temperature_c})}) : null),
            card('Links', h('div', {class: 'stack'},
              h('a', {href: location.protocol + '//' + location.hostname + ':8000/', target: '_blank', rel: 'noopener', text: 'Switch project (Agribot / Smart Lamp) ↗'}),
              h('a', {href: '/farmer', text: 'Simple farm reports page'}),
              h('a', {href: '/history.csv', text: 'Download every leaf check (CSV)'}),
              h('a', {href: '/health', target: '_blank', text: 'Technical health data (JSON)'})),
              h('p', {class: 'small muted', style: 'margin-top:.5rem', text: 'Install on a phone: open this page in Chrome or Safari, then choose “Add to Home screen”.'})));
        } catch (error) { fill(body, h('div', {class: 'notice bad', text: error.message})); }
      })();
      return {};
    },
  };

  // =============================================================== router
  const ROUTES = {home: Home, drive: Drive, patrol: Patrol, leaves: Leaves, leaf: Leaves, assistant: Assistant, system: System};
  function setTitle(text) { text = t(text); $('view-title').textContent = text; document.title = text + ' · Agribot'; }
  // Screen transitions: tabs slide toward the tab you picked, opening a report slides in from the right,
  // going back slides from the left. Only the content area moves; the header, tab bar and STOP stay put.
  const NAV_ORDER = ['home', 'drive', 'patrol', 'leaves', 'assistant', 'system'];
  let lastNav = null, lastDepth = 0;
  function enterAnimation(root, nav, depth) {
    let kind = 'fade';
    if (lastNav && lastNav !== nav) kind = NAV_ORDER.indexOf(nav) > NAV_ORDER.indexOf(lastNav) ? 'next' : 'prev';
    else if (lastNav && depth !== lastDepth) kind = depth > lastDepth ? 'next' : 'prev';
    lastNav = nav; lastDepth = depth;
    root.removeAttribute('data-enter');
    void root.offsetWidth;  // restart the animation
    root.dataset.enter = kind;
    clearTimeout(enterAnimation.timer);  // a timer, not animationend, so a hidden tab cannot leave it set
    enterAnimation.timer = setTimeout(() => root.removeAttribute('data-enter'), 450);
  }
  function route() {
    const parts = location.hash.replace(/^#\/?/, '').split('/');
    const name = ROUTES[parts[0]] ? parts[0] : 'home';
    const param = parts[1] ? decodeURIComponent(parts[1]) : null;
    if (S.view && S.view.destroy) { try { S.view.destroy(); } catch (_) { /* ignore */ } }
    const view = ROUTES[name];
    const root = $('view');
    root.replaceChildren();
    setTitle(view.title);
    document.querySelectorAll('[data-route]').forEach(a => a.classList.toggle('active', a.dataset.route === view.nav));
    document.body.dataset.view = view.nav;
    S.view = view.render(root, param) || {};
    enterAnimation(root, view.nav, param ? 1 : 0);
    root.focus({preventScroll: true});
    window.scrollTo(0, 0);
  }
  // Old links such as /?inspection=<id> open the matching report.
  const legacy = new URLSearchParams(location.search).get('inspection');
  if (legacy) history.replaceState(null, '', '/#/leaf/' + encodeURIComponent(legacy));
  // Static page text (menus, tab bar, header) is translated in place; the original English is kept.
  const SHELL_SKIP = '#view, #toasts, #banner, #view-title, #robot-chip, #lang-btn';
  const shellOriginal = new Map();
  function translateShell() {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (!node.nodeValue.trim() || (node.parentElement && node.parentElement.closest(SHELL_SKIP))) continue;
      if (!shellOriginal.has(node)) shellOriginal.set(node, node.nodeValue);
      const raw = shellOriginal.get(node), core = raw.trim();
      node.nodeValue = raw.replace(core, t(core));
    }
    document.querySelectorAll('[aria-label], [title]').forEach(el => {
      if (el.closest(SHELL_SKIP)) return;
      for (const attr of ['aria-label', 'title']) {
        if (!el.hasAttribute(attr)) continue;
        const key = 'orig' + attr.replace('-', '');
        if (!(key in el.dataset)) el.dataset[key] = el.getAttribute(attr);
        el.setAttribute(attr, t(el.dataset[key]));
      }
    });
  }
  function showLang() {
    document.documentElement.lang = LANG;
    document.body.dataset.lang = LANG;
    const btn = $('lang-btn');
    btn.setAttribute('aria-label', LANG === 'bn' ? 'ভাষা: বাংলা। ইংরেজিতে দেখুন' : 'Language: English. Switch to Bangla');
    btn.title = LANG === 'bn' ? 'ইংরেজিতে দেখুন' : 'Switch to Bangla';
    translateShell();
  }
  $('lang-btn').addEventListener('click', () => {
    LANG = LANG === 'bn' ? 'en' : 'bn';
    document.cookie = 'agribot_lang=' + LANG + '; Path=/; Max-Age=31536000; SameSite=Lax';
    if (['auto', 'bn'].includes(S.chat.language)) S.chat.language = LANG === 'bn' ? 'bn' : 'auto';
    showLang();
    if (S.robot) applyRobot(S.robot);
    route();
  });
  showLang();
  window.addEventListener('hashchange', route);
  route();
  poll();
  setInterval(() => { if (!document.hidden || S.ownControl) poll(); }, 1000);
})();
