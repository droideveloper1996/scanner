"""Fifteen-minute NSE chart snapshots and rule-based candle reads."""

from collections import defaultdict, deque
from datetime import datetime, time, timedelta
from math import isfinite
from statistics import median
from threading import Lock
from time import monotonic
from zoneinfo import ZoneInfo

from . import data

IST = ZoneInfo("Asia/Kolkata")
INTERVAL = timedelta(minutes=15)
REGULAR_OPEN, REGULAR_CLOSE = time(9, 15), time(15, 30)
REFRESH_SECONDS = 30
CACHE = {}
LOCK = Lock()


def build_snapshot(history, now):
    now = now.astimezone(IST)
    history = history.reindex(columns=data.FIELDS).dropna().sort_index()
    history = history[~history.index.duplicated(keep="last")]
    volumes = defaultdict(lambda: deque(maxlen=10))
    bars = []
    for stamp, opening, high, low, close, volume in history.itertuples(name=None):
        stamp = stamp.tz_localize(IST) if stamp.tzinfo is None else stamp.tz_convert(IST)
        clock = stamp.time()
        if stamp > now or not REGULAR_OPEN <= clock < REGULAR_CLOSE or clock.minute % 15:
            continue
        o, h, l, c, v = map(float, (opening, high, low, close, volume))
        if not all(map(isfinite, (o, h, l, c, v))) or not (0 < l <= min(o, c) <= max(o, c) <= h and v >= 0):
            continue
        closed = stamp + INTERVAL <= now
        spread = h - l
        score = ((2 * (2 * c - h - l) + c - o) / (3 * spread)) if spread else 0
        pressure = "buy" if score >= 0.35 else "sell" if score <= -0.35 else "mixed"
        prior = volumes[clock]
        baseline = median(prior) if len(prior) >= 3 else 0
        rvol = v / baseline if closed and baseline else None
        bars.append(dict(time=stamp.isoformat(), open=o, high=h, low=l, close=c, volume=int(v),
                         closed=closed, pressure=pressure, score=round(score, 2),
                         rvol=rvol))
        if closed:
            prior.append(v)
    completed = [bar for bar in bars if bar["closed"]]
    latest = bars[-1] if bars else None
    latest_day = latest["time"][:10] if latest else None
    current_session = latest_day == now.date().isoformat()
    regular_hours = now.weekday() < 5 and REGULAR_OPEN <= now.time() < REGULAR_CLOSE
    lagging = bool(regular_hours and (not current_session
                   or now - datetime.fromisoformat(latest["time"]) >= 2 * INTERVAL))
    return dict(bars=bars[-75:], verdict=verdict(completed), current_session=current_session,
                regular_hours=regular_hours, lagging=lagging, fetched_at=now.isoformat())


def verdict(closed):
    if not closed:
        return dict(kind="wait", title="Waiting for a close", reason="A full candle is needed for the read.")
    bar = closed[-1]
    prev = closed[-2] if len(closed) > 1 else None
    consecutive = prev is not None and datetime.fromisoformat(bar["time"]) - datetime.fromisoformat(prev["time"]) == INTERVAL
    if bar["high"] == bar["low"]:
        read = dict(kind="wait", title="Flat candle · wait", time=bar["time"],
                    reason="The candle printed a single price. Volume alone gives no directional confirmation.")
        if consecutive and prev["high"] > prev["low"]:
            read.update(upper=prev["high"], lower=prev["low"])
            read["reason"] += " Levels use the previous candle’s range."
        return read
    kind = "wait"
    title = {"buy": "Buyers pressing · wait", "sell": "Sellers pressing · wait", "mixed": "Two-sided · wait"}[bar["pressure"]]
    if not consecutive:
        reason = "Waiting for two consecutive closes in the same session."
    elif bar["rvol"] is None:
        reason = "Too little same-time volume history to confirm participation."
    elif bar["rvol"] < 1.25:
        reason = f"{bar['rvol']:.2f}× same-time volume. Confirmation requires at least 1.25×."
    elif bar["pressure"] == "buy" and bar["close"] > prev["high"]:
        kind, title = "buy", "Buy-side follow-through"
        reason = f"Closed above the prior high on {bar['rvol']:.2f}× same-time volume."
    elif bar["pressure"] == "sell" and bar["close"] < prev["low"]:
        kind, title = "sell", "Sell-side follow-through"
        reason = f"Closed below the prior low on {bar['rvol']:.2f}× same-time volume."
    else:
        reason = "Volume picked up, but the close and range break did not confirm together."
    return dict(kind=kind, title=title, reason=reason, time=bar["time"], upper=bar["high"], lower=bar["low"])


def snapshot(symbol):
    import yfinance as yf

    with LOCK:
        cached = CACHE.get(symbol)
        if cached and monotonic() - cached[0] < REFRESH_SECONDS:
            return cached[1]
        history = yf.Ticker(symbol).history(period="1mo", interval="15m", auto_adjust=False,
                                          prepost=False, timeout=8, raise_errors=True)
        result = build_snapshot(history, datetime.now(IST))
        if not result["bars"]:
            raise ValueError("No intraday candles")
        result["symbol"] = symbol.removesuffix(".NS")
        CACHE[symbol] = (monotonic(), result)
        return result
