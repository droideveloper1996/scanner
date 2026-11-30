import type { Bar } from './types.ts';
import { tfDef } from './types.ts';
import { analyse } from './signal.ts';
import { trueRange, wilder } from './indicators.ts';
import { getBars, UpstreamError } from './yahoo.ts';
import { watchList, readDiscovery, NAMES, INDEXES } from './universe.ts';
import { getStore } from './store.ts';
import { sendStockCards, sendTo, telegramConfigured } from './telegram.ts';
import { loadWatch, watchedSyms, personalTriggers, MAX_EXTRA } from './watch.ts';
import { setupCheck, optionIdea, type Setup } from './setups.ts';
import { advanceCandle, QUARTER, type CandleState } from './candle-alerts.ts';
import { dueEvents, loadEvents } from './events.ts';
import { loadAlertFilters, matchesFilter, type StockCard } from './alert-filters.ts';
import { tradeTables, type TradeRow } from './trade-table.ts';
import { advancePlan, loadPlans, maximumReference, netRewardRisk, type PlanState, type WatchPlan } from './plan-alerts.ts';

export type AlertRec = StockCard & { row?: TradeRow; at: string; kind: 'signal' | 'break' | 'pre-momentum' | 'paper-entry' | 'paper-exit' | 'pre-event' | 'plan-retest' | 'plan-confirmed' | 'plan-invalid'; delivered: boolean };
export type AlertState = {
  last: Record<string, string>;                       // last 1h label per stock
  breaks: Record<string, { dir: 'up' | 'down'; at: string }>;
  recent: AlertRec[];
  checked: string | null;
  setupDay?: string;                                  // IST date the daily setups were last computed
  candles?: Record<string, CandleState>;
  paperPlans?: Record<string, PlanState>;
  setups?: (Pick<Setup, 'sym' | 'dir' | 'level' | 'invalid'> & { triggered?: boolean })[];
};
export const STATE_KEY = 'stock-alerts-state';
const emptyState = (): AlertState => ({ last: {}, breaks: {}, recent: [], checked: null });

export const fmt = (x: number) => x.toLocaleString('en-IN', { minimumFractionDigits: x >= 100 ? 2 : 2, maximumFractionDigits: 2 });
const esc = (s: string) => s.replace(/[&<>]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]!));
const ist = (t: number) => new Date(t + 5.5 * 3600e3).toISOString().slice(11, 16) + ' IST';

/** NSE session ends 10:00 UTC (15:30 IST). A bar counts as closed once its interval has passed, or the session is over. */
export function closedBars(bars: Bar[], ms: number, now: number): Bar[] {
  const last = bars[bars.length - 1];
  if (!last) return bars;
  const d = new Date(last.t); const end = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), 10, 0);
  return now < Math.min(last.t + ms, end) ? bars.slice(0, -1) : bars;
}

const atr15 = (c: Bar[]) => { const a = wilder(trueRange(c.map(b => b.h), c.map(b => b.l), c.map(b => b.c)), 14); return a[a.length - 1] ?? 0; };

