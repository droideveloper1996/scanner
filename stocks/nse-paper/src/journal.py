import fcntl
import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

import pandas as pd
from . import config as C
PATH = "data/signals.json"

def load():
    try:
        with Path(PATH).open(encoding="utf-8") as stream:
            return json.load(stream)
    except FileNotFoundError:
        return []

def save(rows):
    write_json(PATH, rows)


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as pending:
        temporary = Path(pending.name)
        try:
            json.dump(value, pending, indent=1, allow_nan=False)
            pending.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

@contextmanager
def writer_lock():
    lock = Path(PATH).with_suffix(".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def add(rows, new, date):
    seen = {(r["date"], r["symbol"], r["setup"]) for r in rows}
    for n in new:
        if n["side"] == "WATCH" or (date, n["symbol"], n["setup"]) in seen:
            continue
        rows.append(dict(n, date=date, status="PENDING", execution_version=2,
                         cost_bps=C.COST_BPS, max_entry_gap_r=C.MAX_ENTRY_GAP_R,
                         fill_window=C.FILL_WINDOW, hold_bars=C.HOLD_BARS))
        seen.add((date, n["symbol"], n["setup"]))
    return rows

def resolve(s, d):
    """Evaluate only bars after the signal and prefer the stop on ambiguous bars."""
    side = 1 if s["side"] == "LONG" else -1
    trig, stop, tgt = side * s["trigger"], side * s["stop"], side * s["target"]
    fill_window = s.get("fill_window", C.FILL_WINDOW)
    hold_bars = s.get("hold_bars", C.HOLD_BARS)
    bars = d.loc[d.index > pd.Timestamp(s["date"])]
    entry = None
    entered_on = s.get("entry_date") if s["status"] == "OPEN" else None
    if entered_on:
        entry_date = pd.Timestamp(entered_on)
        bars = bars.loc[bars.index >= entry_date]
        if bars.empty or bars.index[0] != entry_date:
            return {}
        entry = side * s["entry"]
        ei, edate = 0, entry_date
    for i, (dt, opening, high, low, close, _) in enumerate(bars.itertuples(name=None)):
        o, h, l, c = (opening, high, low, close) if side == 1 else (-opening, -low, -high, -close)
        if entry is None:
            if i >= fill_window:
                return dict(status="NOFILL", exit_reason="EXPIRED")
            if h < trig:
                continue
            entry = max(o, trig)
            if s.get("execution_version", 1) >= 2:
                allowed_gap = s["max_entry_gap_r"] * (trig - stop)
                if entry >= tgt or entry - trig > allowed_gap + 1e-8:
                    return dict(status="NOFILL", exit_reason="ENTRY_GAP", exit_date=str(dt.date()))
            ei, edate = i, dt
        elif entered_on and i == 0:
            continue
        if i > ei and o <= stop:
            ex, why = o, "STOP_GAP"
        elif i > ei and o >= tgt:
            ex, why = o, "TARGET_GAP"
        elif l <= stop:
            ex, why = stop, "STOP"
        elif h >= tgt:
            ex, why = tgt, "TARGET"
        elif i - ei >= hold_bars:
            ex, why = c, "TIME"
        else:
            continue
        return _close(s, side, entry, ex, why, edate, dt)
    if entry is not None:
        raw_entry = round(float(side * entry), 8)
        return dict(status="OPEN", entry=raw_entry, entry_date=str(edate.date()))
    if len(bars) >= fill_window:
        return dict(status="NOFILL", exit_reason="EXPIRED", exit_date=str(bars.index[-1].date()))
    return dict(status="PENDING")


def _close(s, side, entry, ex, why, edate, xdate):
    cost = s.get("cost_bps", C.COST_BPS) / 1e4 * abs(entry) * s["qty"]
    pnl = (ex - entry) * s["qty"] - cost
    risk = s["qty"] * abs(s["trigger"] - s["stop"])
    return dict(status="CLOSED", entry=round(float(side * entry), 2),
                exit=round(float(side * ex), 2), exit_reason=why,
                entry_date=str(edate.date()), exit_date=str(xdate.date()),
                pnl_rs=round(float(pnl), 2), R=round(float(pnl / risk), 4) if risk else 0.0)


def update(rows, history, sessions=None):
    for row in rows:
        if row["status"] not in ("PENDING", "OPEN") or row["symbol"] not in history:
            continue
        bars = history[row["symbol"]]
        if sessions is not None:
            anchor = pd.Timestamp(row.get("entry_date") or row["date"])
            if sessions.empty or anchor < sessions[0]:
                continue
            bars = bars.loc[bars.index.isin(sessions)]
            required = sessions[sessions > anchor]
            missing = required[~required.isin(bars.index)]
            first_missing = missing[0] if len(missing) else None
            if first_missing is not None:
                bars = bars.loc[bars.index < first_missing]
        row.update(resolve(row, bars))
    return rows
