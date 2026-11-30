import argparse
import html
import json
import time
import traceback
from pathlib import Path

import pandas as pd
import yaml
from datetime import datetime, time as wall_time
from zoneinfo import ZoneInfo
from . import config as C, data, signals, journal, learn, llm, screen
from .telegram import send, esc

IST = ZoneInfo("Asia/Kolkata")
today = lambda: datetime.now(IST).date()
sym = lambda s: s.replace(".NS", "")
ICON = {"RALLY_BREAKOUT": "🚀", "MOMENTUM": "📈", "BREAKDOWN": "🔻", "PRE_EVENT": "⏳"}

def load_events(t):
    try:
        ev = (yaml.safe_load(Path("events.yaml").read_text()) or {}).get("events") or []
    except FileNotFoundError:
        ev = []
    calendar = Path(__file__).resolve().parents[2] / "events.json"
    if calendar.is_file():
        shared = json.loads(calendar.read_text(encoding="utf-8"))
        ev = [*ev, *(event | {"symbol": event["symbol"] + ".NS"} if event["symbol"] != "*"
                     else event for event in shared)]
    out = {}
    for e in ev:
        d = (pd.Timestamp(e["date"]).date() - t).days
        if 0 <= d <= 7 and (e["symbol"] not in out or d < out[e["symbol"]][0]):
            out[e["symbol"]] = (d, e["name"])
    return out

def lessons_text():
    try:
        return Path("lessons.md").read_text()[-3000:]
    except FileNotFoundError:
        return ""

def fetch_fresh(session_date, universe):
    tickers = universe + [C.BENCH, C.VIX]
    history = data.fetch(tickers)
    for attempt in range(4):
        benchmark = history.get(C.BENCH)
        if data.on_session(benchmark, session_date) and len(benchmark) >= C.MIN_BENCH_BARS:
            missing = [ticker for ticker in tickers if not data.on_session(history.get(ticker), session_date)]
            if missing:
                history.update(data.fetch(missing))
            return history, True
        if attempt < 3:
            time.sleep(300)
            retry = [ticker for ticker in tickers
                     if ticker == C.BENCH or not data.on_session(history.get(ticker), session_date)]
            history.update(data.fetch(retry))
    return history, False


def line(c, v):
    k = f"{c['setup']}"
    head = f"{ICON.get(k, '•')} <b>{esc(sym(c['symbol']))}</b> {k} {c['side']} · score {c['score']}"
    if c["side"] == "WATCH":
        body = f"  range {c['stop']}–{c['trigger']} · event: {esc(c['why']['event'])} in {c['why']['days']}d"
    else:
        lead = "Long trigger" if c["side"] == "LONG" else "Short paper trigger"
        risk = abs(c["trigger"] - c["stop"]) * c["qty"]
        body = (f"  {lead} ₹{c['trigger']} · stop ₹{c['stop']} · target ₹{c['target']}"
                f" · {c['qty']} shares · planned stop risk ₹{risk:,.0f}")
    evidence = c.get("why", {})
    extra = ""
    if c["side"] != "WATCH" and "vol_x" in evidence:
        extra = (f"\n  Evidence: {evidence['vol_x']}× avg volume · "
                 f"63-session relative-strength percentile {evidence['rs_pct']} · "
                 f"{evidence['off_52wh_pct']}% from {evidence.get('high_lookback', 'up to 252')}-session high")
        if "turnover_cr" in evidence:
            extra += f" · median turnover ₹{evidence['turnover_cr']}cr"
        if evidence.get("event"):
            extra += f"\n  Calendar: {esc(evidence['event'])} in {evidence['days']} calendar days"
    if v:
        confidence = v.get("confidence")
        opinion = f" · model confidence {confidence:.0%}" if confidence is not None else ""
        extra += f"\n  Model opinion: {esc(v['verdict'])}{opinion} · {esc(v['thesis'])}"
        if v.get("invalidation"):
            extra += f"\n  ✖ {esc(v['invalidation'])}"
        if v.get("red_flags"):
            extra += f"\n  ⚠ {esc('; '.join(v['red_flags']))}"
    return head + "\n" + body + extra

