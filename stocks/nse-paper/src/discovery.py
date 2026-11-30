"""Scan NSE main-board and SME equity from the exchange's daily bulk files."""

import argparse
import csv
import io
from math import ceil, floor
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import isfinite
from pathlib import Path
from statistics import median
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo

import requests

from . import journal, telegram
from .discovery_image import write_image

ARCHIVE = "https://archives.nseindia.com"
MASTERS = {
    "Main board": "content/equities/EQUITY_L.csv",
    "SME": "emerge/corporates/content/SME_EQUITY_L.csv",
}
SERIES = {"EQ", "BE", "BZ", "SM", "ST", "SZ"}
RESTRICTED = {"BE", "BZ", "ST", "SZ"}
HISTORY = 20
OUTPUT = Path("data/discovery")
CACHE = Path("data/nse-archive")
CSV_FIELDS = ("symbol", "name", "isin", "board", "series", "close", "day_pct", "five_pct",
              "volume", "rvol", "turnover_lakh", "median_turnover_lakh", "trades", "history",
              "status", "prior_high", "flags")


@dataclass(frozen=True)
class Security:
    symbol: str
    name: str
    isin: str
    board: str
    series: str


@dataclass(frozen=True)
class Bar:
    symbol: str
    series: str
    opening: float
    high: float
    low: float
    close: float
    reference: float
    volume: int
    value: float
    trades: int


class MissingReport(Exception):
    pass


def csv_rows(content):
    rows = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
    return [{key.strip().replace(" ", "_"): value.strip()
             for key, value in row.items() if key and value is not None} for row in rows]


def parse_master(content, board):
    result = []
    for row in csv_rows(content):
        if {"SYMBOL", "NAME_OF_COMPANY", "ISIN_NUMBER", "SERIES"} - row.keys():
            raise ValueError(f"Unexpected {board} security register format")
        if (row["SERIES"] in SERIES and row["SYMBOL"] and row["ISIN_NUMBER"].startswith("INE")
                and not re.search(r"-RE[0-9]*$", row["SYMBOL"])):
            result.append(Security(row["SYMBOL"], row["NAME_OF_COMPANY"], row["ISIN_NUMBER"], board, row["SERIES"]))
    if not result:
        raise ValueError(f"Empty {board} equity register")
    return result


def parse_bhavcopy(content, session):
    with ZipFile(io.BytesIO(content)) as archive:
        files = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if len(files) != 1:
            raise ValueError("Expected one CSV in the NSE report")
        rows = csv_rows(archive.read(files[0]))
    if not rows or any(row.get("TradDt") != session.isoformat() for row in rows):
        raise ValueError(f"Bhavcopy date does not match {session}")
    by_isin = {}
    for row in rows:
        if row["SctySrs"] not in SERIES or not row["ISIN"]:
            continue
        try:
            bar = Bar(row["TckrSymb"], row["SctySrs"],
                      *(float(row[key]) for key in ("OpnPric", "HghPric", "LwPric", "ClsPric", "PrvsClsgPric")),
                      int(row["TtlTradgVol"]), float(row["TtlTrfVal"]), int(row["TtlNbOfTxsExctd"]))
        except ValueError:
            continue
        values = (bar.opening, bar.high, bar.low, bar.close, bar.reference, bar.value)
        if not all(map(isfinite, values)) or not (0 < bar.low <= min(bar.opening, bar.close)
                <= max(bar.opening, bar.close) <= bar.high and bar.reference > 0 and bar.volume > 0
                and bar.value > 0 and bar.trades > 0):
            continue
        previous = by_isin.get(row["ISIN"])
        if previous is None or bar.value > previous.value:
            by_isin[row["ISIN"]] = bar
    if not by_isin:
        raise ValueError(f"No traded equity rows in the {session} report")
    return by_isin


def download(relative):
    response = requests.get(f"{ARCHIVE}/{relative}", timeout=(5, 12),
                            headers={"User-Agent": "scanner-nse-discovery/1.0"})
    if response.status_code == 404:
        raise MissingReport(relative)
    response.raise_for_status()
    return response.content


