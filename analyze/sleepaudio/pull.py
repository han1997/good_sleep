"""Pull recorded sessions from an Android phone over adb."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

REMOTE = "/sdcard/Android/data/net.goodsleep.recorder/files/nights"


def _adb() -> list[str]:
    exe = shutil.which("adb")
    if exe:
        return [exe]
    import os
    candidates = [
        os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"),
        str(Path.home() / "Android/Sdk/platform-tools/adb"),
        "/usr/bin/adb",
        "/usr/local/bin/adb",
    ]
    for c in candidates:
        if Path(c).exists():
            return [c]
    raise RuntimeError("adb not found; install platform-tools or add adb to PATH")


def _serial(adb: list[str]) -> str | None:
    out = subprocess.run(adb + ["devices"], capture_output=True, text=True, check=True).stdout
    devices = [l.split()[0] for l in out.splitlines()[1:] if l.strip().endswith("device")]
    if not devices:
        return None
    if len(devices) > 1:
        print(f"multiple devices: {devices}; using {devices[0]}", file=sys.stderr)
    return devices[0]


def pull(out_dir: str | Path, serial: str | None = None, clean: bool = False) -> list[Path]:
    adb = _adb()
    serial = serial or _serial(adb)
    if serial is None:
        raise RuntimeError("no adb device connected")
    base = adb + ["-s", serial]
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    listing = subprocess.run(
        base + ["shell", f"ls {REMOTE}"],
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    sessions = [s.strip() for s in listing if s.strip().startswith("session-")]
    if not sessions:
        raise RuntimeError(f"no sessions under {REMOTE}")

    pulled: list[Path] = []
    for name in sessions:
        dest = out / name
        if clean and dest.exists():
            shutil.rmtree(dest)
        dest.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            base + ["pull", f"{REMOTE}/{name}/.", str(dest)],
            check=True, capture_output=True,
        )
        wavs = sorted(dest.glob("part-*.wav"))
        meta = dest / "meta.json"
        status = "closed" if meta.exists() else "in-progress"
        size = sum(p.stat().st_size for p in wavs) / 1048576.0
        print(f"{name}: {len(wavs)} parts, {size:.1f} MB, {status}")
        pulled.append(dest)
    return pulled


def main(argv: list[str] | None = None) -> int:
    import argparse
    p = argparse.ArgumentParser(prog="sleepaudio-pull", description="Pull sessions via adb")
    p.add_argument("--out", default="nights")
    p.add_argument("--serial", default=None)
    p.add_argument("--clean", action="store_true", help="delete local copies before pulling")
    args = p.parse_args(argv)
    try:
        pulled = pull(args.out, args.serial, args.clean)
    except RuntimeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    for d in pulled:
        print(f"analyze with: python -m sleepaudio analyze \"{d}\"")
    return 0
