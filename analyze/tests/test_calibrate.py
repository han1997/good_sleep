"""Tests for offline audit-label calibration (confusion matrix + threshold hints)."""
from __future__ import annotations

import csv
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from sleepaudio import calibrate, cli


def _event(kind: str, start: float, **feat) -> dict:
    base = {
        "kind": kind, "start": start, "end": start + 1.0, "duration": 1.0,
        "rms_db": -50.0, "rel_db": 20.0, "zcr": 0.2, "centroid": 300.0,
        "lf_ratio": 0.7, "hf_ratio": 0.2, "tonality": 15.0, "flux": 0.1,
        "flatness": 0.1, "bandwidth": 300.0, "confidence": 0.5,
    }
    base.update(feat)
    return base


class CalibrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="gs-calib-"))
        self.session = self.tmp / "nights" / "session-20261210-225100"
        report = self.session / "report"
        report.mkdir(parents=True)
        events = []
        labels = []

        # 16 correct snores (hf 0.20) + 4 snores that are really env (hf 0.44):
        # one snore_max_hf tweak should fix those 4 without breaking the rest.
        for i in range(16):
            start = 10.0 + i
            events.append(_event("snore", start, hf_ratio=0.20, lf_ratio=0.70, zcr=0.20, flatness=0.10))
            labels.append(("snore@%s" % round(start, 2), "snore", "right", ""))
        for i in range(4):
            start = 100.0 + i
            events.append(_event("snore", start, hf_ratio=0.44, lf_ratio=0.52, zcr=0.30, flatness=0.18))
            labels.append(("snore@%s" % round(start, 2), "snore", "wrong", "env"))
        for i in range(2):
            start = 200.0 + i
            events.append(_event("snore", start, hf_ratio=0.25, lf_ratio=0.80, zcr=0.15, flatness=0.08))
            labels.append(("snore@%s" % round(start, 2), "snore", "wrong", "breath"))

        gaps = [
            {"start": 30.0, "gap_s": 12.0, "after_kind": "snore", "confidence": 0.8},
            {"start": 60.0, "gap_s": 20.0, "after_kind": "snore", "confidence": 0.7},
            {"start": 90.0, "gap_s": 15.0, "after_kind": "talk", "confidence": 0.6},
            {"start": 120.0, "gap_s": 30.0, "after_kind": "snore", "confidence": 0.5},
        ]
        labels += [
            ("gap@30", "gap", "right", ""),
            ("gap@60", "gap", "right", ""),
            ("gap@90", "gap", "wrong", "notgap"),
            ("gap@120", "gap", "wrong", "long"),
        ]

        summary = {
            "note": "", "path": "synth", "duration_s": 3600.0,
            "noise_floor_db": -70.0, "duration": 3600.0,
            "snore_s": 220.0, "snore_pct": 6.1, "talk_s": 0.0, "cough_s": 0.0,
            "events": events, "suspected_gaps": gaps,
            "session": {"device": "KB2000", "start_iso": "2026-12-10 22:51:00"},
            "config": {}, "analyzed_at": "2026-12-11 07:00",
        }
        (report / "summary.json").write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
        with open(self.session / "labels.csv", "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(["key", "kind", "verdict", "label", "start_s", "updated_at"])
            for key, kind, verdict, label in labels:
                w.writerow([key, kind, verdict, label, key.split("@")[1], "2026-12-11 07:00:00"])
        self.out = self.tmp / "calibration"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_load_records_and_confusion(self) -> None:
        data = calibrate.load_records(self.tmp / "nights")
        self.assertEqual(data["sessions"], 1)
        self.assertEqual(data["labeled_sessions"], 1)
        self.assertEqual(len(data["events"]), 22)
        self.assertEqual(len(data["gaps"]), 4)
        matrix = calibrate.confusion(data["events"])
        self.assertEqual(matrix["snore"]["snore"], 16)
        self.assertEqual(matrix["snore"]["env"], 4)
        self.assertEqual(matrix["snore"]["breath"], 2)
        self.assertEqual(sum(matrix["talk"].values()), 0)
        # clock uses session start + offset
        self.assertEqual(data["events"][0]["clock"], "22:51:10")

    def test_threshold_suggestion_finds_hf_cut(self) -> None:
        data = calibrate.load_records(self.tmp / "nights")
        sug = calibrate.suggest_thresholds(data["events"], calibrate.Config())
        self.assertEqual(sug["n"], 20)       # breath labels are excluded from scoring
        self.assertEqual(sug["baseline"], 16)
        fields = {s["field"]: s for s in sug["suggestions"]}
        self.assertIn("snore_max_hf", fields)
        s = fields["snore_max_hf"]
        self.assertLessEqual(s["candidate"], 0.3)
        self.assertEqual(s["after"], 20)
        self.assertGreaterEqual(s["gain"], 2)

    def test_calibrate_writes_report_and_training_csv(self) -> None:
        res = calibrate.calibrate(self.tmp / "nights", self.out, calibrate.Config())
        self.assertEqual(res["event_labels"], 22)
        self.assertEqual(res["gap_labels"], 4)
        md = Path(res["markdown"]).read_text(encoding="utf-8")
        self.assertIn("事件混淆矩阵", md)
        self.assertIn("呼吸声", md)
        self.assertIn("snore_max_hf", md)
        self.assertIn("labeled_events.csv", md)
        with open(self.out / "labeled_events.csv", encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(len(rows), 22)
        self.assertEqual(rows[0]["auto_kind"], "snore")
        self.assertTrue(all(r["actual_kind"] for r in rows))
        ev = json.loads((self.out / "calibration.json").read_text(encoding="utf-8"))
        self.assertEqual(ev["summary"]["confusion"]["snore"]["env"], 4)
        self.assertTrue((self.out / "labeled_gaps.csv").is_file())

    def test_empty_root_reports_no_labels(self) -> None:
        res = calibrate.calibrate(self.tmp / "nothing", self.out, calibrate.Config())
        self.assertEqual(res["event_labels"], 0)
        md = Path(res["markdown"]).read_text(encoding="utf-8")
        self.assertIn("还没有任何事件标签", md)

    def test_cli_calibrate(self) -> None:
        code = cli.main(["calibrate", str(self.tmp / "nights"), "--out", str(self.out)])
        self.assertEqual(code, 0)
        self.assertTrue((self.out / "calibration.md").is_file())


if __name__ == "__main__":
    unittest.main()
