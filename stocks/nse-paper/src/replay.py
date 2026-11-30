"""Replay the daily NSE scanner across an explicit range of completed sessions."""

import argparse
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from . import config as C, data, journal, learn, screen, signals


def replay(history, start, end, universe):
    benchmark = history[C.BENCH].loc[:pd.Timestamp(end)]
    vix = history.get(C.VIX)
    stock_bars = {symbol: history[symbol].loc[:pd.Timestamp(end)]
                  for symbol in universe if symbol in history}
    features = {symbol: signals.feature_history(bars).iloc[C.MIN_STOCK_BARS - 1:]
                for symbol, bars in stock_bars.items() if len(bars) >= C.MIN_STOCK_BARS}
    sessions = benchmark.loc[pd.Timestamp(start):].index
    rows, active, coverage = [], [], []
    completed = []
    for day in sessions:
        prior_nifty = benchmark.loc[:day]
        if len(prior_nifty) < C.MIN_BENCH_BARS:
            continue
        active_symbols = {row["symbol"] for row in active}
        bars_to_date = {symbol: stock_bars[symbol].loc[:day] for symbol in active_symbols}
        journal.update(active, bars_to_date, prior_nifty.index)
        completed.extend(row for row in active if row["status"] == "CLOSED")
        active = [row for row in active if row["status"] in ("PENDING", "OPEN")]
        weights = learn.compute(completed)[1] if C.ADAPTIVE_WEIGHTS else {}
        vix_to_date = vix.loc[:day] if vix is not None else None
        regime = signals.regime(prior_nifty, vix_to_date if data.on_session(vix_to_date, day.date()) else None)
        today_features = {symbol: frame.loc[day].to_dict()
                          for symbol, frame in features.items() if day in frame.index}
        _, _, candidates = screen.rank(today_features, regime, {}, weights, len(universe))
        new = journal.add([], candidates, str(day.date()))
        rows.extend(new)
        active.extend(new)
        coverage.append(len(today_features))
    return rows, coverage


def report(rows, coverage, universe_size):
    average = sum(coverage) / len(coverage)
    withheld = sum(not screen.sufficient_coverage(count, universe_size) for count in coverage)
    yield (f"{len(coverage)} sessions · {average:.1f}/{universe_size} mean daily data coverage · "
           f"minimum {min(coverage)} · {withheld} scans withheld for coverage")
    yield (f"Costs {C.COST_BPS:g} bps per round trip · entry gap limit {C.MAX_ENTRY_GAP_R:g}R · "
           f"{'adaptive' if C.ADAPTIVE_WEIGHTS else 'fixed'} ranking")
    partitions = [("Selected", True), ("Shadow", False)]
    for label, selected in partitions:
        cohort = [row for row in rows if row["alerted"] is selected]
        outcomes = pd.Series([row["status"] for row in cohort]).value_counts()
        yield (f"{label} · {len(cohort)} signals · {outcomes.get('CLOSED', 0)} closed · "
               f"{outcomes.get('NOFILL', 0)} no fill · {outcomes.get('OPEN', 0)} open · "
               f"{outcomes.get('PENDING', 0)} pending")
        failures = pd.Series([row.get("exit_reason") for row in cohort if row["status"] == "NOFILL"]).value_counts()
        if len(failures):
            yield "  No-fill reasons · " + " · ".join(f"{label} {count}" for label, count in failures.items())
        stats, _ = learn.compute(cohort, limit=None)
        for setup, item in stats.items():
            yield (f"  {setup} · {item['n']} closed · "
                   f"{item['win']:.0%} wins · mean {item['exp_R']:+.2f}R · SD {item['sd_R']:.2f}R")
    yield "Open and pending outcomes are censored at the end date. Individual paper trades can overlap."
    yield "Historical replay uses today's symbol list and Yahoo-adjusted data, so it is subject to survivorship and revision bias."


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True, type=date.fromisoformat)
    parser.add_argument("--end", required=True, type=date.fromisoformat,
                        help="Inclusive end date before today (IST)")
    args = parser.parse_args()
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    if not args.start <= args.end < today:
        parser.error("expected start <= end < today in IST")
    universe = data.load_universe()
    history = data.fetch(universe + [C.BENCH, C.VIX],
                         start=(args.start - timedelta(days=400)).isoformat(),
                         end=(args.end + timedelta(days=1)).isoformat())
    if C.BENCH not in history:
        parser.exit(1, "Yahoo returned no Nifty history for the requested range.\n")
    rows, coverage = replay(history, args.start, args.end, universe)
    if not coverage:
        parser.exit(1, "No complete benchmark sessions with enough warm-up history.\n")
    print(f"NSE paper replay · {args.start} to {args.end}")
    print("\n".join(report(rows, coverage, len(universe))))


if __name__ == "__main__":
    main()