def regime_line(r):
    volatility = f"{r['vix']}" if r["vix"] is not None else "unavailable"
    if r["vix_5d_chg_pct"] is not None:
        volatility += f" ({r['vix_5d_chg_pct']:+}% over 5 sessions)"
    return (f"<b>Regime</b> {r['trend']} · Nifty {r['nifty']} "
            f"({r['vs_200dma_pct']:+}% vs 200DMA) · VIX {volatility}")

def pre():
    t = today()
    d = data.fetch([C.BENCH, C.VIX])
    benchmark = d.get(C.BENCH)
    prior = benchmark[benchmark.index < pd.Timestamp(t)] if benchmark is not None else None
    if prior is None or len(prior) < C.MIN_BENCH_BARS:
        send(f"ℹ️ {t}: pre-market plan unavailable without sufficient prior Nifty history.")
        return
    latest = prior.index[-1]
    vix = d.get(C.VIX)
    if vix is not None:
        vix = vix.loc[:latest]
    reg = signals.regime(prior, vix if data.on_session(vix, latest.date()) else None)
    rows = journal.load()
    plan = [row for row in rows if row["status"] == "PENDING" and row.get("alerted") is True
            and prior.index[0] <= pd.Timestamp(row["date"]) <= latest
            and (prior.index > pd.Timestamp(row["date"])).sum() < row.get("fill_window", C.FILL_WINDOW)]
    held = [row for row in rows if row["status"] == "OPEN" and row.get("alerted") is True]
    ev = load_events(t)
    msg = [f"🌅 <b>Pre-market {t}</b>", regime_line(reg), f"Data through {latest.date()}", ""]
    todays = [f"{k}: {n}" for k, (dd, n) in ev.items() if dd == 0]
    if todays:
        msg.append("📅 Today: " + esc("; ".join(todays)))
    msg.append(f"<b>Plan ({len(plan)})</b> · conditional paper setups")
    msg += [line(r, None) for r in plan] or ["none"]
    if held:
        msg += ["", f"<b>Open paper positions ({len(held)})</b>"] + [
            f"• {esc(sym(r['symbol']))} {r['side']} entry {r.get('entry')} SL {r['stop']} T {r['target']}" for r in held]
    send("\n".join(msg))

def scorecard_lines(rows, session_date):
    closed = [row for row in rows if row["status"] == "CLOSED"]
    groups = {
        "Alerted setups": [],
        "Shadow setups": [],
        "Unknown alert status": [],
    }
    for row in closed:
        alerted = row.get("alerted")
        label = {True: "Alerted setups", False: "Shadow setups"}.get(
            alerted, "Unknown alert status"
        )
        groups[label].append(row)

    lines = [f"📊 <b>Scorecard {session_date}</b>"]
    for label, trades in groups.items():
        if label == "Unknown alert status" and not trades:
            continue
        today_trades = [row for row in trades if row.get("exit_date") == str(session_date)]
        daily_pnl = sum(row["pnl_rs"] for row in today_trades)
        daily_r = sum(row["R"] for row in today_trades)
        cumulative_pnl = sum(row["pnl_rs"] for row in trades)
        lines.append(
            f"<b>{label}</b> · Closed on date: {len(today_trades)} · "
            f"P&L ₹{daily_pnl:,.0f} · {daily_r:+.2f}R · "
            f"cumulative paper P&L ₹{cumulative_pnl:,.0f}"
        )
        lines.extend(
            f"  {esc(sym(row['symbol']))} {esc(row['setup'])} "
            f"{esc(row['exit_reason'])} {row['R']:+}R"
            for row in today_trades
        )
    return lines


def post():
    now = datetime.now(IST)
    t = now.date()
    if t.weekday() >= 5 or now.time() < wall_time(15, 30):
        send(f"ℹ️ {t}: run the daily scan after the NSE regular session closes.")
        return
    with journal.writer_lock() as acquired:
        if not acquired:
            print("A post-market scan is already running for this journal.")
            return
        run_daily_session(t)


