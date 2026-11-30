# Stock signal alerts (Telegram)

Same idea as the crypto scanner, for NSE stocks. Alerts only: it never places orders.

**What it sends** (HTML cards, each with Entry / Stop / T1 +1R / T2 +2R):
- 1h signal entering **Strong Buy** or **Strong Sell** (Supertrend 10/3, EMA 9/21, MACD, RSI, VWAP, ADX downgrade; closed candles only). Strong Sell cards say "avoid buying, short only through puts".
- 15m **breakout or breakdown** of the previous ~session high/low (26 candles) on at least 1.5x volume (not required for Nifty and Bank Nifty).
- **Fast move**: 2% in 1h for stocks, 0.8% for the indexes.
- 3-hour cooldown per stock and direction. The first ever run only records state and sends nothing.

**Personal watchlists (subscribe to a stock):** anyone who messages the bot can follow their own stocks.
- Send a stock name or symbol (`Tata Motors`, `SWIGGY`) or `/watch NAME` to subscribe; `/unwatch NAME`, `/list`, `/check NAME` (card without subscribing), `/help`. Up to 10 stocks per person, any NSE stock (names found through the universe list, then Yahoo search).
- Reply: a research card with the stance (Bullish to Bearish from up to five +1/-1 votes: price vs 200-day avg, 20 vs 50-day avg, 20-day strength vs Nifty, 1h signal, headline tone), 20-day high/low, pivots, 50-day avg, ATR, a rules-based plan, any CALL/PUT setup, and recent headlines that name the stock.
- Every trading day (first run after 08:45 IST): a digest of the person's own list (full cards for up to 3 stocks, one line each otherwise, full card when the stance changed).
- Intraday: watched stocks outside the shared universe are scanned with the same break / strong-signal rules (up to 40 extra names) and those alerts go only to their watchers. Headlines naming a watched stock go to the watcher from the news workflow.
- `/ask TCS vs INFY` (up to 4): stance and returns side by side. `/ask NAME[: question]`: the research card plus 1w/1m/3m/6m/1y returns and volume. With a question and the repo secret `ANTHROPIC_API_KEY`, Claude (default `claude-opus-5-5` at low effort, override with repo variable `ASK_MODEL`) answers from the same data pack only (prices, averages, levels, returns, stance, setup, matching headlines); it says so when the data does not cover the question (no fundamentals). Without the key, the bot answers with the matching section of the data. Max 15 model answers per chat per day.
  - **Open models instead (any OpenAI-compatible host):** repo variables `LLM_BASE_URL` and `LLM_MODEL`, secret `LLM_API_KEY`. Checked first, Claude is the fallback. Examples: Groq free tier (`https://api.groq.com/openai/v1`, an open Llama/Qwen model id from their models page), OpenRouter `:free` models (`https://openrouter.ai/api/v1`), Cloudflare Workers AI's OpenAI-compatible endpoint. Free-tier limits and model ids change often; check the provider's page. Roughly 2-3k input and 200-400 output tokens per question, about ₹1-2 each at Opus 5.5 list prices (Oct 2026).
- ⭐ Personal price alerts on every watched stock (universe or not), last closed 15m candle vs levels from the previous close: day move of 3%, 5% or 8% (one message at the highest step), close through the 20-day high/low, new 52-week high/low, cross of the 200-day average. Each fires once per stock per day (state key `stock-watch-triggers`), sent only to that stock's watchers.
- Messages are read by the scheduled runs (every 5 min in market hours, every 10 min 06:30-23:30 IST otherwise), so replies are not instant. State: `stock-watch` in the Actions cache. Workflow input `digest` sends all digests now.

**Reliable timing (important):** GitHub runs `schedule:` crons late or skips them (on 24-25 Oct 2026 the 10-minute news cron fired every 2-5 hours). Runs started through the API start within seconds, so use a free external cron (cron-job.org) to start them:
1. GitHub > Settings > Developer settings > Fine-grained tokens: new token, only this repo, permission **Actions: Read and write**. Keep it out of chat.
2. cron-job.org, job 1 (alerts): `POST https://api.github.com/repos/droideveloper1996/scanner/actions/workflows/stock-alerts.yml/dispatches`, every 5 minutes, Mon-Fri, 09:00-15:40 in the Asia/Kolkata timezone. Headers `Authorization: Bearer <token>`, `Accept: application/vnd.github+json`. Body `{"ref":"main"}`.
3. Job 2 (news + replies to bot messages): same, with `news.yml`, every 10 minutes, every day 06:30-23:30 IST.
The `schedule:` crons stay as a fallback; extra runs are harmless (the bot-state concurrency group runs them one at a time and alerts have cooldowns).

**Schedule:** GitHub Actions, every 5 minutes, 09:15-15:30 IST, Monday to Friday (`.github/workflows/stock-alerts.yml`). A day with no fresh 15m candle (market holiday) sends nothing.

**Data:** Yahoo Finance chart endpoint (unofficial, free, 15m and 1h bars for SYMBOL.NS, ^NSEI, ^NSEBANK). It can lag a few minutes and has no official uptime promise. Groww's API needs keys and a fixed IP, so it is not used.

**Location:** this folder (`stocks/`) in the scanner repo; workflow is `.github/workflows/stock-alerts.yml`.

