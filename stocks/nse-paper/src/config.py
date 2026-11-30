import math
import os
def _f(key, default):
    value = float(os.getenv(key) or default)
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{key} must be finite and nonnegative")
    return value


CAPITAL = _f("CAPITAL", 1_000_000)        # paper capital, INR
RISK_PCT = _f("RISK_PCT", 0.5) / 100      # risk per trade as % of capital
COST_BPS = _f("COST_BPS", 25)             # round-trip costs+slippage in bps (VERIFY for your broker/segment)
MIN_TURNOVER = _f("MIN_TURNOVER", 5e7)    # median 20d traded value, INR (5 cr)
MIN_STOCK_BARS = 210
MIN_BENCH_BARS = 200
ATR_STOP = 1.5
TARGET_R = 2.0
FILL_WINDOW = 2      # bars after signal in which trigger must be hit
HOLD_BARS = 10       # time stop after fill
MAX_ALERTS = 8
MIN_N_GATE = 30      # trades before a setup can be demoted/muted
ROLLING_N = 90       # trades per setup used for stats
BENCH, VIX = "^NSEI", "^INDIAVIX"

MAX_POSITION_PCT = _f("MAX_POSITION_PCT", 10) / 100
MAX_ENTRY_GAP_R = _f("MAX_ENTRY_GAP_R", 0.5)
ADAPTIVE_WEIGHTS = os.getenv("ADAPTIVE_WEIGHTS") == "1"
MIN_SCAN_COVERAGE = _f("MIN_SCAN_COVERAGE_PCT", 80) / 100

if not 0 < MIN_SCAN_COVERAGE <= 1 or MAX_POSITION_PCT > 1 or RISK_PCT > 1:
    raise ValueError("Coverage and position/risk limits are percentages between 0 and 100, with positive coverage")
