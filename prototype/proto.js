/* good_sleep · UI prototype — mock night, formatting, theme, clip player.
   Mock data is deterministic (seeded) and only exists for the prototype;
   audio clips are the real synthetic-night clips from analyze/sample-report. */
(function () {
  'use strict';

  const THEME_KEY = 'gs-proto-theme';

  function bootTheme() {
    let theme;
    try { theme = localStorage.getItem(THEME_KEY); } catch (e) { /* private mode */ }
    if (theme !== 'light' && theme !== 'dark') {
      theme = window.matchMedia && matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
    }
    document.documentElement.dataset.theme = theme;
  }

  function bindThemeToggles() {
    document.querySelectorAll('[data-theme-toggle]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        const next = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
        document.documentElement.dataset.theme = next;
        try { localStorage.setItem(THEME_KEY, next); } catch (e) { /* ignore */ }
      });
    });
  }

  function mulberry32(seed) {
    let a = seed >>> 0;
    return function () {
      a = (a + 0x6D2B79F5) >>> 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  const NIGHT = {
    nightNo: 3,
    totalNights: 3,
    label: '12月16日 → 12月17日',
    shortLabel: '12.16 → 12.17',
    plan: '基线复测 · 侧卧',
    session: 'session-20261216-231204',
    startClock: '23:12',
    endClock: '07:04',
    startSec: 23 * 3600 + 12 * 60,
    duration: 7 * 3600 + 52 * 60,
    analyzedAt: '2026-12-17 07:41',
    parts: 95,
    source: 'UNPROCESSED',
    noiseFloor: -64.8,
    clippedS: 0,
    clipDir: '../analyze/sample-report/clips/'
  };

  const CLIPS = {
    snore: ['snore-001', 'snore-002', 'snore-003', 'snore-004', 'snore-005', 'snore-006',
      'snore-007', 'snore-008', 'snore-009', 'snore-010', 'snore-011', 'snore-012',
      'snore-013', 'snore-014', 'snore-015', 'snore-016', 'snore-017', 'snore-018',
      'snore-019', 'snore-020'],
    talk: ['talk-001', 'talk-002'],
    cough: ['cough-001'],
    gap: ['gap-001', 'gap-002', 'gap-003', 'gap-004']
  };

  const KIND_LABEL = { snore: '鼾声', talk: '梦话', cough: '咳嗽', gap: '间隙', noise: '噪声' };

  function clipFor(kind, i) {
    const list = CLIPS[kind] || CLIPS.snore;
    return NIGHT.clipDir + list[i % list.length] + '.wav';
  }

  function round(v, n) {
    const f = Math.pow(10, n || 0);
    return Math.round(v * f) / f;
  }

  function buildNight() {
    const rand = mulberry32(0x5eed1284);
    const D = NIGHT.duration;
    const bins = Math.ceil(D / 60);
    const density = new Array(bins).fill(0);

    // Snore pressure: strongest mid-sleep, quiet on sleep onset and the last hour.
    function pressure(minute) {
      const m = minute;
      let p = 0.55 + 0.45 * Math.sin(m * 0.021 + 1.1);
      p *= 0.75 + 0.25 * Math.sin(m * 0.093 + 0.3);
      if (m < 48) p *= 0.25 + 0.55 * (m / 48);
      if (m > bins - 55) p *= 0.45;
      // Two long quiet stretches: position change, blanket pulled aside.
      if (minute > 118 && minute < 143) p *= 0.18;
      if (minute > 352 && minute < 371) p *= 0.12;
      return Math.max(0.05, Math.min(0.92, p));
    }

    const raw = [];
    for (let m = 0; m < bins; m++) {
      if (rand() < pressure(m) * 0.84) {
        const start = m * 60 + rand() * 46;
        const dur = 7 + Math.pow(rand(), 1.5) * 74;
        raw.push({ start: start, end: Math.min(D, start + dur) });
      }
    }
    raw.sort(function (a, b) { return a.start - b.start; });

    // Merge into episodes: same type, gap <= 1.2 s.
    const episodes = [];
    raw.forEach(function (r) {
      const last = episodes[episodes.length - 1];
      if (last && r.start - last.end <= 1.2) {
        last.end = Math.max(last.end, r.end);
      } else {
        episodes.push({ start: r.start, end: r.end, merged: 0 });
      }
    });

    const events = [];
    episodes.forEach(function (ep, i) {
      const duration = ep.end - ep.start;
      ep.merged = Math.max(0, Math.round(duration / 9) - 1);
      events.push({
        id: 's' + i,
        kind: 'snore',
        start: round(ep.start, 2),
        dur: round(duration, 2),
        rel_db: round(13 + rand() * 15, 1),
        lf: round(0.56 + rand() * 0.38, 2),
        hf: round(0.02 + rand() * 0.16, 2),
        conf: round(0.52 + rand() * 0.46, 2),
        merged: ep.merged
      });
    });

    function pushSparse(kind, count, minDur, maxDur, lf0, lf1, hf0, hf1) {
      for (let i = 0; i < count; i++) {
        const start = 180 + rand() * (D - 600);
        const dur = minDur + rand() * (maxDur - minDur);
        events.push({
          id: kind[0] + i,
          kind: kind,
          start: round(start, 2),
          dur: round(dur, 2),
          rel_db: round(9 + rand() * 16, 1),
          lf: round(lf0 + rand() * (lf1 - lf0), 2),
          hf: round(hf0 + rand() * (hf1 - hf0), 2),
          conf: round(0.38 + rand() * 0.48, 2)
        });
      }
    }
    pushSparse('talk', 7, 1.6, 17.5, 0.18, 0.58, 0.16, 0.48);
    pushSparse('cough', 4, 0.2, 0.85, 0.14, 0.42, 0.52, 0.87);

    events.sort(function (a, b) { return a.start - b.start; });

    // Density for the timeline: seconds of snoring per minute.
    events.filter(function (e) { return e.kind === 'snore'; }).forEach(function (e) {
      let b = Math.floor(e.start / 60);
      let t = e.start;
      while (t < e.start + e.dur && b < bins) {
        const segEnd = Math.min(e.start + e.dur, (b + 1) * 60);
        density[b] = Math.min(60, density[b] + (segEnd - t));
        t = segEnd;
        b++;
      }
    });

    // Gaps: quiet stretch that begins after snoring, 9-27 s, then sound resumes.
    const snore = events.filter(function (e) { return e.kind === 'snore'; });
    const gaps = [];
    for (let i = 1; i < snore.length - 1 && gaps.length < 9; i++) {
      const ep = snore[i];
      const next = snore[i + 1];
      const quiet = next.start - (ep.start + ep.dur);
      if (quiet >= 14 && rand() < 0.34) {
        const start = ep.start + ep.dur + 0.3;
        const dur = Math.min(quiet - 1.5, 9 + rand() * 18);
        if (dur < 8) continue;
        gaps.push({
          kind: 'gap',
          start: round(start, 2),
          dur: round(dur, 2),
          after: next.kind,
          margin_db: round(2.2 + rand() * 4.6, 1),
          conf: round(0.7 + rand() * 0.27, 2)
        });
      }
    }

    // Clip assignment (prototype reuses the sample clips).
    let si = 0, ti = 0, ci = 0, gi = 0;
    events.forEach(function (e) {
      if (e.kind === 'snore') e.clip = clipFor('snore', si++);
      else if (e.kind === 'talk') e.clip = clipFor('talk', ti++);
      else if (e.kind === 'cough') e.clip = clipFor('cough', ci++);
    });
    gaps.forEach(function (g) { g.clip = clipFor('gap', gi++); });

    const snoreS = events.reduce(function (s, e) { return s + (e.kind === 'snore' ? e.dur : 0); }, 0);
    const talkS = events.reduce(function (s, e) { return s + (e.kind === 'talk' ? e.dur : 0); }, 0);
    const snoreEpisodes = events.filter(function (e) { return e.kind === 'snore'; }).length;
    const talkEpisodes = events.filter(function (e) { return e.kind === 'talk'; }).length;
    const coughEpisodes = events.filter(function (e) { return e.kind === 'cough'; }).length;

    const auditPool = events.slice().sort(function (a, b) { return a.conf - b.conf; });
    const audit = auditPool.slice(0, 12);
    audit.forEach(function (e) { e.audit = true; });

    const longestGap = gaps.reduce(function (m, g) { return Math.max(m, g.dur); }, 0);

    return {
      events: events,
      gaps: gaps,
      density: density,
      stats: {
        duration: D,
        snoreS: round(snoreS, 1),
        snorePct: round(snoreS / D * 100, 1),
        snoreEpisodes: snoreEpisodes,
        talkS: round(talkS, 1),
        talkEpisodes: talkEpisodes,
        coughEpisodes: coughEpisodes,
        gaps: gaps.length,
        longestGap: round(longestGap, 1),
        audit: audit.length
      },
      audit: audit
    };
  }

  function pad(n) { return String(n).padStart(2, '0'); }

  // Offset from recording start -> wall clock, wrapping past midnight.
  function wall(seconds, withSeconds) {
    const t = (NIGHT.startSec + Math.max(0, seconds)) % 86400;
    const h = Math.floor(t / 3600);
    const m = Math.floor(t % 3600 / 60);
    const s = Math.floor(t % 60);
    return withSeconds === false ? pad(h) + ':' + pad(m) : pad(h) + ':' + pad(m) + ':' + pad(s);
  }

  // Duration-style clock: 7:52:10 / 12:04.
  function span(seconds) {
    const t = Math.max(0, Math.round(seconds));
    const h = Math.floor(t / 3600);
    const m = Math.floor(t % 3600 / 60);
    const s = t % 60;
    return h ? h + ':' + pad(m) + ':' + pad(s) : pad(m) + ':' + pad(s);
  }

  function humanDuration(seconds) {
    const t = Math.max(0, Math.round(seconds));
    const h = Math.floor(t / 3600);
    const m = Math.round(t % 3600 / 60);
    if (h && m) return h + ' 小时 ' + m + ' 分';
    if (h) return h + ' 小时';
    return m + ' 分';
  }

  function pct(v, digits) { return round(v * 100, digits === undefined ? 0 : digits) + '%'; }

  /* ---------- clip player ---------- */

  const Player = (function () {
    let el = null;
    let audio = null;
    let seek = null;
    let title = null;
    let cur = null;
    let of = null;
    let playBtn = null;

    const PLAY_SVG = '<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M5 3.2v9.6L13 8z" fill="currentColor"/></svg>';
    const PAUSE_SVG = '<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><rect x="4" y="3" width="3" height="10" rx="1" fill="currentColor"/><rect x="9" y="3" width="3" height="10" rx="1" fill="currentColor"/></svg>';

    function init(root) {
      el = root;
      audio = el.querySelector('audio');
      seek = el.querySelector('input[type="range"]');
      title = el.querySelector('.player-title');
      cur = el.querySelector('.player-time .cur');
      of = el.querySelector('.player-time .of');
      playBtn = el.querySelector('.play');

      playBtn.addEventListener('click', function () {
        if (audio.paused) audio.play().catch(function () {});
        else audio.pause();
      });
      el.querySelector('[data-close]').addEventListener('click', close);
      seek.addEventListener('input', function () {
        if (!audio.duration) return;
        audio.currentTime = audio.duration * (seek.value / 1000);
      });
      audio.addEventListener('timeupdate', paint);
      audio.addEventListener('loadedmetadata', paint);
      audio.addEventListener('play', function () {
        playBtn.innerHTML = PAUSE_SVG;
        playBtn.setAttribute('aria-label', '暂停');
      });
      audio.addEventListener('pause', function () {
        playBtn.innerHTML = PLAY_SVG;
        playBtn.setAttribute('aria-label', '播放');
      });
      audio.addEventListener('ended', function () {
        playBtn.innerHTML = PLAY_SVG;
        seek.value = 0;
        seek.style.setProperty('--p', 0);
        cur.textContent = '0:00';
      });
    }

    function paint() {
      if (!audio || !audio.duration) return;
      const p = audio.currentTime / audio.duration;
      seek.value = Math.round(p * 1000);
      seek.style.setProperty('--p', (p * 100).toFixed(1));
      cur.textContent = span(audio.currentTime);
      of.textContent = span(audio.duration);
    }

    function open(item, label) {
      if (!el || !audio) return;
      audio.src = item.clip;
      title.innerHTML = '<span class="tag ' + item.kind + '"><i></i>' + (label || KIND_LABEL[item.kind]) + '</span>';
      cur.textContent = '0:00';
      of.textContent = '0:00';
      el.hidden = false;
      seek.value = 0;
      seek.style.setProperty('--p', 0);
      document.dispatchEvent(new CustomEvent('gs:play', { detail: item }));
      audio.play().catch(function () {});
    }

    function close() {
      if (!el) return;
      audio.pause();
      el.hidden = true;
    }

    return { init: init, open: open, close: close };
  })();

  window.Proto = {
    NIGHT: NIGHT,
    KIND_LABEL: KIND_LABEL,
    night: buildNight(),
    wall: wall,
    span: span,
    humanDuration: humanDuration,
    pct: pct,
    round: round,
    pad: pad,
    Player: Player,
    boot: function () {
      bootTheme();
      bindThemeToggles();
      const player = document.getElementById('player');
      if (player) Player.init(player);
    }
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { window.Proto.boot(); });
  } else {
    window.Proto.boot();
  }
})();
