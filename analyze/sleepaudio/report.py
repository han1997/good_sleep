"""Night report: clips, CSV/JSON, Markdown summary, static HTML timeline."""
from __future__ import annotations

import csv
import html
import json
from pathlib import Path
from typing import Any

from .audio import extract_clip, normalize_wav
from .config import Config
from . import theme, view

CLIP_VERSION = 6  # regenerate clips after restoring playback context


def _clock(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def _pick_clips(result: dict[str, Any], cfg: Config) -> list[dict[str, Any]]:
    events = result["events"]
    picks: list[dict[str, Any]] = []

    gaps = sorted(result["suspected_gaps"], key=lambda g: g["start"])
    for i, gap in enumerate(gaps, 1):
        start = max(0.0, gap["start"] - 10.0)
        end = min(result["duration_s"], gap["end"] + 15.0,
                  start + cfg.max_gap_clip_s)
        picks.append({
            "name": f"gap-{int(round(gap['start'] * 10)):06d}.wav",
            "start": start, "end": end,
            "kind": "gap", "label": f"疑似呼吸间隙 {gap['gap_s']}s",
            "meta": gap,
        })

    def top(kind: str, limit: int, rows: list[dict[str, Any]] | None = None
            ) -> list[dict[str, Any]]:
        rows = [e for e in (rows if rows is not None else events) if e["kind"] == kind]
        rows.sort(key=lambda e: (e["duration"] * max(1.0, e["rel_db"])), reverse=True)
        return rows[:limit]

    episodes = result.get("episodes") or events

    for ev in top("snore", cfg.max_snore_clips, episodes):
        picks.append({
            "name": f"snore-{int(round(ev['start'] * 10)):06d}.wav",
            "start": max(0.0, ev["start"] - cfg.clip_pad_s),
            "end": min(result["duration_s"], ev["end"] + cfg.clip_pad_s),
            "kind": "snore", "label": f"鼾声 {ev['duration']:.1f}s",
            "episode": ev,
        })

    # Least certain labels first: those are the ones worth a listen.
    audit = sorted((e for e in events if e["kind"] in ("snore", "talk", "cough")),
                   key=lambda e: e.get("confidence", 0.5))[:cfg.max_audit_clips]
    for ev in audit:
        picks.append({
            "name": f"check-{int(round(ev['start'] * 10)):06d}.wav",
            "start": max(0.0, ev["start"] - cfg.clip_pad_s),
            "end": min(result["duration_s"], ev["end"] + cfg.clip_pad_s),
            "kind": "audit", "label": f"{ev['kind']} 置信度 {ev.get('confidence', 0.5):.2f}",
            "event": ev,
        })
    for ev in top("talk", cfg.max_talk_clips):
        picks.append({
            "name": f"talk-{int(round(ev['start'] * 10)):06d}.wav",
            "start": max(0.0, ev["start"] - cfg.clip_pad_s),
            "end": min(result["duration_s"], ev["end"] + cfg.clip_pad_s + 1.0),
            "kind": "talk", "label": "疑似梦话/人声", "event": ev,
        })
    for ev in top("cough", 20):
        picks.append({
            "name": f"cough-{int(round(ev['start'] * 10)):06d}.wav",
            "start": max(0.0, ev["start"] - cfg.clip_pad_s),
            "end": min(result["duration_s"], ev["end"] + cfg.clip_pad_s + 1.0),
            "kind": "cough", "label": "短促声", "event": ev,
        })
    return picks


KIND_LABEL = {"snore": "鼾声", "talk": "梦话", "cough": "咳嗽",
              "gap": "间隙", "noise": "噪声"}


def write_outputs(
    result: dict[str, Any],
    source,
    out_dir: str | Path,
    cfg: Config,
    note: str = "",
    listen: bool = False,
) -> dict[str, Any]:
    out = Path(out_dir)
    clips_dir = out / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)
    marker = clips_dir / ".version"
    try:
        current = marker.read_text(encoding="utf-8").strip()
    except OSError:
        current = ""
    if current != str(CLIP_VERSION):
        for stale in clips_dir.glob("*.wav"):
            try:
                stale.unlink()
            except OSError:
                pass
        marker.write_text(str(CLIP_VERSION), encoding="utf-8")
    if isinstance(source, (list, tuple)):
        first = Path(source[0])
        title = first.parent.name
    else:
        source = Path(source)
        title = source.stem

    picks = _pick_clips(result, cfg)
    wanted = {p["name"] for p in picks}
    for stale in clips_dir.glob("*.wav"):
        if stale.name not in wanted:
            try:
                stale.unlink()
            except OSError:
                pass
    clip_map: dict[int, str] = {}
    exported: list[dict[str, Any]] = []
    for pick in picks:
        path = clips_dir / pick["name"]
        if not (path.exists() and path.stat().st_size > 1024):
            extract_clip(source, path, pick["start"], pick["end"], cfg.sample_rate)
            # Clips are for listening; keep measurement columns on raw levels.
            normalize_wav(path, cfg.clip_peak_db, cfg.clip_max_gain_db)
        pick["file"] = f"clips/{pick['name']}"
        exported.append(pick)
        if "event" in pick:
            clip_map[pick["event"]["id"]] = pick["file"]
        if "episode" in pick:
            clip_map[("ep", pick["episode"]["start"])] = pick["file"]

    (out / "events.csv").write_text(_events_csv(result), encoding="utf-8")
    (out / "summary.json").write_text(
        json.dumps({"note": note, **result}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    body = _report_page(result, title, note, cfg, listen, clip_map, exported)
    (out / "report.html").write_text(body, encoding="utf-8")

    md = _summary_md(result, source, note)
    (out / "summary.md").write_text(md, encoding="utf-8")

    return {
        "out": str(out),
        "clips": len(exported),
        "report": str(out / "report.html"),
        "summary": str(out / "summary.md"),
    }


def _report_page(
    result: dict[str, Any], title: str, note: str, cfg: Config, listen: bool,
    clip_map: dict[Any, str], exported: list[dict[str, Any]],
) -> str:
    start = view.start_seconds(result)
    episodes = result.get("episodes") or result["events"]
    counts = result["counts"]
    data = view.timeline(result)
    data_json = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    metrics = "".join(
        f'<article class="metric"><span>{label}</span><strong>{value}</strong><small>{detail}</small></article>'
        for label, value, detail in (
            ("录音时长", view.human(result["duration_s"]), "整夜录音"),
            ("鼾声", f'{result["snore_pct"]:.1f}%', f'{result["snore_s"] / 60:.0f} 分钟累计'),
            ("事件总数", str(sum(counts.values())), f'{len(episodes)} 段合并事件'),
            ("候选间隙", str(result["suspected_gap_count"]), "仅供回听，不是诊断"),
        )
    )
    event_rows = sorted(result["events"], key=lambda e: e["start"])
    audit = sorted(
        (e for e in event_rows if e["kind"] in ("snore", "talk", "cough")),
        key=lambda e: e.get("confidence", 0.5),
    )
    audit_ids = {e["id"] for e in audit[:cfg.max_audit_clips]}

    def event_markup(ev: dict[str, Any]) -> str:
        kind = str(ev["kind"])
        clip = clip_map.get(ev["id"]) or clip_map.get(("ep", ev["start"]), "")
        label = KIND_LABEL.get(kind, kind)
        t = view.clock((start or 0) + ev["start"]) if start is not None else view.span(ev["start"])
        return (
            f'<button class="event" type="button" data-kind="{html.escape(kind)}" '
            f'data-src="{html.escape(clip, quote=True)}" data-title="{label} · {t}" '
            f'data-start="{ev["start"]:.2f}">' 
            f'<time>{t}</time><span class="tag {html.escape(kind)}"><i></i>{html.escape(label)}</span>'
            f'<span class="event-detail">{ev["duration"]:.1f}s · {ev.get("rel_db", 0):+.1f} dB</span>'
            f'<span class="confidence">{ev.get("confidence", 0.5):.2f}</span></button>'
        )

    event_html = "".join(event_markup(e) for e in event_rows)
    audit_html = "".join(event_markup(e) for e in audit if e["id"] in audit_ids)
    gap_clips = {p["meta"]["start"]: p["file"] for p in exported if p["kind"] == "gap"}
    gap_html = "".join(
        f'<button class="event" type="button" data-kind="gap" data-src="{html.escape(gap_clips.get(g["start"], ""), quote=True)}" '
        f'data-title="疑似间隙 · {g["gap_s"]:.1f}s" data-start="{g["start"]:.2f}">'
        f'<time>{view.clock((start or 0) + g["start"]) if start is not None else view.span(g["start"])}</time>'
        f'<span class="tag gap"><i></i>疑似间隙</span><span class="event-detail">{g["gap_s"]:.1f}s 安静 · 之后 {html.escape(str(g["after_kind"]))}</span>'
        f'<span class="confidence">{g["confidence"]:.2f}</span></button>'
        for g in result["suspected_gaps"]
    ) or '<p class="empty">没有检测到候选间隙。</p>'
    warnings = _warnings_html(result)
    date = view.date_label(result) or "本地分析"
    note_html = f'<p class="sub note">备注：{html.escape(note)}</p>' if note else ""
    listen_html = '<a class="btn" href="listen.html">整夜回放</a>' if listen else ""
    css = """
    main { max-width: 1180px; margin: auto; padding: 36px 28px 100px; }
    .head { display:flex; align-items:flex-end; justify-content:space-between; gap:20px; margin-bottom:28px; }
    .head p { color:var(--muted); font-size:13px; margin-top:8px; }
    .actions { display:flex; gap:8px; align-items:center; }
    .metrics { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); border:1px solid var(--line); background:var(--surface); margin:24px 0 34px; }
    .metric { padding:18px 20px; border-right:1px solid var(--line); display:grid; gap:5px; }
    .metric:last-child { border:0; } .metric span,.metric small {color:var(--muted);font-size:11px}
    .metric strong {font:500 26px/1.2 var(--font-mono); letter-spacing:-.04em}
    section { margin-top:34px; } .section-head { display:flex; justify-content:space-between; align-items:end; gap:16px; margin-bottom:14px; }
    .section-head p { color:var(--muted); font-size:12px; margin-top:5px; }
    .panel { border:1px solid var(--line); background:var(--surface); padding:18px; }
    .timeline { width:100%; height:170px; display:block; } .axis {display:flex;justify-content:space-between;color:var(--muted);font:11px var(--font-mono);margin-top:7px}
    .legend { display:flex;gap:16px;flex-wrap:wrap;color:var(--muted);font-size:11px;margin-top:14px }
    .legend .tag {font-size:11px}
    .tabs { display:flex; gap:2px; overflow:auto; border-bottom:1px solid var(--line); margin-bottom:0; }
    .tab { background:none; border:0; border-bottom:2px solid transparent; padding:10px 13px; color:var(--muted); white-space:nowrap; cursor:pointer; font-size:12px; }
    .tab[aria-selected="true"] { color:var(--accent); border-color:var(--accent); }
    .tab b {font:11px var(--font-mono);margin-left:5px}
    .list { border:1px solid var(--line); border-top:0; background:var(--surface); }
    .event { width:100%; display:grid; grid-template-columns:100px 100px 1fr 60px; gap:12px; align-items:center; text-align:left; padding:12px 14px; color:var(--fg); background:transparent; border:0; border-bottom:1px solid var(--line); cursor:pointer; }
    .event:last-child {border-bottom:0}.event:hover {background:var(--surface-2)}.event time,.confidence {font:11px var(--font-mono);color:var(--muted)}
    .event-detail {font-size:12px;color:var(--fg-2)}.confidence{text-align:right}.empty{padding:20px;color:var(--muted);font-size:13px}
    .warn {margin:16px 0}.note {margin-top:12px;max-width:800px}.files {display:flex;gap:16px;margin-top:14px;font-size:12px}.files a{color:var(--muted)}
    .player {display:none}.player.open {display:flex}.player audio {width:min(620px,100%);height:34px}
    footer {margin-top:48px;padding-top:16px;border-top:1px solid var(--line);color:var(--faint);font-size:11px}
    @media(max-width:720px){main{padding:24px 15px 100px}.head{align-items:flex-start;flex-direction:column}.metrics{grid-template-columns:repeat(2,1fr)}.metric:nth-child(2){border-right:0}.metric:nth-child(-n+2){border-bottom:1px solid var(--line)}.panel{padding:12px}.timeline{height:130px}.event{grid-template-columns:74px 84px 1fr 38px;gap:8px;padding:11px 9px}.event-detail{font-size:11px}.player{left:10px;right:10px;bottom:10px;width:auto;transform:none;flex-wrap:wrap}.player audio{width:100%}}
    @media(prefers-reduced-motion:reduce){*,*::before,*::after{scroll-behavior:auto!important;animation:none!important;transition:none!important}}
    """
    script = """
    (function(){
      const data=JSON.parse(document.getElementById('timeline-data').textContent), canvas=document.querySelector('.timeline'), ctx=canvas.getContext('2d');
      function draw(){const r=canvas.getBoundingClientRect(),dpr=window.devicePixelRatio||1;canvas.width=r.width*dpr;canvas.height=r.height*dpr;ctx.scale(dpr,dpr);ctx.clearRect(0,0,r.width,r.height);const h=r.height,w=r.width,base=h-20,bins=data.density,max=Math.max(1,...bins);ctx.strokeStyle=getComputedStyle(document.documentElement).getPropertyValue('--line-2');ctx.beginPath();ctx.moveTo(0,base);ctx.lineTo(w,base);ctx.stroke();const bw=w/bins.length;bins.forEach((v,i)=>{ctx.fillStyle=getComputedStyle(document.documentElement).getPropertyValue('--snore');ctx.globalAlpha=.18+.82*v/max;ctx.fillRect(i*bw,base-(h-35)*v/max,Math.max(1,bw-1),(h-35)*v/max)});ctx.globalAlpha=1;data.marks.forEach(m=>{ctx.fillStyle=m[2]==='talk'?getComputedStyle(document.documentElement).getPropertyValue('--talk'):getComputedStyle(document.documentElement).getPropertyValue('--cough');ctx.fillRect(w*m[0]/data.duration,base-12,Math.max(2,w*m[1]/data.duration),7)});data.gaps.forEach(g=>{ctx.fillStyle=getComputedStyle(document.documentElement).getPropertyValue('--gap');ctx.fillRect(w*g[0]/data.duration,base-3,Math.max(2,w*g[1]/data.duration),3)})}
      draw();new ResizeObserver(draw).observe(canvas);document.querySelectorAll('.tab').forEach(b=>b.addEventListener('click',()=>{document.querySelectorAll('.tab').forEach(x=>x.setAttribute('aria-selected',String(x===b)));document.querySelectorAll('[data-panel]').forEach(p=>p.hidden=p.dataset.panel!==b.dataset.tab)}));
      const player=document.querySelector('.player'),audio=player.querySelector('audio'),titleEl=player.querySelector('.player-title');document.querySelectorAll('.event').forEach(b=>b.addEventListener('click',()=>{if(!b.dataset.src)return;audio.src=b.dataset.src;titleEl.textContent=b.dataset.title;player.classList.add('open');audio.play().catch(()=>{})}));
    })();
    """
    body = f"""
    <main>
      <header class="head"><div><p class="kicker">GOOD_SLEEP / NIGHT REPORT</p><h1>{html.escape(title)}</h1><p>{html.escape(date)} · {view.human(result['duration_s'])} · 分析于 {html.escape(str(result.get('analyzed_at') or '—'))}</p>{note_html}</div><div class="actions">{listen_html}{theme.THEME_BTN}</div></header>
      {warnings}<div class="metrics">{metrics}</div>
      <section><div class="section-head"><div><p class="kicker">OVERVIEW</p><h2>整夜事件分布</h2><p>按分钟汇总鼾声密度；标记为声音事件与候选间隙。</p></div></div>
      <div class="panel"><canvas class="timeline" role="img" aria-label="整夜事件时间线"></canvas><div class="axis"><span>0:00</span><span>{view.human(result['duration_s'])}</span></div><div class="legend"><span class="tag snore"><i></i>鼾声密度</span><span class="tag talk"><i></i>梦话 / 人声</span><span class="tag cough"><i></i>短促声</span><span class="tag gap"><i></i>候选间隙</span></div></div></section>
      <section><div class="section-head"><div><p class="kicker">EVIDENCE</p><h2>事件证据</h2><p>置信度不是医疗概率；回听原始片段核验分类。</p></div></div>
        <nav class="tabs" role="tablist"><button class="tab" role="tab" aria-selected="true" data-tab="all">全部 <b>{len(event_rows)}</b></button><button class="tab" role="tab" aria-selected="false" data-tab="audit">优先核验 <b>{min(len(audit), cfg.max_audit_clips)}</b></button><button class="tab" role="tab" aria-selected="false" data-tab="gap">候选间隙 <b>{len(result['suspected_gaps'])}</b></button></nav>
        <div class="list" role="tabpanel" data-panel="all">{event_html or '<p class="empty">没有检测到声音事件。</p>'}</div><div class="list" role="tabpanel" data-panel="audit" hidden>{audit_html or '<p class="empty">没有待核验事件。</p>'}</div><div class="list" role="tabpanel" data-panel="gap" hidden>{gap_html}</div>
      </section>
      <section><div class="section-head"><div><p class="kicker">METHOD</p><h2>判读边界</h2></div></div><div class="panel"><p class="sub">本工具仅整理声音记录与候选事件，不构成医疗诊断。疑似间隙是“鼾声 → 安静 → 恢复”的启发式候选，不等同于呼吸暂停或 AHI；无血氧数据时可能漏检。出现憋醒、白天嗜睡或观察到呼吸停顿，应进行睡眠监测。</p><div class="files"><a href="events.csv">events.csv</a><a href="summary.json">summary.json</a><a href="summary.md">summary.md</a></div></div></section>
      <footer>good_sleep · 本地分析 · 无云端上传</footer>
    </main><aside class="player" aria-label="片段播放器"><span class="player-title">选择事件回听</span><audio controls preload="none"></audio></aside>
    <script type="application/json" id="timeline-data">{data_json}</script>
    <script>{theme.THEME_JS}{script}</script>
    """
    return theme.page(f"夜间声音报告 · {title}", css, body, description="本地夜间声音事件时间线与回听报告")


def _warnings_html(result: dict[str, Any]) -> str:
    rows = list(result.get("warnings") or [])
    session = result.get("session") or {}
    if session:
        bits = []
        if session.get("device"):
            bits.append(str(session["device"]))
        if session.get("audio_source"):
            bits.append(f"源 {session['audio_source']}")
        if session.get("segments") or result.get("segments", 1) > 1:
            bits.append(f"{result.get('segments', 1)} 段拼接")
        if session.get("battery_start") is not None:
            bits.append(f"电量 {session['battery_start']}→{session.get('battery_end', '?')}%")
        if session.get("silent_s") is not None:
            bits.append(f"静音 {session['silent_s']}s")
        if bits:
            rows.insert(0, "录音信息：" + " · ".join(bits))
    if not rows:
        return ""
    items = "".join(f"<li>{html.escape(r)}</li>" for r in rows)
    return (f'<div class="warn"><ul style="margin:0;padding-left:18px">{items}</ul></div>')


def _events_csv(result: dict[str, Any]) -> str:
    fields = ["id", "start", "end", "duration", "kind", "rms_db", "rel_db",
              "zcr", "centroid", "lf_ratio", "hf_ratio", "tonality", "flux",
              "flatness", "bandwidth", "confidence"]
    import io
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for ev in result["events"]:
        writer.writerow(ev)
    return buf.getvalue()


def _summary_md(result: dict[str, Any], source, note: str) -> str:
    title = Path(source[0]).parent.name if isinstance(source, (list, tuple)) else Path(source).name
    lines = [
        f"# 夜间声音摘要 · {title}",
        "",
        f"- 时长：{_clock(result['duration_s'])}",
        f"- 鼾声：{result['snore_s'] / 60:.1f} 分钟（{result['snore_pct']:.1f}%），"
        f"{sum(1 for e in (result.get('episodes') or result['events']) if e['kind'] == 'snore')} 段"
        f"（{result['counts'].get('snore', 0)} 个事件，相邻已合并）",
        f"- 疑似梦话：{result['counts'].get('talk', 0)} 段，{result['talk_s']:.0f} 秒",
        f"- 短促声：{result['counts'].get('cough', 0)} 段（宽带爆发，含咳嗽/碰撞）",
        f"- 疑似呼吸间隙：{result['suspected_gap_count']} 次，"
        f"总 {result['suspected_gap_total_s']:.0f} 秒，"
        f"最长 {result['longest_gap_s']:.0f} 秒",
        f"- 底噪：{result['noise_floor_db']} dBFS",
    ]
    if note:
        lines.append(f"- 备注：{note}")
    lines += [
        "",
        "## 疑似呼吸间隙",
        "",
    ]
    gaps = result["suspected_gaps"]
    if gaps:
        for g in gaps:
            lines.append(
                f"- {_clock(g['start'])} · {g['gap_s']:.1f}s · 置信度 {g['confidence']:.2f} "
                f"· 之后：{g['after_kind']}"
            )
    else:
        lines.append("未检测到“鼾声 → 安静 → 恢复”候选。")
    lines += [
        "",
        "> 仅用于个人观察，不是诊断，也不是 AHI。请结合症状与医生意见。",
        "",
    ]
    return "\n".join(lines)
