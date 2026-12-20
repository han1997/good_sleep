"""Shared look for every generated page: tokens, type, controls, page shell.

One stylesheet string, no build step, no external request: the NAS box and the
phone WebView both open these files offline. Tokens and components are copied
from the approved prototype (prototype/proto.css) so the generated pages and the
prototype stay recognizably the same surface.
"""
from __future__ import annotations

import html

TOKENS = """
:root {
  color-scheme: dark;
  --font-sans: "Segoe UI Variable Text", "Segoe UI", system-ui, -apple-system,
    "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  --font-mono: "Cascadia Mono", "JetBrains Mono", ui-monospace, "SF Mono", Consolas, monospace;

  --bg: #0d0c0a;
  --bg-rail: #100f0c;
  --surface: #16140f;
  --surface-2: #1d1a14;
  --line: #2a261f;
  --line-2: #3b352a;
  --fg: #ede7db;
  --fg-2: #c9bfae;
  --muted: #8f8779;
  --faint: #645d50;
  --accent: #d8a253;
  --accent-strong: #e9b866;
  --accent-ink: #1a1206;

  --snore: #d8a253;
  --talk: #7ea79a;
  --cough: #c87a5f;
  --gap: #9ba6b5;
  --ok: #89ab86;
  --bad: #c87a5f;

  --r-sm: 3px;
  --r-md: 8px;
  --shadow: 0 24px 70px -28px rgba(0, 0, 0, .8);
  --ease: cubic-bezier(.2, .7, .3, 1);
}
[data-theme="light"] {
  color-scheme: light;
  --bg: #f5f1e8;
  --bg-rail: #efeae0;
  --surface: #faf7f0;
  --surface-2: #fffdf8;
  --line: #e1d9ca;
  --line-2: #cfc5b2;
  --fg: #1b1813;
  --fg-2: #403a31;
  --muted: #6d665a;
  --faint: #948b7c;
  --accent: #966222;
  --accent-strong: #7d4f16;
  --accent-ink: #fff8ec;
  --snore: #a36c18;
  --talk: #3f6f64;
  --cough: #a04a34;
  --gap: #5f6b7c;
  --ok: #4a7350;
  --bad: #a04a34;
  --shadow: 0 24px 60px -34px rgba(60, 45, 20, .35);
}
* { box-sizing: border-box; }
[hidden] { display: none !important; }
html { scroll-behavior: smooth; scroll-padding-top: 24px; -webkit-text-size-adjust: 100%; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--fg);
  font: 400 15px/1.6 var(--font-sans);
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
}
/* Grain: breaks the flat vector surface without a background image request. */
body::after {
  content: "";
  position: fixed;
  inset: 0;
  z-index: 90;
  pointer-events: none;
  opacity: .045;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='140' height='140'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='2' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='140' height='140' filter='url(%23n)'/%3E%3C/svg%3E");
}
[data-theme="light"] body::after { opacity: .035; }
::selection { background: color-mix(in srgb, var(--accent) 35%, transparent); color: var(--fg); }
a { color: inherit; }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
button { font: inherit; color: inherit; }
.skip {
  position: absolute; left: 12px; top: -60px; z-index: 100;
  padding: 8px 12px; background: var(--accent); color: var(--accent-ink);
  border-radius: var(--r-sm); font-size: 13px; transition: top .15s var(--ease);
}
.skip:focus { top: 12px; }
"""

TYPE = """
.kicker {
  margin: 0; font: 500 10.5px/1.4 var(--font-mono); letter-spacing: .15em;
  text-transform: uppercase; color: var(--muted);
}
h1, h2, h3 { margin: 0; font-weight: 600; letter-spacing: -.025em; line-height: 1.15; }
h1 { font-size: clamp(27px, 3vw, 38px); }
h2 { font-size: 20px; }
h3 { font-size: 15px; }
p { margin: 0; }
.sub { color: var(--muted); font-size: 13px; }
.mono { font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
.wordmark {
  display: inline-flex; align-items: center; gap: 8px;
  font: 500 13px/1 var(--font-mono); letter-spacing: -.01em; text-decoration: none;
  white-space: nowrap;
}
.wordmark i {
  width: 6px; height: 6px; border-radius: 50%; background: var(--accent);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 16%, transparent);
}
"""

