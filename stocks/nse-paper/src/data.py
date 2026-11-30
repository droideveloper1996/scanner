from pathlib import Path

import numpy as np

FIELDS = ["Open", "High", "Low", "Close", "Volume"]


def load_universe(path="universe.txt"):
    lines = Path(path).read_text().splitlines()
    return list(dict.fromkeys(line.strip() for line in lines
                              if line.strip() and not line.lstrip().startswith("#")))


def fetch(tickers, period="15mo", *, start=None, end=None):
    import yfinance as yf

    tickers = list(dict.fromkeys(tickers))
    if not tickers:
        return {}
    dates = {"start": start, "end": end} if start is not None else {"period": period}
    # Yahoo's shared SQLite cache can lock during threaded downloads.
    raw = yf.download(tickers, interval="1d", group_by="ticker", auto_adjust=True,
                      threads=False, progress=False, timeout=12, **dates)
    out = {}
    for ticker in tickers:
        if raw.columns.nlevels > 1:
            if ticker not in raw.columns.get_level_values(0):
                continue
            raw_bars = raw[ticker]
        elif len(tickers) == 1:
            raw_bars = raw
        else:
            continue
        bars = raw_bars.reindex(columns=FIELDS).dropna().sort_index()
        bars = bars[~bars.index.duplicated(keep="last")]
        if bars.empty:
            continue
        if bars.index.tz is not None:
            bars.index = bars.index.tz_convert("Asia/Kolkata").tz_localize(None)
        bars.index = bars.index.normalize()
        bars = bars[~bars.index.duplicated(keep="last")]
        valid = (np.isfinite(bars).all(axis=1)
                 & (bars.Low > 0) & (bars.Volume >= 0)
                 & (bars.Low <= bars[["Open", "Close"]].min(axis=1))
                 & (bars.High >= bars[["Open", "Close"]].max(axis=1)))
        bars = bars.loc[valid]
        if not bars.empty:
            out[ticker] = bars
    return out


def on_session(bars, session):
    return bars is not None and not bars.empty and bars.index[-1].date() == session