type Plan = { side: 'LONG' | 'AVOID'; entry: number; stop: number; t1: number; t2: number; far: boolean };
function plan(dir: 'up' | 'down', entry: number, stop: number): Plan {
  const R = Math.abs(entry - stop) || entry * 0.01, s = dir === 'up' ? 1 : -1;
  return { side: dir === 'up' ? 'LONG' : 'AVOID', entry, stop, t1: entry + s * R, t2: entry + s * 2 * R, far: R / entry > 0.04 };
}
function planBlock(p: Plan) {
  const row = (k: string, v: string) => `${k.padEnd(7)}₹${v}`;
  const lines = p.side === 'LONG'
    ? [row('Entry', fmt(p.entry)), row('Stop', fmt(p.stop)), row('T1 +1R', fmt(p.t1) + '  (then stop to entry)'), row('T2 +2R', fmt(p.t2))]
    : [row('Now', fmt(p.entry)), row('Break', fmt(p.stop)), row('Next', fmt(p.t1) + ' / ' + fmt(p.t2))];
  return `<pre>${lines.join('\n')}</pre>` + (p.far ? '\n⚠️ Stop is more than 4% away: size down.' : '') + (p.side === 'AVOID' ? '\nAvoid buying. Short only through puts in F&amp;O.' : '');
}
const tv = (sym: string) => `https://www.tradingview.com/chart/?symbol=NSE:${encodeURIComponent(sym.replace('&', '_'))}`;
const head = (sym: string) => `<b><a href="${tv(sym)}">${esc(sym)}</a></b>${NAMES[sym] && NAMES[sym] !== sym ? ' · ' + esc(NAMES[sym]) : ''}`;
const link = (sym: string) => INDEXES.has(sym) ? '' : `\n<a href="https://groww.in/search?q=${encodeURIComponent(sym)}">Open in Groww</a>`;

/* ---- 1h signal entering Strong Buy / Strong Sell ---- */
export function strongCheck(sym: string, bars1h: Bar[], now: number) {
  const tf = tfDef('1h');
  const c = closedBars(bars1h, tf.ms, now);
  if (c.length < 36) return null;
  const a = analyse(c, tf);
  const close = c[c.length - 1].c, stop = a.ST.line[a.n];
  return { sym, label: a.label, score: a.score, close, rsi: Math.round((a.R[a.n] ?? 0) * 10) / 10, stop, adx: a.adx, candle: c[c.length - 1].t };
}
const strongText = (r: NonNullable<ReturnType<typeof strongCheck>>) => {
  const up = r.label.includes('Buy');
  return `${up ? '▲' : '▼'} ${head(r.sym)}\n${r.label} on 1h · score ${r.score > 0 ? '+' : ''}${r.score} · RSI ${r.rsi}${r.adx != null ? ` · ADX ${r.adx.toFixed(0)}` : ''}\n` +
    (r.stop ? planBlock(plan(up ? 'up' : 'down', r.close, r.stop)) : `Price ₹${fmt(r.close)}`) + link(r.sym);
};

/* ---- 15m breakouts: one-session high/low break on volume, or a fast 1h move ---- */
const LOOK = 26, WIN = 4, VOLX = 1.5, COOLDOWN = 3 * 3600e3;   // 26 x 15m bars = about one session
const MOVE = (s: string) => INDEXES.has(s) ? 0.8 : 2.0, MARGIN = (s: string) => (INDEXES.has(s) ? 0.15 : 0.3) / 100;

