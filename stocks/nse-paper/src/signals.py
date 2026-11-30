import numpy as np, pandas as pd
from . import config as C

def _atr(d, n=14):
    pc = d.Close.shift()
    tr = pd.concat([d.High - d.Low, (d.High - pc).abs(), (d.Low - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n).mean()

def feature_history(d):
    c, h, l, v = d.Close, d.High, d.Low, d.Volume
    sma20, sma50, sma200 = (c.rolling(n).mean() for n in (20, 50, 200))
    bbw = 4 * c.rolling(20).std() / sma20
    # The minimum rank counts only observations strictly below the current value.
    rank = (bbw.rolling(120).rank(method="min") - 1) / 119
    bar_range = h - l
    return pd.DataFrame(dict(
        date=d.index.strftime("%Y-%m-%d"), close=c, high=h, low=l,
        atr=_atr(d), sma50=sma50, sma200=sma200,
        sma50_up=sma50 > sma50.shift(9),
        hi20=h.shift().rolling(20).max(), lo20=l.shift().rolling(20).min(),
        hi252=h.rolling(252, min_periods=200).max(),
        high_lookback=np.minimum(np.arange(1, len(d) + 1), 252),
        vol_ratio=v / v.shift().rolling(20).mean().clip(lower=1),
        close_loc=((c - l) / bar_range).where(bar_range > 0, 0.5),
        ret63=c / c.shift(63) - 1, sq_now=rank,
        sq_recent=rank.rolling(10, min_periods=1).min(), turnover=(c * v).rolling(20).median(),
    ), index=d.index)


def features(d):
    return feature_history(d).iloc[-1].to_dict()


def regime(nifty, vix):
    c = nifty.Close
    s50, s200, last = c.rolling(50).mean().iloc[-1], c.rolling(200).mean().iloc[-1], c.iloc[-1]
    trend = "UP" if last > s50 > s200 else "DOWN" if last < s50 < s200 else "MIXED"
    v = float(vix.Close.iloc[-1]) if vix is not None and len(vix) else None
    v5 = float(vix.Close.iloc[-1] / vix.Close.iloc[-6] - 1) * 100 if v and len(vix) >= 6 else None
    return dict(trend=trend, nifty=round(float(last), 1), vs_200dma_pct=round(float(last / s200 - 1) * 100, 2),
                ret63=float(last / c.iloc[-64] - 1), vix=v and round(v, 2), vix_5d_chg_pct=v5 and round(v5, 1))

def _tick(x):
    return round(round(x / 0.05) * 0.05, 2)

def _levels(f, side):
    direction = 1 if side == "LONG" else -1
    boundary = f["high"] if direction == 1 else f["low"]
    trig = _tick(boundary * (1 + direction * 0.001))
    stop = _tick(trig - direction * C.ATR_STOP * f["atr"])
    risk = round(direction * (trig - stop), 2)
    tgt = _tick(trig + direction * C.TARGET_R * risk)
    if risk <= 0 or min(trig, stop, tgt) <= 0:
        return trig, stop, tgt, 0
    stressed_price = trig + C.MAX_ENTRY_GAP_R * risk if direction == 1 else trig
    stressed_loss = risk * (1 + C.MAX_ENTRY_GAP_R) + stressed_price * C.COST_BPS / 1e4
    qty = int(min(C.CAPITAL * C.RISK_PCT / stressed_loss,
                  C.CAPITAL * C.MAX_POSITION_PCT / stressed_price))
    return trig, stop, tgt, qty


def _rfactor(reg, side):
    b = {("UP", "LONG"): 1, ("MIXED", "LONG"): .8, ("DOWN", "LONG"): .5,
         ("DOWN", "SHORT"): 1, ("MIXED", "SHORT"): .8, ("UP", "SHORT"): .5}[(reg["trend"], side)]
    if side == "LONG" and reg.get("vix") and reg["vix"] > 22:
        b *= .8
    return b

def scan(feats, reg, events):
    """events: {symbol or '*': (days_to_event, name)}"""
    ok = {s: f for s, f in feats.items()
          if f["turnover"] >= C.MIN_TURNOVER
          and not any(not np.isfinite(v) for v in f.values() if isinstance(v, (float, np.floating)))}
    if not ok:
        return []
    rs = pd.Series({s: f["ret63"] for s, f in ok.items()}).rank(pct=True)
    out = []
    for s, f in ok.items():
        r, vr = float(rs[s]), min(f["vol_ratio"] / 3, 1)
        why = dict(vol_x=round(f["vol_ratio"], 2), rs_pct=round(r * 100), close_loc=round(f["close_loc"], 2),
                   squeeze_pct=round(f["sq_recent"] * 100), high_lookback=f.get("high_lookback", 252),
                   turnover_cr=round(f["turnover"] / 1e7, 1), off_52wh_pct=round((f["close"] / f["hi252"] - 1) * 100, 1))

        relevant_events = [event for event in (events.get(s), events.get("*")) if event]
        if relevant_events:
            days, name = min(relevant_events)
            why.update(event=name, days=days)

        def add(setup, side, strength):
            trig, stop, tgt, qty = _levels(f, side)
            if qty <= 0:
                return
            out.append(dict(symbol=s, setup=setup, side=side, trigger=trig, stop=stop, target=tgt, qty=qty,
                            score=round(100 * strength * _rfactor(reg, side), 1), why=why, close=round(f["close"], 2)))

        up = f["close"] > f["sma50"] > f["sma200"]
        breakout = f["close"] > f["hi20"] and f["vol_ratio"] >= 1.5 and f["close"] > f["sma50"] and f["close_loc"] >= .7
        if breakout and f["sq_recent"] <= .25:
            add("RALLY_BREAKOUT", "LONG", .4 * vr + .3 * r + .3 * (1 - f["sq_recent"]))
        elif up and f["sma50_up"] and f["close"] >= .95 * f["hi252"] and r >= .8 and f["vol_ratio"] >= .8:
            add("MOMENTUM", "LONG", .5 * r + .3 * vr + .2 * f["close_loc"])
        if f["close"] < f["lo20"] and f["vol_ratio"] >= 1.5 and f["close"] < f["sma50"] and f["close_loc"] <= .3:
            add("BREAKDOWN", "SHORT", .4 * vr + .3 * (1 - r) + .3 * (1 - f["close_loc"]))
        if relevant_events and f["sq_now"] <= .30:
            out.append(dict(symbol=s, setup="PRE_EVENT", side="WATCH", trigger=round(f["hi20"], 2), stop=round(f["lo20"], 2),
                            target=None, qty=0, score=round(100 * (1 - f["sq_now"]) * (1 - days / 10), 1),
                            why=why, close=round(f["close"], 2)))
    return sorted(out, key=lambda x: -x["score"])
