"""Tests for the v2 App API (JSON model, labels.csv, static shell, guard rails).

Run from the repository root:
    PYTHONPATH=analyze python -m unittest discover -s analyze/tests -v
"""
from __future__ import annotations

import functools
import json
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from sleepaudio import appapi, watch

REPO = Path(__file__).resolve().parents[2]
SAMPLE = REPO / "analyze" / "sample-report"
SID = "session-20261210-225100"


def _make_session(root: Path, sample: bool = True) -> Path:
    session = root / SID
    shutil.copytree(SAMPLE, session / "report")
    return session


class ModelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="gs-appapi-"))
        self.session = _make_session(self.tmp)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_night_model_matches_report(self) -> None:
        nights = appapi.build_nights(self.tmp)
        self.assertEqual(len(nights), 1)
        n = nights[0]
        summary = json.loads((self.session / "report" / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(n["id"], SID)
        self.assertEqual(n["reg"]["no"], 1)
        self.assertEqual(n["reg"]["label"], "第 1 夜")
        self.assertEqual(n["stats"]["snorePct"], round(summary["snore_pct"], 1))
        self.assertEqual(n["stats"]["gaps"], summary["suspected_gap_count"])
        self.assertAlmostEqual(sum(n["density"]), summary["snore_s"], delta=0.5)
        # No raw part WAVs in sample-report: fall back to a 5-minute grid.
        self.assertEqual(n["parts"], 1)
        self.assertEqual(n["partList"][0]["start"], 0.0)
        self.assertAlmostEqual(n["partList"][0]["end"], summary["duration_s"], delta=0.05)
        # Legacy sample has no check clips, so there is nothing to verify.
        self.assertEqual(n["audit"], [])
        self.assertTrue(all("key" in e for e in n["events"]))
        self.assertTrue(all("key" in g for g in n["gaps"]))
        self.assertIn("/report/summary.json", n["links"]["summary"])

    def test_nights_sort_by_recording_time_not_folder_name(self) -> None:
        # Parity/test folders must not outrank real timestamped nights.
        for name, epoch in (("session-zzz", 1765030000000), ("session-aaa", 1765200000000)):
            d = self.tmp / name
            d.mkdir()
            shutil.copytree(SAMPLE, d / "report")
            (d / "meta.json").write_text(json.dumps({"start_epoch_ms": epoch}), encoding="utf-8")
        nights = appapi.build_nights(self.tmp)
        self.assertEqual([n["id"] for n in nights], ["session-aaa", "session-zzz", SID])
        self.assertEqual(nights[0]["reg"]["label"], "第 3 夜")
        self.assertEqual(nights[0]["reg"]["no"], 3)

    def test_audit_uses_check_clips_and_orders_by_confidence(self) -> None:
        summary_path = self.session / "report" / "summary.json"
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        clips = self.session / "report" / "clips"
        clips.mkdir(exist_ok=True)
        picked = []
        for ev in summary["events"][:3]:
            ev["kind"] = "snore"
            ev["confidence"] = 0.11 + 0.1 * len(picked)
            name = "check-%06d.wav" % int(round(ev["start"] * 10))
            (clips / name).write_bytes(b"RIFF")
            picked.append((ev, name))
        summary_path.write_text(json.dumps(summary), encoding="utf-8")

        n = appapi.build_nights(self.tmp)[0]
        self.assertEqual(len(n["audit"]), 3)
        confs = [a["conf"] for a in n["audit"]]
        self.assertEqual(confs, sorted(confs))
        for item in n["audit"]:
            self.assertTrue(item["clip"].endswith(".wav"))
            self.assertIn("/report/clips/check-", item["clip"])

    def test_labels_roundtrip_and_validation(self) -> None:
        ok = appapi.apply_label
        self.assertEqual(ok(self.session, {"key": "snore@10.5", "verdict": "right"})[0], 200)
        self.assertEqual(ok(self.session, {"key": "snore@10.5", "verdict": "wrong"})[0], 400)
        self.assertEqual(ok(self.session, {"key": "snore@10.5", "verdict": "wrong", "label": "snore"})[0], 400)
        self.assertEqual(ok(self.session, {"key": "snore@10.5", "verdict": "wrong", "label": "env"})[0], 200)
        self.assertEqual(ok(self.session, {"key": "talk@12", "verdict": "wrong", "label": "breath"})[0], 200)
        self.assertEqual(ok(self.session, {"key": "gap@20", "verdict": "wrong", "label": "long"})[0], 200)
        self.assertEqual(ok(self.session, {"key": "gap@20", "verdict": "wrong", "label": "cough"})[0], 400)
        self.assertEqual(ok(self.session, {"key": "gap@21", "verdict": "wrong", "label": "breath"})[0], 200)
        self.assertEqual(ok(self.session, {"key": "bogus@1", "verdict": "right"})[0], 400)
        rows = appapi.read_labels(self.session)
        self.assertEqual(rows, [
            {"key": "snore@10.5", "v": "wrong", "label": "env"},
            {"key": "talk@12", "v": "wrong", "label": "breath"},
            {"key": "gap@20", "v": "wrong", "label": "long"},
            {"key": "gap@21", "v": "wrong", "label": "breath"},
        ])
        ok(self.session, {"key": "snore@10.5", "remove": True})
        self.assertEqual(appapi.read_labels(self.session), [
            {"key": "talk@12", "v": "wrong", "label": "breath"},
            {"key": "gap@20", "v": "wrong", "label": "long"},
            {"key": "gap@21", "v": "wrong", "label": "breath"},
        ])
        ok(self.session, {"reset": True})
        self.assertEqual(appapi.read_labels(self.session), [])
        self.assertIn("key,kind,verdict,label,start_s,updated_at", (self.session / "labels.csv").read_text(encoding="utf-8"))


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="gs-appapi-http-"))
        cls.session = _make_session(cls.tmp)

        class Quiet(watch._QuietHandler):
            def log_message(self, fmt, *args):  # noqa: D401 - silence test output
                return

        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(cls.tmp)))
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=3)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _req(self, method: str, path: str, body=None, ctype: str = "application/json"):
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = ctype
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.headers.get("Content-Type", ""), resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers.get("Content-Type", ""), exc.read()

    def test_static_shell_and_api(self) -> None:
        status, ctype, body = self._req("GET", "/app/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn(b"good_sleep", body)
        status, ctype, body = self._req("GET", "/app/app.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", ctype)
        # Traversal and unknown files stay closed.
        self.assertEqual(self._req("GET", "/app/../watch.py")[0], 404)
        self.assertEqual(self._req("GET", "/app/nope.txt")[0], 404)

        status, _, body = self._req("GET", "/api/ping")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["nights"], 1)
        status, _, body = self._req("GET", "/api/nights")
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertEqual(data["nights"][0]["id"], SID)
        # Raw parts and session meta stay private, as before.
        self.assertEqual(self._req("GET", "/%s/meta.json" % SID)[0], 403)
        self.assertEqual(self._req("GET", "/api/nights/session-nope")[0], 404)

    def test_labels_endpoint(self) -> None:
        path = "/api/nights/%s/labels" % SID
        status, _, body = self._req("POST", path, {"key": "snore@10.5", "verdict": "right"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["labels"], [{"key": "snore@10.5", "v": "right"}])
        # Non-JSON content type is rejected (cheap CSRF guard for a LAN service).
        self.assertEqual(self._req("POST", path, {"key": "snore@10.5", "verdict": "right"}, "text/plain")[0], 415)
        self.assertEqual(self._req("POST", path, {"key": "bad", "verdict": "right"})[0], 400)
        self.assertEqual(self._req("POST", path, {"key": "snore@10.5", "remove": True})[0], 200)
        self.assertEqual(self._req("DELETE", path)[0], 200)
        status, _, body = self._req("GET", path)
        self.assertEqual(json.loads(body)["labels"], [])
        # Labels never leak into another night's file.
        self.assertFalse((self.tmp / SID / "labels.csv").read_text(encoding="utf-8").strip().count("snore@10.5"))


if __name__ == "__main__":
    unittest.main()
