import csv
import json
from html import escape
from pathlib import Path
from urllib.parse import urlencode

REPORTS = Path("data/discovery")


def contains_symbol(symbol):
    try:
        with (REPORTS / "coverage.csv").open(newline="", encoding="utf-8") as stream:
            return any(row["symbol"] == symbol for row in csv.DictReader(stream))
    except FileNotFoundError:
        return False


def render(search):
    query = search.strip()[:60]
    try:
        report = json.loads((REPORTS / "latest.json").read_text())
        with (REPORTS / "coverage.csv").open(newline="", encoding="utf-8") as stream:
            records = [row for row in csv.DictReader(stream)
                       if query.casefold() in (row["symbol"] + " " + row["name"]).casefold()] if query else []
    except FileNotFoundError:
        return page('<p class="empty">No discovery report yet. Run <code>python -m src.discovery</code> after the NSE final file is available.</p>')
    s = report["summary"]
    stats = "".join(f"<article><h2>{label}</h2><strong>{s[key]:,}</strong></article>"
                    for label, key in (("Listed equity", "listed"), ("Traded", "traded"),
                                       ("Watch candidates", "watches"), ("Risk review", "risks")))
    intro = (f'<p class="feed-status">{escape(report["date"])} · NSE main board and SME · '
             f'Latest report · <a href="/discovery.csv">Download all {s["listed"]:,} rows</a></p>')
    intro += f'<section class="stats" aria-label="Discovery coverage">{stats}</section>'
    if query:
        body = table("Matching securities", records[:100])
    else:
        body = table("Watch candidates", report["watches"][:20]) + table("Risk review", report["risks"][:20])
    return page(intro + search_form(query) + body)


def table(title, records):
    header = "<h2>" + title + "</h2>"
    if not records:
        return f'<section class="ledger">{header}<p class="empty">No matching records.</p></section>'
    columns = (("Symbol", "symbol"), ("Board / series", "board"), ("Close (₹)", "close"),
               ("Day (%)", "day_pct"), ("Volume ×", "rvol"), ("Turnover (₹ lakh)", "turnover_lakh"),
               ("Status", "status"), ("Risk flags", "flags"))
    headings = "".join(f'<th scope="col">{label}</th>' for label, _ in columns)
    body = []
    for row in records:
        cells = []
        for _, key in columns:
            value = row.get(key)
            if key == "flags" and isinstance(value, list):
                value = ", ".join(value)
            if key == "symbol":
                link = escape("/chart?" + urlencode({"symbol": value}))
                cells.append(f'<td><a href="{link}">{escape(value)}</a></td>')
                continue
            if key == "board":
                value = f"{value} / {row['series']}"
            cells.append("<td>" + escape(str(value) if value not in ("", None) else "—") + "</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return (f'<section class="ledger"><div class="ledger-head">{header}</div>'
            f'<div class="table" tabindex="0"><table><thead><tr>{headings}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div></section>')


def search_form(query):
    return (f'<form class="discovery-search" action="/discovery"><label>Symbol or company'
            f'<input name="symbol" value="{escape(query)}"></label><button type="submit">Find</button>'
            '<a href="/discovery">Reset</a></form>')


def page(content):
    return f'''<!doctype html><html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>NSE Market Discovery</title><link rel="stylesheet" href="/dashboard.css"></head>
<body><header><div class="shell"><a href="/">NSE / Setup journal</a><a href="/chart">Intraday chart</a></div></header>
<main class="shell pressure-page"><h1>Market discovery</h1>{content}</main>
</body></html>'''