def bhavcopy(session, cache):
    filename = f"BhavCopy_NSE_CM_0_0_0_{session:%Y%m%d}_F_0000.csv.zip"
    cached = cache / filename
    if cached.is_file():
        return parse_bhavcopy(cached.read_bytes(), session)
    content = download("content/cm/" + filename)
    parsed = parse_bhavcopy(content, session)
    cache.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=cache, delete=False) as pending:
        temporary = Path(pending.name)
        try:
            pending.write(content)
            pending.close()
            temporary.replace(cached)
        finally:
            temporary.unlink(missing_ok=True)
    return parsed


def percent(value, reference):
    return (value / reference - 1) * 100


def evaluate(security, current, previous, penny_max, min_turnover):
    row = dict(symbol=security.symbol, name=security.name, isin=security.isin,
               board=security.board, series=security.series, status="no trades", flags=[])
    if current is None:
        return row
    history = [bar for bar in previous if bar is not None]
    rvol = current.volume / median(bar.volume for bar in history) if history else None
    turnover = median(bar.value for bar in history) if history else None
    gain = percent(current.close, current.reference)
    recent = previous[-5:]
    five = percent(current.close, recent[0].close) if len(recent) == 5 and all(recent) else None
    high = max((bar.high for bar in history), default=None)
    spread = current.high - current.low
    location = (current.close - current.low) / spread if spread else None
    adjacent = [*previous, current]
    discontinuity = any(left and right and abs(percent(right.reference, left.close)) >= 3
                        for left, right in zip(adjacent, adjacent[1:]))
    flags = []
    if security.board == "SME":
        flags.append("SME board")
    if current.series in RESTRICTED:
        flags.append("Trade-to-trade series")
    if spread == 0:
        flags.append("One-price session")
    if current.value < min_turnover or current.trades < 100:
        flags.append("Thin session liquidity")
    if len(history) < 15:
        flags.append("Fewer than 15 traded sessions in baseline")
    if turnover is not None and turnover < min_turnover:
        flags.append("Thin median turnover")
    if discontinuity:
        flags.append("Price-reference discontinuity")
    if rvol is not None and rvol >= 2 and location is not None and location < .35:
        flags.append("Volume spike with weak close")
    if five is not None and five >= 30 and not discontinuity:
        flags.append("Extended five-session move")

    status = "covered"
    if flags and (gain >= 5 or (rvol is not None and rvol >= 2)):
        status = "risk review"
    elif not flags and five is not None and five > 0 and high and rvol is not None:
        if current.close > high and rvol >= 1.5 and location is not None and location >= .7:
            status = "breakout watch"
        elif .97 * high <= current.close <= high and rvol >= 1.25 and location is not None and location >= .55:
            status = "pre-momentum watch"
    return row | dict(series=current.series, close=current.close, day_pct=round(gain, 2),
                      five_pct=round(five, 2) if five is not None and not discontinuity else None,
                      high=current.high, low=current.low, volume=current.volume, rvol=round(rvol, 2) if rvol is not None else None,
                      turnover_lakh=round(current.value / 1e5, 2),
                      median_turnover_lakh=round(turnover / 1e5, 2) if turnover is not None else None,
                      trades=current.trades, history=len(history), status=status, prior_high=high,
                      flags=flags, low_price=current.close <= penny_max)


def scan(securities, current, history, penny_max, min_turnover):
    rows = [evaluate(stock, current.get(stock.isin), [session.get(stock.isin) for session in history],
                     penny_max, min_turnover) for stock in securities]
    watches = [row for row in rows if row["status"] in ("pre-momentum watch", "breakout watch")]
    risks = [row for row in rows if row["status"] == "risk review"]
    for group in (watches, risks):
        group.sort(key=lambda row: (not row["low_price"], -row["day_pct"], row["symbol"]))
    return rows, watches, risks


