"""Read-only browser view of the local paper-trading journal."""

import argparse
import json
import re
from datetime import datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from zoneinfo import ZoneInfo

from . import data, discovery_view, intraday, journal

ASSETS = Path(__file__).parent
GROUPS = {"alerted": "Alerted", "shadow": "Shadow", "unknown": "Unknown"}
STATUSES = {"PENDING": "Pending", "OPEN": "Open", "CLOSED": "Closed", "NOFILL": "No fill"}


def group(row):
    if row.get("alerted") is True:
        return "alerted"
    if row.get("alerted") is False:
        return "shadow"
    return "unknown"


def options(labels, selected, all_label):
    items = {"": all_label, **labels}
    return "".join(
        f'<option value="{key}"{" selected" if key == selected else ""}>{label}</option>'
        for key, label in items.items()
    )


def amount(value, precision=0):
    return "—" if value is None else f"₹{value:,.{precision}f}"


def setup_details(row):
    title = escape(row["setup"].replace("_", " ").title())
    evidence = row.get("why") or {}
    details = []
    if row.get("score") is not None:
        details.append(f"Ranking score {row['score']}")
    if "vol_x" in evidence and "rs_pct" in evidence:
        details.append(f"{evidence['vol_x']}× average volume · relative strength percentile {evidence['rs_pct']}")
    if row.get("benchmark_regime"):
        details.append(f"Nifty regime {row['benchmark_regime']}")
    if row.get("covered_symbols") is not None and row.get("universe_size") is not None:
        details.append(f"{row['covered_symbols']}/{row['universe_size']} symbols covered")
    if evidence.get("event"):
        details.append(f"Calendar event {evidence['event']}")
    if row.get("exit_reason"):
        details.append(f"Outcome {row['exit_reason'].replace('_', ' ').lower()}")
    if row.get("R") is not None:
        details.append(f"Return {row['R']:+.2f}R")
    if row.get("llm_verdict"):
        details.append(f"Model opinion {row['llm_verdict']}")
    if not details:
        return title
    items = "".join(f"<li>{escape(item)}</li>" for item in details)
    return f"<details><summary>{title}</summary><ul>{items}</ul></details>"


def render(rows, query, error=""):
    status = query.get("status", [""])[0]
    source = query.get("group", [""])[0]
    search = query.get("symbol", [""])[0].strip()
    closed = [row for row in rows if row["status"] == "CLOSED"]
    cards = []
    for key, label in GROUPS.items():
        trades = [row for row in closed if group(row) == key]
        if key == "unknown" and not trades:
            continue
        pnl = sum(row["pnl_rs"] for row in trades)
        tone = "gain" if pnl > 0 else "loss" if pnl < 0 else ""
        cards.append(f'<article><h2>{label} paper P&L</h2><strong class="{tone}">{amount(pnl)}</strong>'
                     f'<p>{len(trades)} closed · {sum(row["R"] for row in trades):+.2f}R</p></article>')
    cards.append('<article><h2>Open positions</h2>'
                 f'<strong>{sum(row["status"] == "OPEN" for row in rows)}</strong>'
                 f'<p>{sum(row["status"] == "PENDING" for row in rows)} pending setups</p></article>')

    matches = []
    for row in sorted(rows, key=lambda item: item["date"], reverse=True):
        if status and row["status"] != status:
            continue
        if source and group(row) != source:
            continue
        if search.casefold() not in row["symbol"].casefold():
            continue
        cells = (
            row["date"], row["symbol"].removesuffix(".NS"),
            row["side"].title(), GROUPS[group(row)], STATUSES.get(row["status"], row["status"]),
            amount(row.get("trigger"), 2), amount(row.get("entry"), 2), amount(row.get("stop"), 2),
            amount(row.get("target"), 2), f"{row['pnl_rs']:+,.2f}" if row.get("pnl_rs") is not None else "—",
        )
        columns = [f"<td>{escape(str(cell))}</td>" for cell in cells]
        href = escape("/chart?" + urlencode({"symbol": row["symbol"].removesuffix(".NS")}))
        columns[1] = f'<td><a href="{href}">{escape(cells[1])}</a></td>'
        columns.insert(2, f"<td>{setup_details(row)}</td>")
        matches.append("<tr>" + "".join(columns) + "</tr>")

    if matches:
        headers = ("Signal date", "Symbol", "Setup", "Side", "Group", "Status",
                   "Trigger", "Entry", "Stop", "Target", "P&L (₹)")
        head = "".join(f'<th scope="col">{label}</th>' for label in headers)
        content = (f'<div class="table" tabindex="0" aria-label="Trade records"><table>'
                   f'<thead><tr>{head}</tr></thead><tbody>{"".join(matches)}</tbody></table></div>')
    elif error:
        content = f'<p class="empty" role="alert">{escape(error)}</p>'
    elif rows:
        content = '<p class="empty">No trades match these filters. <a href="/">Clear filters</a>.</p>'
    else:
        content = '<p class="empty">The journal is empty. Run <code>python -m src.main postmarket</code> after the market closes to record setups.</p>'

    day = datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>NSE Setup Journal</title><link rel="stylesheet" href="/dashboard.css">