CONTROLS = """
.btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 8px;
  height: 38px; padding: 0 15px; border: 1px solid var(--line-2);
  border-radius: var(--r-sm); background: transparent; color: var(--fg);
  font: 500 13px/1 var(--font-sans); text-decoration: none; cursor: pointer;
  transition: background .2s var(--ease), border-color .2s var(--ease), transform .12s var(--ease);
}
.btn:hover { background: var(--surface); border-color: var(--faint); }
.btn:active { transform: translateY(1px); }
.btn--primary {
  background: var(--accent); border-color: var(--accent); color: var(--accent-ink); font-weight: 600;
}
.btn--primary:hover { background: var(--accent-strong); border-color: var(--accent-strong); }
.btn--quiet { border-color: transparent; color: var(--muted); padding-inline: 8px; }
.btn--quiet:hover { color: var(--fg); background: transparent; border-color: transparent; }
.btn svg { flex: none; }
.iconbtn {
  display: inline-grid; place-items: center; width: 34px; height: 34px; padding: 0;
  border: 1px solid transparent; border-radius: 6px; background: none; color: var(--fg-2);
  cursor: pointer;
  transition: background .2s var(--ease), color .2s var(--ease), border-color .2s var(--ease);
}
.iconbtn:hover { background: var(--surface); border-color: var(--line); color: var(--fg); }
.iconbtn:active { transform: translateY(1px); }
.iconbtn--sm { width: 30px; height: 30px; }
.segmented {
  display: inline-flex; gap: 2px; padding: 2px;
  border: 1px solid var(--line); border-radius: 6px; background: var(--bg);
}
.segmented button {
  padding: 5px 10px; border: 0; border-radius: 4px; background: none; color: var(--muted);
  font: 500 12px/1.3 var(--font-sans); cursor: pointer;
  transition: background .15s var(--ease), color .15s var(--ease);
}
.segmented button:hover { color: var(--fg); }
.segmented button[aria-pressed="true"] {
  background: var(--surface-2); color: var(--fg); box-shadow: inset 0 0 0 1px var(--line-2);
}
.switch {
  appearance: none; position: relative; flex: none; width: 40px; height: 22px; margin: 0;
  border-radius: 11px; background: var(--line-2); cursor: pointer;
  transition: background .2s var(--ease);
}
.switch::after {
  content: ""; position: absolute; top: 3px; left: 3px; width: 16px; height: 16px;
  border-radius: 50%; background: var(--fg-2);
  transition: transform .2s var(--ease), background .2s var(--ease);
}
.switch:checked { background: var(--accent); }
.switch:checked::after { transform: translateX(18px); background: var(--accent-ink); }
.tag {
  display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; color: var(--fg-2);
  white-space: nowrap;
}
.tag i { width: 6px; height: 6px; border-radius: 1px; background: currentColor; flex: none; }
.tag.snore { color: var(--snore); }
.tag.talk { color: var(--talk); }
.tag.cough { color: var(--cough); }
.tag.gap { color: var(--gap); }
.dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: currentColor; flex: none; }
.dot.ok { color: var(--ok); }
.dot.warn { color: var(--accent); }
.dot.bad { color: var(--bad); }
"""

PLAYER = """
.player {
  position: fixed; left: 50%; bottom: 20px; z-index: 40; transform: translateX(-50%);
  display: flex; align-items: center; gap: 12px; width: min(760px, calc(100% - 32px));
  padding: 10px 12px; border: 1px solid var(--line-2); border-radius: 10px;
  background: var(--surface-2); box-shadow: var(--shadow); animation: rise .22s var(--ease);
}
@keyframes rise { from { transform: translate(-50%, 8px); opacity: 0; } }
.player .play {
  display: grid; place-items: center; flex: none; width: 36px; height: 36px;
  border: 0; border-radius: 50%; background: var(--accent); color: var(--accent-ink); cursor: pointer;
}
.player-main { flex: 1; min-width: 0; display: grid; gap: 6px; }
.player-line { display: flex; align-items: baseline; gap: 10px; min-width: 0; }
.player-title { font-size: 13px; color: var(--fg); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.player-time { font: 400 11.5px var(--font-mono); color: var(--muted); white-space: nowrap; }
.player input[type="range"] { width: 100%; height: 14px; margin: 0; }
input[type="range"] { -webkit-appearance: none; appearance: none; background: transparent; cursor: pointer; }
input[type="range"]::-webkit-slider-runnable-track {
  height: 3px; border-radius: 2px;
  background: linear-gradient(90deg, var(--accent) calc(var(--p, 0) * 1%), var(--line-2) 0);
}
input[type="range"]::-webkit-slider-thumb {
  -webkit-appearance: none; width: 10px; height: 10px; margin-top: -3.5px;
  border-radius: 50%; background: var(--accent);
}
input[type="range"]::-moz-range-track { height: 3px; border-radius: 2px; background: var(--line-2); }
input[type="range"]::-moz-range-progress { height: 3px; border-radius: 2px; background: var(--accent); }
input[type="range"]::-moz-range-thumb { width: 10px; height: 10px; border: 0; border-radius: 50%; background: var(--accent); }
input[type="range"]:focus-visible { outline-offset: 4px; }
"""