export function breakCheck(sym: string, bars15: Bar[], now: number) {
  const c = closedBars(bars15, 15 * 60e3, now);
  if (c.length < LOOK + WIN + 1) return null;
  const n = c.length - 1, m = MARGIN(sym);
  let hit: { dir: 'up' | 'down'; kind: 'breakout' | 'breakdown' | 'move'; level: number | null; volx: number | null } | null = null;
  for (let i = n - WIN + 1; i <= n; i++) {
    const prior = c.slice(i - LOOK, i);
    const hi = Math.max(...prior.map(r => r.h)), lo = Math.min(...prior.map(r => r.l));
    const av = prior.reduce((s, r) => s + r.v, 0) / LOOK, vx = av ? c[i].v / av : 0;
    const needVol = !INDEXES.has(sym);   // index candles carry no volume on Yahoo
    if (c[i].c > hi * (1 + m) && c[n].c > hi && (!needVol || vx >= VOLX)) hit = { dir: 'up', kind: 'breakout', level: hi, volx: needVol ? vx : null };
    else if (c[i].c < lo * (1 - m) && c[n].c < lo && (!needVol || vx >= VOLX)) hit = { dir: 'down', kind: 'breakdown', level: lo, volx: needVol ? vx : null };
  }
  const move = (c[n].c / c[n - WIN].c - 1) * 100;
  if (!hit && Math.abs(move) >= MOVE(sym)) hit = { dir: move > 0 ? 'up' : 'down', kind: 'move', level: null, volx: null };
  return hit ? { ...hit, sym, close: c[n].c, move: Math.round(move * 100) / 100, atr: atr15(c) } : null;
}
const breakText = (h: NonNullable<ReturnType<typeof breakCheck>>) => {
  const up = h.dir === 'up', mv = `${h.move > 0 ? '+' : ''}${h.move.toFixed(1)}%`;
  const what = h.kind === 'move'
    ? `${up ? 'surged' : 'dropped'} ${mv} in 1h`
    : `${h.kind} ${up ? 'above' : 'below'} session ${up ? 'high' : 'low'} ₹${fmt(h.level!)}${h.volx ? ` · volume ${h.volx.toFixed(1)}x` : ''} · ${mv} 1h`;
  const stop = h.level != null ? (up ? h.level * 0.995 : h.level * 1.005) : (up ? h.close - 2 * h.atr : h.close + 2 * h.atr);
  return `${up ? '🚀' : '🔻'} ${head(h.sym)}\n${what}\n${planBlock(plan(h.dir, h.close, stop))}${link(h.sym)}`;
};

/* ---- pre-breakout setups (daily) and their triggers (15m close through the level) ---- */
const istDate = (t: number) => new Date(t + 5.5 * 3600e3).toISOString().slice(0, 10);
export function closedDaily(d: Bar[], now: number) {
  const last = d[d.length - 1];
  if (!last) return d;
  const sameDay = istDate(last.t) === istDate(now), end = Date.UTC(new Date(now).getUTCFullYear(), new Date(now).getUTCMonth(), new Date(now).getUTCDate(), 10, 5);
  return sameDay && now < end ? d.slice(0, -1) : d;
}
export const setupText = (x: Setup, now: number) => {
  const up = x.dir === 'up';
  return `${up ? '🟢 CALL watch' : '🔴 PUT watch'} · ${head(x.sym)}\nSetup ${x.points}/${x.max}: ${x.reasons.map(esc).join(', ')}.\n` +
    `<pre>Now      ₹${fmt(x.close)}\nTrigger  ${up ? 'above' : 'below'} ₹${fmt(x.level)} (${x.dist.toFixed(1)}% away)\nCancel   ${up ? 'below' : 'above'} ₹${fmt(x.invalid)}</pre>\n` +
    `On a 15m close ${up ? 'above' : 'below'} ₹${fmt(x.level)}: ${esc(optionIdea(x.sym, x.dir, x.level, now))}${link(x.sym)}`;
};
const triggerText = (x: { sym: string; dir: 'up' | 'down'; level: number; invalid: number }, close: number, volx: number, now: number) => {
  const up = x.dir === 'up';
  return `${up ? '🚀 CALL trigger' : '🔻 PUT trigger'} · ${head(x.sym)}\n15m close ₹${fmt(close)} ${up ? 'above' : 'below'} the setup level ₹${fmt(x.level)}${volx ? ` · volume ${volx.toFixed(1)}x` : ''}.\n` +
    `${esc(optionIdea(x.sym, x.dir, close, now))}\nInvalid if it closes back ${up ? 'below' : 'above'} ₹${fmt(x.level)}; hard stop ₹${fmt(x.invalid)} on the stock.${link(x.sym)}`;
};