</head>
<body>
<header><div class="shell"><span>NSE / Paper trading</span><nav aria-label="Stock tools"><a href="/discovery">Market discovery</a> <a href="/chart">Intraday chart</a></nav><time>{day} IST</time></div></header>
<main class="shell">
<h1>Setup journal</h1>
<section class="stats" aria-label="Paper trading summary">{''.join(cards)}</section>
<section class="ledger" aria-labelledby="records-heading">
<div class="ledger-head"><h2 id="records-heading">Trade records</h2><span>{len(matches)} of {len(rows)} records</span></div>
<form method="get">
<label>Symbol<input name="symbol" value="{escape(search)}" placeholder="Search symbol"></label>
<label>Status<select name="status">{options(STATUSES, status, "All statuses")}</select></label>
<label>Group<select name="group">{options(GROUPS, source, "All groups")}</select></label>
<button type="submit">Apply filters</button><a href="/">Reset</a>
</form>
{content}
</section>
</main>
</body></html>"""


def chart_symbols(requested):
    symbols = {ticker.removesuffix(".NS"): ticker for ticker in data.load_universe()
               if ticker.endswith(".NS")}
    if (requested not in symbols and re.fullmatch(r"[A-Z0-9&-]{1,20}", requested)
            and discovery_view.contains_symbol(requested)):
        symbols[requested] = requested + ".NS"
    return symbols


def chart_page(symbols, requested):
    selected = requested if requested in symbols else next(iter(symbols), "")
    names = "".join(f'<option value="{escape(symbol)}"{" selected" if symbol == selected else ""}>'
                    f'{escape(symbol)}</option>' for symbol in symbols)
    return (ASSETS / "chart.html").read_text(encoding="utf-8").replace("__SYMBOLS__", names)


class DashboardHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/dashboard.css":
            self.respond(200, "text/css", (ASSETS / "dashboard.css").read_text(encoding="utf-8"))
        elif url.path == "/chart.js":
            self.respond(200, "text/javascript", (ASSETS / "chart.js").read_text(encoding="utf-8"))
        elif url.path == "/discovery":
            search = parse_qs(url.query).get("symbol", [""])[0]
            self.respond(200, "text/html", discovery_view.render(search))
        elif url.path == "/discovery.csv":
            try:
                report = (discovery_view.REPORTS / "coverage.csv").read_text(encoding="utf-8")
            except FileNotFoundError:
                self.send_error(404)
            else:
                self.respond(200, "text/csv", report)
        elif url.path in ("/chart", "/api/candles"):
            requested = parse_qs(url.query).get("symbol", [""])[0].upper().removesuffix(".NS")
            try:
                symbols = chart_symbols(requested)
            except OSError:
                self.respond(503, "text/plain", "The scanner universe could not be read.")
                return
            if url.path == "/chart":
                self.respond(200, "text/html", chart_page(symbols, requested))
            elif requested not in symbols:
                self.respond(400, "application/json", json.dumps({"error": "Choose a symbol from the scanner universe."}))
            else:
                try:
                    payload = json.dumps(intraday.snapshot(symbols[requested]), allow_nan=False)
                except Exception as error:
                    self.log_error("Intraday source unavailable: %s", type(error).__name__)
                    self.respond(502, "application/json", json.dumps({"error": "Yahoo Finance candles are temporarily unavailable."}))
                else:
                    self.respond(200, "application/json", payload)
        elif url.path == "/":
            query = parse_qs(url.query)
            try:
                page = render(journal.load(), query)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                page = render([], query, "The trade journal could not be read. Check data/signals.json and reload.")
                self.respond(500, "text/html", page)
            else:
                self.respond(200, "text/html", page)
        else:
            self.send_error(404)

    def respond(self, status, content_type, body):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), DashboardHandler) as server:
        print(f"NSE Setup Journal is available at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