WARN = """
.warn {
  margin: 18px 0 0; padding: 12px 14px; border-left: 2px solid var(--accent);
  background: var(--surface); border-radius: 0 var(--r-sm) var(--r-sm) 0;
  color: var(--fg-2); font-size: 12.5px; line-height: 1.7;
}
.warn ul { margin: 0; padding-left: 18px; }
.foot {
  display: flex; justify-content: space-between; gap: 20px; margin-top: 52px;
  padding-top: 16px; border-top: 1px solid var(--line); color: var(--faint); font-size: 11.5px;
}
.files { display: flex; flex-wrap: wrap; gap: 6px 18px; margin-top: 14px; font-size: 12px; }
.files a { color: var(--muted); text-decoration: none; border-bottom: 1px solid var(--line-2); }
.files a:hover { color: var(--fg); border-color: var(--accent); }
.mini-top {
  display: flex; align-items: center; justify-content: space-between; gap: 16px;
  max-width: 1040px; margin: 0 auto; padding: 18px 24px; border-bottom: 1px solid var(--line);
}
.mini-top .left { display: flex; align-items: center; gap: 14px; min-width: 0; }
.mini-top .crumb { color: var(--muted); font-size: 12px; }
"""

BASE_CSS = TOKENS + TYPE + CONTROLS + PLAYER + WARN

# Boot before first paint: stored choice, else the OS preference.
BOOT_JS = """<script>try{var t=localStorage.getItem('gs-theme');
if(t!=='light'&&t!=='dark')t=matchMedia('(prefers-color-scheme: light)').matches?'light':'dark';
document.documentElement.dataset.theme=t;}catch(e){}</script>"""

THEME_JS = """
document.querySelectorAll('[data-theme-toggle]').forEach(function (btn) {
  btn.addEventListener('click', function () {
    var next = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem('gs-theme', next); } catch (e) { /* private mode */ }
  });
});
"""

THEME_BTN = """<button class="iconbtn" data-theme-toggle aria-label="切换明暗主题" title="切换明暗主题">
  <svg width="18" height="18" viewBox="0 0 20 20" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.4">
    <circle cx="10" cy="10" r="7"/><path d="M10 3a7 7 0 0 0 0 14z" fill="currentColor" stroke="none"/>
  </svg>
</button>"""

FAVICON = (
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
    "%3Crect width='32' height='32' rx='7' fill='%230d0c0a'/%3E"
    "%3Cellipse cx='16' cy='19' rx='10' ry='4.5' fill='none' stroke='%23d8a253' stroke-width='1.6'/%3E"
    "%3Cpath d='M7 19c3 0 3-4 6-4s3 4 6 4 3-4 6-4' fill='none' stroke='%23d8a253' stroke-width='1.6'/%3E"
    "%3C/svg%3E"
)


def page(title: str, css: str, body: str, *, description: str = "") -> str:
    """One generated page: theme boot, tokens + shared components + page CSS."""
    desc = f'<meta name="description" content="{html.escape(description)}">' if description else ""
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{html.escape(title)}</title>
{desc}
<link rel="icon" href="{FAVICON}">
{BOOT_JS}
<style>{BASE_CSS}{css}</style>
</head>
<body>
{body}
</body>
</html>
"""
