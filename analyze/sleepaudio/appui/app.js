/* good_sleep · NAS App — app.js
   Single-page App served by the NAS and bundled in the Android App: Tonight (native recorder on
   the phone, browser microphone recorder on the NAS), Report (timeline + verification queue),
   Playback (skip-silence chain / timeline mode), Settings.
   Mock night data uses the same seeded generator as ../proto.js so numbers match the
   desktop prototype and the docs. Clips are the real sample clips in
   analyze/sample-report/clips (relative), with a timed fallback when audio cannot load. */

(function () {
  'use strict';

  /* ============================================================
     0. helpers & icons
     ============================================================ */

  const $ = function (s, r) { return (r || document).querySelector(s); };
  const $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  const pad2 = function (n) { return String(n).padStart(2, '0'); };
  const round = function (v, n) { const f = Math.pow(10, n || 0); return Math.round(v * f) / f; };
  const clamp = function (v, lo, hi) { return Math.max(lo, Math.min(hi, v)); };
  /* Android WebView bridge (window.GSApp) is present only in the on-device App. */
  const NATIVE = (typeof window.GSApp !== 'undefined' && window.GSApp) ? window.GSApp : null;
  /* Outside the native App the NAS page can record with the browser microphone
     (needs a secure context: HTTPS, or localhost). Same flow as the phone. */
  const CAN_CAPTURE = !NATIVE && !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia &&
    (window.AudioContext || window.webkitAudioContext));
  const WEBINFO = { tls_port: 0, segmentSeconds: 300, version: '', loaded: false, jobAnalyzing: false };
  let PENDING = [];
  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }

  const ICONS = {
    moon: '<path d="M16.6 12.2A6.9 6.9 0 0 1 7.8 3.4a6.9 6.9 0 1 0 8.8 8.8z"/>',
    bars: '<path d="M4.5 16.2v-5.4M10 16.2V4.8M15.5 16.2V8.6"/>',
    headphones: '<path d="M4 13.2v-2.4a6 6 0 0 1 12 0v2.4"/><rect x="3" y="12.4" width="3.6" height="5.2" rx="1.6"/><rect x="13.4" y="12.4" width="3.6" height="5.2" rx="1.6"/>',
    sliders: '<path d="M4 6.6h7M15 6.6h1.4M4 13.4h1.4M9.4 13.4H16"/><circle cx="13" cy="6.6" r="1.7"/><circle cx="7.4" cy="13.4" r="1.7"/>',
    cloud: '<path d="M6.4 15.6h7.3a3.3 3.3 0 0 0 .5-6.6 4.7 4.7 0 0 0-9.1-1.3 3.9 3.9 0 0 0 1.3 7.9z"/><path d="M10 9.6v3.6M8.5 11.7l1.5 1.5 1.5-1.5"/>',
    'chevron-down': '<path d="M5 7.8l5 5 5-5"/>',
    'chevron-right': '<path d="M7.8 5l5 5-5 5"/>',
    'arrow-right': '<path d="M4 10h11M10.6 5.6L15 10l-4.4 4.4"/>',
    'arrow-up-right': '<path d="M6 14L14 6M7 6h7v7"/>',
    play: '<path d="M6.8 4.4v11.2L15.4 10z" fill="currentColor" stroke="none"/>',
    pause: '<rect x="5.6" y="4.4" width="3" height="11.2" rx="1" fill="currentColor" stroke="none"/><rect x="11.4" y="4.4" width="3" height="11.2" rx="1" fill="currentColor" stroke="none"/>',
    prev: '<path d="M14 5l-5 5 5 5"/><path d="M5.8 5v10"/>',
    next: '<path d="M6 5l5 5-5 5"/><path d="M14.2 5v10"/>',
    check: '<path d="M4.4 10.4l3.5 3.5 7.4-8.2"/>',
    x: '<path d="M5.4 5.4l9.2 9.2M14.6 5.4l-9.2 9.2"/>',
    calendar: '<rect x="3.4" y="4.8" width="13.2" height="11.8" rx="2.6"/><path d="M3.4 8.6h13.2M7 3v3.4M13 3v3.4"/>',
    mic: '<rect x="8" y="2.8" width="4" height="8.6" rx="2"/><path d="M4.8 9.4a5.2 5.2 0 0 0 10.4 0M10 14.6v2.6"/>',
    bell: '<path d="M5.4 14.6V9.2a4.6 4.6 0 0 1 9.2 0v5.4M3.8 14.6h12.4M8.4 16.8a1.8 1.8 0 0 0 3.2 0"/>',
    bolt: '<path d="M11.2 2.6L5 11h4.2l-1 6.4L15 9h-4.2z"/>',
    info: '<circle cx="10" cy="10" r="7"/><path d="M10 9.2v4.4M10 6.2v.2"/>'
  };

  function icon(name, size) {
    size = size || 20;
    return '<svg width="' + size + '" height="' + size + '" viewBox="0 0 20 20" fill="none" stroke="currentColor" ' +
      'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (ICONS[name] || '') + '</svg>';
  }

  function mountIcons(root) {
    $$('[data-icon]', root || document).forEach(function (n) {
      if (n.dataset.iconDone === '1') return;
      n.innerHTML = icon(n.dataset.icon, parseInt(n.dataset.iconSize || '20', 10));
      n.dataset.iconDone = '1';
    });
  }

  /* ============================================================
     1. data — three nights, same generator as ../proto.js
     ============================================================ */

  const API_BASE = '/api';
  const KIND_LABEL = { snore: '鼾声', talk: '梦话', cough: '咳嗽', gap: '疑似间隙' };
  const OUTBOX_KEY = 'gs-app-outbox-v1';
  let NIGHTS = [];
  let LATEST = null;
  let API_ONLINE = false;
  let outbox = [];
  let flushBusy = false;

  /* NAS App API (watch.py :8099) read from the phone through the native bridge.
     Going through GSApp keeps the WebView free of CORS and lets clips / report
     links be plain absolute URLs on the NAS. */
  const NAS = { enabled: false, base: '', online: false, nights: 0 };
  let SRC_COUNTS = { local: 0, nas: 0 };
  let SRC_BY_ID = {};

  function mulberry32(seed) {
    let a = seed >>> 0;
    return function () {
      a = (a + 0x6D2B79F5) >>> 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function apiGet(path) {
    return fetch(API_BASE + path, { headers: { Accept: 'application/json' }, cache: 'no-store' })
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      });
  }

  function apiSend(method, path, body) {
    const opts = { method: method, headers: { Accept: 'application/json' }, cache: 'no-store' };
    if (body) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    return fetch(API_BASE + path, opts).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    });
  }

  function hydrateNight(raw) {
    const night = raw;
    night._baseStats = Object.assign({}, raw.stats || {});
    const byKey = {};
    (night.events || []).forEach(function (e) { e.key = e.kind + '@' + e.start; byKey[e.key] = e; });
    (night.gaps || []).forEach(function (g) { g.key = 'gap@' + g.start; byKey[g.key] = g; });
    night.audit = night.audit || [];
    night.audit.forEach(function (e) { e.key = e.kind + '@' + e.start; e.audit = true; byKey[e.key] = e; });
    night.auditSorted = night.audit.slice().sort(function (a, b) { return a.conf - b.conf || a.start - b.start; });
    night.gapsSorted = (night.gaps || []).slice().sort(function (a, b) { return a.start - b.start; });
    night.byKey = byKey;
    night._cues = null;
    night.reg.id = night.id;
    return night;
  }

  /* ---------- NAS source (phone only) ---------- */

  function refreshNasConfig() {
    if (!NATIVE) return;
    let st = {};
    try { st = JSON.parse(NATIVE.settings()) || {}; } catch (e) { st = {}; }
    const base = st.nasUrl ? String(st.nasUrl).replace(/\/+$/, '') : '';
    NAS.enabled = !!base;
    NAS.base = base;
  }

  function nasCall(method, path, body) {
    if (!NATIVE || !NAS.enabled) return Promise.reject(new Error('NAS 未配置'));
    let raw;
    try {
      if (method === 'GET') raw = NATIVE.nasGet(path);
      else if (method === 'DELETE') raw = NATIVE.nasDelete(path);
      else raw = NATIVE.nasPost(path, JSON.stringify(body || {}));
    } catch (e) { return Promise.reject(e); }
    let d;
    try { d = JSON.parse(raw); } catch (e) { return Promise.reject(new Error('NAS 返回无法解析')); }
    if (!d || !d.ok) return Promise.reject(new Error((d && d.error) || 'NAS 请求失败'));
    return Promise.resolve(d);
  }

  function nasAbs(u) {
    if (typeof u !== 'string' || !u) return u;
    if (/^https?:\/\//i.test(u) || u.charAt(0) !== '/') return u;
    return NAS.base + u;
  }

  function prefixNasNight(n) {
    ['events', 'gaps', 'audit'].forEach(function (k) {
      (n[k] || []).forEach(function (it) { if (it && it.clip) it.clip = nasAbs(it.clip); });
    });
    if (n.links) {
      Object.keys(n.links).forEach(function (k) { if (n.links[k]) n.links[k] = nasAbs(n.links[k]); });
    }
    return n;
  }

  function nightTs(id) {
    const m = /(\d{8})-(\d{6})/.exec(id || '');
    return m ? parseInt(m[1] + m[2], 10) : 0;
  }

  /* Local nights (recorded on this phone) + NAS nights (uploaded) in one list.
     Same session on both sides is shown once, preferring the NAS copy. */
  function mergeNights(local, nas) {
    const seen = {};
    const out = [];
    local.forEach(function (n) { n._src = 'local'; });
    nas.forEach(function (n) {
      n._src = 'nas';
      if (NAS.base) prefixNasNight(n);
      seen[n.id] = true;
    });
    nas.forEach(function (n) { out.push(n); });
    local.forEach(function (n) { if (!seen[n.id]) out.push(n); });
    out.sort(function (a, b) { return nightTs(b.id) - nightTs(a.id); });
    let maxNas = 0;
    nas.forEach(function (n) { maxNas = Math.max(maxNas, (n.reg && n.reg.no) || 0); });
    let nextNo = maxNas;
    // Local-only nights are newer recordings still waiting for upload; number
    // them after the NAS nights so "第 N 夜" keeps counting forward.
    out.filter(function (n) { return n._src === 'local'; })
      .sort(function (a, b) { return nightTs(a.id) - nightTs(b.id); })
      .forEach(function (n) {
        nextNo += 1;
        if (n.reg) { n.reg.no = nextNo; n.reg.label = '第 ' + nextNo + ' 夜'; }
      });
    return out;
  }

  function applyLabelsFromServer(night) {
    const map = {};
    (night.labels || []).forEach(function (l) {
      if (!l || !l.key) return;
      map[l.key] = l.v === 'wrong' ? { v: 'wrong', label: l.label || '' } : { v: 'right' };
    });
    store.audit[night.id] = map;
  }

  function applyNights(list) {
    NIGHTS = (list || []).map(hydrateNight);
    LATEST = NIGHTS[0] || null;
    SRC_BY_ID = {};
    NIGHTS.forEach(function (n) {
      SRC_BY_ID[n.id] = n._src || 'local';
      applyLabelsFromServer(n);
    });
    // Replay unsent local judgements so the UI never loses a tap during a NAS blip.
    outbox.forEach(function (op) {
      const n = nightById(op.night);
      if (!n) return;
      if (!store.audit[n.id]) store.audit[n.id] = {};
      if (op.reset) store.audit[n.id] = {};
      else if (op.remove) delete store.audit[n.id][op.key];
      else store.audit[n.id][op.key] = op.verdict === 'wrong'
        ? { v: 'wrong', label: op.label || '' } : { v: 'right' };
    });
    NIGHTS.forEach(recomputeStats);
    if (!nightById(store.nightId)) store.nightId = LATEST ? LATEST.id : null;
  }

  function loadNights() {
    refreshNasConfig();
    const localLimit = NATIVE ? 6 : 200;
    const localP = apiGet('/nights?limit=' + localLimit).then(function (d) {
      if (!d || !d.ok) throw new Error('bad payload');
      return d.nights || [];
    }).catch(function (e) { return { __err: e }; });
    const nasP = (NATIVE && NAS.enabled)
      ? nasCall('GET', '/api/nights?limit=12').then(function (d) {
          NAS.online = true;
          return d.nights || [];
        }).catch(function () {
          NAS.online = false;
          return null;
        })
      : Promise.resolve(null);
    return Promise.all([localP, nasP]).then(function (res) {
      const local = Array.isArray(res[0]) ? res[0] : null;
      const nas = res[1]; // array, or null when disabled / unreachable
      if (!local && !nas) throw (res[0] && res[0].__err) || new Error('offline');
      API_ONLINE = true;
      const merged = mergeNights(local || [], nas || []);
      SRC_COUNTS = { local: (local || []).length, nas: (nas || []).length };
      NAS.nights = (nas || []).length;
      applyNights(merged);
      return { ok: true, nights: merged };
    });
  }

  function refreshNights(showToast) {
    return loadNights().then(function () {
      renderTonightLast();
      setTabBadges();
      if (store.tab === 'report') { reportDirty = true; renderReport(); }
      if (store.tab === 'listen') { listenDirty = true; buildListen(); }
      if (store.tab === 'me') paintMe();
      if (!NATIVE) refreshWebStatus();
      flushOutbox();
      if (showToast) toast('已刷新 · 共 ' + NIGHTS.length + ' 晚');
    });
  }

  function loadOutbox() {
    try {
      const raw = localStorage.getItem(OUTBOX_KEY);
      const arr = raw ? JSON.parse(raw) : [];
      if (Array.isArray(arr)) outbox = arr.filter(function (op) { return op && typeof op.night === 'string'; });
    } catch (e) { outbox = []; }
  }

  function saveOutbox() {
    try { localStorage.setItem(OUTBOX_KEY, JSON.stringify(outbox)); } catch (e) { /* ignore */ }
  }

  function queueLabel(op) {
    outbox.push(op);
    saveOutbox();
    flushOutbox();
  }

  function flushOutbox() {
    if (!API_ONLINE || flushBusy || !outbox.length) return;
    flushBusy = true;
    const op = outbox[0];
    const path = '/nights/' + encodeURIComponent(op.night) + '/labels';
    const src = SRC_BY_ID[op.night] || 'local';
    const send = function (method, payload) {
      // apiSend() resolves against API_BASE ('/api'); nasCall needs the full path.
      return src === 'nas' ? nasCall(method, '/api' + path, payload) : apiSend(method, path, payload);
    };
    let req;
    if (op.reset) req = send('DELETE');
    else if (op.remove) req = send('POST', { key: op.key, remove: true });
    else req = send('POST', { key: op.key, verdict: op.verdict, label: op.label || '' });
    req.then(function () {
      outbox.shift();
      saveOutbox();
      flushBusy = false;
      flushOutbox();
    }).catch(function () {
      flushBusy = false;
      toast(NATIVE ? '未能保存核验标签，稍后自动重试' : '未能写入 NAS，稍后自动重试');
      setTimeout(flushOutbox, 4000);
    });
  }

  function nightById(id) { return NIGHTS.find(function (n) { return n.id === id; }) || null; }

  /* ---------- time formatting ---------- */

  function wall(night, t, withSec) {
    const tt = (night.reg.startSec + Math.max(0, t)) % 86400;
    const h = Math.floor(tt / 3600), m = Math.floor((tt % 3600) / 60), s = Math.floor(tt % 60);
    return withSec === false ? pad2(h) + ':' + pad2(m) : pad2(h) + ':' + pad2(m) + ':' + pad2(s);
  }
  function span(sec) {
    const t = Math.max(0, Math.round(sec || 0));
    const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = t % 60;
    return h ? h + ':' + pad2(m) + ':' + pad2(s) : pad2(m) + ':' + pad2(s);
  }
  function fmtSec(sec) {
    const t = Math.max(0, Math.round(sec || 0));
    const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = t % 60;
    return h ? h + ':' + pad2(m) + ':' + pad2(s) : m + ':' + pad2(s);
  }
  function humanDur(sec) {
    const t = Math.max(0, Math.round(sec || 0));
    const h = Math.floor(t / 3600), m = Math.round((t % 3600) / 60);
    if (h && m) return h + ' 小时 ' + m + ' 分';
    if (h) return h + ' 小时';
    return m + ' 分';
  }
  function humanShort(sec) {
    sec = Math.max(0, Math.round(sec));
    if (sec >= 3600) return Math.floor(sec / 3600) + ' 小时 ' + Math.round((sec % 3600) / 60) + ' 分';
    if (sec >= 60) return Math.floor(sec / 60) + ' 分 ' + (sec % 60) + ' 秒';
    return sec + ' 秒';
  }
  function fmtDb(v) { return '−' + Math.abs(v).toFixed(1) + ' dBFS'; }
  function confClass(c) { return c < 0.55 ? 'low' : c < 0.75 ? 'mid' : ''; }

  /* ============================================================
     2. store & persistence
     ============================================================ */

  const AUDIT_KEY = 'gs-app-audit-v1';
  const THEME_KEY = 'gs-app-theme';

  const store = {
    tab: 'tonight',
    nightId: null,
    audit: {},
    permAsked: false,
    reportTab: 'audit',
    reportLimit: 30
  };

  function saveAudit() {
    if (API_ONLINE) return; // labels.csv on the NAS is the source of truth
    try { localStorage.setItem(AUDIT_KEY, JSON.stringify(store.audit)); } catch (e) { /* ignore */ }
  }
  function getJudged(night, key) {
    const m = store.audit[night.id];
    return (m && m[key]) || null;
  }
  function activeNight() { return nightById(store.nightId) || NIGHTS[0] || null; }
  function effectiveKind(night, it) {
    const j = getJudged(night, it.key);
    return (j && j.v === 'wrong' && j.label) ? j.label : it.kind;
  }
  function gapVoided(night, g) {
    const j = getJudged(night, g.key);
    return !!(j && j.v === 'wrong' && (j.label === 'notgap' || j.label === 'other' || j.label === 'breath'));
  }

  /* Recompute display stats from auto results + human corrections.
     A wrong event label moves its duration out of the auto class and into the
     corrected one; a gap judged as notgap/other/breath stops counting as a gap.
     Episode durations are merged spans (approximate vs raw-event seconds). */
  function recomputeStats(night) {
    const base = night._baseStats || night.stats || {};
    const s = Object.assign({}, base);
    const duration = Number(base.duration || (night.reg && night.reg.duration) || 0);
    let snoreS = Number(base.snoreS || 0), talkS = Number(base.talkS || 0), coughS = Number(base.coughS || 0);
    let sn = 0, tk = 0, ck = 0, corrected = 0;
    (night.events || []).forEach(function (e) {
      const j = getJudged(night, e.key);
      let k = e.kind;
      if (j && j.v === 'wrong' && j.label && j.label !== e.kind) {
        k = j.label;
        corrected++;
        const d = Number(e.dur || 0);
        if (e.kind === 'snore') snoreS -= d; else if (e.kind === 'talk') talkS -= d; else if (e.kind === 'cough') coughS -= d;
        if (k === 'snore') snoreS += d; else if (k === 'talk') talkS += d; else if (k === 'cough') coughS += d;
      }
      if (k === 'snore') sn++; else if (k === 'talk') tk++; else if (k === 'cough') ck++;
    });
    snoreS = Math.max(0, snoreS); talkS = Math.max(0, talkS); coughS = Math.max(0, coughS);

    let gapRemovedDur = 0;
    const keptGaps = [];
    (night.gaps || []).forEach(function (g) {
      if (gapVoided(night, g)) gapRemovedDur += Number(g.dur || 0);
      else keptGaps.push(g);
    });
    let longest = 0;
    keptGaps.forEach(function (g) { longest = Math.max(longest, Number(g.dur || 0)); });

    s.snoreS = +snoreS.toFixed(1);
    s.talkS = +talkS.toFixed(1);
    s.coughS = +coughS.toFixed(1);
    s.snorePct = duration > 0 ? +(snoreS / duration * 100).toFixed(1) : 0;
    s.snoreEpisodes = sn; s.talkEpisodes = tk; s.coughEpisodes = ck;
    if (Array.isArray(night.gaps)) {
      s.gaps = keptGaps.length;
      s.longestGap = Math.round(longest * 10) / 10;
    }
    const audibleS = snoreS + talkS + coughS;
    const baseCueS = Number(base.cueS || 0);
    const baseGapS = Math.max(0, baseCueS - Number(base.audibleS || 0));
    const cueS = Math.max(0, audibleS + Math.max(0, baseGapS - gapRemovedDur));
    s.audibleS = +audibleS.toFixed(1);
    s.cueS = +cueS.toFixed(1);
    s.cueShare = duration > 0 ? cueS / duration : Number(base.cueShare || 0);
    s.corrected = corrected;
    s.gapCorrected = keptGaps.length === (night.gaps || []).length ? 0 : (night.gaps || []).length - keptGaps.length;
    night.stats = s;
  }

  function auditStats(night) {
    const m = store.audit[night.id] || {};
    let done = 0, right = 0, wrong = 0;
    night.audit.forEach(function (e) {
      const j = m[e.key];
      if (j) { done++; if (j.v === 'right') right++; else wrong++; }
    });
    return { total: night.audit.length, done: done, pending: night.audit.length - done, right: right, wrong: wrong };
  }

  /* ============================================================
     3. Clip engine — real audio with a timed fallback
     ============================================================ */

  const Clip = (function () {
    const audio = new Audio();
    audio.preload = 'auto';
    let ses = null;
    let seq = 0;
    let simTimer = null;

    function clearSim() { if (simTimer) { clearInterval(simTimer); simTimer = null; } }
    function emitState() { if (ses && ses.cb.onState) ses.cb.onState(!!ses.playing); }
    function emitTick() {
      if (!ses) return;
      let t, d;
      if (ses.mode === 'audio') {
        t = audio.currentTime || 0;
        d = (isFinite(audio.duration) && audio.duration > 0) ? audio.duration : (ses.item.dur || t || 1);
      } else {
        t = Math.min(ses.dur, Math.max(0, (performance.now() - ses.startedAt) / 1000));
        d = ses.dur;
      }
      ses.t = t; ses.d = d;
      if (ses.cb.onTick) ses.cb.onTick(t, d);
    }
    function finish(id) {
      if (!ses || ses.id !== id) return;
      clearSim();
      ses.playing = false;
      ses.t = ses.d || ses.t;
      const s = ses;
      if (s.cb.onTick) s.cb.onTick(s.t, s.d);
      if (s.cb.onState) s.cb.onState(false);
      if (s.cb.onEnd) s.cb.onEnd(s.item);
    }
    function runSim(id) {
      clearSim();
      simTimer = setInterval(function () {
        if (!ses || ses.id !== id) { clearSim(); return; }
        emitTick();
        if ((performance.now() - ses.startedAt) / 1000 >= ses.dur) finish(id);
      }, 100);
    }
    function startSim(id) {
      if (!ses || ses.id !== id || ses.mode === 'sim') return;
      ses.mode = 'sim';
      const base = (ses.item.dur && ses.item.dur > 0) ? clamp(ses.item.dur, 2.4, 7) : 4;
      ses.dur = base;
      ses.startedAt = performance.now() - (ses.t || 0) * 1000;
      ses.playing = true;
      emitState();
      emitTick();
      runSim(id);
    }

    audio.addEventListener('timeupdate', function () { if (ses && ses.mode === 'audio') emitTick(); });
    audio.addEventListener('durationchange', function () { if (ses && ses.mode === 'audio') emitTick(); });
    audio.addEventListener('ended', function () { if (ses && ses.mode === 'audio') finish(ses.id); });
    audio.addEventListener('error', function () { if (ses && ses.mode === 'audio') startSim(ses.id); });
    audio.addEventListener('playing', function () {
      if (ses && ses.mode === 'audio') { ses.playing = true; emitState(); }
    });
    audio.addEventListener('pause', function () {
      if (ses && ses.mode === 'audio' && ses.playing) { ses.playing = false; emitState(); }
    });

    function play(item, cb, opts) {
      if (!item || !item.clip) {
        ses = null;
        if (cb && cb.onEnd) cb.onEnd(item);
        return null;
      }
      clearSim();
      try { audio.pause(); } catch (e) { /* ignore */ }
      const id = ++seq;
      ses = { id: id, item: item, mode: 'audio', cb: cb || {}, playing: false, t: 0, d: 0, startedAt: 0, dur: 0 };
      audio.src = item.clip;
      audio.volume = (opts && opts.volume != null) ? clamp(opts.volume, 0, 1) : 1;
      try { audio.currentTime = 0; } catch (e) { /* ignore */ }
      let p = null;
      try { p = audio.play(); } catch (e) { /* ignore */ }
      if (p && p.catch) {
        p.catch(function () {
          if (ses && ses.id === id && ses.mode === 'audio' && !ses.playing) startSim(id);
        });
      }
      return id;
    }
    function pause() {
      if (!ses) return;
      if (ses.mode === 'audio') {
        try { audio.pause(); } catch (e) { /* ignore */ }
        if (ses.playing) { ses.playing = false; emitState(); }
      } else if (ses.playing) {
        clearSim();
        ses.pausedAt = Math.min(ses.dur, (performance.now() - ses.startedAt) / 1000);
        ses.t = ses.pausedAt;
        ses.playing = false;
        emitState();
      }
    }
    function resume() {
      if (!ses || ses.playing) return;
      const id = ses.id;
      if (ses.mode === 'audio') {
        if (ses.t >= ses.d - 0.05) return;
        let p = null;
        try { p = audio.play(); } catch (e) { /* ignore */ }
        if (p && p.catch) p.catch(function () { if (ses && ses.id === id) startSim(id); });
      } else {
        ses.startedAt = performance.now() - (ses.pausedAt || 0) * 1000;
        ses.playing = true;
        emitState();
        runSim(id);
      }
    }
    function stop() {
      clearSim();
      ses = null;
      try { audio.pause(); audio.removeAttribute('src'); } catch (e) { /* ignore */ }
    }
    function seek(f) {
      if (!ses) return;
      f = clamp(f, 0, 1);
      if (ses.mode === 'audio') {
        if (isFinite(audio.duration) && audio.duration > 0) {
          try { audio.currentTime = f * audio.duration; } catch (e) { /* ignore */ }
          emitTick();
        }
      } else {
        ses.startedAt = performance.now() - f * ses.dur * 1000;
        ses.pausedAt = f * ses.dur;
        ses.t = f * ses.dur;
        emitTick();
      }
    }
    function setVolume(v) {
      try { audio.volume = clamp(v, 0, 1); } catch (e) { /* ignore */ }
    }

    return {
      play: play, pause: pause, resume: resume, stop: stop, seek: seek, setVolume: setVolume,
      hasSession: function () { return !!ses; },
      isPlaying: function () { return !!(ses && ses.playing); }
    };
  })();

  /* ============================================================
     4. sheets + toast
     ============================================================ */

  const sheetLayer = $('#sheetLayer');
  let sheetCtx = { name: null, onClose: null };
  let toastTimer = null;

  function toast(msg) {
    const el = $('#toast');
    if (!el) return;
    el.textContent = msg;
    el.classList.add('on');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.remove('on'); }, 2300);
  }

  function bindSheetDrag() {
    const grab = $('.sheet-grab', sheetLayer);
    const sheet = $('.sheet', sheetLayer);
    if (!grab || !sheet) return;
    let startY = 0, dy = 0, dragging = false;
    grab.addEventListener('pointerdown', function (e) {
      dragging = true; startY = e.clientY; dy = 0;
      sheetLayer.classList.add('dragging');
      try { grab.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
    });
    grab.addEventListener('pointermove', function (e) {
      if (!dragging) return;
      dy = Math.max(0, e.clientY - startY);
      sheet.style.transform = 'translateY(' + dy + 'px)';
    });
    function end() {
      if (!dragging) return;
      dragging = false;
      sheetLayer.classList.remove('dragging');
      sheet.style.transform = '';
      if (dy > 90) closeSheet();
    }
    grab.addEventListener('pointerup', end);
    grab.addEventListener('pointercancel', end);
  }

  function openSheet(name, html, onClose) {
    sheetCtx = { name: name, onClose: onClose || null };
    sheetLayer.innerHTML = '<div class="sheet-backdrop" data-close-sheet></div>' +
      '<div class="sheet" role="dialog" aria-modal="true" tabindex="-1">' + html + '</div>';
    mountIcons(sheetLayer);
    void sheetLayer.offsetWidth;
    sheetLayer.classList.add('open');
    sheetLayer.setAttribute('aria-hidden', 'false');
    bindSheetDrag();
    const sheet = $('.sheet', sheetLayer);
    if (sheet) { try { sheet.focus({ preventScroll: true }); } catch (e) { /* ignore */ } }
  }

  function closeSheet() {
    if (!sheetLayer.classList.contains('open')) return;
    const ctx = sheetCtx;
    sheetLayer.classList.remove('open', 'dragging');
    sheetLayer.setAttribute('aria-hidden', 'true');
    sheetCtx = { name: null, onClose: null };
    if (ctx && ctx.onClose) { try { ctx.onClose(); } catch (e) { /* ignore */ } }
    setTimeout(function () {
      if (!sheetLayer.classList.contains('open')) sheetLayer.innerHTML = '';
    }, 360);
  }

  /* ============================================================
     5. 今晚 — recording state machine
     ============================================================ */

  const rec = {
    phase: 'idle', prepStart: 0, recStart: 0,
    prepTimer: null, recTimer: null, analyzeTimer: null, dialTimer: null
  };
  const recEls = {
    card: $('#recCard'), label: $('#recLabel'), timer: $('#recTimer'), sub: $('#recSub'),
    guide: $('#recGuide'), btn: $('#recBtn'), under: $('#underAction')
  };
  const DIAL = { cx: 130, cy: 130, r1: 104, n: 64 };
  let dialTicks = [];

  function buildDial() {
    const svg = $('#dialSvg');
    if (!svg) return;
    let out = '';
    out += '<circle class="dial-breathe" cx="130" cy="130" r="98" fill="none" stroke="var(--accent)" stroke-width="1.2"/>';
    out += '<circle cx="130" cy="130" r="88" fill="var(--dial-well)"/>';
    out += '<circle cx="130" cy="130" r="88" fill="none" stroke="var(--line)" stroke-width="1" opacity=".7"/>';
    out += '<g class="dial-spin"><circle cx="130" cy="130" r="113" fill="none" stroke="var(--accent)" stroke-width="1.4" stroke-linecap="round" stroke-dasharray="1.5 21"/></g>';
    for (let i = 0; i < DIAL.n; i++) {
      out += '<line x1="0" y1="0" x2="0" y2="0" stroke="var(--line-2)" stroke-width="2.2" stroke-linecap="round"/>';
    }
    svg.innerHTML = out;
    dialTicks = $$('line', svg);
    dialTicks.forEach(function (ln, i) {
      const a = (i / DIAL.n) * Math.PI * 2 - Math.PI / 2;
      ln._c = Math.cos(a);
      ln._s = Math.sin(a);
    });
  }

  function setTick(ln, len, dy) {
    const r = DIAL.r1 + len;
    ln.setAttribute('x1', (DIAL.cx + ln._c * DIAL.r1).toFixed(1));
    ln.setAttribute('y1', (DIAL.cy + ln._s * DIAL.r1).toFixed(1));
    ln.setAttribute('x2', (DIAL.cx + ln._c * (r + dy)).toFixed(1));
    ln.setAttribute('y2', (DIAL.cy + ln._s * (r + dy)).toFixed(1));
  }

  function paintDialIdle() {
    dialTicks.forEach(function (ln, i) {
      const len = i % 4 === 0 ? 6.5 : 4;
      setTick(ln, len, 0);
      ln.setAttribute('stroke', 'var(--line-2)');
      ln.setAttribute('opacity', i % 4 === 0 ? 0.9 : 0.5);
    });
  }

  function stopDialAnim() {
    if (rec.dialTimer) { clearInterval(rec.dialTimer); rec.dialTimer = null; }
  }

  function startDialAnim(kind) {
    stopDialAnim();
    rec.dialTimer = setInterval(function () {
      const t = performance.now() / 1000;
      dialTicks.forEach(function (ln, i) {
        let v;
        if (kind === 'live') {
          v = 0.16 + 0.84 * Math.abs(Math.sin(t * 2.1 + i * 0.52) * Math.sin(t * 0.83 + i * 0.19 + 1.2));
          v = Math.max(v, i % 4 === 0 ? 0.22 : 0.1);
        } else {
          v = 0.12 + 0.22 * Math.abs(Math.sin(t * 1.15 + i * 0.33));
        }
        setTick(ln, 3 + 13 * v, 0);
        ln.setAttribute('opacity', (0.3 + 0.7 * v).toFixed(2));
        ln.setAttribute('stroke', v > 0.52 ? 'var(--accent)' : 'var(--line-2)');
      });
    }, 90);
  }

  function fmtElapsed(sec) {
    const t = Math.max(0, Math.floor(sec));
    return pad2(Math.floor(t / 3600)) + ':' + pad2(Math.floor((t % 3600) / 60)) + ':' + pad2(t % 60);
  }

  function setRecPhase(phase) {
    if (NATIVE) { nativePhase(phase); return; }
    rec.phase = phase;
    clearInterval(rec.prepTimer); rec.prepTimer = null;
    clearInterval(rec.recTimer); rec.recTimer = null;
    clearTimeout(rec.analyzeTimer); rec.analyzeTimer = null;
    stopDialAnim();

    const el = recEls;
    const st = LATEST.stats;
    el.card.dataset.phase = phase;
    $('#checksBlock').hidden = phase !== 'idle';
    el.btn.disabled = false;
    el.btn.classList.remove('is-busy');
    el.under.hidden = true;
    $('#tabLiveTonight').hidden = !(phase === 'prep' || phase === 'rec');

    if (phase === 'idle') {
      $('#sbClock').textContent = '23:12';
      el.label.textContent = '待机';
      el.timer.textContent = '00:00:00';
      el.sub.textContent = '今晚还没有开始录音';
      el.guide.textContent = '点“开始录音”：先测 2 秒电平，10 秒后自动开录，然后锁屏。';
      el.btn.textContent = '开始录音';
      paintDialIdle();
      return;
    }
    if (phase === 'prep') {
      rec.prepStart = performance.now();
      el.label.textContent = '准备中 · 测电平';
      el.timer.textContent = '00:00:00';
      el.sub.textContent = '正在测环境电平…';
      el.guide.textContent = '正在测 2 秒环境电平…';
      el.btn.textContent = '取消开录';
      startDialAnim('calm');
      rec.prepTimer = setInterval(prepTick, 100);
      return;
    }
    if (phase === 'rec') {
      rec.recStart = performance.now();
      el.label.textContent = '录音中 · 第 1 段';
      el.sub.textContent = '每 5 分钟封一段 · 边录边传';
      el.guide.textContent = '锁屏后继续录音。停止时先点“停止并保存”，不要清后台。';
      el.btn.textContent = '停止并保存';
      startDialAnim('live');
      rec.recTimer = setInterval(recTick, 200);
      recTick();
      return;
    }
    if (phase === 'saved') {
      $('#sbClock').textContent = '07:04';
      el.label.textContent = '已保存 · 07:04 停止';
      el.timer.textContent = '07:52:00';
      el.sub.textContent = '示例夜 · ' + LATEST.parts + ' 段 · ' + humanDur(LATEST.reg.duration);
      el.guide.textContent = '文件已保存。点“分析这一晚”生成报告。';
      el.btn.textContent = '分析这一晚';
      paintDialIdle();
      return;
    }
    if (phase === 'analyzing') {
      $('#sbClock').textContent = '07:04';
      el.label.textContent = '分析中';
      el.timer.textContent = '07:52:00';
      el.sub.textContent = '读取 ' + LATEST.parts + ' 个分段…';
      el.guide.textContent = '计算整夜时间线、事件与疑似间隙…';
      el.btn.textContent = '分析中…';
      el.btn.disabled = true;
      el.btn.classList.add('is-busy');
      startDialAnim('calm');
      return;
    }
    if (phase === 'done') {
      $('#sbClock').textContent = '07:04';
      el.label.textContent = '报告已生成';
      el.timer.textContent = '07:52:00';
      el.sub.textContent = st.snoreEpisodes + ' 段鼾声 · ' + st.gaps + ' 次疑似间隙 · ' + st.audit + ' 段待核验';
      el.guide.textContent = '先花 3 分钟核验最不确定的 ' + st.audit + ' 段，再看整夜回放。';
      el.btn.textContent = '看报告';
      el.under.hidden = false;
      el.under.textContent = '先听 ' + st.audit + ' 段待核验的 →';
      paintDialIdle();
    }
  }

  function prepTick() {
    if (rec.phase !== 'prep') return;
    const t = (performance.now() - rec.prepStart) / 1000;
    if (t < 2) {
      recEls.label.textContent = '准备中 · 测电平';
      recEls.sub.textContent = '正在测环境电平…';
      recEls.guide.textContent = '正在测 2 秒环境电平…';
    } else if (t < 10) {
      const left = Math.max(1, Math.ceil(10 - t));
      recEls.label.textContent = '倒计时';
      recEls.sub.textContent = left + ' 秒后自动开录';
      recEls.guide.textContent = '放好手机就别再挪动；' + left + ' 秒后自动开录。';
    } else {
      setRecPhase('rec');
    }
  }

  function recTick() {
    if (rec.phase !== 'rec') return;
    const elapsed = (performance.now() - rec.recStart) / 1000;
    recEls.timer.textContent = fmtElapsed(elapsed);
    const part = Math.floor(elapsed / 300) + 1;
    recEls.label.textContent = '录音中 · 第 ' + part + ' 段';
    recEls.sub.textContent = part > 1 ? '第 ' + (part - 1) + ' 段已封段上传' : '每 5 分钟封一段 · 边录边传';
  }

  function openPermSheet() {
    const rows = [
      { icon: 'mic', title: '麦克风', desc: '只在点“开始录音”后启用，录制夜间声音；不后台偷录。' },
      { icon: 'bell', title: '通知', desc: '常驻通知显示录音状态与已录时长，避免被系统清理。' },
      { icon: 'bolt', title: '忽略电池优化', desc: '允许整夜后台运行；不需要定位、通讯录或联网权限。' }
    ].map(function (r) {
      return '<div class="perm-row"><span class="perm-icon">' + icon(r.icon, 20) + '</span>' +
        '<span><b>' + r.title + '</b><small>' + r.desc + '</small></span></div>';
    }).join('');
    openSheet('perm',
      '<div class="sheet-grab"><i></i></div><div class="sheet-body">' +
      '<div class="sheet-title-row"><h2>开录前确认</h2>' +
      '<button class="iconbtn iconbtn--sm" type="button" data-close-sheet aria-label="关闭">' + icon('x', 16) + '</button></div>' +
      '<p class="sheet-lede">good_sleep 只申请录音必需的三项权限，全部只在本机使用。</p>' +
      '<div class="perm-list">' + rows + '</div>' +
      '<div class="perm-actions">' +
      '<button class="btn btn--primary btn--xl" type="button" id="permOk">全部允许并开始</button>' +
      '<button class="btn btn--ghost" type="button" data-close-sheet>暂不允许</button>' +
      '</div></div>', null);
  }

  function onRecBtn() {
    if (NATIVE) { nativeOnBtn(); return; }
    if (CAN_CAPTURE) { webOnBtn(); return; }
    if (rec.phase === 'offline') { webOnOfflineRetry(); return; }
    refreshNights(true).catch(renderOffline);
  }

  function webHttpsUrl() {
    if (location.protocol === 'https:' || !WEBINFO.tls_port) return '';
    return 'https://' + location.hostname + ':' + WEBINFO.tls_port + '/app/';
  }

  function renderStandalone() {
    const el = recEls;
    rec.phase = 'standalone';
    el.card.dataset.phase = 'standalone';
    $('#checksBlock').hidden = false;
    el.label.textContent = '网页录音未启用';
    el.sub.textContent = '当前地址不能使用麦克风';
    el.guide.textContent = '浏览器只允许在 HTTPS 页面使用麦克风。可以改用 HTTPS 打开本页录音，或用手机 App 录音后上传。';
    el.btn.textContent = '刷新夜晚';
    el.btn.disabled = false;
    el.btn.classList.remove('is-busy');
    el.under.hidden = true;
    paintDialIdle();
    decorateStandalone();
  }

  function decorateStandalone() {
    if (rec.phase !== 'standalone') return;
    const el = recEls;
    const url = webHttpsUrl();
    if (url) {
      el.guide.textContent = '当前地址不能用麦克风。可改用 HTTPS 打开本页直接录音（自签证书，首次需点“高级 → 继续前往”），或用手机 App 录音后上传。';
      el.under.hidden = false;
      el.under.textContent = '用 HTTPS 打开并启用网页录音 →';
    } else if (location.protocol === 'https:' && !CAN_CAPTURE) {
      el.guide.textContent = '当前浏览器不支持网页录音（需要 AudioContext 与麦克风权限），请用手机 App 录音并上传。';
    }
  }

  function renderOffline() {
    const el = recEls;
    rec.phase = 'offline';
    el.card.dataset.phase = 'offline';
    el.label.textContent = NATIVE ? '本机服务异常' : '无法连接 NAS';
    el.sub.textContent = '读取夜晚列表失败';
    el.guide.textContent = NATIVE
      ? '点“重试”重新读取本机夜晚列表；录音与分析不受影响。'
      : '确认手机与 NAS 在同一 WiFi，然后点“重试”；已打开的报告页不受影响。';
    el.btn.textContent = '重试';
    el.btn.disabled = false;
    el.under.hidden = true;
    paintDialIdle();
    $('#tonightDate').textContent = '未连接';
    $('#lastDate').textContent = '—';
    $('#figSpan').textContent = '还没有读取到已分析的夜晚';
    try { showView('tonight'); } catch (e) { /* boot still binding */ }
  }

  function tickClock() {
    const d = new Date();
    const hm = pad2(d.getHours()) + ':' + pad2(d.getMinutes());
    const clock = $('#sbClock');
    if (clock) clock.textContent = hm;
    if (rec.phase === 'standalone' && recEls.timer) {
      recEls.timer.textContent = hm + ':' + pad2(d.getSeconds());
    }
  }

  /* ---------- native recorder bridge (window.GSApp) ---------- */

  const nat = { state: null, timer: null, prepAt: 0, stopInfo: null, lastResult: '' };

  function nativeRead() {
    try { return JSON.parse(NATIVE.state()); } catch (e) { return null; }
  }

  function nativeClock(ms) {
    const d = new Date(ms || Date.now());
    return pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }

  function nativePhase(phase) {
    if (rec.phase === phase) return;
    rec.phase = phase;
    recEls.card.dataset.phase = phase;
    nativePaintPhase();
  }

  function nativePaintPhase() {
    const el = recEls;
    const ls = nat.stopInfo || {};
    const phase = rec.phase;
    $('#checksBlock').hidden = !(phase === 'idle' || phase === 'done');
    $('#tabLiveTonight').hidden = !(phase === 'prep' || phase === 'rec');
    el.under.hidden = true;
    el.btn.classList.remove('is-busy');
    el.btn.disabled = false;
    stopDialAnim();

    if (phase === 'idle') {
      el.label.textContent = '待机';
      el.timer.textContent = '00:00:00';
      el.sub.textContent = '今晚还没有开始录音';
      el.guide.textContent = '点“开始录音”：先测 2 秒电平，10 秒后自动开录，然后锁屏。';
      el.btn.textContent = '开始录音';
      paintDialIdle();
      return;
    }
    if (phase === 'prep') {
      el.label.textContent = '准备中 · 测电平';
      el.timer.textContent = '00:00:00';
      el.sub.textContent = '正在测环境电平…';
      el.guide.textContent = '正在测 2 秒环境电平…';
      el.btn.textContent = '取消开录';
      startDialAnim('calm');
      return;
    }
    if (phase === 'rec') {
      el.label.textContent = '录音中 · 第 1 段';
      el.sub.textContent = '准备中…';
      el.guide.textContent = '锁屏后继续录音。停止时先点“停止并保存”，不要清后台。';
      el.btn.textContent = '停止并保存';
      startDialAnim('live');
      return;
    }
    if (phase === 'saved') {
      const kept = ls.kept !== false;
      el.label.textContent = '已保存 · ' + nativeClock(ls.at) + ' 停止';
      el.timer.textContent = fmtElapsed(ls.sec || 0);
      const dur = (ls.sec || 0) < 60 ? Math.round(ls.sec || 0) + ' 秒' : humanDur(ls.sec || 0);
      if (kept) {
        el.sub.textContent = (ls.parts ? ls.parts + ' 段' : '录音已保存') + (ls.sec ? ' · ' + dur : '');
        el.guide.textContent = '文件已保存在手机。点“分析这一晚”在本机生成报告（不联网）。';
        el.btn.textContent = '分析这一晚';
        el.under.hidden = false;
        el.under.textContent = '不分析，直接重新开始录音';
      } else {
        el.sub.textContent = '已上传到 NAS · 本机已清空';
        el.guide.textContent = '按你的设置，录音已自动上传到 NAS 并从手机清空。手机 App 目前只读本机夜晚；可在 NAS 上查看，或在“我的 → 录音与上传设置”里关闭“上传成功后删本地”，以后就能在手机上直接分析、核验和回放。';
        el.btn.textContent = '刷新夜晚';
        el.under.hidden = false;
        el.under.textContent = '知道了，回到待机';
      }
      paintDialIdle();
      return;
    }
    if (phase === 'analyzing') {
      el.label.textContent = '分析中';
      el.sub.textContent = '读取本机分段…';
      el.guide.textContent = '计算整夜时间线、事件与疑似间隙…（本机完成，不联网）';
      el.btn.textContent = '分析中…';
      el.btn.disabled = true;
      el.btn.classList.add('is-busy');
      startDialAnim('calm');
      return;
    }
    if (phase === 'done') {
      const n = LATEST, s = n ? n.stats : null;
      el.label.textContent = '报告已生成';
      el.timer.textContent = fmtElapsed(ls.sec || 0);
      if (s) {
        el.sub.textContent = s.snoreEpisodes + ' 段鼾声 · ' + s.gaps + ' 次疑似间隙 · ' + s.audit + ' 段待核验';
        el.guide.textContent = s.audit
          ? '先花 3 分钟核验最不确定的 ' + s.audit + ' 段，再看整夜回放。'
          : '这一晚没有需要核验的片段，可以直接看报告或回放。';
        el.under.hidden = !s.audit;
        el.under.textContent = '先听 ' + s.audit + ' 段待核验的 →';
      }
      el.btn.textContent = '看报告';
      paintDialIdle();
    }
  }

  function nativeTick() {
    const st = nativeRead();
    if (!st || !st.ok) return;
    const prev = nat.state;
    nat.state = st;
    const el = recEls;
    if (!el || !el.card) return;

    if (st.running) {
      if (st.prep) {
        if (rec.phase !== 'prep') { rec.phase = 'prep'; el.card.dataset.phase = 'prep'; nativePaintPhase(); }
        const since = nat.prepAt ? (Date.now() - nat.prepAt) / 1000 : 99;
        if (since < 2.4 && !st.probeText) {
          el.label.textContent = '准备中 · 测电平';
          el.sub.textContent = '正在测环境电平…';
          el.guide.textContent = '正在测 2 秒环境电平…';
        } else {
          const left = Math.max(1, st.startInSec || 1);
          el.label.textContent = '倒计时';
          el.sub.textContent = left + ' 秒后自动开录';
          el.guide.textContent = (st.probeText ? st.probeText + ' · ' : '') + '放好手机别再挪动；' + left + ' 秒后自动开录。';
        }
        return;
      }
      if (rec.phase !== 'rec') { rec.phase = 'rec'; el.card.dataset.phase = 'rec'; nativePaintPhase(); }
      const sec = Math.max(0, (Date.now() - st.startedAtMs) / 1000);
      const seg = Math.max(30, st.segmentSeconds || 300);
      el.timer.textContent = fmtElapsed(sec);
      el.label.textContent = '录音中 · 第 ' + (Math.floor(sec / seg) + 1) + ' 段';
      const up = st.uploadConfigured ? (st.uploadStatus ? ' · ' + st.uploadStatus : ' · 边录边传') : ' · 仅本机保存';
      el.sub.textContent = '当前 ' + st.lastRmsDb + ' dBFS' + up;
      if (st.probeText) el.guide.textContent = st.probeText + ' · 锁屏后继续录音。';
      return;
    }

    if (st.analyzing) {
      if (rec.phase !== 'analyzing') { rec.phase = 'analyzing'; el.card.dataset.phase = 'analyzing'; nativePaintPhase(); }
      el.sub.textContent = '读取本机分段并计算… 已用 ' + Math.round(st.analyzingSec || 0) + ' 秒';
      return;
    }

    // Just stopped (or cancelled during the countdown).
    if (prev && prev.running && (rec.phase === 'prep' || rec.phase === 'rec')) {
      if (rec.phase === 'prep') {
        nat.stopInfo = null;
        nativePhase('idle');
        toast('已取消开录');
        return;
      }
      nat.stopInfo = st.lastStop || null;
      nativePhase('saved');
      if (st.lastError) toast('录音中断：' + st.lastError);
      else toast('录音已保存');
      refreshNights(false).then(function () { renderTonightLast(); }).catch(function () {});
      return;
    }

    // Analysis finished on device (also catches runs shorter than one poll).
    if (st.analyzeResult && st.analyzeResult !== nat.lastResult) {
      nat.lastResult = st.analyzeResult;
      let res = {};
      try { res = JSON.parse(st.analyzeResult); } catch (e) { res = {}; }
      if (st.analyzeError || res.ok === false) {
        toast('分析失败：' + (st.analyzeError || res.error || '未知错误'));
        if (rec.phase === 'analyzing') nativePhase('saved');
        return;
      }
      const sid = res.session || '';
      refreshNights(false).then(function () {
        renderTonightLast();
        if (sid && nightById(sid)) {
          if (store.nightId !== sid) switchNight(sid, { silent: true });
          nativePhase('done');
          setTabBadges();
        } else {
          // Empty / too-short recording: the analyzer wrote a 0-second report.
          toast('这一晚没有可分析的声音（录音为空或太短）');
          if (rec.phase === 'analyzing') {
            nat.stopInfo = nat.stopInfo || {};
            nat.stopInfo.kept = true;
            nativePhase('saved');
          }
        }
      }).catch(function () {
        toast('报告已生成，但刷新夜晚列表失败');
        if (rec.phase === 'analyzing') nativePhase('saved');
      });
      return;
    }
    if (rec.phase === 'analyzing') return;

    // Reopened the App after a recording that has not been analyzed yet.
    if (rec.phase === 'idle' && st.pending && !nat.stopInfo) {
      nat.stopInfo = { at: st.pending.at, sec: st.pending.sec, parts: st.pending.parts, session: st.pending.session };
      nativePhase('saved');
    }
  }

  function nativeOnBtn() {
    if (rec.phase === 'done') { go('report'); return; }
    if (rec.phase === 'analyzing') return;
    if (rec.phase === 'saved') {
      if (nat.stopInfo && nat.stopInfo.kept === false) {
        refreshNights(true).catch(renderOffline);
        return;
      }
      let r = {};
      try { r = JSON.parse(NATIVE.analyzeLatest()); } catch (e) { r = { ok: false, error: String(e) }; }
      if (r.ok) nativePhase('analyzing');
      else toast(r.error || '无法分析');
      return;
    }
    if (rec.phase === 'prep' || rec.phase === 'rec') {
      NATIVE.stop();
      recEls.btn.disabled = true;
      recEls.btn.classList.add('is-busy');
      if (rec.phase === 'rec') recEls.guide.textContent = '正在封段并保存…';
      return;
    }
    if (rec.phase === 'idle') {
      let r = {};
      try { r = JSON.parse(NATIVE.start()); } catch (e) { r = { ok: false, error: String(e) }; }
      if (r.ok) {
        nat.prepAt = Date.now();
        nat.stopInfo = null;
        nativePhase('prep');
      } else if (r.needPermission) {
        nat.prepAt = Date.now();
        toast('请在系统弹窗里允许录音权限');
      } else {
        toast(r.error || '无法开始录音');
      }
      return;
    }
    if (rec.phase === 'offline') {
      refreshNights(false).then(function () {
        renderTonightLast();
        paintMe();
        applyRoute();
        setTabBadges();
        toast('已恢复 · 共 ' + NIGHTS.length + ' 晚');
      }).catch(renderOffline);
    }
  }

  /* ============================================================
     5b. NAS web recorder — browser microphone -> NAS WAV parts -> NAS analysis
     Mirrors the phone flow: probe level (2 s) -> 10 s countdown -> record ->
     stream PCM16 to /api/record/chunk -> stop -> analyze -> report.
     ============================================================ */

  const web = {
    audioPromise: null, stream: null, ctx: null, node: null, src: null, sink: null,
    sampleRate: 16000, resamplePos: 0, resamplePrev: null,
    rmsDb: null, probe: [], prepAt: 0, starting: false,
    session: '', startedAt: 0, serverSec: 0, part: 1,
    sendChain: Promise.resolve(), queue: [], queuedBytes: 0,
    tickTimer: null, flushTimer: null, pollTimer: null,
    jobSession: '', doneSession: '', lastError: '', stopping: false, pollStartedAt: 0
  };

  async function webEnsureAudio() {
    if (web.audioPromise) return web.audioPromise;
    web.audioPromise = (async function () {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: { ideal: 1 }, echoCancellation: false,
          noiseSuppression: false, autoGainControl: false
        },
        video: false
      });
      web.stream = stream;
      const AC = window.AudioContext || window.webkitAudioContext;
      let ctx = web.ctx;
      if (!ctx) {
        try { ctx = new AC({ sampleRate: 16000 }); } catch (e) { ctx = new AC(); }
        web.ctx = ctx;
      }
      if (ctx.state === 'suspended') { try { await ctx.resume(); } catch (e) { /* ignore */ } }
      web.sampleRate = ctx.sampleRate || 16000;
      web.resamplePos = 0; web.resamplePrev = null;
      const src = ctx.createMediaStreamSource(stream);
      web.src = src;
      const sink = ctx.createGain();
      sink.gain.value = 0;
      sink.connect(ctx.destination);
      web.sink = sink;
      let node = null;
      if (ctx.audioWorklet && window.AudioWorkletNode) {
        try {
          await ctx.audioWorklet.addModule(new URL('recorder-worklet.js', location.href).href);
          node = new AudioWorkletNode(ctx, 'gs-capture', {
            numberOfInputs: 1, numberOfOutputs: 1, channelCount: 1
          });
          node.port.onmessage = function (ev) { webOnPcm(ev.data); };
        } catch (e) { node = null; }
      }
      if (!node) {
        node = ctx.createScriptProcessor(4096, 1, 1);
        node.onaudioprocess = function (ev) {
          webOnPcm(new Float32Array(ev.inputBuffer.getChannelData(0)));
        };
      }
      web.node = node;
      src.connect(node);
      node.connect(sink);
      return true;
    })();
    web.audioPromise.catch(function () { web.audioPromise = null; });
    return web.audioPromise;
  }

  async function webCloseAudio() {
    try { if (web.node) { if (web.node.port) web.node.port.onmessage = null; if (web.node.onaudioprocess !== undefined) web.node.onaudioprocess = null; if (web.node.disconnect) web.node.disconnect(); } } catch (e) { /* ignore */ }
    try { if (web.src) web.src.disconnect(); } catch (e) { /* ignore */ }
    try { if (web.sink) web.sink.disconnect(); } catch (e) { /* ignore */ }
    try { if (web.stream) web.stream.getTracks().forEach(function (t) { t.stop(); }); } catch (e) { /* ignore */ }
    try { if (web.ctx && web.ctx.close) await web.ctx.close(); } catch (e) { /* ignore */ }
    web.node = web.src = web.sink = web.stream = web.ctx = null;
    web.audioPromise = null;
  }

  function webResample(input) {
    const rate = web.sampleRate;
    if (!rate || rate === 16000) return input;
    const step = rate / 16000;
    const n = input.length;
    const out = [];
    const prev = web.resamplePrev;
    let pos = web.resamplePos;
    while (pos < n) {
      const i0 = Math.floor(pos);
      const frac = pos - i0;
      let a, b;
      if (i0 < 0) { a = (prev == null ? input[0] : prev); b = input[0]; }
      else { a = input[i0]; b = (i0 + 1 < n) ? input[i0 + 1] : input[i0]; }
      out.push(a + (b - a) * frac);
      pos += step;
    }
    web.resamplePrev = input[n - 1];
    web.resamplePos = pos - n;
    return Float32Array.from(out);
  }

  function webOnPcm(buf) {
    if (!buf || !buf.length) return;
    let sum = 0;
    for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
    const rms = Math.sqrt(sum / buf.length);
    web.rmsDb = rms > 1e-6 ? 20 * Math.log10(rms) : null;
    if (rec.phase === 'prep') {
      if (web.prepAt && (performance.now() - web.prepAt) < 2200 && web.rmsDb != null) web.probe.push(web.rmsDb);
      return;
    }
    if (rec.phase !== 'rec') return;
    let mono = buf;
    if (web.sampleRate !== 16000) mono = webResample(buf);
    if (!mono || !mono.length) return;
    const pcm = new Int16Array(mono.length);
    for (let i = 0; i < mono.length; i++) {
      const v = Math.max(-1, Math.min(1, mono[i]));
      pcm[i] = v < 0 ? v * 0x8000 : v * 0x7fff;
    }
    web.queue.push(pcm);
    web.queuedBytes += pcm.byteLength;
    if (web.queuedBytes >= 64000) webFlushChunks();   // ~2 s of 16 kHz PCM16
  }

  function webFlushChunks() {
    if (!web.session || !web.queue.length) return;
    const chunks = web.queue;
    web.queue = [];
    web.queuedBytes = 0;
    let total = 0;
    chunks.forEach(function (c) { total += c.length; });
    const merged = new Int16Array(total);
    let off = 0;
    chunks.forEach(function (c) { merged.set(c, off); off += c.length; });
    const blob = new Blob([merged.buffer], { type: 'application/octet-stream' });
    const sid = web.session;
    web.sendChain = web.sendChain.then(function () {
      if (!sid) return null;
      return fetch(API_BASE + '/record/chunk?session=' + encodeURIComponent(sid), {
        method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: blob
      }).then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      }).then(function (d) {
        if (!d || !d.ok) throw new Error((d && d.error) || '写入失败');
        web.serverSec = d.seconds || web.serverSec;
        web.part = d.part || web.part;
      });
    }).catch(function (e) {
      web.lastError = '写入 NAS 失败：' + (e && e.message ? e.message : e);
      if (rec.phase === 'rec' && !web.stopping) {
        toast('写入 NAS 失败，正在停止录音');
        webStop(true);
      }
    });
  }

  function webMedianProbe() {
    if (!web.probe.length) return '';
    const arr = web.probe.slice().sort(function (a, b) { return a - b; });
    return '环境电平约 ' + Math.round(arr[Math.floor(arr.length / 2)]) + ' dBFS';
  }

  function webStopTimers() {
    if (web.tickTimer) { clearInterval(web.tickTimer); web.tickTimer = null; }
    if (web.flushTimer) { clearInterval(web.flushTimer); web.flushTimer = null; }
  }

  function webStopPoll() {
    if (web.pollTimer) { clearInterval(web.pollTimer); web.pollTimer = null; }
  }

  function webPhase(phase) {
    rec.phase = phase;
    recEls.card.dataset.phase = phase;
    webPaintPhase();
  }

  function webPaintPhase() {
    const el = recEls;
    const phase = rec.phase;
    if (!el || !el.card) return;
    $('#checksBlock').hidden = !(phase === 'idle' || phase === 'prep' || phase === 'done');
    $('#tabLiveTonight').hidden = !(phase === 'prep' || phase === 'rec');
    el.under.hidden = true;
    el.btn.classList.remove('is-busy');
    el.btn.disabled = false;
    stopDialAnim();

    if (phase === 'idle') {
      el.label.textContent = '待机';
      el.timer.textContent = '00:00:00';
      el.sub.textContent = '今晚还没有开始录音';
      el.guide.textContent = '点“开始录音”：先测 2 秒电平，10 秒后自动开录。网页录音时请保持此页打开并插电。';
      el.btn.textContent = '开始录音';
      paintDialIdle();
    } else if (phase === 'prep') {
      el.label.textContent = '准备中 · 测电平';
      el.timer.textContent = '00:00:00';
      el.sub.textContent = '正在请求麦克风权限…';
      el.guide.textContent = '请在浏览器弹窗里点“允许”使用麦克风。';
      el.btn.textContent = '取消开录';
      startDialAnim('calm');
    } else if (phase === 'rec') {
      el.label.textContent = '录音中 · 第 1 段';
      el.timer.textContent = '00:00:00';
      el.sub.textContent = '正在接收麦克风数据…';
      el.guide.textContent = '网页录音时请保持此页打开、设备插电；停止时点“停止并保存”，不要关页面。';
      el.btn.textContent = '停止并保存';
      startDialAnim('live');
    } else if (phase === 'saved') {
      el.label.textContent = '已保存 · 待分析';
      el.timer.textContent = fmtElapsed(web.serverSec || 0);
      el.sub.textContent = web.lastError || '录音已写入 NAS';
      el.guide.textContent = '录音文件已保存在 NAS。点“重新分析这一晚”重试；NAS 后台也会在下次扫描时自动分析并生成报告。';
      el.btn.textContent = '重新分析这一晚';
      el.under.hidden = false;
      el.under.textContent = '知道了，回到待机';
      paintDialIdle();
    } else if (phase === 'analyzing') {
      el.label.textContent = '分析中';
      el.timer.textContent = fmtElapsed(web.serverSec || 0);
      el.sub.textContent = '读取 NAS 分段并计算…';
      el.guide.textContent = '计算整夜时间线、事件与疑似间隙…（在 NAS 上完成）';
      el.btn.textContent = '分析中…';
      el.btn.disabled = true;
      el.btn.classList.add('is-busy');
      startDialAnim('calm');
    } else if (phase === 'done') {
      const sid = web.doneSession || web.session;
      const n = (sid && nightById(sid)) || LATEST;
      const st = n ? n.stats : null;
      el.label.textContent = '报告已生成';
      el.timer.textContent = fmtElapsed(web.serverSec || (n ? n.reg.duration : 0));
      if (st) {
        el.sub.textContent = st.snoreEpisodes + ' 段鼾声 · ' + st.gaps + ' 次疑似间隙 · ' + st.audit + ' 段待核验';
        el.guide.textContent = st.audit
          ? '先花 3 分钟核验最不确定的 ' + st.audit + ' 段，再看整夜回放。'
          : '这一晚没有需要核验的片段，可以直接看报告或回放。';
        el.under.hidden = !st.audit;
        el.under.textContent = '先听 ' + st.audit + ' 段待核验的 →';
      } else {
        el.sub.textContent = '报告已生成';
        el.guide.textContent = '点“看报告”查看这一晚。';
      }
      el.btn.textContent = '看报告';
      paintDialIdle();
    }
    renderPending();
  }

  function webTick() {
    const el = recEls;
    const phase = rec.phase;
    if (phase === 'prep') {
      if (!web.prepAt) {
        el.sub.textContent = '正在请求麦克风权限…';
        el.guide.textContent = '请在浏览器弹窗里点“允许”使用麦克风。';
        return;
      }
      const t = (performance.now() - web.prepAt) / 1000;
      if (t < 2) {
        el.label.textContent = '准备中 · 测电平';
        el.sub.textContent = '正在测环境电平…' + (web.rmsDb != null ? ' ' + Math.round(web.rmsDb) + ' dBFS' : '');
        el.guide.textContent = '正在测 2 秒环境电平…';
      } else if (t < 10) {
        const left = Math.max(1, Math.ceil(10 - t));
        const probe = webMedianProbe();
        el.label.textContent = '倒计时';
        el.sub.textContent = left + ' 秒后自动开录';
        el.guide.textContent = (probe ? probe + ' · ' : '') + '放好设备别再挪动；' + left + ' 秒后自动开录。';
      } else {
        webStartRec();
      }
      return;
    }
    if (phase === 'rec') {
      const sec = Math.max(0, (Date.now() - web.startedAt) / 1000);
      const seg = WEBINFO.segmentSeconds || 300;
      el.timer.textContent = fmtElapsed(sec);
      el.label.textContent = '录音中 · 第 ' + (Math.floor(sec / seg) + 1) + ' 段';
      el.sub.textContent = (web.rmsDb == null ? '正在接收麦克风数据' : '当前 ' + Math.round(web.rmsDb) + ' dBFS') + ' · 直接写入 NAS';
    }
  }

  function webStartPrep() {
    if (!CAN_CAPTURE) { toast('当前页面不能使用麦克风'); openNasSheet(); return; }
    if (window.isSecureContext === false) { toast('浏览器只允许在 HTTPS 页面使用麦克风'); openNasSheet(); return; }
    web.lastError = ''; web.probe = []; web.rmsDb = null; web.prepAt = 0;
    web.stopping = false; web.starting = false; web.session = ''; web.doneSession = '';
    web.serverSec = 0; web.part = 1; web.queue = []; web.queuedBytes = 0;
    web.sendChain = Promise.resolve();
    webStopPoll();
    webStopTimers();
    // Create/resume the AudioContext inside the click gesture so mobile
    // browsers allow playback of the captured stream later.
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!web.ctx) {
        try { web.ctx = new AC({ sampleRate: 16000 }); } catch (e) { web.ctx = new AC(); }
      }
      if (web.ctx.state === 'suspended') web.ctx.resume().catch(function () {});
    } catch (e) { /* ignore */ }
    webPhase('prep');
    webEnsureAudio().then(function () {
      if (rec.phase !== 'prep') return;
      web.prepAt = performance.now();
    }).catch(function (e) {
      webCloseAudio();
      if (rec.phase === 'prep') webPhase('idle');
      const name = e && e.name;
      const msg = name === 'NotAllowedError' ? '未授权麦克风权限'
        : name === 'NotFoundError' ? '没有找到麦克风设备'
          : name === 'NotReadableError' ? '麦克风被其它程序占用'
            : (e && e.message ? e.message : '未知错误');
      toast('无法打开麦克风：' + msg);
    });
    if (!web.tickTimer) web.tickTimer = setInterval(webTick, 200);
  }

  function webCancelPrep() {
    webStopTimers();
    web.starting = false;
    webCloseAudio();
    if (rec.phase === 'prep') { webPhase('idle'); toast('已取消开录'); }
  }

  async function webStartRec() {
    if (rec.phase !== 'prep' || web.starting) return;
    web.starting = true;
    let r;
    try {
      r = await apiSend('POST', '/record/start', { startedAtMs: Date.now() });
      if (!r || !r.ok) throw new Error((r && r.error) || '无法在 NAS 上创建会话');
    } catch (e) {
      web.starting = false;
      if (rec.phase === 'prep') { webCloseAudio(); webStopTimers(); webPhase('idle'); }
      toast('无法开始录音：' + (e && e.message ? e.message : '未知错误'));
      return;
    }
    if (rec.phase !== 'prep') {
      // cancelled while the start request was in flight
      web.starting = false;
      apiSend('POST', '/record/abort', { session: r.session }).catch(function () {});
      return;
    }
    web.session = r.session;
    web.startedAt = Date.now();
    web.serverSec = 0; web.part = 1;
    web.probe = [];
    web.starting = false;
    webPhase('rec');
    if (!web.flushTimer) web.flushTimer = setInterval(function () {
      if (rec.phase === 'rec') webFlushChunks();
    }, 2000);
    toast('已开始录音，正在写入 NAS');
  }

  async function webStop(failed) {
    if (web.stopping || rec.phase !== 'rec') return;
    web.stopping = true;
    webStopTimers();
    const sid = web.session;
    const el = recEls;
    el.btn.disabled = true;
    el.btn.classList.add('is-busy');
    el.guide.textContent = '正在封段并保存到 NAS…';
    await webCloseAudio();
    webFlushChunks();
    try { await web.sendChain; } catch (e) { /* reported via lastError */ }
    webFlushChunks();
    try { await web.sendChain; } catch (e) { /* reported via lastError */ }
    if (!sid) { web.stopping = false; webPhase('idle'); return; }
    try {
      if (failed) throw new Error(web.lastError || '写入 NAS 失败');
      const r = await apiSend('POST', '/record/stop', { session: sid });
      if (!r || !r.ok) throw new Error((r && r.error) || '保存失败');
    } catch (e) {
      web.stopping = false;
      web.doneSession = sid;
      web.lastError = '保存/分析请求失败：' + (e && e.message ? e.message : e);
      webPhase('saved');
      toast(web.lastError);
      return;
    }
    web.stopping = false;
    webStartAnalyzePoll(sid);
  }

  function webStartAnalyzePoll(sid) {
    web.jobSession = sid;
    web.pollStartedAt = Date.now();
    web.doneSession = '';
    web.lastError = '';
    webPhase('analyzing');
    webStopPoll();
    web.pollTimer = setInterval(webPollJob, 1000);
    webPollJob();
  }

  async function webOnJobDone(sid) {
    webStopPoll();
    web.doneSession = sid;
    try { await refreshNights(false); } catch (e) { /* keep polling result */ }
    const n = nightById(sid);
    if (n && store.nightId !== sid) switchNight(sid, { silent: true });
    refreshWebStatus();
    if (!CAN_CAPTURE) {
      renderStandalone();
      decorateStandalone();
      toast(n ? '分析完成 · 已生成新的一晚' : '分析完成，但没有可展示的内容');
      return;
    }
    if (n) { webPhase('done'); setTabBadges(); }
    else {
      web.lastError = '这一晚没有可分析的声音（录音为空或太短）';
      webPhase('saved');
      toast(web.lastError);
    }
  }

  async function webPollJob() {
    if (rec.phase !== 'analyzing') { webStopPoll(); return; }
    const el = recEls;
    const sid = web.jobSession;
    let elapsed = 0;
    try {
      elapsed = Math.round((Date.now() - web.pollStartedAt) / 1000);
      const st = await apiGet('/status');
      applyWebInfo(st);
      const job = (st && st.job) || {};
      if (job.state === 'analyzing' && job.session === sid) {
        el.sub.textContent = '读取 NAS 分段并计算… 已用 ' + elapsed + ' 秒';
        return;
      }
      if (job.state === 'done' && job.session === sid) {
        web.serverSec = Math.round((job.result && job.result.duration_s) || web.serverSec);
        await webOnJobDone(sid);
        return;
      }
      if (job.state === 'error' && job.session === sid) {
        webStopPoll();
        web.doneSession = sid;
        web.lastError = job.error || '分析失败';
        if (!CAN_CAPTURE) { renderStandalone(); decorateStandalone(); refreshWebStatus(); }
        else webPhase('saved');
        toast('分析失败：' + web.lastError);
        return;
      }
      // Queued behind another job, or the watch loop already analyzed it.
      el.sub.textContent = '等待 NAS 分析… 已用 ' + elapsed + ' 秒';
      if (elapsed >= 4 && elapsed % 4 === 0) {
        try {
          const one = await apiGet('/nights/' + encodeURIComponent(sid));
          if (one && one.ok && one.night) { await webOnJobDone(sid); return; }
        } catch (e) { /* report not ready yet */ }
      }
      if (elapsed > 900) {
        webStopPoll();
        web.doneSession = sid;
        web.lastError = '分析超时（超过 15 分钟）';
        webPhase('saved');
      }
    } catch (e) {
      el.sub.textContent = '正在等待 NAS 返回… 已用 ' + elapsed + ' 秒';
    }
  }

  async function webRetryAnalyze(sid) {
    try {
      const r = await apiSend('POST', '/analyze', { session: sid });
      if (!r || !r.ok) throw new Error((r && r.error) || '无法开始分析');
      webStartAnalyzePoll(sid);
    } catch (e) {
      toast('无法分析：' + (e && e.message ? e.message : '未知错误'));
    }
  }

  function webOnBtn() {
    const phase = rec.phase;
    if (phase === 'done') { go('report'); return; }
    if (phase === 'analyzing') return;
    if (phase === 'prep') { webCancelPrep(); return; }
    if (phase === 'rec') { webStop(false); return; }
    if (phase === 'saved') {
      if (web.doneSession) webRetryAnalyze(web.doneSession);
      else webPhase('idle');
      return;
    }
    if (phase === 'idle') { webStartPrep(); return; }
    if (phase === 'offline') { webOnOfflineRetry(); return; }
    if (phase === 'standalone') {
      if (webHttpsUrl()) location.href = webHttpsUrl();
      else toast('当前地址不支持网页录音，请用 HTTPS 打开或使用手机 App');
    }
  }

  function webOnOfflineRetry() {
    refreshNights(false).then(function () {
      renderTonightLast();
      if (CAN_CAPTURE) webPhase('idle');
      else { renderStandalone(); decorateStandalone(); }
      paintMe();
      applyRoute();
      setTabBadges();
      refreshWebStatus();
      toast('已恢复 · 共 ' + NIGHTS.length + ' 晚');
    }).catch(renderOffline);
  }

  /* ---------- NAS status: pending sessions, job, TLS port ---------- */

  function applyWebInfo(st) {
    if (!st) return;
    const info = st.info || {};
    if (info.tls_port) WEBINFO.tls_port = info.tls_port;
    if (info.segmentSeconds) WEBINFO.segmentSeconds = info.segmentSeconds;
    if (info.version) WEBINFO.version = info.version;
    WEBINFO.loaded = true;
    if (Array.isArray(st.pending)) PENDING = st.pending;
    WEBINFO.jobAnalyzing = !!(st.job && st.job.state === 'analyzing');
    if (!NATIVE) {
      renderPending();
      const seg = $('#meSegment');
      if (seg) seg.textContent = Math.round((WEBINFO.segmentSeconds || 300) / 60) + ' 分钟 / 段';
      if (rec.phase === 'standalone') decorateStandalone();
    }
  }

  function refreshWebStatus() {
    if (NATIVE) return Promise.resolve(null);
    return apiGet('/status').then(function (st) { applyWebInfo(st); return st; }).catch(function () { return null; });
  }

  function renderPending() {
    if (NATIVE) return;
    const block = $('#pendingBlock');
    if (!block) return;
    const show = (rec.phase === 'idle' || rec.phase === 'standalone') && PENDING.length > 0;
    block.hidden = !show;
    if (!show) return;
    const rows = PENDING;
    const first = rows[0];
    const when = String(first.at || '').slice(5, 16);
    $('#pendingCount').textContent = rows.length + ' 段';
    const durTxt = (first.seconds || 0) < 60 ? Math.max(1, Math.round(first.seconds || 0)) + ' 秒' : humanDur(first.seconds || 0);
    $('#pendingText').textContent = rows.length === 1
      ? ('发现 1 段尚未分析的录音 · ' + when + ' · ' + durTxt + ' · ' + first.parts + ' 段')
      : ('发现 ' + rows.length + ' 段尚未分析的录音 · 最新 ' + when + ' · ' + durTxt);
    const btn = $('#pendingAnalyzeBtn');
    btn.disabled = false;
    btn.textContent = '开始分析';
    btn.onclick = function () {
      btn.disabled = true;
      btn.textContent = '分析中…';
      webRetryAnalyze(first.session);
    };
  }

  function initWebMode() {
    if (CAN_CAPTURE) webPhase('idle');
    else { renderStandalone(); decorateStandalone(); }
    refreshWebStatus().then(function (st) {
      if (!st) return;
      const job = st.job || {};
      if (job.state === 'analyzing' && job.session) webStartAnalyzePoll(job.session);
    });
  }

  function openNasSheet() {
    const host = location.host || '—';
    const secure = window.isSecureContext === false ? '非安全上下文' : '安全上下文';
    const mic = CAN_CAPTURE
      ? '可用（' + (location.protocol === 'https:' ? 'HTTPS' : 'localhost/安全上下文') + '）'
      : '不可用（需 HTTPS 或 localhost）';
    const httpsUrl = webHttpsUrl();
    const rows = [
      ['服务地址', host],
      ['页面协议', location.protocol.replace(':', '') + ' · ' + secure],
      ['网页录音', mic],
      ['录音分段', Math.round((WEBINFO.segmentSeconds || 300) / 60) + ' 分钟 / 段 · 16 kHz PCM16 单声道'],
      ['分析位置', 'NAS 上完成（watch.py · Python）'],
      ['待分析录音', PENDING.length + ' 段'],
      ['NAS 分析队列', WEBINFO.jobAnalyzing ? '正在分析' : '空闲'],
      ['版本', 'good_sleep App ' + (WEBINFO.version || '1.0.0')]
    ];
    let html = '<div class="sheet-grab"><i></i></div><div class="sheet-body">' +
      '<div class="sheet-title-row"><h2>NAS 服务与网页录音</h2>' +
      '<button class="iconbtn iconbtn--sm" type="button" data-close-sheet aria-label="关闭">' + icon('x', 16) + '</button></div>' +
      '<p class="sheet-lede">NAS 版 App 与手机 App 功能一致：看报告、核验、回放，也可以直接用浏览器录音，音频写入 NAS 后自动分析成新的一晚。</p>' +
      '<div class="card set-card" style="margin-bottom:12px">' +
      rows.map(function (r) {
        return '<div class="set-row"><span class="lbl">' + esc(r[0]) + '</span><span class="val mono">' + esc(r[1]) + '</span></div>';
      }).join('') + '</div>';
    if (!CAN_CAPTURE) {
      html += '<p class="sheet-lede">浏览器只允许在 HTTPS 页面使用麦克风。' +
        (httpsUrl
          ? '打开 <span class="mono">' + esc(httpsUrl) + '</span>（自签证书，首次需点“高级 → 继续前往”）即可启用网页录音。'
          : '请通过 HTTPS 打开本页，或使用手机 App 录音后上传。') + '</p>';
      if (httpsUrl) {
        html += '<a class="btn btn--primary btn--xl" href="' + esc(httpsUrl) + '">用 HTTPS 打开并启用网页录音</a>';
      }
    }
    html += '<button class="btn btn--ghost" type="button" data-close-sheet>关闭</button></div></div>';
    openSheet('nasinfo', html, null);
  }

  function renderSpark(host, night) {
    const bins = night.density;
    const n = 64, W = 300, H = 44;
    let out = '<svg viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="none" aria-hidden="true">';
    for (let i = 0; i < n; i++) {
      const a = Math.floor(i * bins.length / n);
      const b = Math.max(a + 1, Math.floor((i + 1) * bins.length / n));
      let sum = 0, cnt = 0;
      for (let j = a; j < b && j < bins.length; j++) { sum += bins[j]; cnt++; }
      const frac = clamp((sum / Math.max(1, cnt)) / 60, 0, 1);
      const h = Math.max(2, frac * (H - 4));
      out += '<rect x="' + (i * W / n + 0.5).toFixed(1) + '" y="' + (H - h + 2).toFixed(1) +
        '" width="' + (W / n - 1.7).toFixed(1) + '" height="' + h.toFixed(1) + '" rx="1" fill="var(--snore)" opacity="' +
        (0.3 + 0.6 * frac).toFixed(2) + '"/>';
    }
    out += '</svg>';
    host.innerHTML = out;
  }

  function renderTonightLast() {
    if (!LATEST) return;
    const n = LATEST, st = n.stats;
    $('#lastDate').textContent = n.reg.shortDate || n.reg.date;
    $('#figSnore').textContent = st.snorePct.toFixed(1) + '%';
    $('#figGap').textContent = st.gaps + ' 次';
    $('#figTalk').textContent = st.talkEpisodes + ' 段';
    $('#figFloor').textContent = n.reg.noiseFloor == null ? '—' : '−' + Math.abs(n.reg.noiseFloor).toFixed(1);
    $('#figSpan').textContent = n.reg.startClock + ' – ' + n.reg.endClock + ' · ' + humanDur(n.reg.duration);
    $('#syncText').textContent = n.parts + ' 段已归档';
    $('#listenTopLabel').textContent = st.audit ? '先听 ' + st.audit + ' 段' : '听回放';
    renderSpark($('#lastSpark'), n);

    const d = new Date();
    const week = '日一二三四五六'[d.getDay()];
    $('#tonightDate').textContent = (d.getMonth() + 1) + '月' + d.getDate() + '日 周' + week +
      ' · 已记录 ' + NIGHTS.length + ' 晚';
  }

  function bindTonight() {
    recEls.btn.addEventListener('click', onRecBtn);
    recEls.under.addEventListener('click', function () {
      if (NATIVE) {
        if (rec.phase === 'done') { go('report', { verify: '1' }); return; }
        if (rec.phase === 'saved') {
          if (nat.stopInfo && nat.stopInfo.kept === false) {
            nat.stopInfo = null;
            nativePhase('idle');
            return;
          }
          const sid = (nat.stopInfo && nat.stopInfo.session) || '';
          try { if (sid && NATIVE.dismissPending) NATIVE.dismissPending(sid); } catch (e) { /* ignore */ }
          let r = {};
          try { r = JSON.parse(NATIVE.start()); } catch (e) { r = { ok: false, error: String(e) }; }
          if (r.ok) {
            nat.stopInfo = null;
            nat.prepAt = Date.now();
            nativePhase('prep');
          } else if (r.needPermission) {
            nat.prepAt = Date.now();
            toast('请在系统弹窗里允许录音权限');
          } else {
            toast(r.error || '无法开始录音');
          }
          return;
        }
      }
      if (!NATIVE && rec.phase === 'standalone') {
        if (webHttpsUrl()) location.href = webHttpsUrl();
        else toast('当前地址不支持网页录音，请用 HTTPS 打开或使用手机 App');
        return;
      }
      if (!NATIVE && rec.phase === 'saved') {
        if (CAN_CAPTURE) webPhase('idle');
        else { renderStandalone(); decorateStandalone(); refreshWebStatus(); }
        return;
      }
      go('report', { verify: '1' });
    });
    $('#openMeBtn').addEventListener('click', function () { go('me'); });

    $$('[data-check]').forEach(function (input) {
      input.addEventListener('change', function () {
        const done = $$('[data-check]:checked').length;
        $('#checkCount').textContent = done + ' / 3';
        input.closest('.check-row').classList.toggle('ok', input.checked);
      });
    });

    const lastCard = $('#lastCard');
    lastCard.addEventListener('click', function (e) {
      if (e.target.closest('button')) return;
      go('report');
    });
    lastCard.addEventListener('keydown', function (e) {
      if ((e.key === 'Enter' || e.key === ' ') && e.target === lastCard) { e.preventDefault(); go('report'); }
    });
    $('#reportTopBtn').addEventListener('click', function (e) { e.stopPropagation(); go('report'); });
    $('#listenTopBtn').addEventListener('click', function (e) { e.stopPropagation(); go('report', { verify: '1' }); });
  }

  /* ============================================================
     6. 报告 — summary, timeline, events, verification
     ============================================================ */

  let reportDirty = true;
  const tlState = { t: 0, nightId: null, geom: null };

  const TAB_NOTE = {
    audit: '置信度 = 判定规则里最贴近门槛的一项的余量，0 表示刚好压线。先听置信度最低的这些片段：判对、判错都会成为校准标签（写回 NAS 的 labels.csv），攒够 100 条再换数据驱动的分类器。',
    snore: '判据：低频 &lt;500 Hz 占比 ≥45%、高频 &gt;2 kHz ≤45%、过零率低、平坦度 ≤0.22。间隔 ≤1.2 秒的短事件合并成一段，所以一次鼾声可能是一行长段。',
    talk: '1.5–20 秒、过零率 0.035–0.35、质心 400–4500 Hz、平坦度 ≥0.07。过短的“人声”可能只是床响。',
    cough: '≤0.9 秒的宽带爆发：高频占比 ≥50%、过零率 ≥0.25、平坦度 ≥0.15。听到低沉“呼噜”多半是判错了。',
    gap: '规则：鼾声结束 → 8–45 秒安静（峰值不超过底噪 +5 dB）→ 下一次声音。这是候选，不是 AHI；没有血氧，无法区分无声的低通气。',
    corrected: '人工核验判错的片段：事件行用「实际：…」替代自动标签，并从原类别的段数与鼾声占比中扣除；间隙若标为“不是间隙 / 期间有声音 / 呼吸声”则不再计入间隙统计。'
  };

  function floorNote(floor) {
    if (floor == null) return '没有底噪数据';
    if (floor > -60) return '房间偏吵 · 底噪 ' + fmtDb(floor);
    if (floor < -78) return '电平偏低 · 底噪 ' + fmtDb(floor) + '（麦克风可能被挡）';
    return '录音电平正常 · 底噪 ' + fmtDb(floor);
  }

  function renderVerifyCard(night) {
    const zone = $('#verifyZone');
    if (!zone) return;
    const a = auditStats(night);
    if (!a.total) {
      zone.innerHTML = '<section class="card verify-card is-done"><div class="verify-copy"><h3>这一晚没有待核验的片段</h3>' +
        '<p>可能是报告尚未导出 check 片段，或没有检测到需要校准的事件。</p></div></section>';
      return;
    }
    const C = 2 * Math.PI * 21;
    const pct = a.total ? a.done / a.total : 0;
    const allDone = a.pending === 0;
    zone.innerHTML = '<section class="card verify-card' + (allDone ? ' is-done' : '') + '">' +
      '<div class="verify-ring" aria-hidden="true"><svg viewBox="0 0 50 50">' +
      '<circle cx="25" cy="25" r="21" fill="none" stroke="var(--line)" stroke-width="4"/>' +
      '<circle cx="25" cy="25" r="21" fill="none" stroke="' + (allDone ? 'var(--ok)' : 'var(--accent)') + '" stroke-width="4" stroke-linecap="round" stroke-dasharray="' + C.toFixed(1) + '" stroke-dashoffset="' + (C * (1 - pct)).toFixed(1) + '"/>' +
      '</svg><span>' + a.done + '/' + a.total + '</span></div>' +
      '<div class="verify-copy"><h3>' + (allDone ? '待核验已全部听完' : a.pending + ' 段置信度最低，先听这些') + '</h3>' +
      '<p>' + (allDone
        ? '判对 ' + a.right + ' · 判错 ' + a.wrong + ' · 已记为校准标签'
        : '已核验 ' + a.done + ' / ' + a.total + ' · 判对、判错都会成为校准标签') + '</p></div>' +
      '<button class="btn ' + (allDone ? 'btn--outline' : 'btn--primary') + ' btn--sm" id="startVerify" type="button">' +
      (allDone ? '查看结果' : a.done ? '继续核验' : '开始核验') + '</button></section>';
  }

  function eventTabs(night) {
    const a = auditStats(night);
    const st = night.stats;
    const tabs = [
      { id: 'audit', label: '待核验', count: a.pending },
      { id: 'snore', label: '鼾声', count: st.snoreEpisodes },
      { id: 'talk', label: '梦话', count: st.talkEpisodes },
      { id: 'cough', label: '咳嗽', count: st.coughEpisodes }
    ];
    if (st.corrected || st.gapCorrected) tabs.push({ id: 'corrected', label: '已修正', count: st.corrected + st.gapCorrected });
    tabs.push({ id: 'gap', label: '间隙', count: st.gaps });
    return tabs;
  }

  function rowHTML(night, it, tab) {
    const judged = getJudged(night, it.key);
    const isGap = it.kind === 'gap';
    const corrected = !isGap && judged && judged.v === 'wrong' && judged.label && judged.label !== it.kind;
    const tagKind = corrected ? judged.label : it.kind;
    const tagText = corrected ? '实际：' + (REASONS[judged.label] || judged.label) : KIND_LABEL[it.kind];
    let stateCls = '', iconName = 'play';
    if (judged) {
      if (judged.v === 'right') { stateCls = 'ok'; iconName = 'check'; }
      else { stateCls = 'bad'; iconName = 'x'; }
    }
    let flag = '';
    if (judged) {
      flag = judged.v === 'right'
        ? '<span class="ev-flag ok">已标：判对</span>'
        : corrected
          ? '<span class="ev-flag bad">已修正 · 原判' + esc(KIND_LABEL[it.kind] || it.kind) + '</span>'
          : '<span class="ev-flag bad">判错 · ' + esc(REASONS[judged.label] || '未说明') + '</span>';
    }
    const cCls = confClass(it.conf);
    let meta;
    if (isGap) {
      meta = '<span>安静 ' + it.dur.toFixed(1) + ' 秒 · 之后：' + (KIND_LABEL[it.after] || it.after) + '</span>' +
        '<span>置信度 <b class="conf ' + cCls + '">' + it.conf.toFixed(2) + '</b></span>';
    } else {
      meta = '<span>相对底噪 +' + it.rel_db.toFixed(1) + ' dB</span>' +
        '<span>LF ' + Math.round(it.lf * 100) + ' · HF ' + Math.round(it.hf * 100) + '</span>' +
        '<span>置信度 <b class="conf ' + cCls + '">' + it.conf.toFixed(2) + '</b></span>';
    }
    return '<button class="ev-item" type="button" data-key="' + it.key + '">' +
      '<span class="ev-main"><span class="ev-top"><b class="ev-time">' + wall(night, it.start) + '</b>' +
      '<span class="tag ' + tagKind + (corrected ? ' corrected' : '') + '"><i></i>' + tagText + '</span>' +
      '<span class="ev-dur">' + it.dur.toFixed(1) + ' 秒</span></span>' +
      '<span class="ev-meta">' + flag + meta + '</span></span>' +
      '<span class="ev-state ' + stateCls + '">' + icon(iconName, 15) + '</span></button>';
  }

  function renderEventZone(night) {
    const zone = $('#eventZone');
    if (!zone) return;
    const tab = store.reportTab;
    let html = '<div class="chips" role="tablist" aria-label="事件类型">';
    eventTabs(night).forEach(function (t) {
      html += '<button class="chip" role="tab" type="button" data-tab="' + t.id + '" aria-selected="' + (t.id === tab) + '">' +
        t.label + ' <b>' + t.count + '</b></button>';
    });
    html += '</div><div class="ev-list" id="evList">';

    let items;
    if (tab === 'audit') items = night.auditSorted;
    else if (tab === 'gap') items = night.gapsSorted.filter(function (g) { return !gapVoided(night, g); });
    else if (tab === 'corrected') {
      const changedEvents = night.events.filter(function (e) { return effectiveKind(night, e) !== e.kind; });
      const changedGaps = (night.gaps || []).filter(function (g) { return gapVoided(night, g); });
      items = changedEvents.concat(changedGaps);
    }
    else items = night.events.filter(function (e) { return effectiveKind(night, e) === tab; });

    if (tab !== 'audit' && tab !== 'gap') {
      items = items.slice().sort(function (a, b) { return a.start - b.start; });
    }

    const rows = items.slice(0, store.reportLimit);
    if (!rows.length) html += '<p class="empty-row" style="padding:28px 0;text-align:center;color:var(--muted);font-size:13px">没有检测到该类型事件。</p>';
    rows.forEach(function (it) { html += rowHTML(night, it, tab); });
    html += '</div>';
    if (items.length > store.reportLimit) {
      html += '<button class="more-rows" id="moreRows" type="button">显示更多（还剩 ' + (items.length - store.reportLimit) + ' 段）</button>';
    }
    html += '<p class="tab-note">' + TAB_NOTE[tab] + '</p>';
    zone.innerHTML = html;
  }

  function summaryCardHTML(night) {
    const st = night.stats;
    const C = 2 * Math.PI * 30;
    const pct = st.snorePct;
    return '<section class="card summary-card" aria-label="昨晚概览">' +
      '<div class="sum-main"><div><p class="kicker">整夜鼾声占比</p>' +
      '<p class="sum-big">' + pct.toFixed(1) + '<span>%</span></p>' +
      '<p class="sum-note">' + humanDur(st.snoreS) + ' · ' + st.snoreEpisodes + ' 段</p></div>' +
      '<div class="sum-ring" aria-hidden="true"><svg viewBox="0 0 76 76">' +
      '<circle cx="38" cy="38" r="30" fill="none" stroke="var(--line)" stroke-width="6"/>' +
      '<circle cx="38" cy="38" r="30" fill="none" stroke="var(--snore)" stroke-width="6" stroke-linecap="round" stroke-dasharray="' + C.toFixed(1) + '" stroke-dashoffset="' + (C * (1 - Math.min(1, pct / 100))).toFixed(1) + '"/>' +
      '</svg></div></div>' +
      '<div class="sum-bar" aria-hidden="true"><i style="width:' + Math.min(100, pct).toFixed(1) + '%"></i></div>' +
      '<div class="sum-grid">' +
      '<div><span>疑似间隙</span><b>' + st.gaps + '<small>次</small></b><em>最长 ' + st.longestGap + ' 秒</em></div>' +
      '<div><span>梦话</span><b>' + st.talkEpisodes + '<small>段</small></b><em>共 ' + Math.round(st.talkS) + ' 秒</em></div>' +
      '<div><span>咳嗽</span><b>' + st.coughEpisodes + '<small>次</small></b><em>短促声</em></div>' +
      '</div>' +
      '<div class="quality-row"><span><i class="dot ok"></i>' + floorNote(night.reg.noiseFloor) + '</span>' +
      '<span>' + night.parts + ' 段 · 分析于 ' + night.reg.analyzedAt + '</span></div>' +
      ((st.corrected || st.gapCorrected)
        ? '<p class="sum-corr">已按人工核验修正 ' + (st.corrected + st.gapCorrected) + ' 段 · 统计以修正后为准</p>'
        : '') + '</section>';
  }

  function renderReport() {
    const night = activeNight();
    const st = night.stats;
    if (store.reportTab === 'audit' && !night.audit.length) store.reportTab = 'snore';
    if (store.reportTab === 'corrected' && !(st.corrected + st.gapCorrected)) store.reportTab = 'snore';
    reportDirty = false;
    const sc = $('#reportScroll');

    let html = '';
    html += '<header class="top-head"><div><p class="eyebrow">NIGHT REPORT</p><h1 class="v-title">夜间报告</h1></div>' +
      '<button class="pill-btn" id="nightSwitchR" type="button" aria-label="切换夜晚">' +
      '<span data-icon="calendar" data-icon-size="15"></span>' + night.reg.label +
      '<span data-icon="chevron-down" data-icon-size="14"></span></button></header>';
    html += '<p class="report-meta">' + night.reg.date + ' · ' + night.reg.plan + ' · ' +
      night.reg.startClock + ' – ' + night.reg.endClock + ' · ' + humanDur(night.reg.duration) + '</p>';

    /* summary */
    html += summaryCardHTML(night);

    /* verify card mount point */
    html += '<div id="verifyZone"></div>';

    /* timeline */
    html += '<section class="block" aria-label="整夜时间线">' +
      '<div class="sec-head"><h2>整夜时间线</h2><span class="sec-count">拖动查看任意时刻</span></div>' +
      '<div class="card tl-card">' +
      '<div class="tl-readout" id="tlReadout"></div>' +
      '<div class="tl-host" id="tlHost"></div>' +
      '<div class="tl-foot"><div class="legend">' +
      '<span><i style="background:var(--snore)"></i>鼾声</span>' +
      '<span><i style="background:var(--gap);opacity:.6"></i>疑似间隙</span>' +
      '<span><i style="background:var(--talk)"></i>梦话</span>' +
      '<span><i style="background:var(--cough)"></i>咳嗽</span>' +
      '</div><button class="btn btn--outline btn--sm" id="tlPlayBtn" type="button">从 01:42 听起</button></div>' +
      '</div></section>';

    /* events */
    html += '<section class="block" aria-label="事件">' +
      '<div class="sec-head"><h2>事件</h2><span class="sec-count">点一条试听 · 听完可判对错</span></div>' +
      '<div id="eventZone"></div></section>';

    /* how to read */
    html += '<section class="block" aria-label="怎么读">' +
      '<div class="sec-head"><h2>这份报告怎么读</h2></div>' +
      '<div class="card read-card">' +
      '<p><b>相对底噪</b>：事件响度减去当晚局部底噪，不是绝对音量；换房间或摆位后不可直接比较。</p>' +
      '<p><b>置信度</b>：0 表示刚好压线，1 表示离门槛很远；越低越该先回听。</p>' +
      '<p><b>疑似间隙</b>：只用声音判定——鼾声后安静 8–45 秒，再出现下一次声音。不是 AHI，更不是呼吸暂停。</p>' +
      '<button class="linkbtn" id="methodBtn" type="button">判定规则与免责声明 →</button>' +
      '</div>' +
      '<p class="fineprint">只做声音记录与候选整理，不是诊断。若出现憋醒、白天嗜睡、晨起头痛，或床伴看到呼吸停顿，请直接做 HSAT / PSG，把这份报告和片段带给医生。</p>' +
      '</section>';

    sc.innerHTML = html;
    mountIcons(sc);
    sc.scrollTop = 0;

    renderVerifyCard(night);
    renderEventZone(night);
    drawTimeline();
  }

  function drawTimeline() {
    const night = activeNight();
    const host = $('#tlHost');
    if (!host) return;
    const W = Math.max(280, host.clientWidth || 326);
    const H = 136, top = 8, BASE = 94, maxH = BASE - top, D = night.reg.duration;
    const plotW = W - 4, padL = 2;
    const x = function (t) { return padL + plotW * t / D; };
    const bins = night.density, n = bins.length, bw = plotW / n;

    let out = '<svg viewBox="0 0 ' + W + ' ' + H + '" width="' + W + '" height="' + H + '" role="img" aria-label="整夜鼾声密度、疑似间隙、梦话与咳嗽时间线">';
    out += '<rect x="' + padL + '" y="' + top + '" width="' + plotW + '" height="' + maxH + '" fill="currentColor" opacity=".025" rx="4"/>';
    [0.25, 0.5, 0.75].forEach(function (f) {
      const y = BASE - maxH * f;
      out += '<line x1="' + padL + '" y1="' + y + '" x2="' + (padL + plotW) + '" y2="' + y + '" stroke="var(--line)" stroke-width="1" opacity=".45"/>';
    });
    for (let i = 0; i < n; i++) {
      const sec = bins[i];
      if (sec <= 0) continue;
      const h = Math.max(1.6, maxH * Math.min(1, sec / 58));
      const op = (0.32 + 0.68 * Math.min(1, sec / 42)).toFixed(2);
      out += '<rect x="' + (padL + plotW * i / n).toFixed(2) + '" y="' + (BASE - h).toFixed(1) +
        '" width="' + Math.max(0.9, bw + 0.25).toFixed(2) + '" height="' + h.toFixed(1) +
        '" fill="var(--snore)" opacity="' + op + '" rx=".4"/>';
    }
    night.gaps.forEach(function (g) {
      const x0 = x(g.start), x1 = x(g.start + g.dur);
      out += '<rect x="' + x0.toFixed(1) + '" y="' + top + '" width="' + Math.max(2.5, x1 - x0).toFixed(1) +
        '" height="' + maxH + '" fill="var(--gap)" opacity=".16" rx="1"/>';
      out += '<line x1="' + x0.toFixed(1) + '" y1="' + top + '" x2="' + x0.toFixed(1) + '" y2="' + (BASE + 4) +
        '" stroke="var(--gap)" stroke-width="1.2" opacity=".55" stroke-dasharray="2 3"/>';
    });
    out += '<line x1="' + padL + '" y1="' + (BASE + 2) + '" x2="' + (padL + plotW) + '" y2="' + (BASE + 2) + '" stroke="var(--line-2)" stroke-width="1"/>';
    out += '<line x1="' + padL + '" y1="104" x2="' + (padL + plotW) + '" y2="104" stroke="var(--line-2)" stroke-width="1" opacity=".25"/>';
    out += '<line x1="' + padL + '" y1="114" x2="' + (padL + plotW) + '" y2="114" stroke="var(--line-2)" stroke-width="1" opacity=".25"/>';
    night.events.forEach(function (e) {
      if (e.kind === 'talk') {
        out += '<rect x="' + x(e.start).toFixed(1) + '" y="106" width="' + Math.max(2, plotW * e.dur / D).toFixed(1) + '" height="5" fill="var(--talk)" opacity=".9" rx="1"/>';
      } else if (e.kind === 'cough') {
        out += '<rect x="' + x(e.start).toFixed(1) + '" y="116" width="' + Math.max(2, plotW * e.dur / D).toFixed(1) + '" height="5" fill="var(--cough)" opacity=".9" rx="1"/>';
      }
    });
    const startAbs = night.reg.startSec;
    const firstTick = Math.ceil((startAbs + 1800) / 7200) * 7200;
    for (let abs = firstTick; abs < startAbs + D - 600; abs += 7200) {
      const tt = abs - startAbs;
      const xx = x(tt);
      out += '<line x1="' + xx.toFixed(1) + '" y1="' + top + '" x2="' + xx.toFixed(1) + '" y2="' + BASE +
        '" stroke="var(--line-2)" stroke-width="1" opacity=".4" stroke-dasharray="2 3"/>';
      out += '<text x="' + xx.toFixed(1) + '" y="131" text-anchor="middle" font-family="var(--font-mono)" font-size="9.5" fill="var(--faint)">' + wall(night, tt, false) + '</text>';
    }
    out += '<g id="tlCursor"><line x1="0" y1="' + top + '" x2="0" y2="' + (BASE + 2) + '" stroke="var(--fg)" stroke-width="1.1" opacity=".65"/>' +
      '<circle cx="0" cy="' + top + '" r="3" fill="var(--fg)"/></g>';
    out += '</svg>';
    host.innerHTML = out;

    tlState.geom = { W: W, D: D, x: x, padL: padL, plotW: plotW, svg: host.querySelector('svg'), cursor: host.querySelector('#tlCursor') };
    if (tlState.nightId !== night.id) {
      tlState.nightId = night.id;
      let bi = 0;
      for (let i = 1; i < bins.length; i++) { if (bins[i] > bins[bi]) bi = i; }
      tlState.t = clamp((bi + 0.5) * 60, 60, D - 60);
    }
    bindTimelineScrub(night);
    paintTimelineCursor(night);
  }

  function paintTimelineCursor(night) {
    const g = tlState.geom;
    if (!g || !g.cursor) return;
    const t = tlState.t;
    g.cursor.setAttribute('transform', 'translate(' + g.x(t).toFixed(1) + ',0)');
    const bin = Math.min(night.density.length - 1, Math.floor(t / 60));
    const snoreS = Math.round(night.density[bin]);
    const inMin = function (e) { return e.start < (bin + 1) * 60 && e.start + e.dur > bin * 60; };
    const talk = night.events.filter(function (e) { return e.kind === 'talk' && inMin(e); }).length;
    const cough = night.events.filter(function (e) { return e.kind === 'cough' && inMin(e); }).length;
    const gap = night.gaps.filter(function (x) { return x.start < (bin + 1) * 60 && x.start + x.dur > bin * 60; }).length;
    const segs = ['鼾声 ' + snoreS + ' 秒'];
    if (gap) segs.push('间隙 ' + gap);
    if (talk) segs.push('梦话 ' + talk);
    if (cough) segs.push('咳嗽 ' + cough);
    const readout = $('#tlReadout');
    if (readout) readout.innerHTML = '<b>' + wall(night, t, false) + '</b><span>' + segs.join(' · ') + '</span>';
    const btn = $('#tlPlayBtn');
    if (btn) btn.textContent = '从 ' + wall(night, t, false) + ' 听起';
  }

  function bindTimelineScrub(night) {
    const host = $('#tlHost');
    if (!host) return;
    const svg = host.querySelector('svg');
    if (!svg) return;
    let dragging = false;
    function apply(e) {
      const g = tlState.geom;
      if (!g) return;
      const r = svg.getBoundingClientRect();
      const px = (e.clientX - r.left) * (g.W / r.width);
      tlState.t = clamp((px - g.padL) / g.plotW * g.D, 0, g.D);
      paintTimelineCursor(night);
    }
    svg.addEventListener('pointerdown', function (e) {
      dragging = true;
      try { svg.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
      apply(e);
      e.preventDefault();
    });
    svg.addEventListener('pointermove', function (e) { if (dragging) apply(e); });
    ['pointerup', 'pointercancel'].forEach(function (ev) {
      svg.addEventListener(ev, function () { dragging = false; });
    });
  }

  function refreshReportAudit(night) {
    setTabBadges();
    if (LATEST && night && LATEST.id === night.id) renderTonightLast();
    if (!night || night.id !== store.nightId) return;
    const sc = $('#reportScroll');
    const top = sc ? sc.scrollTop : 0;
    const card = sc && sc.querySelector('.summary-card');
    if (card) {
      const tmp = document.createElement('div');
      tmp.innerHTML = summaryCardHTML(night);
      if (tmp.firstElementChild) card.replaceWith(tmp.firstElementChild);
    }
    renderVerifyCard(night);
    if (sc && $('#eventZone')) renderEventZone(night);
    if (sc) sc.scrollTop = top;
  }

  function bindReport() {
    const sc = $('#reportScroll');
    sc.addEventListener('click', function (e) {
      const night = activeNight();
      if (e.target.closest('#nightSwitchR')) { openNightsSheet(); return; }
      if (e.target.closest('#startVerify')) { openVerifyQueue(night); return; }
      if (e.target.closest('#tlPlayBtn')) { go('listen', { from: Math.round(tlState.t) }); return; }
      const chip = e.target.closest('.chip[data-tab]');
      if (chip) {
        store.reportTab = chip.dataset.tab;
        store.reportLimit = 30;
        const top = sc.scrollTop;
        renderEventZone(night);
        sc.scrollTop = top;
        return;
      }
      const ev = e.target.closest('.ev-item');
      if (ev) { openEventSheet(night, ev.dataset.key, {}); return; }
      if (e.target.closest('#moreRows')) {
        store.reportLimit += 40;
        const top = sc.scrollTop;
        renderEventZone(night);
        sc.scrollTop = top;
        return;
      }
      if (e.target.closest('#methodBtn')) { openMethodSheet(); return; }
    });
  }

  /* ---------- event sheet & verification queue ---------- */

  const REASONS = {
    talk: '梦话', cough: '咳嗽', snore: '鼾声', breath: '呼吸声', env: '环境声', unclear: '听不清',
    notgap: '不是间隙', long: '安静超过 45 秒', other: '期间有声音'
  };

  let es = null; // { nightId, key, item, queue, qi, timer, playback }

  function hashStr(s) {
    let h = 2166136261;
    for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
    return h >>> 0;
  }

  function waveHTML(key) {
    const rnd = mulberry32(hashStr(key));
    const n = 42;
    let bars = '';
    for (let i = 0; i < n; i++) {
      const env = 0.35 + 0.65 * Math.pow(Math.sin(Math.PI * (i + 0.5) / n), 0.55);
      const v = clamp(env * (0.35 + 0.65 * rnd()), 0.12, 1);
      bars += '<i style="--h:' + Math.round(v * 100) + '%"></i>';
    }
    return '<div class="wave-row">' + bars + '</div><div class="wave-row on">' + bars + '</div>';
  }

  function reasonsFor(item) {
    if (item.kind === 'gap') {
      return [
        { id: 'notgap', label: '不是间隙' },
        { id: 'long', label: '安静超过 45 秒' },
        { id: 'other', label: '期间有声音' },
        { id: 'breath', label: '呼吸声' },
        { id: 'unclear', label: '听不清' }
      ];
    }
    return ['talk', 'cough', 'snore', 'breath', 'env', 'unclear']
      .filter(function (id) { return id !== item.kind; })
      .map(function (id) { return { id: id, label: REASONS[id] }; });
  }

  function judgeInner(night, item, queueMode) {
    const judged = getJudged(night, item.key);
    if (judged) {
      const ok = judged.v === 'right';
      return '<div class="verdict ' + (ok ? 'ok' : 'bad') + '">' +
        '<span class="v-icon">' + icon(ok ? 'check' : 'x', 16) + '</span>' +
        '<span class="v-copy"><b>' + (ok ? '已标记：判对了' : '已标记：判错了') + '</b>' +
        '<small>' + (ok ? '计为 1 条正确标签，统计不变' : '实际标为：' + esc(REASONS[judged.label] || '未说明') + '，已按修正更新统计') + '</small></span>' +
        (queueMode ? '' : '<button class="linkbtn" type="button" id="esUndo">撤销</button>') +
        '</div>';
    }
    const rs = reasonsFor(item);
    return '<p class="judge-q">标签对吗？<small>听完再判；判对、判错都会成为校准标签，不影响原始录音。</small></p>' +
      '<div class="judge-btns">' +
      '<button class="btn judge-ok" type="button" data-judge="right">' + icon('check', 18) + '判对了</button>' +
      '<button class="btn judge-no" type="button" data-judge="wrong">' + icon('x', 18) + '判错了</button>' +
      '</div>' +
      '<div class="judge-reasons" id="esReasons" hidden><p>实际上更像：</p><div class="chips">' +
      rs.map(function (r) { return '<button class="chip" type="button" data-reason="' + r.id + '" aria-pressed="false">' + r.label + '</button>'; }).join('') +
      '</div></div>';
  }

  const CRITERIA = {
    snore: '判据：低频 &lt;500 Hz 占比 ≥45%、高频 &gt;2 kHz ≤45%、过零率低、频谱平坦度 ≤0.22。',
    talk: '判据：1.5–20 秒、过零率 0.035–0.35、质心 400–4500 Hz、平坦度 ≥0.07。',
    cough: '判据：≤0.9 秒的宽带爆发，高频占比 ≥50%、过零率 ≥0.25、平坦度 ≥0.15。',
    gap: '鼾声结束后安静 8–45 秒，再出现下一次声音。只是“值得回听”的候选，不是呼吸暂停。'
  };

  function eventBodyHTML(night, item) {
    const kind = item.kind;
    const isGap = kind === 'gap';
    const judged = getJudged(night, item.key);
    let extra = '';
    if (!isGap && item.merged > 0) extra += '由 ' + (item.merged + 1) + ' 个短事件合并成一段（间隔 ≤1.2 秒）。';
    extra += CRITERIA[kind] || '';

    let grid;
    if (isGap) {
      grid = '<div><span>安静时长</span><b>' + item.dur.toFixed(1) + ' 秒</b></div>' +
        '<div><span>之后</span><b>' + (KIND_LABEL[item.after] || item.after) + '</b></div>' +
        '<div><span>置信度</span><b>' + item.conf.toFixed(2) + '</b></div>' +
        '<div><span>底噪余量</span><b>+' + item.margin_db.toFixed(1) + ' dB</b></div>';
    } else {
      grid = '<div><span>相对底噪</span><b>+' + item.rel_db.toFixed(1) + ' dB</b></div>' +
        '<div><span>置信度</span><b>' + item.conf.toFixed(2) + '</b></div>' +
        '<div><span>低频 LF</span><b>' + Math.round(item.lf * 100) + '%</b></div>' +
        '<div><span>高频 HF</span><b>' + Math.round(item.hf * 100) + '%</b></div>';
    }

    return '<div class="es-head"><div><p class="kicker">' + wall(night, item.start) + ' · ' + night.reg.label + ' · ' + (isGap ? '疑似间隙' : '事件') + '</p>' +
      '<h2 class="es-title"><span class="tag ' + kind + '"><i></i>' + KIND_LABEL[kind] + '</span><span class="dur">' + item.dur.toFixed(1) + ' 秒</span></h2></div>' +
      '<button class="iconbtn iconbtn--sm" type="button" data-close-sheet aria-label="关闭">' + icon('x', 16) + '</button></div>' +
      '<div class="es-player">' +
      '<div class="wave" id="esWave" style="--p:0%" role="slider" aria-label="片段进度">' + waveHTML(item.key) + '</div>' +
      '<div class="es-player-row">' +
      '<button class="play-circle" id="esPlay" type="button" aria-label="播放">' + icon('play', 20) + '</button>' +
      '<div class="es-times"><span id="esCur">0:00</span><span class="sep">/</span><span id="esDur">' + fmtSec(item.dur) + '</span></div>' +
      '<span class="es-hint">' + (item.clip ? '片段 · 峰值已归一' : '没有单独导出的片段') + '</span>' +
      '</div></div>' +
      '<div class="es-grid">' + grid + '</div>' +
      '<p class="es-extra">' + extra + '</p>' +
      '<div class="es-judge" id="esJudge">' + judgeInner(night, item, !!(es && es.queue)) + '</div>' +
      '<div class="es-foot"><button class="linkbtn" type="button" id="esLocate">在整夜回放中定位' + icon('arrow-right', 13) + '</button>' +
      '<span class="es-queue" id="esQueue"></span></div>';
  }

  function paintEsChrome() {
    if (!es) return;
    const q = $('#esQueue');
    if (q) q.textContent = es.queue ? '第 ' + (es.qi + 1) + ' / ' + es.queue.length + ' 段' : '';
  }

  function paintEsPlayer() {
    if (!es || !es.playback) return;
    const p = es.playback;
    const f = p.d ? clamp(p.t / p.d, 0, 1) : 0;
    const wave = $('#esWave');
    if (wave) wave.style.setProperty('--p', (f * 100).toFixed(1) + '%');
    const cur = $('#esCur');
    if (cur) cur.textContent = fmtSec(p.t);
    const dur = $('#esDur');
    if (dur) dur.textContent = fmtSec(p.d || es.item.dur);
    const btn = $('#esPlay');
    if (btn) {
      btn.innerHTML = icon(p.playing ? 'pause' : 'play', 20);
      btn.setAttribute('aria-label', p.playing ? '暂停' : '播放');
    }
  }

  function playEsClip(night, item) {
    es.playback = { t: 0, d: item.dur, playing: false };
    paintEsPlayer();
    if (!item.clip) { toast('这一段没有单独导出的片段，可在回放页听整夜'); return; }
    Clip.play({ clip: item.clip, dur: item.dur }, {
      volume: 1,
      onTick: function (t, d) {
        if (!es || es.key !== item.key) return;
        es.playback.t = t; es.playback.d = d; paintEsPlayer();
      },
      onState: function (p) {
        if (!es || es.key !== item.key) return;
        es.playback.playing = p; paintEsPlayer();
      },
      onEnd: function () {
        if (!es || es.key !== item.key) return;
        es.playback.playing = false;
        es.playback.t = es.playback.d;
        paintEsPlayer();
      }
    });
  }

  function esOnClose() {
    if (es && es.timer) { clearTimeout(es.timer); es.timer = null; }
    Clip.stop();
    const nid = es && es.nightId;
    es = null;
    const n = (nid && nightById(nid)) || activeNight();
    refreshReportAudit(n);
  }

  function openEventSheet(night, key, opts) {
    opts = opts || {};
    const item = night.byKey[key];
    if (!item) return;
    const wasOpen = sheetLayer.classList.contains('open') && (sheetCtx.name === 'event' || sheetCtx.name === 'done');
    /* pause any background playback from 回放 so only one clip plays at a time */
    if (!wasOpen && L.playing) {
      if (L.mode === 'chain') { Clip.pause(); L.pausedMid = true; }
      else { stopTime(); L.overlayKey = null; }
      L.playing = false;
      paintListen();
    }
    es = {
      nightId: night.id, key: key, item: item,
      queue: opts.queue || null,
      qi: opts.qi != null ? opts.qi : (opts.queue ? opts.queue.indexOf(key) : -1),
      timer: null, playback: null
    };
    if (!wasOpen) {
      openSheet('event', '<div class="sheet-grab"><i></i></div><div class="sheet-body" id="esBody"></div>', esOnClose);
    } else {
      sheetCtx.name = 'event';
    }
    const body = $('#esBody');
    body.innerHTML = eventBodyHTML(night, item);
    mountIcons(body);
    body.scrollTop = 0;
    paintEsChrome();
    playEsClip(night, item);
  }

  function doneInner(night) {
    const a = auditStats(night);
    const msg = a.pending > 0
      ? '还有 ' + a.pending + ' 段没听完，可以关掉弹层后再回来继续。'
      : (a.wrong ? '判错的段落已记下实际类型，后续会用来校准分类器。' : '全部判对。再攒一些“判错”的样本会更有用。');
    return '<div class="done-ring">' + icon('check', 34) + '</div>' +
      '<h2>' + (a.pending === 0 ? a.total + ' 段全部核验完' : '已核验 ' + a.done + ' / ' + a.total) + '</h2>' +
      '<p>' + msg + '</p>' +
      '<div class="done-stats"><div><b>' + a.right + '</b><span>判对</span></div>' +
      '<div><b>' + a.wrong + '</b><span>判错</span></div>' +
      '<div><b>' + a.pending + '</b><span>待核验</span></div></div>' +
      '<button class="btn btn--primary btn--xl" type="button" data-close-sheet>完成</button>';
  }

  function openDoneSheet(night) {
    Clip.stop();
    if (es && es.timer) clearTimeout(es.timer);
    es = { nightId: night.id, key: null, item: null, queue: null, qi: -1, timer: null, playback: null };
    openSheet('done', '<div class="sheet-grab"><i></i></div><div class="sheet-body"><div class="es-done">' + doneInner(night) + '</div></div>', esOnClose);
  }

  function showQueueDone(night) {
    Clip.stop();
    const body = $('#esBody');
    if (!body) { openDoneSheet(night); return; }
    if (es) { es.timer = null; es.queue = null; es.key = null; es.playback = null; }
    body.innerHTML = '<div class="es-done">' + doneInner(night) + '</div>';
    mountIcons(body);
    body.scrollTop = 0;
    sheetCtx.name = 'done';
    toast('核验完成');
  }

  function openVerifyQueue(night) {
    const q = night.auditSorted.map(function (e) { return e.key; });
    let idx = -1;
    for (let i = 0; i < q.length; i++) { if (!getJudged(night, q[i])) { idx = i; break; } }
    if (idx === -1) { openDoneSheet(night); return; }
    openEventSheet(night, q[idx], { queue: q, qi: idx });
  }

  function markCurrent(v, label) {
    if (!es || !es.key) return;
    const night = nightById(es.nightId);
    if (!store.audit[night.id]) store.audit[night.id] = {};
    store.audit[night.id][es.key] = v === 'right' ? { v: 'right' } : { v: 'wrong', label: label };
    saveAudit();
    recomputeStats(night);
    queueLabel({ night: night.id, key: es.key, verdict: v, label: v === 'wrong' ? label : '' });
    refreshReportAudit(night);
    const j = $('#esJudge');
    if (j) { j.innerHTML = judgeInner(night, es.item, !!es.queue); mountIcons(j); }
    if (es.queue) {
      const key = es.key;
      es.timer = setTimeout(function () {
        if (!es || es.key !== key) return;
        advanceQueue(night);
      }, 620);
    } else {
      toast(v === 'right' ? '已记录：判对了' : '已记录：' + REASONS[label]);
    }
  }

  function advanceQueue(night) {
    if (!es || !es.queue) return;
    const q = es.queue;
    let next = -1;
    for (let k = 1; k <= q.length; k++) {
      const idx = (es.qi + k) % q.length;
      if (!getJudged(night, q[idx])) { next = idx; break; }
    }
    if (next === -1) { showQueueDone(night); return; }
    openEventSheet(night, q[next], { queue: q, qi: next });
  }

  function toggleEsPlay() {
    if (!es || !es.playback) return;
    const p = es.playback;
    if (p.playing) { Clip.pause(); return; }
    if (p.t >= p.d - 0.05 || !Clip.hasSession()) {
      playEsClip(nightById(es.nightId), es.item);
    } else {
      p.playing = true;
      paintEsPlayer();
      Clip.resume();
    }
  }

  function undoSingle() {
    if (!es || !es.key) return;
    const night = nightById(es.nightId);
    if (store.audit[night.id]) delete store.audit[night.id][es.key];
    saveAudit();
    recomputeStats(night);
    queueLabel({ night: night.id, key: es.key, remove: true });
    refreshReportAudit(night);
    const j = $('#esJudge');
    if (j) { j.innerHTML = judgeInner(night, es.item, false); mountIcons(j); }
    toast('已撤销标记');
  }

  function locateFromSheet() {
    if (!es || !es.item) return;
    const n = nightById(es.nightId);
    const item = es.item;
    const key = item.key;
    closeSheet();
    const cue = cueList(n).find(function (c) { return c.key === key; });
    L.mode = 'chain';
    stopTime();
    Clip.stop();
    L.playing = false; L.pausedMid = false; L.overlayKey = null;
    go('listen', { night: n.id, from: Math.round(item.start) });
    /* playCue is triggered by route; fall back if hash did not change */
    if (cue && location.hash.indexOf('#/listen') === 0 && L.currentKey !== cue.key) {
      setTimeout(function () { if (!L.playing && L.mode === 'chain' && !L.currentKey) playCue(cue); }, 0);
    }
  }

  /* ---------- nights / jump / method sheets ---------- */

  function openNightsSheet() {
    const cur = store.nightId;
    let rows = '';
    NIGHTS.forEach(function (n) {
      const st = n.stats;
      rows += '<button class="night-row' + (n.id === cur ? ' is-active' : '') + '" type="button" data-night="' + n.id + '">' +
        '<span class="n-radio">' + icon('check', 13) + '</span>' +
        '<span class="n-main"><span class="n-top"><b>' + n.reg.label + '</b><span>' + n.reg.date + '</span></span>' +
        '<span class="n-sub">' + n.reg.plan + ' · ' + humanDur(n.reg.duration) + ' · 间隙 ' + st.gaps + ' · 梦话 ' + st.talkEpisodes + '</span></span>' +
        '<span class="n-pct"><b>' + st.snorePct.toFixed(1) + '%</b><span>鼾声占比</span></span></button>';
    });
    openSheet('nights',
      '<div class="sheet-grab"><i></i></div><div class="sheet-body">' +
      '<div class="sheet-title-row"><h2>夜晚</h2>' +
      '<button class="iconbtn iconbtn--sm" type="button" data-close-sheet aria-label="关闭">' + icon('x', 16) + '</button></div>' +
      '<p class="sheet-lede">共 ' + NIGHTS.length + ' 晚，最近一晚是 ' + LATEST.reg.label + '（' + LATEST.reg.date + '）。切夜后时间线、事件与回放队列一起切换，不混合两晚。</p>' + rows +

      '<p class="set-note" style="margin-top:4px">换房间、摆位或侧卧之后，不要直接比较“相对底噪”；先看同一位置下的趋势与同类型事件的占比。</p>' +
      '</div>', null);
  }

  function openMethodSheet() {
    const judge = [
      '<b>事件触发</b>：局部底噪 + 8 dB，绝对下限 −72 dBFS；0.4 秒内的间隙合并。底噪按 10 秒窗的 10 分位取，每分钟平滑。',
      '<b>鼾声</b>：低频 &lt;500 Hz 占比 ≥45%，高频 &gt;2 kHz ≤45%，过零率低，频谱平坦度 ≤0.22。',
      '<b>梦话</b>：1.5–20 秒，过零率 0.035–0.35，质心 400–4500 Hz，平坦度 ≥0.07。',
      '<b>咳嗽 / 短促声</b>：≤0.9 秒的宽带爆发，高频占比 ≥50%、过零率 ≥0.25、平坦度 ≥0.15。',
      '<b>合并成段</b>：同类型、间隔 ≤1.2 秒的事件算一次；表里的“段”是合并后的数，原始事件仍在 events.csv。'
    ];
    const read = [
      '<b>置信度</b>：判定规则里最贴近门槛的一项的余量，按该特征的尺度归一。0 = 刚好压线，1 = 离门槛很远。低置信度优先回听。',
      '<b>相对底噪</b>：事件响度减去当晚局部底噪，不是绝对音量；换房间、换摆位后不可直接比较这个数。',
      '<b>片段增益</b>：clips 已把峰值归一到 −3 dBFS，只为人耳听清；报告里的数值仍是原始测量值。',
      '<b>不是诊断</b>：没有血氧就无法区分低通气与安静；床伴的鼾声也会被算进来。'
    ];
    openSheet('method',
      '<div class="sheet-grab"><i></i></div><div class="sheet-body">' +
      '<div class="sheet-title-row"><h2>判定规则与口径</h2>' +
      '<button class="iconbtn iconbtn--sm" type="button" data-close-sheet aria-label="关闭">' + icon('x', 16) + '</button></div>' +
      '<p class="sheet-lede">所有阈值都在 config.py，可用 --config 覆盖；换参数不改变原始录音。</p>' +
      '<div class="method-sec"><h3>怎么判定</h3><ul>' + judge.map(function (x) { return '<li>' + x + '</li>'; }).join('') + '</ul></div>' +
      '<div class="method-sec"><h3>怎么读</h3><ul>' + read.map(function (x) { return '<li>' + x + '</li>'; }).join('') + '</ul></div>' +
      '<div class="disclaimer-box"><strong>如果出现憋醒、白天嗜睡、晨起头痛，或床伴看到呼吸停顿</strong>，直接做 HSAT / PSG，把这份报告和 clips 带给医生。这个工具的价值是让就诊时有证据。</div>' +
      '</div>', null);
  }

  /* ============================================================
     7. 回放 — skip-silence chain & timeline modes
     ============================================================ */

  const L = {
    mode: 'chain', offset: 0, playing: false, pausedMid: false,
    gain: 24, autoNext: true, currentKey: null, overlayKey: null,
    timeTimer: null, lastTick: 0, el: null, trackGeom: null,
    nearSig: '', explainSig: '', nightId: null
  };
  let listenDirty = true;
  let jumpHour = null;

  function cueList(night) {
    if (!night._cues) {
      night._cues = night.events.filter(function (e) { return !!e.clip; }).map(function (e) {
        return { key: e.key, start: e.start, dur: e.dur, kind: e.kind, clip: e.clip, item: e };
      }).concat(night.gaps.filter(function (g) { return !!g.clip; }).map(function (g) {
        return { key: g.key, start: g.start, dur: g.dur, kind: 'gap', clip: g.clip, item: g };
      })).sort(function (a, b) { return a.start - b.start; });
    }
    return night._cues;
  }

  function gainToVol(g) { return g === 0 ? 0.28 : clamp(0.42 + g / 48, 0, 1); }

  function stopTime() {
    if (L.timeTimer) { clearInterval(L.timeTimer); L.timeTimer = null; }
  }

  function listenHTML(night) {
    const cues = cueList(night);
    return '<header class="top-head"><div><p class="eyebrow">PLAYBACK</p><h1 class="v-title">回放</h1></div>' +
      '<button class="pill-btn" id="nightSwitchL" type="button" aria-label="切换夜晚">' +
      '<span data-icon="calendar" data-icon-size="15"></span>' + night.reg.label +
      '<span data-icon="chevron-down" data-icon-size="14"></span></button></header>' +
      '<p class="report-meta">' + night.reg.date + ' · ' + night.reg.startClock + ' – ' + night.reg.endClock + ' · ' +
      humanDur(night.reg.duration) + ' · 共 ' + night.parts + ' 段</p>' +
      '<section class="card deck-card" aria-label="播放控制">' +
      '<div class="deck-clock-row"><span class="deck-clock" id="dkClock">' + wall(night, 0) + '</span>' +
      '<span class="deck-meta"><span><b id="dkPart">第 1 段</b> / 共 ' + night.parts + ' 段</span>' +
      '<span id="dkElapsed">已播 0:00 / ' + span(night.reg.duration) + '</span></span></div>' +
      '<div class="track-host" id="trackHost" role="slider" aria-label="整夜播放位置" tabindex="0"></div>' +
      '<div class="track-legend"><span><i style="background:var(--snore)"></i>鼾声</span>' +
      '<span><i style="background:var(--gap);opacity:.6"></i>间隙</span>' +
      '<span><i style="background:var(--talk)"></i>梦话</span>' +
      '<span><i style="background:var(--cough)"></i>咳嗽</span>' +
      '<span style="margin-left:auto" id="dkState">已暂停</span></div>' +
      '<div class="mode-row"><div class="seg seg--mode" id="modeSeg" role="tablist" aria-label="回放方式">' +
      '<button type="button" role="tab" data-mode="chain" aria-selected="true">跳过安静</button>' +
      '<button type="button" role="tab" data-mode="time" aria-selected="false">按时间</button></div></div>' +
      '<p class="mode-explain" id="modeExplain"></p>' +
      '<div class="transport">' +
      '<button class="btn btn--outline side-btn" id="prevCue" type="button">' + icon('prev', 15) + '上一事件</button>' +
      '<button class="play-big" id="playBtn" type="button" aria-label="播放">' + icon('play', 26) + '</button>' +
      '<button class="btn btn--outline side-btn" id="nextCue" type="button">下一事件' + icon('next', 15) + '</button>' +
      '</div>' +
      '<div class="gain-row"><span class="gain-label">GAIN</span><div class="seg seg--mono seg--gain" id="gainSeg" role="group" aria-label="回放增益">' +
      [0, 12, 18, 24, 30].map(function (g) {
        return '<button type="button" data-gain="' + g + '" aria-pressed="' + (g === L.gain) + '">' + (g === 0 ? '0' : '+' + g) + '</button>';
      }).join('') + '</div></div>' +
      '<div class="auto-row"><label><input type="checkbox" class="switch" id="autoNext"' + (L.autoNext ? ' checked' : '') +
      ' aria-label="自动连播下一段"><span>自动接下一段（共 ' + cues.length + ' 处声音与间隙）</span></label></div>' +
      '</section>' +
      '<div class="near-head"><h2>这一刻附近</h2>' +
      '<button class="linkbtn" id="jumpBtn" type="button">按时间跳转' + icon('chevron-right', 13) + '</button></div>' +
      '<div class="near-list" id="nearList"></div>' +
      '<p class="fineprint">“跳过安静”按已导出的片段连播（共 ' + cues.length + ' 处）；“按时间”走时间轴，经过有片段的事件时播放该段，没有单独片段的事件不播。整夜连续推流（服务端 16-bit 增益）' + (night.links && night.links.listen ? '见 <a href="' + night.links.listen + '" target="_blank" rel="noopener">NAS 整夜回放页</a>。' : '需要 NAS 上的整夜回放页。') + '</p>';
  }

  function cacheListenEls() {
    L.el = {
      clock: $('#dkClock'), part: $('#dkPart'), elapsed: $('#dkElapsed'), state: $('#dkState'),
      playBtn: $('#playBtn'), explain: $('#modeExplain'), near: $('#nearList'),
      auto: $('#autoNext'), modeBtns: $$('#modeSeg button'), gainBtns: $$('#gainSeg button')
    };
  }

  function buildListen() {
    const night = activeNight();
    listenDirty = false;
    stopTime(); Clip.stop();
    L.playing = false; L.pausedMid = false; L.overlayKey = null; L.currentKey = null;
    L.offset = 0; L.el = null; L.trackGeom = null; L.nearSig = ''; L.explainSig = '';
    L.nightId = night.id;

    const host = $('#listenScroll');
    host.innerHTML = listenHTML(night);
    mountIcons(host);
    cacheListenEls();
    drawTrack(night);
    paintListen();
    host.scrollTop = 0;
  }

  function paintPlayhead() {
    const g = L.trackGeom;
    if (!g || !g.head) return;
    const night = activeNight();
    const x = clamp(L.offset / g.D, 0, 1) * g.W;
    g.head.setAttribute('transform', 'translate(' + x.toFixed(1) + ',0)');
    const host = $('#trackHost');
    if (host) host.setAttribute('aria-valuenow', Math.round(L.offset));
    void night;
  }

  function paintExplain(night) {
    if (!L.el) return;
    let html;
    if (L.mode === 'chain') {
      const quietPct = Math.round(100 - night.stats.cueShare * 100);
      const cues = cueList(night);
      html = !cues.length
        ? '这一晚没有导出可播放的片段（旧报告或 clips 尚未生成）。可到 NAS 上打开整夜回放页收听。'
        : '只放有声音或有嫌疑的片段，跳过约 <b>' + quietPct + '%</b> 的安静；共 ' + cues.length + ' 段，播完自动接下一段。';
    } else {
      const cues = cueList(night);
      const next = cues.find(function (c) { return c.start > L.offset + 0.4; });
      if (next) {
        const delta = Math.max(0, next.start - L.offset);
        html = '按真实时间走（1 倍速）。下一处声音 <b>' + wall(night, next.start, false) + '</b>，' +
          (delta < 1 ? '就在此刻' : humanShort(delta) + '后') + '；想跳过安静就切回“跳过安静”。';
      } else {
        html = '按真实时间走（1 倍速）。后面没有更多声音了。';
      }
    }
    if (html !== L.explainSig) {
      L.explainSig = html;
      L.el.explain.innerHTML = html;
    }
  }

  function renderNear(night) {
    if (!L.el) return;
    const cues = cueList(night);
    if (!cues.length) { L.el.near.innerHTML = ''; return; }
    let idx = 0, best = Infinity;
    for (let i = 0; i < cues.length; i++) {
      const c = cues[i];
      const inside = L.offset >= c.start && L.offset <= c.start + Math.max(c.dur, 0.2);
      const d = inside ? 0 : Math.abs(c.start - L.offset);
      if (d < best) { best = d; idx = i; }
    }
    const from = Math.max(0, idx - 2);
    const to = Math.min(cues.length, idx + 3);
    const activeKey = L.mode === 'chain' ? L.currentKey : L.overlayKey;
    const sig = night.id + '|' + from + ':' + to + '|' + activeKey + '|' + (L.playing ? 1 : 0);
    if (sig === L.nearSig) return;
    L.nearSig = sig;
    let html = '';
    for (let i = from; i < to; i++) {
      const c = cues[i];
      const active = c.key === activeKey;
      const meta = c.kind === 'gap' ? '安静 ' + c.dur.toFixed(1) + ' 秒' : c.dur.toFixed(1) + ' 秒';
      const st = (active && L.playing)
        ? '<span class="bars" aria-label="播放中"><i></i><i></i><i></i><i></i></span>'
        : icon('play', 15);
      html += '<button class="near-item' + (active ? ' is-active' : '') + '" type="button" data-cue="' + c.key + '">' +
        '<span class="ev-time">' + wall(night, c.start, false) + '</span>' +
        '<span class="near-info"><span class="tag ' + c.kind + '"><i></i>' + KIND_LABEL[c.kind] + '</span>' +
        '<span class="near-dur">' + meta + '</span></span>' +
        '<span class="near-state">' + st + '</span></button>';
    }
    L.el.near.innerHTML = html;
  }

  function paintListen() {
    const night = activeNight();
    const el = L.el;
    if (!el || L.nightId !== night.id) return;
    const D = night.reg.duration;
    el.clock.textContent = wall(night, L.offset, true);
    const part = Math.min(night.parts, Math.floor(L.offset / 300) + 1);
    el.part.textContent = '第 ' + part + ' 段';
    el.elapsed.textContent = '已播 ' + span(L.offset) + ' / ' + span(D);
    el.state.textContent = L.playing ? '播放中' : (L.offset >= D - 0.4 ? '已结束' : '已暂停');
    el.playBtn.innerHTML = icon(L.playing ? 'pause' : 'play', 26);
    el.playBtn.setAttribute('aria-label', L.playing ? '暂停' : '播放');
    el.modeBtns.forEach(function (b) { b.setAttribute('aria-selected', String(b.dataset.mode === L.mode)); });
    paintPlayhead();
    paintExplain(night);
    renderNear(night);
  }

  function drawTrack(night) {
    const host = $('#trackHost');
    if (!host) return;
    const W = Math.max(260, host.clientWidth || 326);
    const H = 96, BASE = 46, AXIS = 52, TALK = 58, COUGH = 68, LABELS = 90;
    const D = night.reg.duration;
    const scale = W / D;
    const bins = night.density, n = bins.length, bw = W / n;

    let out = '<svg viewBox="0 0 ' + W + ' ' + H + '" width="' + W + '" height="' + H + '" aria-hidden="true">';
    out += '<rect x="0" y="0" width="' + W + '" height="' + AXIS + '" fill="currentColor" opacity=".025" rx="4"/>';
    for (let s = 300; s < D; s += 300) {
      const x = s * scale;
      out += '<line x1="' + x.toFixed(1) + '" y1="' + (AXIS - 5) + '" x2="' + x.toFixed(1) + '" y2="' + AXIS + '" stroke="var(--line-2)" stroke-width="1" opacity=".28"/>';
    }
    for (let i = 0; i < n; i++) {
      const sec = bins[i];
      if (sec <= 0) continue;
      const h = Math.max(1.3, (BASE - 2) * Math.min(1, sec / 55));
      out += '<rect x="' + (W * i / n).toFixed(2) + '" y="' + (BASE - h).toFixed(1) + '" width="' +
        Math.max(1, bw + 0.3).toFixed(2) + '" height="' + h.toFixed(1) + '" fill="var(--snore)" opacity="' +
        (0.3 + 0.7 * Math.min(1, sec / 42)).toFixed(2) + '"/>';
    }
    night.gaps.forEach(function (g) {
      const x0 = g.start * scale, x1 = (g.start + g.dur) * scale;
      out += '<rect x="' + x0.toFixed(1) + '" y="0" width="' + Math.max(1.6, x1 - x0).toFixed(1) + '" height="' + AXIS + '" fill="var(--gap)" opacity=".15"/>';
    });
    out += '<line x1="0" y1="' + (TALK + 5) + '" x2="' + W + '" y2="' + (TALK + 5) + '" stroke="var(--line-2)" stroke-width="1" opacity=".28"/>';
    out += '<line x1="0" y1="' + (COUGH + 5) + '" x2="' + W + '" y2="' + (COUGH + 5) + '" stroke="var(--line-2)" stroke-width="1" opacity=".28"/>';
    night.events.forEach(function (e) {
      if (e.kind !== 'talk' && e.kind !== 'cough') return;
      const x = e.start * scale;
      const y = e.kind === 'talk' ? TALK : COUGH;
      out += '<rect x="' + x.toFixed(1) + '" y="' + y + '" width="' + Math.max(2, e.dur * scale).toFixed(1) +
        '" height="5" rx="1" fill="var(--' + e.kind + ')" opacity=".9"/>';
    });
    out += '<line x1="0" y1="' + AXIS + '" x2="' + W + '" y2="' + AXIS + '" stroke="var(--line-2)" stroke-width="1"/>';
    const startAbs = night.reg.startSec;
    const first = Math.ceil((startAbs + 1800) / 7200) * 7200;
    for (let abs = first; abs < startAbs + D - 600; abs += 7200) {
      const tt = abs - startAbs;
      const x = tt * scale;
      out += '<line x1="' + x.toFixed(1) + '" y1="4" x2="' + x.toFixed(1) + '" y2="' + AXIS + '" stroke="var(--line-2)" stroke-width="1" opacity=".45" stroke-dasharray="2 3"/>';
      out += '<text x="' + x.toFixed(1) + '" y="' + LABELS + '" text-anchor="middle" font-family="var(--font-mono)" font-size="9.5" fill="var(--faint)">' + wall(night, tt, false) + '</text>';
    }
    out += '<g id="tkHead"><line x1="0" y1="0" x2="0" y2="' + AXIS + '" stroke="var(--accent)" stroke-width="1.6" opacity=".95"/>' +
      '<circle cx="0" cy="1.5" r="3.2" fill="var(--accent)"/></g>';
    out += '</svg>';
    host.innerHTML = out;
    L.trackGeom = { W: W, D: D, head: host.querySelector('#tkHead') };
    bindTrackScrub(night);
    paintPlayhead();
  }

  function bindTrackScrub(night) {
    const host = $('#trackHost');
    if (!host) return;
    const svg = host.querySelector('svg');
    if (!svg) return;
    let dragging = false;
    function apply(e) {
      const r = svg.getBoundingClientRect();
      const f = clamp((e.clientX - r.left) / r.width, 0, 1);
      scrubTo(f * night.reg.duration);
    }
    svg.addEventListener('pointerdown', function (e) {
      dragging = true;
      try { svg.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
      apply(e);
      e.preventDefault();
    });
    svg.addEventListener('pointermove', function (e) { if (dragging) apply(e); });
    ['pointerup', 'pointercancel'].forEach(function (ev) {
      svg.addEventListener(ev, function () { dragging = false; });
    });
  }

  /* ---------- playback actions ---------- */

  function playOverlay(cue) {
    if (!cue || !cue.clip) return;
    L.overlayKey = cue.key;
    Clip.play({ clip: cue.clip, dur: cue.dur }, {
      volume: gainToVol(L.gain),
      onEnd: function () {
        if (L.overlayKey === cue.key) { L.overlayKey = null; paintListen(); }
      }
    });
  }

  function playCue(cue) {
    const night = activeNight();
    stopTime();
    L.mode = 'chain';
    L.playing = true;
    L.pausedMid = false;
    L.currentKey = cue.key;
    L.overlayKey = null;
    L.offset = cue.start;
    L.nearSig = '';
    paintListen();
    Clip.play({ clip: cue.clip, dur: cue.dur }, {
      volume: gainToVol(L.gain),
      onTick: function (t, d) {
        if (L.mode !== 'chain' || L.currentKey !== cue.key) return;
        L.offset = cue.start + (d > 0 ? clamp(t / d, 0, 1) : 0) * cue.dur;
        paintListen();
      },
      onState: function (p) {
        if (L.mode !== 'chain' || L.currentKey !== cue.key) return;
        L.playing = p;
        paintListen();
      },
      onEnd: function () {
        if (L.mode !== 'chain' || L.currentKey !== cue.key) return;
        L.playing = false;
        L.offset = cue.start + cue.dur;
        if (L.autoNext) {
          const cues = cueList(night);
          const i = cues.findIndex(function (c) { return c.key === cue.key; });
          if (i >= 0 && i < cues.length - 1) { playCue(cues[i + 1]); return; }
          paintListen();
          toast('已听完最后一处声音');
        } else {
          paintListen();
        }
      }
    });
  }

  function startTimePlay() {
    stopTime();
    L.mode = 'time';
    L.playing = true;
    L.pausedMid = false;
    L.currentKey = null;
    L.lastTick = performance.now();
    L.timeTimer = setInterval(timeStep, 200);
    paintListen();
  }

  function timeStep() {
    const night = activeNight();
    const D = night.reg.duration;
    if (!L.playing || L.mode !== 'time') { stopTime(); return; }
    const now = performance.now();
    const dt = Math.min(1.2, (now - L.lastTick) / 1000);
    L.lastTick = now;
    const prev = L.offset;
    const next = Math.min(D, prev + dt);
    L.offset = next;
    const crossed = night.events.find(function (e) {
      return e.clip && e.start > prev - 0.05 && e.start <= next && e.start + e.dur > prev - 0.05;
    });
    if (crossed) playOverlay({ key: crossed.key, start: crossed.start, dur: crossed.dur, kind: crossed.kind, clip: crossed.clip });
    paintListen();
    if (next >= D) {
      stopTime();
      L.playing = false;
      L.overlayKey = null;
      Clip.stop();
      paintListen();
      toast('已到录音结尾');
    }
  }

  function togglePlay() {
    const night = activeNight();
    if (L.mode === 'chain') {
      if (L.playing) { Clip.pause(); L.pausedMid = true; L.playing = false; paintListen(); return; }
      if (L.pausedMid && L.currentKey) {
        L.pausedMid = false;
        L.playing = true;
        paintListen();
        Clip.resume();
        return;
      }
      const cues = cueList(night);
      let cue = L.currentKey ? cues.find(function (c) { return c.key === L.currentKey; }) : null;
      if (!cue) cue = cues.find(function (c) { return c.start + c.dur >= L.offset; }) || cues[0];
      if (cue) playCue(cue);
      return;
    }
    if (L.playing) {
      stopTime();
      L.playing = false;
      L.overlayKey = null;
      Clip.pause();
      paintListen();
    } else {
      if (L.offset >= night.reg.duration - 0.5) L.offset = 0;
      startTimePlay();
    }
  }

  function stepCue(dir) {
    const night = activeNight();
    const cues = cueList(night);
    if (!cues.length) return;
    if (L.mode === 'chain') {
      let target;
      if (L.currentKey) {
        const i = cues.findIndex(function (c) { return c.key === L.currentKey; });
        target = i + dir;
      } else {
        const i = cues.findIndex(function (c) { return c.start + c.dur > L.offset; });
        target = dir > 0 ? (i < 0 ? cues.length - 1 : i) : ((i < 0 ? cues.length : i) - 1);
      }
      if (target < 0 || target >= cues.length) {
        toast(dir > 0 ? '已经是最后一处声音' : '已经是第一处声音');
        return;
      }
      playCue(cues[target]);
      return;
    }
    let idx = -1;
    if (dir > 0) {
      idx = cues.findIndex(function (c) { return c.start > L.offset + 0.4; });
    } else {
      for (let i = cues.length - 1; i >= 0; i--) {
        if (cues[i].start < L.offset - 0.4) { idx = i; break; }
      }
    }
    if (idx < 0) {
      toast(dir > 0 ? '后面没有更多声音了' : '前面没有更早的声音了');
      return;
    }
    const cue = cues[idx];
    Clip.stop();
    L.overlayKey = null;
    L.currentKey = null;
    L.offset = cue.start;
    if (L.playing) L.lastTick = performance.now();
    playOverlay(cue);
    paintListen();
  }

  function setMode(mode) {
    if (mode === L.mode) return;
    const wasPlaying = L.playing;
    stopTime();
    Clip.stop();
    L.playing = false;
    L.pausedMid = false;
    L.overlayKey = null;
    L.mode = mode;
    L.nearSig = '';
    if (mode === 'chain') {
      const cues = cueList(activeNight());
      const cur = cues.find(function (c) { return c.start + c.dur > L.offset + 0.2; }) || cues[cues.length - 1];
      L.currentKey = cur ? cur.key : null;
      if (cur) L.offset = cur.start;
      paintListen();
      if (wasPlaying && cur) playCue(cur);
    } else {
      L.currentKey = null;
      paintListen();
      if (wasPlaying) startTimePlay();
    }
  }

  function setGain(g) {
    L.gain = g;
    if (L.el) {
      L.el.gainBtns.forEach(function (b) {
        b.setAttribute('aria-pressed', String(parseInt(b.dataset.gain, 10) === g));
      });
    }
    Clip.setVolume(gainToVol(g));
  }

  /* scrub from the track finger (continuous drag) */
  function scrubTo(t) {
    const night = activeNight();
    const D = night.reg.duration;
    t = clamp(t, 0, D);
    if (L.mode === 'chain') {
      Clip.stop();
      stopTime();
      L.mode = 'time';
      L.currentKey = null;
      L.pausedMid = false;
      L.overlayKey = null;
      L.playing = false;
      L.nearSig = '';
    }
    if (L.mode === 'time') {
      Clip.stop();
      L.overlayKey = null;
      L.offset = t;
      if (L.playing) L.lastTick = performance.now();
      paintListen();
    }
  }

  /* discrete jump: pause & land at a wall-clock time in time mode */
  function jumpToTime(t, opts) {
    const night = activeNight();
    const D = night.reg.duration;
    opts = opts || {};
    t = clamp(t, 0, D);
    stopTime();
    Clip.stop();
    L.pausedMid = false;
    L.overlayKey = null;
    L.currentKey = null;
    L.mode = 'time';
    L.offset = t;
    L.nearSig = '';
    if (opts.play) startTimePlay();
    else { L.playing = false; paintListen(); }
  }

  /* ---------- jump sheet ---------- */

  function hoursOf(night) {
    const groups = [];
    night.partList.forEach(function (p) {
      const h = wall(night, p.start, false).slice(0, 2);
      let g = groups[groups.length - 1];
      if (!g || g.h !== h) { g = { h: h, parts: [] }; groups.push(g); }
      g.parts.push(p);
    });
    return groups;
  }

  function openJumpSheet() {
    const night = activeNight();
    jumpHour = wall(night, L.offset, false).slice(0, 2);
    openSheet('jump',
      '<div class="sheet-grab"><i></i></div><div class="sheet-body" id="jumpBody"></div>', null);
    renderJumpSheet();
  }

  function renderJumpSheet() {
    const body = $('#jumpBody');
    if (!body) return;
    const night = activeNight();
    const groups = hoursOf(night);
    const curHour = wall(night, L.offset, false).slice(0, 2);
    if (!groups.some(function (g) { return g.h === jumpHour; })) jumpHour = curHour;
    body.innerHTML = '<div class="sheet-title-row"><h2>按时间跳转</h2>' +
      '<button class="iconbtn iconbtn--sm" type="button" data-close-sheet aria-label="关闭">' + icon('x', 16) + '</button></div>' +
      '<p class="sheet-lede">先选小时，再选 5 分钟分段。带小圆点的分段里有声音或间隙。</p>' +
      '<div class="hour-chips" role="group" aria-label="小时">' +
      groups.map(function (g) {
        return '<button class="hour-chip" type="button" data-hour="' + g.h + '" aria-pressed="' + (g.h === jumpHour) + '">' + g.h + ' 点</button>';
      }).join('') + '</div>' +
      '<div class="part-grid" id="partGrid"></div>';
    mountIcons(body);
    renderJumpParts();
  }

  function renderJumpParts() {
    const night = activeNight();
    const grid = $('#partGrid');
    if (!grid) return;
    const groups = hoursOf(night);
    const g = groups.find(function (x) { return x.h === jumpHour; }) || groups[0];
    const cues = cueList(night);
    grid.innerHTML = g.parts.map(function (p) {
      let hasEv = false, hasGap = false;
      cues.forEach(function (c) {
        if (c.start < p.end && c.start + c.dur > p.start) {
          if (c.kind === 'gap') hasGap = true; else hasEv = true;
        }
      });
      const marks = [];
      if (hasEv) marks.push('var(--snore)');
      if (hasGap) marks.push('var(--gap)');
      const isNow = L.offset >= p.start && L.offset < p.end;
      return '<button class="part-btn' + (isNow ? ' is-now' : '') + '" type="button" data-start="' + p.start + '">' +
        wall(night, p.start, false) +
        '<span class="marks">' + marks.map(function (c) { return '<i style="background:' + c + '"></i>'; }).join('') + '</span></button>';
    }).join('');
    $$('.hour-chip', sheetLayer).forEach(function (b) {
      b.setAttribute('aria-pressed', String(b.getAttribute('data-hour') === jumpHour));
    });
  }

  function bindListen() {
    const sc = $('#listenScroll');
    sc.addEventListener('click', function (e) {
      const night = activeNight();
      if (e.target.closest('#nightSwitchL')) { openNightsSheet(); return; }
      const modeBtn = e.target.closest('#modeSeg button');
      if (modeBtn) { setMode(modeBtn.dataset.mode); return; }
      if (e.target.closest('#playBtn')) { togglePlay(); return; }
      if (e.target.closest('#prevCue')) { stepCue(-1); return; }
      if (e.target.closest('#nextCue')) { stepCue(1); return; }
      const gBtn = e.target.closest('#gainSeg button');
      if (gBtn) { setGain(parseInt(gBtn.dataset.gain, 10)); return; }
      const near = e.target.closest('[data-cue]');
      if (near) {
        const cue = cueList(night).find(function (c) { return c.key === near.dataset.cue; });
        if (cue) playCue(cue);
        return;
      }
      if (e.target.closest('#jumpBtn')) { openJumpSheet(); return; }
    });
    sc.addEventListener('change', function (e) {
      if (e.target && e.target.id === 'autoNext') L.autoNext = e.target.checked;
    });
  }

  /* ============================================================
     8. 我的 — settings
     ============================================================ */

  function syncThemeUI() {
    const t = document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
    $$('#themeSeg button').forEach(function (b) {
      b.setAttribute('aria-pressed', String(b.dataset.themeSet === t));
    });
  }

  function applyTheme(t, persist) {
    document.documentElement.dataset.theme = t === 'light' ? 'light' : 'dark';
    if (persist !== false) {
      try { localStorage.setItem(THEME_KEY, t); } catch (e) { /* ignore */ }
    }
    syncThemeUI();
  }

  function paintMe() {
    refreshNasConfig();
    const origin = $('#nasOrigin');
    if (origin) {
      origin.textContent = NATIVE
        ? (NAS.enabled ? '本机 + NAS · ' + NAS.base.replace(/^https?:\/\//, '') : '本机 · 127.0.0.1')
        : (location.host || '—');
    }
    const cnt = $('#nightCount');
    if (cnt) {
      cnt.textContent = API_ONLINE
        ? (NATIVE && NAS.enabled
          ? NIGHTS.length + ' 晚（本机 ' + SRC_COUNTS.local + ' · NAS ' + SRC_COUNTS.nas + '）'
          : NIGHTS.length + ' 晚')
        : '—';
    }
    const sub = $('#connSub');
    if (sub) sub.textContent = (LATEST
      ? ('最近分析 ' + (LATEST.reg.analyzedAt || '—') + ' · ' + LATEST.reg.label)
      : '还没有已分析的夜晚');
    const dot = $('#connDot'), text = $('#connText');
    if (dot && text) {
      dot.className = 'dot' + (API_ONLINE ? ' ok' : '');
      text.textContent = !API_ONLINE ? '未连接'
        : (NATIVE && NAS.enabled
          ? (NAS.online ? '已连接' : '仅本机')
          : '已连接');
    }
    const n = activeNight();
    const le = $('#linkEvents'), ls = $('#linkSummary');
    if (le && n && n.links) le.href = n.links.events;
    if (ls && n && n.links) ls.href = n.links.summary;
    const reset = $('#resetAuditBtn');
    if (reset) reset.disabled = !(API_ONLINE && n);
    if (NATIVE) {
      const ns = $('#nasHint');
      if (ns) ns.textContent = NAS.enabled
        ? (NAS.online
          ? '已读取 NAS 上的夜晚；核验标签写回 NAS 的 labels.csv'
          : '连不上 NAS：确认手机与 NAS 在同一 WiFi，或在设置里检查 NAS 地址')
        : '当前只读本机；填好 WebDAV 地址后会自动读取 NAS 上的夜晚';
      const aw = $('#meAnalyzeWhere');
      if (aw) aw.textContent = (NATIVE && NAS.online) ? '本机（Chaquopy）与 NAS（watch.py）' : '本机完成（Chaquopy）';
      const upv = $('#meUploadVal');
      if (upv) {
        let st = {};
        try { st = JSON.parse(NATIVE.settings()); } catch (e) { /* ignore */ }
        upv.textContent = st.upload ? (st.configured ? '自动上传到 NAS' : '已开启 · 未填地址') : '仅本机保存';
      }
      const rs = $('#recSettingsBtn');
      if (rs) rs.hidden = false;
    } else {
      const ns = $('#nasHint');
      if (ns) ns.textContent = CAN_CAPTURE
        ? '已连接家庭 NAS；网页录音直接写入 NAS 并分析'
        : '已连接家庭 NAS；当前地址不能录音，可用 HTTPS 打开';
      const aw = $('#meAnalyzeWhere');
      if (aw) aw.textContent = 'NAS 上完成（watch.py）';
      const upv = $('#meUploadVal');
      if (upv) upv.textContent = '无需上传 · 直接写入 NAS';
      const seg = $('#meSegment');
      if (seg) seg.textContent = Math.round((WEBINFO.segmentSeconds || 300) / 60) + ' 分钟 / 段';
      const rs = $('#recSettingsBtn');
      if (rs) rs.hidden = false;
      const rl = $('#recSettingsLabel');
      if (rl) {
        rl.innerHTML = 'NAS 服务与网页录音<small style="display:block;color:var(--muted);font-size:11.5px;font-weight:400">' +
          '服务地址、HTTPS 录音、待分析队列与分析位置</small>';
      }
    }
  }

  function bindMe() {
    $('#themeSeg').addEventListener('click', function (e) {
      const b = e.target.closest('button[data-theme-set]');
      if (b) applyTheme(b.dataset.themeSet, true);
    });
    $$('[data-theme-toggle]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        applyTheme(document.documentElement.dataset.theme === 'light' ? 'dark' : 'light', true);
      });
    });
    $('#nasTest').addEventListener('click', function () {
      const btn = this;
      btn.disabled = true;
      btn.textContent = '测试中…';
      const t0 = performance.now();
      const done = function (msg) {
        btn.disabled = false;
        btn.textContent = '测试连接';
        toast(msg);
      };
      const localP = apiGet('/ping').then(function (d) { return (d && d.ok) ? d : null; })
        .catch(function () { return null; });
      const nasP = (NATIVE && NAS.enabled)
        ? nasCall('GET', '/api/ping').catch(function () { return null; })
        : Promise.resolve(null);
      Promise.all([localP, nasP]).then(function (res) {
        const loc = res[0], nasPing = res[1];
        const ms = Math.max(1, Math.round(performance.now() - t0));
        if (!NATIVE) {
          if (loc) {
            done('连接正常 · ' + ms + ' ms · 已分析 ' + loc.nights + ' 晚');
            if (loc.nights !== NIGHTS.length) refreshNights(false);
          } else {
            done('NAS 返回异常');
          }
          return;
        }
        if (loc && NAS.enabled && nasPing) {
          done('本机正常 · NAS 正常 · ' + ms + ' ms · 本机 ' + loc.nights + ' 晚 / NAS ' + nasPing.nights + ' 晚');
        } else if (loc && NAS.enabled) {
          done('本机正常 · NAS 连接失败，检查 WiFi 或设置里的 NAS 地址');
        } else if (loc) {
          done('本机服务正常 · ' + ms + ' ms · 已分析 ' + loc.nights + ' 晚');
        } else if (nasPing) {
          done('NAS 正常 · 本机服务异常');
        } else {
          done(NATIVE
            ? (NAS.enabled ? '连接失败：请确认手机与 NAS 在同一 WiFi' : '本机服务异常')
            : '连接失败：请确认与 NAS 在同一 WiFi');
        }
        refreshNights(false).catch(function () {});
      });
    });
    const recSet = $('#recSettingsBtn');
    if (recSet) recSet.addEventListener('click', function () {
      if (NATIVE) NATIVE.openSettings();
      else openNasSheet();
    });
    $('#meMethodBtn').addEventListener('click', openMethodSheet);
    $('#resetAuditBtn').addEventListener('click', function () {
      const n = activeNight();
      if (!n || !API_ONLINE) return;
      store.audit[n.id] = {};
      recomputeStats(n);
      queueLabel({ night: n.id, reset: true });
      refreshReportAudit(n);
      toast('已清空 ' + n.reg.label + ' 的核验记录');
    });
  }

  /* ============================================================
     9. sheet delegation
     ============================================================ */

  function bindSheet() {
    sheetLayer.addEventListener('click', function (e) {
      const t = e.target;
      if (t.closest('[data-close-sheet]') && sheetLayer.contains(t.closest('[data-close-sheet]'))) {
        closeSheet();
        return;
      }
      const name = sheetCtx.name;

      if (name === 'perm') {
        if (t.closest('#permOk')) {
          store.permAsked = true;
          closeSheet();
          setRecPhase('prep');
        }
        return;
      }
      if (name === 'nights') {
        const nrow = t.closest('.night-row');
        if (nrow) {
          const id = nrow.getAttribute('data-night');
          closeSheet();
          switchNight(id);
        }
        return;
      }
      if (name === 'jump') {
        const hchip = t.closest('.hour-chip');
        if (hchip) { jumpHour = hchip.getAttribute('data-hour'); renderJumpParts(); return; }
        const pbtn = t.closest('.part-btn');
        if (pbtn) {
          const st = parseFloat(pbtn.getAttribute('data-start'));
          closeSheet();
          jumpToTime(st, { play: false });
          toast('已跳到 ' + wall(activeNight(), st, false));
        }
        return;
      }
      if (name === 'event' || name === 'done') {
        if (!es) return;
        if (t.closest('#esPlay')) { toggleEsPlay(); return; }
        const judge = t.closest('[data-judge]');
        if (judge) {
          const night = nightById(es.nightId);
          if (!es.item || getJudged(night, es.key)) return;
          if (judge.getAttribute('data-judge') === 'right') {
            markCurrent('right');
          } else {
            const box = $('#esReasons');
            if (box) box.hidden = false;
          }
          return;
        }
        const reason = t.closest('[data-reason]');
        if (reason) {
          const night = nightById(es.nightId);
          if (!es.item || getJudged(night, es.key)) return;
          markCurrent('wrong', reason.getAttribute('data-reason'));
          return;
        }
        if (t.closest('#esUndo')) { undoSingle(); return; }
        if (t.closest('#esLocate')) { locateFromSheet(); return; }
      }
    });

    /* event sheet waveform seek */
    sheetLayer.addEventListener('pointerdown', function (e) {
      const wave = e.target.closest('#esWave');
      if (!wave || !es || !es.playback) return;
      const r = wave.getBoundingClientRect();
      const f = clamp((e.clientX - r.left) / r.width, 0, 1);
      es.playback.t = f * es.playback.d;
      Clip.seek(f);
      paintEsPlayer();
    });
  }

  /* ============================================================
     10. router, view switching, night switching
     ============================================================ */

  const TABS = ['tonight', 'report', 'listen', 'me'];

  function parseHash() {
    const h = location.hash.replace(/^#\/?/, '');
    const parts = h.split('?');
    return { path: parts[0] || 'tonight', params: new URLSearchParams(parts[1] || '') };
  }

  function go(tab, params) {
    let qs = '';
    if (params) {
      const usp = new URLSearchParams();
      Object.keys(params).forEach(function (k) {
        if (params[k] != null) usp.set(k, params[k]);
      });
      const s = usp.toString();
      if (s) qs = '?' + s;
    }
    const h = '#/' + tab + qs;
    if (location.hash === h) applyRoute();
    else location.hash = h;
  }

  function setTabBadges() {
    const night = activeNight();
    if (!night) return;
    const a = auditStats(night);
    const badge = $('#tabBadgeReport');
    if (badge) {
      badge.hidden = a.pending === 0;
      badge.textContent = String(a.pending);
    }
  }

  function showEmptyView(tab) {
    if (tab === 'report') reportDirty = true;
    if (tab === 'listen') { listenDirty = true; L.el = null; L.nightId = null; }
    if (tab === 'me') paintMe();
    $$('.view').forEach(function (v) {
      const on = v.dataset.view === tab;
      v.classList.toggle('is-active', on);
      try { v.inert = !on; } catch (e) { /* older engines */ }
    });
    $$('.tab').forEach(function (a) {
      const on = a.dataset.tab === tab;
      a.classList.toggle('is-active', on);
      if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
    });
    store.tab = tab;
    const host = tab === 'report' ? $('#reportScroll') : tab === 'listen' ? $('#listenScroll') : null;
    if (host) {
      host.innerHTML = '<header class="top-head"><div><p class="eyebrow">' +
        (tab === 'report' ? 'NIGHT REPORT' : 'PLAYBACK') + '</p><h1 class="v-title">' +
        (tab === 'report' ? '夜间报告' : '整夜回放') + '</h1></div></header>' +
        '<section class="card"><h3 style="margin:0 0 6px">还没有可看的夜晚</h3>' +
        '<p style="margin:0;color:var(--muted);font-size:12.5px;line-height:1.6">在“今晚”录一晚并点“分析这一晚”后，报告与回放会出现在这里。</p></section>';
      mountIcons(host);
    }
    setTabBadges();
  }

  function showView(tab) {
    if (!NIGHTS.length) { showEmptyView(tab); return; }
    if (tab === 'report' && reportDirty) renderReport();
    if (tab === 'listen' && (listenDirty || !L.el)) buildListen();
    if (tab === 'me') paintMe();
    $$('.view').forEach(function (v) {
      const on = v.dataset.view === tab;
      v.classList.toggle('is-active', on);
      try { v.inert = !on; } catch (e) { /* older engines */ }
    });
    $$('.tab').forEach(function (a) {
      const on = a.dataset.tab === tab;
      a.classList.toggle('is-active', on);
      if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
    });
    store.tab = tab;
    setTabBadges();
  }

  function switchNight(id, opts) {
    opts = opts || {};
    const n = nightById(id);
    if (!n || id === store.nightId) return;
    stopTime();
    Clip.stop();
    L.playing = false; L.pausedMid = false; L.overlayKey = null; L.currentKey = null;
    L.offset = 0; L.el = null; L.trackGeom = null; L.nearSig = ''; L.explainSig = ''; L.nightId = null;

    store.nightId = id;
    store.reportTab = 'audit';
    store.reportLimit = 30;
    tlState.nightId = null;
    tlState.t = 0;
    reportDirty = true;
    listenDirty = true;

    if (store.tab === 'report') renderReport();
    else if (store.tab === 'listen') buildListen();
    setTabBadges();
    if (!opts.silent) toast('已切换到 ' + n.reg.label);
  }

  function applyRoute() {
    if (!API_ONLINE && !NIGHTS.length) return;
    const r = parseHash();
    const tab = TABS.indexOf(r.path) >= 0 ? r.path : 'tonight';
    if (!NIGHTS.length) { showEmptyView(tab); return; }
    const params = r.params;

    const nid = params.get('night');
    if (nid && nightById(nid) && nid !== store.nightId) switchNight(nid, { silent: true });
    showView(tab);

    if (tab === 'report') {
      if (params.has('verify')) {
        setTimeout(function () {
          if (store.tab === 'report') openVerifyQueue(activeNight());
        }, 70);
      }
    } else if (tab === 'listen') {
      const night = activeNight();
      const from = params.get('from');
      const t = params.get('t');
      const play = params.get('play') === '1';
      const mode = params.get('mode');
      if (from != null && isFinite(parseFloat(from))) {
        const ft = parseFloat(from);
        const cues = cueList(night);
        let cue = cues.find(function (c) { return ft >= c.start && ft <= c.start + c.dur; }) ||
          cues.find(function (c) { return c.start >= ft; }) || cues[cues.length - 1];
        if (cue) {
          stopTime();
          L.playing = false; L.pausedMid = false; L.overlayKey = null;
          playCue(cue);
        }
      } else if (t != null && isFinite(parseFloat(t))) {
        jumpToTime(parseFloat(t), { play: play });
      } else if (mode === 'time' || mode === 'chain') {
        if (mode !== L.mode) setMode(mode);
      }
    }
  }

  /* ============================================================
     11. boot
     ============================================================ */

  let resizeTimer = null;
  function onResize() {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      if ($('#tlHost') && $('#tlHost').clientWidth) drawTimeline();
      if (L.el && $('#trackHost') && $('#trackHost').clientWidth) {
        const w = $('#trackHost').clientWidth;
        if (!L.trackGeom || Math.abs(w - L.trackGeom.W) > 2) drawTrack(activeNight());
      }
    }, 120);
  }

  function boot() {
    mountIcons(document);
    buildDial();
    loadOutbox();
    bindTonight();
    bindReport();
    bindListen();
    bindMe();
    bindSheet();
    syncThemeUI();
    if (NATIVE) {
      document.body.classList.add('is-native');
      nativePaintPhase();
      let resumeAt = 0;
      window.GSAppNative = {
        resume: function () {
          nativeTick();
          // Coming back from the settings screen: pick up a changed NAS address.
          if (Date.now() - resumeAt < 1500) return;
          resumeAt = Date.now();
          refreshNasConfig();
          refreshNights(false).catch(function () {});
        },
        denied: function () {
          nat.prepAt = 0;
          if (rec.phase === 'prep') nativePhase('idle');
          toast('没有麦克风权限，无法录音');
        }
      };
      nat.timer = setInterval(nativeTick, 500);
    } else {
      initWebMode();
    }
    showView('tonight');
    tickClock();
    setInterval(tickClock, 1000);

    window.addEventListener('hashchange', applyRoute);
    window.addEventListener('resize', onResize);
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && sheetLayer.classList.contains('open')) closeSheet();
    });

    loadNights().then(function () {
      renderTonightLast();
      paintMe();
      flushOutbox();
      applyRoute();
      setTabBadges();
      if (NATIVE) nativeTick();
    }).catch(function () {
      renderOffline();
    });
  }

  boot();
})();
