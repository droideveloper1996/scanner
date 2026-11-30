import unittest
from unittest.mock import patch

import pandas as pd
from pandas.testing import assert_frame_equal

from src import config as C, data, journal, learn, llm, replay, screen, signals
from src.dashboard import render


def bars(*ohlc):
    return pd.DataFrame(
        [(*values, 1_000_000) for values in ohlc],
        columns=data.FIELDS,
        index=pd.bdate_range("2026-01-02", periods=len(ohlc)),
    )


def setup(side="LONG", **updates):
    row = dict(date="2026-01-01", symbol="TEST.NS", setup="TEST", side=side,
               trigger=100, stop=95 if side == "LONG" else 105,
               target=110 if side == "LONG" else 90, qty=10,
               status="PENDING", alerted=True, execution_version=2, max_entry_gap_r=0.5,
               cost_bps=25, fill_window=2, hold_bars=10)
    return row | updates


class JournalTests(unittest.TestCase):
    def test_gap_rejected_symmetrically(self):
        self.assertEqual(journal.resolve(setup(), bars((112, 115, 111, 114)))["exit_reason"], "ENTRY_GAP")
        self.assertEqual(journal.resolve(setup("SHORT"), bars((88, 89, 85, 86)))["exit_reason"], "ENTRY_GAP")

    def test_legacy_gap_rule_preserved(self):
        trade = setup()
        del trade["execution_version"]
        self.assertEqual(journal.resolve(trade, bars((112, 115, 111, 114)))["exit_reason"], "TARGET")

    def test_fill_window_expires_at_second_close(self):
        history = bars((96, 99, 95, 97), (97, 99, 96, 98))
        self.assertEqual(journal.resolve(setup(), history.iloc[:1])["status"], "PENDING")
        self.assertEqual(journal.resolve(setup(), history)["status"], "NOFILL")

    def test_stop_wins_when_both_levels_touch(self):
        closed = journal.resolve(setup(), bars((100, 111, 94, 104)))
        self.assertEqual(closed["exit_reason"], "STOP")
        self.assertEqual(closed["pnl_rs"], -52.50)

    def test_open_position_uses_recorded_entry_when_history_moves(self):
        history = bars((100, 108, 97, 106), (92, 96, 88, 90))
        opened = setup(status="OPEN", entry=100, entry_date="2026-01-02")
        outcome = journal.resolve(opened, history)
        self.assertEqual(outcome["exit_reason"], "STOP_GAP")
        self.assertEqual(outcome["entry"], 100)

    def test_missing_session_does_not_resolve_from_later_bars(self):
        history = bars((96, 99, 95, 97), (97, 99, 96, 98))
        row = setup()
        journal.update([row], {"TEST.NS": history.iloc[1:]}, history.index)
        self.assertEqual(row["status"], "PENDING")


class SignalTests(unittest.TestCase):
    def test_feature_history_matches_prefix_snapshot(self):
        values = [(100 + i / 10, 102 + i / 10, 98 + i / 10, 101 + i / 10) for i in range(270)]
        history = bars(*values)
        frame = signals.feature_history(history)
        assert_frame_equal(frame.iloc[:240], signals.feature_history(history.iloc[:240]))
        self.assertEqual(frame.iloc[239].to_dict(), signals.features(history.iloc[:240]))

    def test_new_position_size_caps_notional_and_stressed_risk(self):
        trigger, stop, _, qty = signals._levels(dict(high=1000, atr=0.2), "LONG")
        entry = trigger + C.MAX_ENTRY_GAP_R * (trigger - stop)
        self.assertLessEqual(qty * entry, C.CAPITAL * C.MAX_POSITION_PCT)
        self.assertLessEqual(qty * (entry - stop + entry * C.COST_BPS / 1e4), C.CAPITAL * C.RISK_PCT)


class LearningTests(unittest.TestCase):
    def test_default_ranking_keeps_losing_setup_visible(self):
        closed = [setup(status="CLOSED", exit_date="2026-01-02", R=-1) for _ in range(40)]
        with patch("src.config.ADAPTIVE_WEIGHTS", False, create=True):
            stats, weights = learn.compute(closed)
        self.assertEqual(stats["TEST|LONG"]["n"], 40)
        self.assertEqual(weights["TEST|LONG"], 1.0)


class PipelineTests(unittest.TestCase):
    def test_partial_coverage_blocks_new_rankings(self):
        with patch.object(C, "MIN_SCAN_COVERAGE", 0.8), patch.object(signals, "scan") as scan:
            self.assertEqual(screen.rank({"X": {}}, {}, {}, {}, 2), ([], [], []))
            scan.assert_not_called()

    def test_rank_logs_selected_trade_outside_unweighted_cutoff(self):
        muted = [setup(symbol=f"M{i}", setup="MUTED", score=100 - i) for i in range(31)]
        selected = setup(symbol="SEL", setup="LIVE", score=1)
        with patch.object(signals, "scan", return_value=muted + [selected]):
            top, _, log = screen.rank({"X": {}}, {}, {}, {"MUTED|LONG": 0}, 1)
        self.assertEqual(top, [selected])
        self.assertEqual(len(log), 30)
        self.assertTrue(log[0]["alerted"])
        self.assertFalse(log[-1]["alerted"])

    def test_replay_cannot_fill_on_signal_bar_or_after_end_date(self):
        history = bars(*([(100, 112, 99, 101)] * 220))
        date = history.index[-2].date()
        with patch.object(screen, "rank", return_value=([], [], [setup()])):
            pending, _ = replay.replay({C.BENCH: history, "TEST.NS": history}, date, date, ["TEST.NS"])
            later, _ = replay.replay({C.BENCH: history, "TEST.NS": history},
                                     date, history.index[-1].date(), ["TEST.NS"])
        self.assertEqual(pending[0]["status"], "PENDING")
        self.assertEqual(later[0]["status"], "CLOSED")
        self.assertEqual(later[0]["entry_date"], str(history.index[-1].date()))

    def test_model_cannot_add_or_replace_setup_fields(self):
        payload = {"setups": [
            {"symbol": "OUTSIDE", "setup": "TEST", "verdict": "TRADE"},
            {"symbol": "TEST.NS", "setup": "TEST", "verdict": "WATCH",
             "confidence": "100%", "red_flags": [42, "Wide spread"], "trigger": 999},
            {"symbol": "TEST.NS", "setup": "TEST", "verdict": "TRADE"},
        ]}
        with patch.object(llm, "_call", return_value=payload):
            views = llm.analyse([setup()], {}, "")["setups"]
        self.assertEqual(len(views), 1)
        self.assertEqual(views[0]["verdict"], "WATCH")
        self.assertIsNone(views[0]["confidence"])
        self.assertEqual(views[0]["red_flags"], ["Wide spread"])
        self.assertNotIn("trigger", views[0])

    def test_dashboard_escapes_and_filters_setup_evidence(self):
        trade = setup(score=80, why={"event": "<test>"}, covered_symbols=29, universe_size=30)
        page = render([trade], {"status": ["PENDING"], "group": ["alerted"], "symbol": ["test"]})
        self.assertIn("1 of 1 records", page)
        self.assertIn("&lt;test&gt;", page)
        self.assertIn("29/30 symbols covered", page)
        self.assertNotIn("<test>", page)
        self.assertIn("No trades match", render([trade], {"group": ["shadow"]}))


if __name__ == "__main__":
    unittest.main()
