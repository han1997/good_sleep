"""Command line entry point: analyze a recording or session directory."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .audio import probe_duration, session_parts
from .compare import write_compare
from .watch import watch
from .config import Config
from .events import analyze
from .report import write_outputs
from .synth import make_night

META_WARN_SILENT_S = 60


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="sleepaudio", description="Local night-audio analyzer")
    sub = p.add_subparsers(dest="command", required=True)

    a = sub.add_parser("analyze", help="analyze a file or a session directory")
    a.add_argument("input", help="audio file, or a directory containing part-*.wav")
    a.add_argument("--out", default=None, help="output directory (default: runs/<stem>)")
    a.add_argument("--config", default=None, help="JSON config overrides")
    a.add_argument("--note", default="", help="free-text note stored in the summary")
    a.add_argument("--summary", action="store_true", help="print summary.md to stdout")

    s = sub.add_parser("synth", help="write a synthetic demo night")
    s.add_argument("output", help="output .wav path")
    s.add_argument("--duration", type=float, default=180.0)

    p_ = sub.add_parser("pull", help="pull recorded sessions from an adb device")
    p_.add_argument("--out", default="nights")
    p_.add_argument("--serial", default=None)
    p_.add_argument("--clean", action="store_true")

    w = sub.add_parser("watch", help="poll a directory and analyze new segments")
    w.add_argument("--dir", required=True, help="root containing session-* dirs")
    w.add_argument("--interval", type=float, default=20.0)
    w.add_argument("--once", action="store_true", help="single pass, then exit")
    w.add_argument("--keep-days", type=float, default=0.0,
                   help="delete finished session audio older than N days (0 = keep)")
    w.add_argument("--serve", type=int, default=0,
                   help="also serve reports over HTTP on this port")
    w.add_argument("--tls-port", type=int, default=0,
                   help="also serve the App over HTTPS on this port (needed for browser recording)")
    w.add_argument("--tls-cert", default="", help="PEM certificate for --tls-port")
    w.add_argument("--tls-key", default="", help="PEM private key for --tls-port")
    w.add_argument("--config", default=None)

    c = sub.add_parser("compare", help="compare analyzed nights")
    c.add_argument("dirs", nargs="+", help="directories containing summary.json")
    c.add_argument("--out", default="kits/compare")

    cal = sub.add_parser("calibrate", help="audit labels -> confusion matrix, threshold hints, training CSV")
    cal.add_argument("root", help="directory containing session-* dirs, or one session directory")
    cal.add_argument("--out", default="calibration", help="output folder (default: calibration)")
    cal.add_argument("--config", default=None, help="base JSON config for threshold search")

    return p


def _session_meta(directory: Path) -> dict:
    path = directory / "meta.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _resolve_input(raw: str):
    source = Path(raw)
    if not source.exists():
        return None, None, None, None
    if source.is_dir():
        parts = session_parts(source)
        if not parts:
            print(f"no part-*.wav in {source}", file=sys.stderr)
            return None, None, None, None
        meta = _session_meta(source)
        return parts, source.name, meta, source
    return [source], source.stem, {}, source


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    if args.command == "synth":
        path = make_night(args.output, duration_s=args.duration)
        print(f"wrote {path} ({probe_duration(path):.0f}s)")
        return 0

    if args.command == "watch":
        cfg = Config.from_json(args.config) if args.config else Config()
        watch(args.dir, cfg, args.interval, args.once, args.keep_days, args.serve,
              args.tls_port, args.tls_cert, args.tls_key)
        return 0

    if args.command == "pull":
        from .pull import pull
        try:
            dirs = pull(args.out, args.serial, args.clean)
        except RuntimeError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        for d in dirs:
            print(f"next: python -m sleepaudio analyze \"{d}\"")
        return 0

    if args.command == "compare":
        md = write_compare(args.dirs, args.out)
        print(md.read_text(encoding="utf-8"))
        print(f"written: {md}")
        return 0

    if args.command == "calibrate":
        from .calibrate import calibrate
        cfg = Config.from_json(args.config) if args.config else Config()
        res = calibrate(args.root, args.out, cfg)
        print(f"sessions: {res['sessions']} (labelled {res['labeled_sessions']}) | "
              f"event labels: {res['event_labels']} | gap labels: {res['gap_labels']}")
        print(f"report: {res['markdown']}")
        print(f"data:   {res['out']}/labeled_events.csv, labeled_gaps.csv, calibration.json")
        return 0

    sources, label, meta, source_path = _resolve_input(args.input)
    if sources is None:
        print(f"input not found or empty: {args.input}", file=sys.stderr)
        return 2

    cfg = Config.from_json(args.config) if args.config else Config()
    out = Path(args.out) if args.out else Path("kits") / label

    warnings: list[str] = []
    silent = int(meta.get("silent_s", 0) or 0)
    if silent >= META_WARN_SILENT_S:
        warnings.append(f"整段静音 {silent}s：麦克风可能被占用或被系统静音")
    if meta.get("error"):
        warnings.append(f"录音端报告错误：{meta['error']}")
    audio_source = meta.get("audio_source")
    if audio_source and audio_source != "UNPROCESSED":
        warnings.append(f"音频源是 {audio_source}，可能带 AGC/降噪，绝对音量不可比")

    started = time.time()
    result = analyze(sources, cfg, label=label)
    result["analyzed_at"] = time.strftime("%Y-%m-%d %H:%M")
    result["session"] = {
        k: meta.get(k) for k in (
            "device", "start_iso", "duration_s", "sample_rate",
            "audio_source", "battery_start", "battery_end", "silent_s", "error",
        ) if k in meta
    }
    result["warnings"] = warnings
    result["segments"] = len(sources) if len(sources) > 1 else 1
    clip_source = sources[0] if len(sources) == 1 and not source_path.is_dir() else sources
    info = write_outputs(result, clip_source, out, cfg, note=args.note)

    counts = result["counts"]
    print(
        f"{label}: {result['duration_s'] / 3600:.2f} h | "
        f"snore {result['snore_s'] / 60:.1f} min ({counts.get('snore', 0)} ev) | "
        f"talk {counts.get('talk', 0)} ev | cough {counts.get('cough', 0)} ev | "
        f"suspected gaps {result['suspected_gap_count']} "
        f"(longest {result['longest_gap_s']:.0f}s) | "
        f"{time.time() - started:.1f}s"
    )
    for w in warnings:
        print(f"warning: {w}")
    print(f"report: {info['report']}")
    print(f"clips:  {info['clips']} -> {Path(info['out']) / 'clips'}")

    if args.summary:
        print()
        print(Path(info["summary"]).read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
