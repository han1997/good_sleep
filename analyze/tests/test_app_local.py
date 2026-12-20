"""Tests for the on-device App API (analyze/app_local.py, Chaquopy entry).

Run from the repository root:
    PYTHONPATH=analyze python -m unittest discover -s analyze/tests -v
"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

import app_local

REPO = Path(__file__).resolve().parents[2]
SAMPLE = REPO / "analyze" / "sample-report"
SID = "session-20261210-225100"


def _call(root: Path, method: str, target: str, body: str = "", ctype: str = ""):
    raw = app_local.handle(str(root), method, target, ctype, body)
    out = json.loads(raw)
    return out["status"], out["body"]


class LocalApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="gs-applocal-"))
        (self.tmp / SID).mkdir()
        shutil.copytree(SAMPLE, self.tmp / SID / "report")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_ping_and_nights(self) -> None:
        status, body = _call(self.tmp, "GET", "/api/ping")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["nights"], 1)
        self.assertEqual(body["source"], "device")

        status, body = _call(self.tmp, "GET", "/api/nights?limit=6")
        self.assertEqual(status, 200)
        self.assertEqual(len(body["nights"]), 1)
        self.assertEqual(body["nights"][0]["id"], SID)

        status, body = _call(self.tmp, "GET", "/api/nights/" + SID)
        self.assertEqual(status, 200)
        self.assertEqual(body["night"]["reg"]["label"], "第 1 夜")

        status, body = _call(self.tmp, "GET", "/api/nights/session-missing")
        self.assertEqual(status, 404)
        status, body = _call(self.tmp, "GET", "/api/nights/..%2Fetc")
        self.assertEqual(status, 404)

    def test_labels_roundtrip_and_validation(self) -> None:
        key = "snore@12.5"
        status, body = _call(self.tmp, "POST", f"/api/nights/{SID}/labels",
                             json.dumps({"key": key, "verdict": "right"}), "application/json")
        self.assertEqual(status, 200)
        self.assertEqual(len(body["labels"]), 1)

        # wrong without a concrete type is rejected
        status, body = _call(self.tmp, "POST", f"/api/nights/{SID}/labels",
                             json.dumps({"key": key, "verdict": "wrong"}), "application/json")
        self.assertEqual(status, 400)

        # wrong must not repeat the original kind
        status, body = _call(self.tmp, "POST", f"/api/nights/{SID}/labels",
                             json.dumps({"key": key, "verdict": "wrong", "label": "snore"}),
                             "application/json")
        self.assertEqual(status, 400)

        status, body = _call(self.tmp, "POST", f"/api/nights/{SID}/labels",
                             json.dumps({"key": key, "verdict": "wrong", "label": "env"}),
                             "application/json")
        self.assertEqual(status, 200)
        self.assertEqual(body["labels"][0]["label"], "env")

        # wrong content type / garbage body
        status, _ = _call(self.tmp, "POST", f"/api/nights/{SID}/labels", "{}", "text/plain")
        self.assertEqual(status, 415)
        status, _ = _call(self.tmp, "POST", f"/api/nights/{SID}/labels", "{", "application/json")
        self.assertEqual(status, 400)

        status, body = _call(self.tmp, "GET", f"/api/nights/{SID}/labels")
        self.assertEqual(status, 200)
        self.assertEqual(len(body["labels"]), 1)
        self.assertTrue((self.tmp / SID / "labels.csv").is_file())

        status, body = _call(self.tmp, "POST", f"/api/nights/{SID}/labels",
                             json.dumps({"key": key, "remove": True}), "application/json")
        self.assertEqual(status, 200)
        self.assertEqual(body["labels"], [])

        _call(self.tmp, "POST", f"/api/nights/{SID}/labels",
              json.dumps({"key": key, "verdict": "right"}), "application/json")
        status, body = _call(self.tmp, "DELETE", f"/api/nights/{SID}/labels")
        self.assertEqual(status, 200)
        self.assertEqual(body["labels"], [])

        status, _ = _call(self.tmp, "POST", f"/api/nights/{SID}/labels",
                          json.dumps({"key": key, "verdict": "right"}))
        self.assertEqual(status, 415)

    def test_unknown_route(self) -> None:
        status, body = _call(self.tmp, "GET", "/api/nope")
        self.assertEqual(status, 404)
        self.assertFalse(body["ok"])


if __name__ == "__main__":
    unittest.main()
