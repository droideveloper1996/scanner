from datetime import date
from io import BytesIO
import unittest
from zipfile import ZipFile

from src import discovery as D


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.stock = D.Security("EXAMPLE", "Example Ltd", "INE001", "Main board", "EQ")
        self.history = [D.Bar("OLDNAME", "EQ", 42, 45, 41, 43, 43, 100_000, 5e6, 300)] * 20

    def test_master_tokenization_and_rights_exclusion(self):
        report = b"SYMBOL,NAME OF COMPANY, SERIES, ISIN NUMBER\nEXAMPLE,Example Ltd,EQ,INE001\nEXAMPLE-RE3,Rights,BE,INE002\n"
        self.assertEqual(D.parse_master(report, "Main board"), [self.stock])

    def test_real_breakout_and_risk_flags_stay_in_separate_groups(self):
        normal = D.Bar("NEWNAME", "EQ", 44, 49, 43, 48, 43, 165_000, 7.5e6, 400)
        rows, watch, flags = D.scan([self.stock], {"INE001": normal},
                                    [{"INE001": bar} for bar in self.history], 100, 2e6)
        self.assertEqual(rows[0]["symbol"], "EXAMPLE")
        self.assertEqual(watch[0]["status"], "breakout watch")
        self.assertFalse(flags)
        thin = D.Bar("EXAMPLE", "BE", 48, 48, 48, 48, 43, 500, 24_000, 10)
        risk = D.evaluate(self.stock, thin, self.history, 100, 2e6)
        self.assertEqual(risk["status"], "risk review")
        self.assertIn("One-price session", risk["flags"])
        self.assertIn("Trade-to-trade series", risk["flags"])

    def test_no_trade_stock_is_kept_and_adjustment_like_gap_blocks_watch(self):
        self.assertEqual(D.evaluate(self.stock, None, self.history, 100, 2e6)["status"], "no trades")
        changed = D.Bar("EXAMPLE", "EQ", 44, 49, 43, 48, 30, 300_000, 5e6, 300)
        row = D.evaluate(self.stock, changed, self.history, 100, 2e6)
        self.assertIn("Price-reference discontinuity", row["flags"])
        self.assertIsNone(row["five_pct"])
        self.assertEqual(row["status"], "risk review")

    def test_report_date_and_primary_series_selection(self):
        output = BytesIO()
        with ZipFile(output, "w") as archive:
            archive.writestr("file.csv",
                "TradDt,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,PrvsClsgPric,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd\n"
                "2026-11-30,INE001,EXAMPLE,BE,10,12,9,10,9,1000,10000,100\n"
                "2026-11-30,INE001,EXAMPLE,EQ,10,12,9,10,9,10000,100000,300\n")
        days = D.parse_bhavcopy(output.getvalue(), date(2026, 11, 30))
        self.assertEqual(days["INE001"].series, "EQ")
        with self.assertRaisesRegex(ValueError, "date does not match"):
            D.parse_bhavcopy(output.getvalue(), date(2026, 11, 27))

    def test_next_session_plans_respect_ceiling_and_turnover(self):
        base = dict(symbol="GOOD", close=100, median_turnover_lakh=2000, high=100,
                    prior_high=98, low=97)
        picks = D.next_session_plans([base, base | {"symbol": "THIN", "median_turnover_lakh": 100},
                                     base | {"symbol": "HIGH", "high": 150},
                                     base | {"symbol": "WIDE", "prior_high": 80, "low": 80}])
        self.assertEqual(picks, [dict(symbol="GOOD", trigger=100, stop=98, target=104, max_price=149.99)])

    def test_generator_picks_across_price_bands(self):
        examples = [
            dict(symbol="A", close=100, high=100, low=96, prior_high=97, median_turnover_lakh=9000),
            dict(symbol="B", close=101, high=101, low=96, prior_high=98, median_turnover_lakh=8000),
            dict(symbol="C", close=102, high=102, low=98, prior_high=99, median_turnover_lakh=7000),
            dict(symbol="D", close=200, high=200, low=194, prior_high=199, median_turnover_lakh=2000),
            dict(symbol="E", close=670, high=675, low=650, prior_high=670, median_turnover_lakh=1500),
        ]
        result = D.next_session_plans(examples)
        self.assertEqual([row["symbol"] for row in result], ["A", "B", "D", "E"])
        self.assertEqual(result[2]["stop"], 194)

    def test_watchlist_date_follows_calendar(self):
        from src.discovery_image import date_heading

        for close, expected in (
            (date(2026, 11, 30), "Tuesday, 1 December"),
            (date(2026, 11, 27), "Monday, 30 November"),
            (date(2026, 12, 24), "Monday, 28 December"),
        ):
            session = D.next_regular_session(close)
            self.assertEqual(date_heading({"next_session": session.isoformat()}), expected)
        self.assertIsNone(D.next_regular_session(date(2026, 12, 31)))
        self.assertEqual(date_heading({"next_session": None}), "Next NSE session")
