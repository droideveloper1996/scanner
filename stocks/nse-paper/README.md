# NSE setup bot (paper-trading signal + learning loop)
Alerts only. No order placement. Not investment advice.

The daily sleeve lives alongside the TypeScript intraday scanner and uses its
own universe, settings and paper journal.

## Run locally

From this directory with Python 3.12 on macOS or Linux:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m src.main scorecard
```

The scorecard reads `data/signals.json` and prints today's IST summary without
network calls. It reports alerted and shadow setups separately. Older records
with no alert status appear in their own group.

Run `python -m src.main premarket` or `python -m src.main postmarket` to
fetch market data. With no Telegram credentials, alerts print to the terminal.
With no Anthropic API key, the bot skips the LLM analysis. Post-market runs
update the local journal when current-session data is available.

## Browser dashboard

Run `python -m src.dashboard` from this directory and open
[http://127.0.0.1:8765](http://127.0.0.1:8765). The dashboard reads the local
journal on each request. It shows paper P&L by alert group, open positions,
and trade records with symbol, status, and alert-group filters. Use
`--port 8766` if the default port is occupied.

## Research and review

The daily scorecard reports Yahoo Finance coverage and excluded symbols.
Rankings use the current-session universe with sufficient history. New
setups are withheld below 80% coverage by default (`MIN_SCAN_COVERAGE_PCT`). Setup
alerts include observed volume, relative strength and distance from the
52-week high alongside the trigger, invalidation level and target. LLM review
is optional commentary. The journal records market regime and scan coverage
for new entries and reports alerted and shadow outcomes separately.

Paper fills use daily OHLC and modeled costs. New positions expire after two
unfilled NSE sessions. An adverse opening gap above 0.5 planned R or at or
beyond the target cancels the setup. On an ambiguous bar, the simulator
assumes that the stop comes first. Gaps through the stop after entry use the
opening price. Missing expected daily bars pause evaluation at the first gap.

The default paper position cap is 10% of configured capital per setup.
Sizing also budgets modeled round-trip cost and the maximum permitted entry
gap against the configured per-setup risk. R is measured against the planned
trigger-to-stop risk. Market gaps after entry can exceed the planned loss.
The journal records the execution settings on new setups and keeps completed
legacy results. Same-date rescans reuse the journal's existing trade setups.

`CAPITAL`, `RISK_PCT` (percent), `MAX_POSITION_PCT` (percent),
`COST_BPS`, and `MAX_ENTRY_GAP_R` configure the paper model. Ranking is fixed
by default. Set `ADAPTIVE_WEIGHTS=1` to enable experimental performance
weights. Friday model reviews are written to local draft JSON files. Edit
`lessons.md` after reviewing a draft if you want it used by later analyses.

## Historical paper replay

Use a completed date range and repeat it under different execution assumptions:

```sh
python -m src.replay --start 2026-09-01 --end 2026-11-27
COST_BPS=50 MAX_ENTRY_GAP_R=0.25 python -m src.replay --start 2026-09-01 --end 2026-11-27
```

Replay computes each session's features from bars available through that
session, places simulated entries starting on the next session, and leaves
open or pending outcomes unresolved at the end date. It uses the same
ranker and fill model as the live scanner and reports selected and shadow
results separately. It reads Yahoo history and uses the current universe.
Historical constituent changes, revisions, options execution, borrow costs,
and portfolio exposure are outside the model.

Run the regression suite with `python -m unittest discover -s tests -v`.

To retain an earlier local paper journal, copy its `data/signals.json` into
this directory's `data/` folder. Keep the journal local or back it up independently.

## Intraday candle pressure

Open `/chart` on the dashboard or follow a symbol link in the journal. The
chart reads 15-minute Yahoo Finance OHLCV candles and refreshes every 30
seconds while visible. The feed can be delayed. Hover, tap, or use the arrow
keys on the chart to inspect a candle's traded volume, OHLC, and relative volume.

Volume bar colors estimate buying or selling pressure from candle structure.
The feed provides one total traded volume per candle. The next-candle read
uses the latest completed candle and shows the high and low to watch. A close
through the preceding candle's range with matching pressure and at least
1.25× same-time volume qualifies as follow-through. Forming candles show
provisional volume and cannot change the confirmed read.

## Full NSE discovery

`python -m src.discovery` scans the NSE main-board and SME equity registers
against the exchange's latest final daily file. Run it after the final file
is published. For a specific completed date, pass `--date YYYY-MM-DD`. The
historical scan uses the current security register and matches daily records
by ISIN, so a valid ticker rename can retain its history. Separately traded
rights entitlements, ETFs and bonds are outside this equity screen.

Discovery records one row per registered security, even when the daily file
has no usable trade for it. The default low-price cutoff is ₹100 and the
minimum turnover screen is ₹20 lakh. Override them with `--penny-max` and
`--min-turnover-lakh`. Watch candidates need strong participation, a close
near or above their prior range, and enough traded history. Risk flags
cover thin turnover, one-price sessions, trade-to-trade series, SME shares,
weak closes on unusual volume, and discontinuities in the reported price
reference. Check current NSE surveillance lists and issuer filings during
deeper review.

The [Market discovery](http://127.0.0.1:8766/discovery) dashboard shows watch
candidates and flagged movers. Use its search to find any scanned equity or
download the complete coverage CSV. The symbol links open the intraday chart
when Yahoo has candles for that stock.

The `nse-discovery` GitHub Action runs at 18:45 IST on weekdays, once the
workflow is published. It saves the report as an artifact. With stock Telegram credentials, the
owner receives a PNG table of the watch and risk lists. The full CSV is
available in the dashboard and GitHub artifact. The
existing intraday workflow can load up to eight recent low-price discovery
candidates in addition to its defaults. An explicit `ALERT_STOCKS` override
continues to control the intraday universe. The bulk scan remains end-of-day.

The PNG heading uses the next regular trading session from the NSE cash
market calendar in `nse-holidays.json`. If the next year's holiday calendar
is unavailable, it displays “Next NSE session” and still shows the dated
close used for the scan. The image and Telegram alerts share the entry-cap
rules in `stocks/plan-rules.json`.