**Set up:**
1. Create a bot with @BotFather, send it /start.
2. The repo already has `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` for the crypto bot: to use a separate stock bot, add `STOCK_TELEGRAM_BOT_TOKEN` and `STOCK_TELEGRAM_CHAT_ID` (the workflow prefers them) (find the chat id with `npx tsx scripts/whoami.ts` after /start).
3. Optional repo variable `ALERT_STOCKS` (comma separated NSE symbols, default is the 43 names in src/universe.ts).
4. Actions tab -> stock-alerts -> Run workflow with "force" ticked to test outside market hours.

Thresholds (src/alerts.ts) are first guesses, not tuned on history.

## Daily NSE paper research

The [daily NSE paper sleeve](nse-paper/README.md) adds end-of-day screening,
a paper journal, and a local browser dashboard alongside the intraday alerts.

## Candle pressure and paper alerts

The existing `stock-alerts` workflow sends the following cards using the
stock bot's configured Telegram destinations. It checks closed 15-minute
candles for NSE shares in the alert universe. Extra personal watchlist
symbols go through the personal alert route.

- **Pre-momentum.** Buy or sell pressure is building near the previous range
  on at least 1.25× normal volume at that time of day. The card gives the
  close needed to confirm and the opposite level to watch. It sends at most
  once per symbol and direction each IST session.
- **Paper entry.** A close through the previous candle's range confirms the
  pressure with at least 1.25× relative volume. The card gives the closing
  reference price, stop at the confirmation candle's opposite extreme, and
  a 2R target. The bot tracks one active intraday plan per symbol.
- **Paper exit.** The bot sends an alert at the simulated stop, target, or
  regular session close. It evaluates only candles after the entry signal
  and uses the stop first when both levels touch in the same candle. A
  missing exit stays unpriced and is reported when the session rolls over.
- **Pre-event.** Edit [events.json](events.json) to add dated company or
  market events with an official HTTPS source. Use the NSE symbol without
  `.NS`, or `*` for a market-wide event. Each event sends once, on the
  first scheduled run within two calendar days of the start. Stock-specific
  calendar alerts match the shared alert universe.

All entry and exit levels are paper references. Candle pressure is estimated
from price action. Volume is the candle's total traded shares, with relative
volume using the median for that 15-minute slot over up to ten earlier
sessions. Yahoo data and GitHub's schedule can delay alerts.

Run `npm test` from `stocks/` with Node.js 22. The alert-flow test uses mocked
Yahoo and Telegram responses and verifies state persistence and deduplication.

## Full NSE discovery

The [NSE discovery scanner](nse-paper/README.md#full-nse-discovery) checks the
full NSE main-board and SME equity universe after the close. The stock alert
workflow can follow up to eight recent low-price watch candidates intraday
when the default alert universe is in use.

## Personal alert filters

Send these commands to the stock Telegram bot:

| Command | Effect |
| --- | --- |
| `/filters` | Show the active filters for this chat |
| `/filters price 100 500` | Keep underlying shares priced ₹100–₹500, inclusive |
| `/filters industry Banking, IT` | Keep either named industry |
| `/filters industries` | List the maintained screening categories |
| `/filters price off` or `/filters industry off` | Clear just that criterion |
| `/filters reset` | Clear both criteria |

Price and industry must both match when both filters are set. Filters apply
to setup broadcasts, stock-event reminders, and intraday stock alerts,
including price triggers on the personal watchlist. Market-wide calendar
reminders still arrive. Index alerts are excluded while filters are active.
A stock with missing price or industry data is excluded only when that
criterion is set. Industry tags are maintained in the repo's screening
map. Direct stock lookups, personal watchlist digests, and news messages
continue to use their existing routing.

Paper entry and exit alerts show **Symbol, Price, Entry, SL, Target, and
Exit** in a fixed-width INR table. Price is the observed candle close.
Exit is the simulated fill, which can differ from the candle close. Exit
alerts match the filter against the original entry reference, so a move
outside the price range does not hide an exit.

## Automated next-session paper plans

The stock workflow checks the plans in `paper-plans.json` on their named
IST trading date. On other sessions, the latest discovery report can add liquid watch candidates across the under-₹150, ₹150–300, ₹300–600,
₹600–1,200, ₹1,200–2,500, and ₹2,500–5,000 bands. It takes up to two
from the first band and one from each other band when qualified. Each plan is
evaluated on its first session with usable candles. With an explicit
`ALERT_STOCKS` universe, automatic discovery plans are limited to that
universe. Dated plans explicitly add the listed symbols for the day.

The bot waits for a completed 15-minute close strictly above the trigger.
If price moves above the maximum reference, the bot waits for a subsequent
candle to test within 0.25% of the trigger and close back above it. The
reference ceiling preserves at least 1.5R after modeled 25 bps round-trip
costs and limits the entry gap to half the planned stop distance. A close
at or below the stop before confirmation invalidates the plan.

The Telegram table uses the confirmation candle's closing price as an
illustrative entry. Yahoo OHLCV has no verified live bid, ask or market
depth, so execution remains unverified. These particular alerts describe
plan validation. The separate 15-minute candle-pressure strategy continues
to track its own paper entries and exits.