function candleText(sym: string, notice: NonNullable<ReturnType<typeof advanceCandle>['notice']>) {
  if (notice.kind === 'paper-exit') {
    const { plan, price, reason, time } = notice;
    const r = price === null ? null : (price - plan.entry) * (plan.dir === 'buy' ? 1 : -1) / Math.abs(plan.entry - plan.stop);
    const outcome = price === null ? 'No exit price observed' : `${r!.toFixed(2)}R before costs`;
    return `<b>Paper exit</b> · ${head(sym)}\n${outcome} · ${esc(reason)} · ${ist(time)}`;
  }
  const { bar, rvol } = notice;
  const participation = `${ist(bar.t)} candle · ${bar.v.toLocaleString('en-IN')} shares · ${rvol.toFixed(2)}× same-time volume`;
  if (notice.kind === 'pre-momentum') {
    const up = notice.dir === 'buy';
    return `<b>Pre-momentum watch</b> · ${head(sym)}\n${up ? 'Buy' : 'Sell'} pressure building · ${participation}\nWait for a 15m close ${up ? 'above' : 'below'} ₹${fmt(notice.trigger)}. Watch invalidation ${up ? 'below' : 'above'} ₹${fmt(notice.invalid)}.`;
  }
  const { plan } = notice, up = plan.dir === 'buy';
  return `<b>Paper entry · ${up ? 'LONG' : 'SHORT'}</b> · ${head(sym)}\n${up ? 'Buy' : 'Sell'} pressure confirmed · ${participation}\nPaper trade tracked to the stop, target, or NSE session close.`;
}

function candleCard(sym: string, notice: NonNullable<ReturnType<typeof advanceCandle>['notice']>) {
  const text = candleText(sym, notice);
  if (notice.kind === 'pre-momentum') return { sym, price: notice.bar.c, text };
  const { plan } = notice;
  const lastClose = notice.bar?.c;
  return {
    sym, price: plan.entry, text,
    row: { sym, price: lastClose, entry: plan.entry, stop: plan.stop, target: plan.target,
      exit: notice.kind === 'paper-exit' ? notice.price : undefined },
  };
}

function planCard(plan: WatchPlan, notice: NonNullable<ReturnType<typeof advancePlan>['notice']>): StockCard & { row: TradeRow } {
  const price = notice.bar.c;
  const confirmed = notice.kind === 'plan-confirmed';
  const title = confirmed ? notice.retest ? 'Paper plan · retest confirmed' : 'Paper plan · close confirmed'
    : notice.kind === 'plan-retest' ? 'Paper plan · wait for retest' : 'Paper plan · invalidated';
  const levels = `Trigger above ₹${fmt(plan.trigger)} · maximum reference ₹${fmt(maximumReference(plan))}`;
  const explanation = confirmed
    ? `${netRewardRisk(plan, price).toFixed(2)}R after modeled costs at the candle close. Bid, ask and depth unavailable.`
    : notice.kind === 'plan-retest'
      ? 'Price exceeded the permitted entry level. Wait for a pullback and a completed close back above the trigger within the permitted range.'
      : 'A completed candle closed at or below the plan’s stop level before confirmation.';
  return {
    sym: plan.symbol, price: plan.trigger,
    text: `<b>${title}</b> · ${head(plan.symbol)}\n${ist(notice.bar.t + QUARTER)} close · ${notice.bar.v.toLocaleString('en-IN')} shares traded · ${levels}\n${explanation}`,
    row: { sym: plan.symbol, price, entry: confirmed ? price : undefined, stop: plan.stop, target: plan.target },
  };
}

function formatStockAlerts(title: string, cards: AlertRec[]) {
  const levels = cards.flatMap(card => card.row ? [card.row] : []);
  const table = tradeTables(levels);
  return [title, table && '<b>Paper trade levels · INR</b>\n' + table, ...cards.map(card => card.text)]
    .filter(Boolean).join('\n\n');
}