def next_session_plans(watches):
    bands = ((0, 150, 2), (150, 300, 1), (300, 600, 1),
             (600, 1200, 1), (1200, 2500, 1), (2500, 5000, 1))
    candidates = sorted(watches, key=lambda row: (-row["median_turnover_lakh"], row["symbol"]))
    plans = []
    for low, high, limit in bands:
        selected = 0
        for row in candidates:
            if not low <= row["close"] < high or row["median_turnover_lakh"] < 1000:
                continue
            trigger = ceil(max(row["high"], row["prior_high"]) * 100) / 100
            if trigger >= high:
                continue
            # Prefer the breakout level. A level with too little room after costs
            # can use the signal day's low if the resulting risk still fits.
            stop_candidates = (row["prior_high"], row["low"]) if row["prior_high"] < row["close"] else (row["low"],)
            for value in stop_candidates:
                stop = floor(value * 100) / 100
                risk = trigger - stop
                if not .013 <= risk / trigger <= .05:
                    continue
                target = round(trigger + 2 * risk, 2)
                cap = {"max_price": 149.99} if high == 150 else {}
                if cap and trigger >= 149.98:
                    continue
                plans.append(dict(symbol=row["symbol"], trigger=trigger, stop=stop, target=target) | cap)
                selected += 1
                break
            if selected == limit:
                break
    return plans


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        def spreadsheet_text(value):
            return "'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@")) else value
        writer.writerows({key: spreadsheet_text(value) for key, value in (row | {
            "flags": " | ".join(row["flags"])
        }).items()} for row in rows)


def digest(report):
    summary = report["summary"]
    lines = [f"<b>NSE all-equity discovery · {report['date']}</b>",
             f"{summary['listed']:,} listed · {summary['traded']:,} traded · "
             f"{summary['no_trades']:,} without usable trades · {summary['low_price']:,} low-price shares",
             f"{summary['watches']} watch candidates · {summary['risks']} flagged movers"]
    for title, key in (("Watch candidates", "watches"), ("Risk review", "risks")):
        lines += ["", f"<b>{title}</b>"]
        for row in report[key][:5]:
            evidence = f"{row['day_pct']:+g}% · {row['rvol']:g}× vol" if row["rvol"] is not None else f"{row['day_pct']:+g}%"
            notes = ", ".join(row["flags"][:2]) if row["flags"] else row["status"]
            lines.append(f"{telegram.esc(row['symbol'])} ₹{row['close']:g} · {evidence} · {telegram.esc(notes)}")
        if not report[key]:
            lines.append("None passed these rules.")
    lines.append("\nEOD watchlist from NSE files. Review liquidity, exchange restrictions and company filings before acting.")
    return "\n".join(lines)


def next_regular_session(session):
    calendar_path = Path(__file__).resolve().parents[1] / "nse-holidays.json"
    calendar = json.loads(calendar_path.read_text(encoding="utf-8"))
    candidate = session + timedelta(days=1)
    while candidate.weekday() >= 5 or candidate.isoformat() in calendar.get(str(candidate.year), {}).get("dates", []):
        candidate += timedelta(days=1)
    return candidate if str(candidate.year) in calendar else None


