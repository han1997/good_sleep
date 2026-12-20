"""Compare several analyzed nights: one table, no scores, no diagnosis."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load_nights(dirs: list[str | Path]) -> list[dict[str, Any]]:
    nights = []
    for raw in dirs:
        d = Path(raw)
        path = d / "summary.json"
        if not path.exists():
            raise FileNotFoundError(f"{d} has no summary.json; analyze it first")
        data = json.loads(path.read_text(encoding="utf-8"))
        data["_dir"] = str(d)
        nights.append(data)
    return nights


def _clock(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}"


def _row(n: dict[str, Any]) -> list[str]:
    gaps = n["suspected_gaps"]
    conf = sum(1 for g in gaps if g["confidence"] >= 0.8)
    return [
        Path(n["_dir"]).name,
        _clock(n["duration_s"]),
        f"{n['snore_pct']:.1f}%",
        f"{n['snore_s'] / 60:.0f} min",
        str(n["counts"].get("snore", 0)),
        str(n["counts"].get("talk", 0)),
        str(n["counts"].get("cough", 0)),
        f"{len(gaps)}（高置信 {conf}）",
        f"{n['longest_gap_s']:.0f}s",
        f"{n['suspected_per_hour']:.1f}",
    ]


HEADER = ["夜", "时长", "鼾声占比", "鼾声总计", "鼾声段",
          "梦话段", "咳嗽段", "疑似间隙", "最长", "间隙/h"]


def render_markdown(nights: list[dict[str, Any]]) -> str:
    lines = [
        "# 三晚对比",
        "",
        "| " + " | ".join(HEADER) + " |",
        "|" + "|".join(["---"] * len(HEADER)) + "|",
    ]
    for n in nights:
        lines.append("| " + " | ".join(_row(n)) + " |")
    lines += [
        "",
        "读法：鼾声占比看同一位置、同一麦克风的相对变化；"
        "疑似间隙只看趋势和最长值，不做诊断，也不等于 AHI。",
        "",
    ]
    for n in nights:
        if n.get("warnings"):
            lines.append(f"- {Path(n['_dir']).name}：" + "；".join(n["warnings"]))
    if any(n.get("warnings") for n in nights):
        lines.append("")
    return "\n".join(lines)


def render_html(nights: list[dict[str, Any]]) -> str:
    head = "".join(f"<th>{h}</th>" for h in HEADER)
    body = "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in _row(n)) + "</tr>"
        for n in nights
    )
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>三晚对比</title>
<style>
:root {{ color-scheme: light dark; --bg:#f7f6f3; --fg:#1c1b19; --muted:#6b6862;
  --card:#fffefb; --border:#dcd8cf; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#171614; --fg:#eae7df;
  --muted:#9d9a92; --card:#1f1e1b; --border:#37342e; }} }}
body {{ margin:0; padding:32px 20px; background:var(--bg); color:var(--fg);
  font:15px/1.55 ui-sans-serif, system-ui, "Segoe UI", "Microsoft YaHei", sans-serif; }}
main {{ max-width:1040px; margin:0 auto; }}
h1 {{ font-size:24px; margin:0 0 6px; }}
p {{ color:var(--muted); font-size:13px; }}
table {{ width:100%; border-collapse:collapse; background:var(--card);
  border:1px solid var(--border); border-radius:10px; overflow:hidden; font-size:13px;
  font-variant-numeric:tabular-nums; }}
th, td {{ text-align:left; padding:10px 12px; border-bottom:1px solid var(--border); }}
th {{ color:var(--muted); font-size:12px; }}
</style></head><body><main>
<h1>三晚对比</h1>
<p>鼾声占比只在同一位置、同一麦克风下可比。疑似间隙是候选，不是 AHI，也不是诊断。</p>
<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>
</main></body></html>"""


def write_compare(dirs: list[str | Path], out: str | Path) -> Path:
    nights = load_nights(dirs)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "compare.md").write_text(render_markdown(nights), encoding="utf-8")
    (out / "compare.html").write_text(render_html(nights), encoding="utf-8")
    return out / "compare.md"