const EVENT_STATE_KEY = 'stock-event-reminders';
async function eventAlerts(store: ReturnType<typeof getStore>, symbols: string[], today: string, at: string, dry: boolean) {
  const sent = (await store.get<Record<string, number>>(EVENT_STATE_KEY)) ?? {};
  const calendar = await loadEvents();
  const events = dueEvents(calendar, today, new Set(symbols), sent);
  const closes: Record<string, number | undefined> = {};
  for (const symbol of new Set(events.map(event => event.symbol))) {
    if (symbol === '*') continue;
    const bars = await getBars(symbol, '1d', '5d').catch(() => []);
    closes[symbol] = closedDaily(bars, Date.parse(at)).at(-1)?.c;
  }
  const alerts: AlertRec[] = events.map(event => ({
    at, sym: event.symbol === '*' ? 'MARKET' : event.symbol, price: closes[event.symbol], kind: 'pre-event', delivered: false,
    text: `<b>Pre-event watch · ${esc(event.symbol === '*' ? 'Market' : event.symbol)}</b>\n${esc(event.name)} · starts ${event.date} IST\nScheduled event risk · direction open. <a href="${esc(event.source).replace(/"/g, '&quot;')}">Source</a>`,
  }));
  if (alerts.length && !dry && telegramConfigured()) {
    const delivery = await sendStockCards(alerts, matches => matches.map(alert => alert.text).join('\n\n'));
    for (const alert of delivery.delivered) alert.delivered = true;
    const liveIds = new Set(calendar.map(event => event.id));
    const next = Object.fromEntries(Object.entries(sent).filter(([id]) => liveIds.has(id)));
    for (const event of events) next[event.id] = Date.parse(at);
    await store.set(EVENT_STATE_KEY, next);
  }
  return alerts;
}

async function pool<T, R>(items: T[], size: number, fn: (x: T) => Promise<R>): Promise<R[]> {
  const out: R[] = []; let i = 0;
  await Promise.all(Array.from({ length: Math.min(size, items.length) }, async () => {
    while (i < items.length) { const k = i++; out[k] = await fn(items[k]); }
  }));
  return out;
}

export type RunOptions = { dry?: boolean; now?: number };