def run(session, cache, output, penny_max, min_turnover):
    current = bhavcopy(session, cache)
    with ThreadPoolExecutor(max_workers=4) as executor:
        masters = executor.map(lambda item: parse_master(download(item[1]), item[0]), MASTERS.items())
        securities = {stock.isin: stock for group in masters for stock in group}
        dates = [session - timedelta(days=offset) for offset in range(1, 36)]
        dates = [day for day in dates if day.weekday() < 5]

        def load(day):
            try:
                return day, bhavcopy(day, cache), None
            except MissingReport:
                return day, None, None
            except (BadZipFile, OSError, ValueError) as error:
                return day, None, type(error).__name__

        downloaded = list(executor.map(load, dates))
    available = [(day, bars) for day, bars, _ in downloaded if bars is not None][:HISTORY][::-1]
    if len(available) < HISTORY:
        raise ValueError(f"Only {len(available)}/{HISTORY} historical files available. Discovery withheld.")
    rows, watches, risks = scan(sorted(securities.values(), key=lambda stock: stock.symbol), current,
                                [bars for _, bars in available], penny_max, min_turnover)
    observed = sum(row["status"] != "no trades" for row in rows)
    listed_now = len(securities)
    if observed < listed_now * .5:
        raise ValueError(f"Only {observed}/{listed_now} registered securities matched today's file. Discovery withheld.")
    watch_symbols = [row["symbol"] for row in watches if row["low_price"]][:8]
    automatic_plans = next_session_plans(watches)
    next_date = next_regular_session(session)
    plan_file = Path(__file__).resolve().parents[2] / "paper-plans.json"
    pinned = json.loads(plan_file.read_text()).get(next_date.isoformat(), []) if next_date and plan_file.is_file() else []
    prices = {row["symbol"]: row.get("close") for row in rows}
    display_plans = [plan | {"price": prices.get(plan["symbol"])} for plan in (pinned or automatic_plans)]
    report = dict(date=session.isoformat(), next_session=next_date.isoformat() if next_date else None, source="NSE equity/SME registers and capital-market bhavcopy",
                  history_dates=[day.isoformat() for day, _ in available], penny_max=penny_max,
                  min_turnover_lakh=min_turnover / 1e5, watches=watches, risks=risks,
                  download_errors=[f"{day}: {error}" for day, _, error in downloaded if error],
                  summary=dict(listed=listed_now, traded=observed, no_trades=listed_now - observed,
                               main_board=sum(stock.board == "Main board" for stock in securities.values()),
                               sme=sum(stock.board == "SME" for stock in securities.values()),
                               low_price=sum(row.get("low_price", False) for row in rows),
                               watches=len(watches), risks=len(risks)),
                  intraday_symbols=watch_symbols, paper_plans=automatic_plans, display_plans=display_plans)
    output.mkdir(parents=True, exist_ok=True)
    for archived in cache.glob("BhavCopy_NSE_CM_0_0_0_*_F_0000.csv.zip"):
        stamp = archived.name.removeprefix("BhavCopy_NSE_CM_0_0_0_")[:8]
        if stamp.isdigit() and stamp < (session - timedelta(days=50)).strftime("%Y%m%d"):
            archived.unlink(missing_ok=True)
    write_csv(output / "coverage.csv", rows)
    write_image(output / "summary.png", report)
    journal.write_json(output / "latest.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    parser.add_argument("--date", type=date.fromisoformat, default=today)
    parser.add_argument("--penny-max", type=float, default=100, help="Low-price ceiling, in rupees")
    parser.add_argument("--min-turnover-lakh", type=float, default=20)
    parser.add_argument("--notify", action="store_true", help="Send the result to the configured Telegram chat")
    args = parser.parse_args()
    if (args.date > today or not isfinite(args.penny_max) or not isfinite(args.min_turnover_lakh)
            or min(args.penny_max, args.min_turnover_lakh) <= 0 or (args.notify and args.date != today)):
        parser.error("use positive finite thresholds and a completed date. Notification is for today's report only.")
    try:
        report = run(args.date, CACHE, OUTPUT, args.penny_max, args.min_turnover_lakh * 1e5)
    except MissingReport:
        print(f"No final NSE bhavcopy for {args.date}. A holiday or an unpublished file is possible.")
        return
    print(digest(report))
    if args.notify:
        if not os.getenv("TELEGRAM_BOT_TOKEN") or not os.getenv("TELEGRAM_CHAT_ID"):
            parser.exit(1, "A Telegram token and chat are required for notification.\n")
        sent = OUTPUT / "sent.json"
        already_sent = json.loads(sent.read_text()) if sent.is_file() else {}
        if already_sent.get("date") != report["date"] or not already_sent.get("photo"):
            telegram.send_photo(OUTPUT / "summary.png", f"NSE discovery watchlist · {report['date']}")
            journal.write_json(sent, {"date": report["date"], "photo": True})


if __name__ == "__main__":
    main()