def run_daily_session(t):
    universe = data.load_universe()
    d, fresh = fetch_fresh(t, universe)
    if not fresh:
        send(f"ℹ️ {t}: no fresh NSE bar (holiday or data lag). Skipped.")
        return
    nifty, vix = d.pop(C.BENCH), d.pop(C.VIX, None)
    d = {symbol: bars for symbol, bars in d.items() if bars.index[-1].date() == t}
    if vix is not None and vix.index[-1].date() != t:
        vix = None
    rows = journal.update(journal.load(), d, nifty.index)
    stats, weights = learn.compute(rows)
    reg = signals.regime(nifty, vix)
    feats = {s: signals.features(x) for s, x in d.items() if len(x) >= C.MIN_STOCK_BARS}
    unavailable = [sym(s) for s in universe if s not in feats]
    coverage = f"Yahoo daily bars {t} · {len(feats)}/{len(universe)} symbols passed date and history checks"
    if unavailable:
        coverage += " · excluded: " + ", ".join(unavailable)
    if vix is None:
        coverage += " · VIX unavailable"
    if not screen.sufficient_coverage(len(feats), len(universe)):
        coverage += f" · new signals withheld below {C.MIN_SCAN_COVERAGE:.0%} coverage"
    top, watch, log = screen.rank(feats, reg, load_events(t), weights, len(universe))
    existing = [row for row in rows if row["date"] == str(t)]
    out = {}
    vmap = {}
    if existing:
        top = [row for row in existing if row.get("alerted") is True]
    else:
        out = llm.analyse(top + watch, reg, lessons_text()) or {}
        vmap = {(view["symbol"], view["setup"]): view for view in out.get("setups", [])}
        for candidate in log:
            view = vmap.get((candidate["symbol"], candidate["setup"]), {})
            candidate.update(source="Yahoo Finance", benchmark_regime=reg["trend"],
                             covered_symbols=len(feats), universe_size=len(universe),
                             llm_verdict=view.get("verdict"), llm_conf=view.get("confidence"))
        journal.add(rows, log, str(t))
    journal.save(rows)

    msg = scorecard_lines(rows, t)
    msg[1:1] = [regime_line(reg), esc(coverage)]
    ranking = "adaptive" if C.ADAPTIVE_WEIGHTS else "fixed"
    msg += ["", f"<b>Rolling setup stats · alerted and shadow pooled · {ranking} ranking</b>"]
    msg += [f"  {k}: n={s['n']} win {s['win']:.0%} expR {s['exp_R']} ± {s['sd_R']} SD (shrunk {s['exp_R_shrunk']}) w={weights[k]}"
            for k, s in stats.items()] or ["  no closed trades yet"]
    lv = learn.llm_value(rows)
    if lv:
        msg.append("  LLM verdict avg R: " + esc(str(lv)))
    send("\n".join(msg))

    sig = [f"🔎 <b>Setups for next session</b> (market view: {esc(out.get('market_view') or 'No model view')})"]
    if existing:
        sig.append("Trade setups are from this session’s saved journal.")
    sig += [line(c, vmap.get((c["symbol"], c["setup"]))) for c in top + watch] or ["none passed filters"]
    send("\n".join(sig))

    draft = Path("data") / f"review-{t}.json"
    if t.weekday() == 4 and not draft.exists():
        keys = ("symbol", "setup", "side", "status", "exit_reason", "R",
                "llm_verdict", "benchmark_regime", "date", "exit_date", "alerted")
        recent = sorted((row for row in rows if row["status"] in ("CLOSED", "NOFILL")),
                        key=lambda row: row.get("exit_date") or row["date"])[-60:]
        review = llm.review(stats, [{key: row.get(key) for key in keys} for row in recent],
                            lv, lessons_text()) if recent else None
        if review and any(review.values()):
            journal.write_json(draft, review)
            send(f"🧪 Weekly review draft saved locally for {t}. Review it before updating lessons.md.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="NSE paper-trading setup bot")
    parser.add_argument("mode", nargs="?", default="postmarket",
                        choices=("premarket", "postmarket", "scorecard"))
    mode = parser.parse_args().mode
    if mode == "scorecard":
        report = "\n".join(scorecard_lines(journal.load(), today()))
        print(html.unescape(report.replace("<b>", "").replace("</b>", "")))
        raise SystemExit(0)
    try:
        {"premarket": pre, "postmarket": post}[mode]()
    except Exception:
        try:
            send(f"❌ <b>{mode} failed</b>\n<pre>{esc(traceback.format_exc()[-1500:])}</pre>")
        except RuntimeError:
            pass
        raise