export async function runAlerts({ dry = false, now = Date.now() }: RunOptions = {}) {
  const store = getStore();
  const state = (await store.get<AlertState>(STATE_KEY)) ?? emptyState();
  const seeding = state.checked == null;      // first ever run: record labels, do not flood
  const today = istDate(now), discovery = readDiscovery();
  const monitored = watchList(discovery);
  const lists = loadPlans(today, discovery);
  const plans = [...lists.pinned, ...lists.discovered.filter(plan => !process.env.ALERT_STOCKS || monitored.includes(plan.symbol))];
  const bySymbol = new Map(plans.map(plan => [plan.symbol, plan]));
  const names = [...new Set([...monitored, ...bySymbol.keys()])];
  // personal watchlist names outside the shared universe: scanned for breaks / strong signals, sent only to their watchers
  const watch = await loadWatch().catch(() => null);
  const extras = watch ? watchedSyms(watch).filter(s => !names.includes(s)).slice(0, MAX_EXTRA) : [];
  for (const s of extras) if (watch?.names[s] && !NAMES[s]) NAMES[s] = watch.names[s];   // so alert cards show the company name
  const skipped: string[] = [];
  const found: AlertRec[] = [];
  const labels: Record<string, string> = {};
  const nextBreaks = { ...state.breaks };
  const nextCandles = { ...state.candles };
  const nextPlans: Record<string, PlanState> = {};
  for (const [symbol, old] of Object.entries(state.paperPlans ?? {})) {
    if (bySymbol.has(symbol)) nextPlans[symbol] = old;
  }
  const at = new Date(now).toISOString();
  let newest = 0;
  const m15map: Record<string, Bar[]> = {};   // 15m bars of watched stocks, for the personal triggers
  const watchedAll = watch ? watchedSyms(watch) : [];

  // daily setups: once per IST day, from closed daily bars (runs pre-market so they arrive before the open)
  const events = await eventAlerts(store, names, today, at, dry).catch(error => {
    skipped.push('event reminders: ' + (error as Error).message);
    return [];
  });
  let setups = state.setupDay === today ? (state.setups ?? []) : null;
  let setupCards: (StockCard & { dir: Setup["dir"]; cheap: boolean })[] = [];
  if (!setups) {
    const nifty = await getBars('NIFTY', '1d', '1y').then(d => closedDaily(d, now)).catch(() => null);
    const got: Setup[] = [];
    await pool(names, 5, async sym => {
      try { const d = closedDaily(await getBars(sym, '1d', '1y'), now); const x = setupCheck(sym, d, nifty); if (x) got.push(x); }
      catch { /* counted in the intraday loop */ }
    });
    got.sort((a, b) => b.points - a.points || a.dist - b.dist);
    // strongest 8 overall (the replay found ~10 a day, too many to act on) plus up to 6 more priced under ₹500
    const top = got.slice(0, 8), cheap = got.filter(x => x.close < 500 && !top.includes(x)).slice(0, 6);
    setups = [...top, ...cheap].map(x => ({ sym: x.sym, dir: x.dir, level: x.level, invalid: x.invalid }));
    setupCards = [...top, ...cheap].map(x => ({
      sym: x.sym, price: x.close, dir: x.dir, cheap: cheap.includes(x), text: setupText(x, now),
    }));
  }
  const intraday = (now + 5.5 * 3600e3) % 864e5 >= (9 * 60 + 20) * 60e3;

  if (intraday) await pool([...names, ...extras], 5, async sym => {
    try {
      const [hourly, quarter] = await Promise.allSettled([
        getBars(sym, '60m', '60d'), getBars(sym, '15m', INDEXES.has(sym) ? '5d' : '1mo'),
      ]);
      if (quarter.status === 'rejected') throw quarter.reason;
      const m15 = quarter.value;
      const h1 = hourly.status === 'fulfilled' ? hourly.value : [];
      const planned = bySymbol.get(sym);
      if (planned) {
        const key = [lists.source, planned.symbol, planned.trigger, planned.stop, planned.target].join('|');
        const result = advancePlan(planned, m15, now, key, nextPlans[sym]);
        if (result.state.last !== undefined) nextPlans[sym] = result.state;
        if (result.notice)
          found.push({ at, ...planCard(planned, result.notice), kind: result.notice.kind, delivered: false });
      }
      if (!INDEXES.has(sym)) {
        const candle = advanceCandle(m15, now, state.candles?.[sym], seeding);
        nextCandles[sym] = candle.state;
        if (candle.notice)
          found.push({ at, ...candleCard(sym, candle.notice), kind: candle.notice.kind, delivered: false });
      }
      newest = Math.max(newest, m15.length ? m15[m15.length - 1].t : 0);
      if (watchedAll.includes(sym)) m15map[sym] = m15;
      const s = strongCheck(sym, h1, now);
      if (s) {
        labels[sym] = s.label;
        if (s.label.startsWith('Strong') && s.label !== state.last[sym] && !seeding)
          found.push({ at, sym, price: s.close, kind: 'signal', text: strongText(s), delivered: false });
      } else skipped.push(`${sym}: too few 1h candles`);
      const su = setups!.find(x => x.sym === sym && !x.triggered);
      if (su) {
        const c = closedBars(m15, QUARTER, now), k = c.length - 1;
        if (k > 26 && istDate(c[k].t) === today) {
          const up = su.dir === 'up', cl = c[k].c;
          const av = c.slice(k - 26, k).reduce((s2, r) => s2 + r.v, 0) / 26, vx = av ? c[k].v / av : 0;
          if (up ? cl > su.level * 1.002 : cl < su.level * 0.998) {
            su.triggered = true;
            if (!seeding) found.push({ at, sym, price: cl, kind: 'break', text: triggerText(su, cl, vx, now), delivered: false });
          }
        }
      }
      const b = breakCheck(sym, m15, now);
      if (b && !seeding) {
        const prev = state.breaks[sym];
        if (!(prev && prev.dir === b.dir && now - Date.parse(prev.at) < COOLDOWN)) {
          found.push({ at, sym, price: b.close, kind: 'break', text: breakText(b), delivered: false });
          nextBreaks[sym] = { dir: b.dir, at };
        }
      }
    } catch (e) {
      skipped.push(`${sym}: ${e instanceof UpstreamError && e.code === 'not_listed' ? 'not listed' : (e as Error).message}`);
    }
  });
  found.sort((a, b) => a.sym.localeCompare(b.sym));

  const stale = intraday && (newest === 0 || now - newest > 45 * 60e3);   // no fresh 15m bar: holiday, or Yahoo is lagging
  if (setupCards.length && telegramConfigured() && !dry && !stale) {
    await sendStockCards(setupCards, cards => {
      const ups = cards.filter(card => card.dir === 'up').length;
      const main = cards.filter(card => !card.cheap).map(card => card.text);
      const lowPrice = cards.filter(card => card.cheap).map(card => card.text);
      const header = `<b>🎯 Setups to watch · ${today}</b>\n${cards.length - ups} PUT watch, ${ups} CALL watch. Wait for the trigger.`;
      const blocks = lowPrice.length ? [...main, '<b>Under ₹500</b>', ...lowPrice] : main;
      return [header, ...blocks, '<i>Pattern-based alerts. Options can lose the full premium.</i>'].join('\n\n');
    });
  }
  const shared = found.filter(f => !extras.includes(f.sym)), personal = found.filter(f => extras.includes(f.sym));
  if (shared.length && telegramConfigured() && !dry && !stale) {
    const result = await sendStockCards(shared, cards => formatStockAlerts(`<b>Stock alerts · ${ist(now)}</b>`, cards));
    for (const card of result.delivered) card.delivered = true;
  }
  if (personal.length && watch && telegramConfigured() && !dry && !stale) {
    const filters = await loadAlertFilters();
    for (const [id, syms] of Object.entries(watch.users)) {
      const mine = personal.filter(card => syms.includes(card.sym) && matchesFilter(card, filters[id]));
      if (!mine.length) continue;
      const result = await sendTo(id, formatStockAlerts(`<b>Your watchlist · ${ist(now)}</b>`, mine)).catch(() => null);
      if (result?.ok) for (const card of mine) card.delivered = true;
    }
  }
  // personal triggers on every watched stock (day moves, 20-day / 52-week breaks, 200-day cross), only to that stock's watchers
  let personalSent = 0;
  if (intraday && watch && Object.keys(m15map).length && telegramConfigured() && !dry && !stale) {
    const msgs = await personalTriggers(watch, m15map, now).catch(e => { skipped.push(`personal triggers: ${(e as Error).message}`); return {} as Record<string, string>; });
    for (const [id, body] of Object.entries(msgs)) {
      const r = await sendTo(id, `<b>⭐ Your stocks · ${ist(now)}</b>\n\n${body}\n\n<i>Price triggers on stocks you follow, not advice. /check NAME for the full card.</i>`).catch(() => null);
      if (r?.ok) personalSent++;
    }
  }

  if (!dry && !stale) {
    await store.set(STATE_KEY, {
      last: { ...state.last, ...labels },
      breaks: nextBreaks,
      recent: [...events, ...found, ...state.recent].slice(0, 40),
      candles: nextCandles,
      paperPlans: nextPlans,
      checked: at,
      setupDay: today,
      setups: setups!,
    } satisfies AlertState);
  }
  return { checkedAt: at, setups: setups!.map(x => `${x.dir === 'up' ? 'CALL' : 'PUT'} ${x.sym} @${x.level.toFixed(2)}${x.triggered ? ' (triggered)' : ''}`), seeded: seeding, dry, stale, stocks: names.length + extras.length, extras, personalSent, storage: store.kind, telegram: telegramConfigured(), alerts: [...events, ...found], skipped };
}
