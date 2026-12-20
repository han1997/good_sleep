"""On-device entrypoint for the Android app (Chaquopy).

Deliberately imports only the analyzer core -- no CLI, no watch server, no
ffmpeg. The app already writes 16 kHz PCM16 WAV, which `iter_pcm` decodes
natively, so the phone runs the *same* code and thresholds as the NAS.

It uses the incremental path (`State` + `add_part` + `build_result`) rather than
a single batch pass, because that is exactly what the NAS `watch` loop produces:
per-segment features merged on a common timeline. Same code, same path, same
numbers -- verified by diffing `events.csv` against the NAS for a full night.

Called from Kotlin as:
    Python.getInstance().getModule("app_analyze").callAttr("run", sessionDir, outDir)
"""
from __future__ import annotations

import json
import sys
import time
import traceback
from pathlib import Path

from sleepaudio.config import Config
from sleepaudio.incremental import State, add_part, build_result, session_meta
from sleepaudio.listen import write_listen_page
from sleepaudio.report import write_outputs


def _parts(session_dir: Path) -> list[Path]:
    return sorted(session_dir.glob("part-*.wav"))


def run(session_dir: str, out_dir: str = "", config_json: str = "") -> str:
    try:
        src = Path(session_dir)
        parts = _parts(src)
        if not parts:
            return json.dumps({"ok": False, "error": f"no part-*.wav in {src}"})

        cfg = Config()
        if config_json:
            data = json.loads(config_json)
            for key, value in data.items():
                if hasattr(cfg, key):
                    setattr(cfg, key, value)

        # Same per-segment path the NAS watcher uses, so both sides agree.
        state = State()
        for part in parts:
            add_part(state, part, cfg)

        meta = session_meta(src)
        result = build_result(state, cfg, label=src.name, session_meta=meta)
        result["analyzed_at"] = time.strftime("%Y-%m-%d %H:%M")
        result["segments"] = len(parts)

        out = Path(out_dir) if out_dir else src / "report"
        info = write_outputs(result, parts, out, cfg, listen=True)
        try:
            write_listen_page(src, parts, result, out)
        except Exception:
            pass  # playback is a nicety; the report is the deliverable

        return json.dumps({
            "ok": True,
            "duration_s": result["duration_s"],
            "snore_s": round(result["snore_s"], 2),
            "talk_s": round(result.get("talk_s", 0.0), 2),
            "cough_s": round(result.get("cough_s", 0.0), 2),
            "counts": result["counts"],
            "gaps": result["suspected_gap_count"],
            "longest_gap_s": round(result.get("longest_gap_s", 0.0), 1),
            "noise_floor_db": round(result.get("noise_floor_db") or 0.0, 1),
            "segments": len(parts),
            "events": len(result["events"]),
            "report": str(info["report"]),
            "listen": str(Path(out) / "listen.html"),
            "events_csv": str(Path(out) / "events.csv"),
            "summary_md": str(info["summary"]),
        })
    except Exception as exc:  # surface a usable message to the app
        return json.dumps({
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "trace": traceback.format_exc(limit=6),
        })


if __name__ == "__main__":
    # Local smoke test: python app_analyze.py <session_dir> [out_dir]
    print(run(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ""))
