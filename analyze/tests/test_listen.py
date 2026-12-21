"""Tests for the standalone whole-night playback page's wall-clock labels."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from sleepaudio import listen

REPO = Path(__file__).resolve().parents[2]
SAMPLE = REPO / "analyze" / "sample-report"


class ListenWallClockTests(unittest.TestCase):
    def _page(self, session: dict) -> str:
        result = json.loads((SAMPLE / "summary.json").read_text(encoding="utf-8"))
        result["session"] = session
        duration = float(result["duration_s"])
        rows = [{"f": "part-000.wav", "s": 0.0, "d": duration}]
        return listen._themed_page(Path("session-test"), rows, result, 24)

    def test_known_start_uses_wall_clock_not_elapsed(self) -> None:
        page = self._page({"id": "session-test", "start_iso": "2026-12-20 23:59:22"})
        self.assertIn("sleepaudio-listen-v4", page)
        # 23:59:22 + 239.98 s crosses midnight -> 00:03:21.
        self.assertIn('<span class="clock" id="cur">23:59:22</span>', page)
        self.assertIn('<span id="elapsed">23:59:22 – 00:03:21</span>', page)
        self.assertIn('<span>23:59:22</span><span>4 分</span><span>00:03:21</span>', page)
        self.assertNotIn("已播 0:00", page)

    def test_missing_start_falls_back_to_relative(self) -> None:
        page = self._page({})
        self.assertIn('<span id="elapsed">已播 0:00 / 04:00</span>', page)


if __name__ == "__main__":
    unittest.main()
