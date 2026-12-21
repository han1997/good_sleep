"""Whole-night playback page: stream parts through a gain stage, seek by event."""
from __future__ import annotations

import html
import json
import wave
from pathlib import Path
from typing import Any, Sequence

from .audio import probe_duration
from . import theme, view

GAIN_CHOICES = (0, 12, 18, 24, 30)


def _duration(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as wf:
            return wf.getnframes() / float(wf.getframerate())
    except (OSError, EOFError, wave.Error):
        try:
            return probe_duration(path)
        except Exception:
            return 0.0


def _clock(t: float) -> str:
    t = max(0.0, t)
    h, rem = divmod(int(round(t)), 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _wall_clock(start_sec: int | None, t: float = 0.0) -> str:
    """HH:MM:SS at the recording's wall-clock time, or offset when start is unknown."""
    if start_sec is None:
        return view.clock(t)
    sec = int(start_sec + max(0.0, t)) % 86400
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _themed_page(
    session: Path, rows: list[dict[str, Any]], result: dict[str, Any], gain_db: int,
) -> str:
    parts_json = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    marks = [
        {"t": round(float(e["start"]), 2), "k": str(e["kind"]), "d": round(float(e["duration"]), 2)}
        for e in result.get("events", [])
    ]
    gaps = [
        {"t": round(float(g["start"]), 2), "d": round(float(g["gap_s"]), 2), "k": "gap"}
        for g in result.get("suspected_gaps", [])
    ]
    events_json = json.dumps(sorted(marks + gaps, key=lambda e: e["t"]),
                             ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    duration = float(result.get("duration_s") or sum(p["d"] for p in rows))
    start_sec = view.start_seconds(result)
    start_label = _wall_clock(start_sec, 0)
    end_label = _wall_clock(start_sec, duration)
    range_label = (f"{start_label} – {end_label}" if start_sec is not None
                   else f"已播 0:00 / {view.span(duration)}")
    timeline = view.timeline(result)
    timeline_json = json.dumps(timeline, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    title = session.name
    date = view.date_label(result) or "本地录音"
    css = """
    main{max-width:1180px;margin:auto;padding:30px 28px 90px}.head{display:flex;justify-content:space-between;align-items:end;gap:20px;margin-bottom:24px}
    .head p{margin-top:8px;color:var(--muted);font-size:13px}.actions{display:flex;gap:8px;align-items:center}
    .deck{border:1px solid var(--line-2);background:var(--surface);padding:20px}.clockrow{display:flex;justify-content:space-between;align-items:baseline;gap:12px}
    .clock{font:500 24px var(--font-mono);font-variant-numeric:tabular-nums}.status{color:var(--muted);font-size:12px}.player-state{display:flex;align-items:center;gap:12px;margin-bottom:14px}.player-state .play{height:42px;font-size:13px}.player-copy{min-width:0}.player-copy strong{display:block;font-size:13px}.player-copy span{display:block;overflow:hidden;color:var(--muted);font-size:11px;text-overflow:ellipsis;white-space:nowrap}
    .track{display:block;width:100%;height:120px;cursor:pointer;touch-action:pan-y}.track:focus-visible{outline:2px solid var(--accent);outline-offset:4px}
    .axis{display:flex;justify-content:space-between;color:var(--muted);font:11px var(--font-mono);margin-top:2px}
    .controls{display:flex;justify-content:space-between;align-items:center;gap:14px;margin-top:18px}.transport,.gains{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.play{min-width:92px}
    .gain-label{color:var(--muted);font-size:11px;margin-right:3px}.segmented button{min-width:42px}
    .meta-row{display:flex;gap:10px;align-items:center;color:var(--muted);font-size:11px;margin-top:12px}.meta-row i{width:3px;height:3px;border-radius:50%;background:var(--line-2)}
    audio{position:absolute;width:1px;height:1px;opacity:0;pointer-events:none}.columns{display:grid;grid-template-columns:1fr 1fr;gap:34px;margin-top:34px}
    section h2{margin-bottom:12px}.hours{display:flex;gap:5px;flex-wrap:wrap;margin-bottom:12px}.hours button,.part-grid button{font:11px var(--font-mono);padding:7px 9px}
    .part-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:5px}.part-grid button.on,.hours button.on{border-color:var(--accent);color:var(--accent);background:var(--surface)}
    .near{list-style:none;padding:0;margin:0;border-top:1px solid var(--line);max-height:560px;overflow:auto}.near li{display:grid;grid-template-columns:76px 1fr auto;gap:10px;align-items:center;padding:10px 0;border-bottom:1px solid var(--line);font-size:12px}.near li.current{background:var(--surface-2);margin:0 -8px;padding-left:8px;padding-right:8px}
    .near time{font:11px var(--font-mono);color:var(--muted)}.near small{color:var(--muted)}.near button{height:30px;padding:0 10px;font-size:11px}.event-tools{display:flex;align-items:center;gap:7px;flex-wrap:wrap;margin:0 0 12px}.event-filter{font-size:11px;padding:6px 9px}.event-filter[aria-pressed="true"]{border-color:var(--accent);color:var(--accent);background:var(--surface)}.event-count{color:var(--muted);font:11px var(--font-mono);margin-left:auto}
    .note{margin-top:14px;color:var(--muted);font-size:11.5px}.err{color:var(--bad);font-size:12px;margin-top:10px}
    @media(max-width:740px){main{padding:22px 15px 80px}.head{align-items:flex-start;flex-direction:column}.columns{grid-template-columns:1fr;gap:28px}.deck{padding:14px}.clock{font-size:20px}.controls{align-items:flex-start;flex-direction:column}.player-state{align-items:flex-start}.player-state .play{height:38px}.part-grid{grid-template-columns:repeat(3,minmax(0,1fr))}.near li{grid-template-columns:64px 1fr auto;gap:6px}}
    """
    script = """
    (function(){
      const parts=JSON.parse(document.getElementById('parts-data').textContent), events=JSON.parse(document.getElementById('events-data').textContent), timeline=JSON.parse(document.getElementById('timeline-data').textContent), duration=__DURATION__;
      const audio=document.getElementById('audio'), track=document.querySelector('.track'), error=document.getElementById('error'), labels={snore:'鼾声',talk:'梦话',cough:'短促声',gap:'疑似间隙',noise:'噪声'};
      let offset=0,index=0,gain=__GAIN__,auto=true,playing=false,resizeTimer,nearWindow=-1,finished=false,filter='all';
      const pad=n=>String(n).padStart(2,'0');
      const span=t=>{t=Math.max(0,Math.floor(t));const h=Math.floor(t/3600),m=Math.floor(t%3600/60),s=t%60;return h?h+':'+pad(m)+':'+pad(s):pad(m)+':'+pad(s)};
      const wall=t=>{if(timeline.startSec===null)return span(t);const sec=Math.floor((timeline.startSec+Math.max(0,t))%86400);return pad(Math.floor(sec/3600))+':'+pad(Math.floor(sec/60)%60)+':'+pad(sec%60)};
      const partAt=t=>{const i=parts.findIndex(p=>t>=p.s&&t<p.s+p.d);return i<0?parts.length-1:i};
      const eventAt=t=>events.findIndex(e=>t>=e.t&&t<=e.t+e.d);
      const nextEvent=after=>events.find(e=>e.t>after);
      const prevEvent=before=>[...events].reverse().find(e=>e.t<before);
      const eventText=e=>e?((labels[e.k]||e.k)+' · '+wall(e.t)):'录音中没有更多事件';
      const audioUrl=i=>'../listen/'+encodeURIComponent(parts[i].f)+'?gain='+gain;
      function draw(){const w=track.clientWidth,h=120,base=88,bins=timeline.density,max=Math.max(1,...bins);let svg='<line x1="0" y1="'+base+'" x2="'+w+'" y2="'+base+'" stroke="var(--line-2)"/>';bins.forEach((v,i)=>{const bh=(base-8)*v/max;svg+='<rect x="'+(i*w/bins.length)+'" y="'+(base-bh)+'" width="'+Math.max(1,w/bins.length)+'" height="'+bh+'" fill="var(--snore)" opacity=".78"/>'});events.forEach(e=>{const color=e.k==='talk'?'var(--talk)':e.k==='cough'?'var(--cough)':e.k==='gap'?'var(--gap)':'var(--snore)';svg+='<rect x="'+(e.t/duration*w)+'" y="'+(e.k==='gap'?4:base+5)+'" width="'+Math.max(2,e.d/duration*w)+'" height="'+(e.k==='gap'?base-4:5)+'" fill="'+color+'" opacity="'+(e.k==='gap'?'.18':'.85')+'"/>'});svg+='<line id="needle" x1="'+offset/duration*w+'" x2="'+offset/duration*w+'" y1="0" y2="'+base+'" stroke="var(--accent)" stroke-width="2"/>';track.innerHTML=svg;track.setAttribute('aria-valuenow',Math.round(offset))}
      function renderEvents(){const rows=events.map((e,i)=>({e,i})).filter(({e})=>filter==='all'||e.k===filter);document.getElementById('near').innerHTML=rows.map(({e,i})=>'<li data-event-index="'+i+'"><time>'+wall(e.t)+'</time><span class="tag '+e.k+'"><i></i>'+ (labels[e.k]||e.k)+' · '+e.d.toFixed(1)+'s</span><button data-time="'+e.t+'" type="button">播放</button></li>').join('')||'<li>没有符合筛选条件的事件</li>';document.getElementById('event-count').textContent=rows.length+' 个事件';document.querySelectorAll('#near [data-time]').forEach(b=>b.onclick=()=>seek(Number(b.dataset.time)-2,true))}
      function renderNear(){const stamp=Math.floor(offset/2);if(stamp===nearWindow)return;nearWindow=stamp;const active=eventAt(offset);document.querySelectorAll('#near [data-event-index]').forEach(row=>row.classList.toggle('current',Number(row.dataset.eventIndex)===active));const upcoming=nextEvent(offset+0.5);document.getElementById('now-event').textContent=active>=0?'正在听：'+eventText(events[active]):(upcoming?'下一事件：'+eventText(upcoming):'已到录音末尾')}
      function paint(){index=partAt(offset);const active=eventAt(offset);document.getElementById('cur').textContent=wall(offset);document.getElementById('state').textContent=finished?'已播放完':(playing?'播放中 · 连续播放':'已暂停 · 连续播放');document.getElementById('toggle').textContent=playing?'Ⅱ 暂停':'▶ 播放整夜';document.getElementById('elapsed').textContent=timeline.startSec===null?('已播 '+span(offset)+' / '+span(duration)):(wall(0)+' – '+wall(duration));document.getElementById('partlabel').textContent='第 '+(index+1)+' 段 / 共 '+parts.length+' 段';document.getElementById('direct').href=audioUrl(index);const needle=track.querySelector('#needle');if(needle){needle.setAttribute('x1',offset/duration*track.clientWidth);needle.setAttribute('x2',offset/duration*track.clientWidth)}renderNear()}
      function seek(t,play){finished=false;offset=Math.max(0,Math.min(duration,t));index=partAt(offset);audio.pause();error.hidden=true;audio.dataset.seek=String(Math.max(0,offset-parts[index].s));audio.dataset.play=play?'1':'0';audio.src=audioUrl(index);audio.load();paint()}
      audio.addEventListener('loadedmetadata',()=>{audio.currentTime=Math.min(Number(audio.dataset.seek||0),Math.max(0,audio.duration-.05));if(audio.dataset.play==='1'){audio.dataset.play='0';audio.play().catch(e=>{if(e.name!=='AbortError'){error.hidden=false;error.textContent='播放失败：'+e.message}})}});audio.addEventListener('timeupdate',()=>{offset=parts[index].s+audio.currentTime;paint()});audio.addEventListener('play',()=>{playing=true;finished=false;paint()});audio.addEventListener('pause',()=>{playing=false;paint()});audio.addEventListener('ended',()=>{offset=parts[index].s+parts[index].d;if(auto&&index+1<parts.length)seek(parts[index+1].s,true);else{playing=false;finished=offset>=duration-.1;paint()}});audio.addEventListener('error',()=>{error.hidden=false;error.textContent='音频无法读取，请检查 NAS 连接。'});
      document.getElementById('toggle').onclick=()=>{if(playing||audio.dataset.play==='1'){audio.dataset.play='0';audio.pause();playing=false;paint()}else if(finished){seek(0,true)}else if(!audio.src){seek(offset,true)}else if(audio.readyState<1){audio.dataset.play='1'}else audio.play().catch(e=>{if(e.name!=='AbortError'){error.hidden=false;error.textContent='播放失败：'+e.message}})};document.getElementById('auto').onchange=e=>auto=e.target.checked;
      document.querySelectorAll('[data-gain]').forEach(b=>b.onclick=()=>{const keep=offset,was=playing||audio.dataset.play==='1';gain=Number(b.dataset.gain);document.querySelectorAll('[data-gain]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));seek(keep,was)});
      document.getElementById('prev').onclick=()=>{const e=prevEvent(offset-1)||events[events.length-1];if(e)seek(Math.max(0,e.t-2),true)};document.getElementById('next').onclick=()=>{const e=nextEvent(offset+1);if(e)seek(Math.max(0,e.t-2),true);else if(offset<duration-.1)seek(duration-.1,true)};
      track.onclick=e=>{const r=track.getBoundingClientRect();seek((e.clientX-r.left)/r.width*duration,false)};track.onkeydown=e=>{if(e.key==='ArrowRight'||e.key==='ArrowLeft'){e.preventDefault();seek(offset+(e.key==='ArrowRight'?30:-30),false)}else if(e.key==='Enter'||e.key===' '){e.preventDefault();document.getElementById('toggle').click()}};document.addEventListener('keydown',e=>{if(e.target.matches('input,button'))return;if(e.key.toLowerCase()==='n')document.getElementById('next').click();if(e.key.toLowerCase()==='p')document.getElementById('prev').click()});
      const byHour=new Map();parts.forEach((p,i)=>{const h=wall(p.s).slice(0,2);if(!byHour.has(h))byHour.set(h,[]);byHour.get(h).push(i)});const hours=document.getElementById('hours');for(const [h,ids] of byHour){const b=document.createElement('button');b.type='button';b.textContent=h;b.dataset.hour=h;b.onclick=()=>{document.getElementById('parts').innerHTML=ids.map(i=>'<button type="button" data-i="'+i+'">'+wall(parts[i].s)+'</button>').join('');document.querySelectorAll('#parts button').forEach(x=>x.onclick=()=>seek(parts[Number(x.dataset.i)].s,true));paint()};hours.appendChild(b)}
      document.querySelectorAll('.event-filter').forEach(b=>b.onclick=()=>{filter=b.dataset.filter;nearWindow=-1;document.querySelectorAll('.event-filter').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));renderEvents();renderNear()});renderEvents();
      window.addEventListener('resize',()=>{clearTimeout(resizeTimer);resizeTimer=setTimeout(draw,120)});draw();if(hours.firstChild)hours.firstChild.click();paint();
    })();
    """.replace('__DURATION__', str(duration)).replace('__GAIN__', str(int(gain_db)))
    body = f"""
    <!-- sleepaudio-listen-v4 -->
    <main><header class="head"><div><p class="kicker">{html.escape(date)} · {html.escape(title)}</p><h1>整夜回放</h1><p>连续分段播放，点击时间线、事件或分段跳转。增益只影响听感，不改变原始测量。</p></div><div class="actions"><a class="btn" href="report.html">查看报告</a>{theme.THEME_BTN}</div></header>
    <section class="deck" aria-label="整夜播放控制"><div class="player-state"><button class="btn btn--primary play" id="toggle" type="button">▶ 播放整夜</button><div class="player-copy"><strong id="state">已暂停 · 连续播放</strong><span id="now-event">准备从录音开头播放</span></div><span class="clock" id="cur">{start_label}</span></div>
      <svg class="track" role="slider" tabindex="0" aria-label="整夜播放位置" aria-valuemin="0" aria-valuemax="{duration:.0f}" aria-valuenow="0"></svg>
      <div class="axis"><span>{start_label}</span><span>{view.human(duration)}</span><span>{end_label}</span></div>
      <div class="controls"><div class="transport"><button class="btn" id="prev" type="button">← 上一事件</button><button class="btn" id="next" type="button">下一事件 →</button></div>
      <div class="gains"><span class="gain-label">回放增益</span><div class="segmented" role="group" aria-label="回放增益">{''.join(f'<button type="button" data-gain="{g}" aria-pressed="{"true" if g == gain_db else "false"}">{"0" if g == 0 else "+"+str(g)} dB</button>' for g in GAIN_CHOICES)}</div></div></div>
      <div class="meta-row"><span id="partlabel">第 1 段 / 共 {len(rows)} 段</span><i></i><span id="elapsed">{range_label}</span><i></i><label><input type="checkbox" id="auto" checked> 连续播放全部录音</label></div>
      <audio id="audio" preload="none"></audio><p class="err" id="error" hidden></p><p class="note">增益流由 NAS 服务端实时生成，16-bit 限幅；音频分段通过 Range 请求读取。浏览器无法播放时，可<a id="direct" href="../listen/{html.escape(rows[0]['f'], quote=True)}?gain={int(gain_db)}" target="_blank" rel="noopener">直接打开当前音频段</a>。</p>
    </section>
    <div class="columns"><section><h2>事件列表</h2><div class="event-tools" role="group" aria-label="按事件类型筛选"><button class="btn event-filter" type="button" data-filter="all" aria-pressed="true">全部</button><button class="btn event-filter" type="button" data-filter="snore" aria-pressed="false">鼾声</button><button class="btn event-filter" type="button" data-filter="talk" aria-pressed="false">梦话</button><button class="btn event-filter" type="button" data-filter="cough" aria-pressed="false">短促声</button><button class="btn event-filter" type="button" data-filter="noise" aria-pressed="false">噪声</button><button class="btn event-filter" type="button" data-filter="gap" aria-pressed="false">间隙</button><span class="event-count" id="event-count"></span></div><ul class="near" id="near"></ul><p class="note">点击任意事件即可从前 2 秒开始播放；筛选后仍保留整晚时间顺序。</p></section><section><h2>按时间跳转</h2><div class="hours" id="hours" aria-label="按小时跳转"></div><div class="part-grid" id="parts" aria-label="录音分段"></div><p class="note">点击小时筛选该时段的可用分段；间隔依录音实际长度而定。</p></section></div>
    <footer class="foot"><span>good_sleep · 本地分析 · 无云端上传</span><a href="report.html">返回报告</a></footer></main>
    <script type="application/json" id="parts-data">{parts_json}</script><script type="application/json" id="events-data">{events_json}</script><script type="application/json" id="timeline-data">{timeline_json}</script>
    <script>{theme.THEME_JS}{script}</script>
    """
    return theme.page(f"整夜回放 · {title}", css, body, description="分段播放整晚录音并跳转到事件")
def write_listen_page(
    session: str | Path,
    parts: Sequence[Path],
    result: dict[str, Any],
    out_dir: str | Path,
    gain_db: int = 24,
) -> Path:
    """Write report/listen.html; audio is streamed by watch._QuietHandler."""
    session = Path(session)
    parts = [Path(p) for p in parts]
    if not parts:
        raise ValueError("no parts to listen to")

    rows = []
    start = 0.0
    for part in parts:
        dur = _duration(part)
        rows.append({"f": part.name, "s": round(start, 3), "d": round(dur, 3)})
        start += dur

    page = _themed_page(session, rows, result, gain_db)
    target = Path(out_dir) / "listen.html"
    target.write_text(page, encoding="utf-8")
    return target
