from datetime import datetime
import unittest
from zoneinfo import ZoneInfo

import pandas as pd

from src.intraday import build_snapshot

IST = ZoneInfo("Asia/Kolkata")


class IntradayTests(unittest.TestCase):
    def setUp(self):
        index = pd.to_datetime(["2026-11-24 09:30", "2026-11-25 09:30", "2026-11-26 09:30",
                                "2026-11-30 09:15", "2026-11-30 09:30", "2026-11-30 09:45"]).tz_localize(IST)
        self.bars = pd.DataFrame([
            (100, 103, 99, 102, 100),
            (100, 103, 99, 102, 100),
            (100, 103, 99, 102, 100),
            (100, 103, 99, 102, 100),
            (102, 107, 102, 106, 150),
            (106, 107, 98, 99, 400),
        ], columns=["Open", "High", "Low", "Close", "Volume"], index=index)

    def test_forming_candle_has_volume_but_cannot_override_verdict(self):
        view = build_snapshot(self.bars, datetime(2026, 11, 30, 9, 52, tzinfo=IST))
        self.assertEqual(view["verdict"]["kind"], "buy")
        self.assertEqual(view["verdict"]["upper"], 107)
        self.assertEqual(view["bars"][-2]["rvol"], 1.5)
        self.assertIsNone(view["bars"][-1]["rvol"])
        self.assertEqual(view["bars"][-1]["pressure"], "sell")
        self.assertEqual(view["bars"][-1]["volume"], 400)
        self.assertFalse(view["bars"][-1]["closed"])

    def test_future_bars_are_excluded(self):
        view = build_snapshot(self.bars, datetime(2026, 11, 30, 9, 40, tzinfo=IST))
        self.assertEqual(len(view["bars"]), 5)
        self.assertEqual(view["verdict"]["kind"], "wait")

    def test_prior_session_is_explicit(self):
        view = build_snapshot(self.bars, datetime(2026, 12, 1, 11, 0, tzinfo=IST))
        self.assertFalse(view["current_session"])

    def test_flat_high_volume_candle_keeps_previous_range(self):
        self.bars.iloc[-1, :4] = [106, 106, 106, 106]
        read = build_snapshot(self.bars, datetime(2026, 11, 30, 10, 0, tzinfo=IST))["verdict"]
        self.assertEqual(read["kind"], "wait")
        self.assertEqual((read["upper"], read["lower"]), (107, 102))
        self.assertIn("single price", read["reason"])
