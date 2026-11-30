import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { runAlerts, STATE_KEY } from '../src/alerts.ts';
import { getStore } from '../src/store.ts';

test('the runner sends the pinned plan as a paper table after a completed candle', async t => {
  const directory = await mkdtemp(join(tmpdir(), 'plan-delivery-'));
  const env = { DATA_DIR: directory, TELEGRAM_CHAT_ID: '123', TELEGRAM_BOT_TOKEN: 'test',
    YAHOO_API_BASE: 'https://mock-yahoo.invalid', TELEGRAM_API_BASE: 'https://mock-telegram.invalid',
    ALERT_STOCKS: 'IDFCFIRSTB', UPSTASH_REDIS_REST_URL: '', KV_REST_API_URL: '', VERCEL: '' };
  for (const [key, value] of Object.entries(env)) {
    const old = process.env[key];
    process.env[key] = value;
    t.after(() => { if (old === undefined) delete process.env[key]; else process.env[key] = old; });
  }
  t.after(() => rm(directory, { recursive: true, force: true }));
  const at = (clock: string) => Date.parse('2026-12-01T' + clock + ':00+05:30');
  const posted: string[] = [];
  t.mock.method(globalThis, 'fetch', async (input: string, init: RequestInit) => {
    const url = new URL(input);
    if (url.host === 'mock-telegram.invalid') {
      if (url.pathname.endsWith('/sendMessage')) posted.push(JSON.parse(String(init.body)).text);
      return Response.json({ ok: true, result: [] });
    }
    assert.equal(url.host, 'mock-yahoo.invalid');
    const include = url.pathname.endsWith('/IDFCFIRSTB.NS') && url.searchParams.get('interval') === '15m';
    const timestamp = include ? [at('09:15') / 1000, at('09:30') / 1000] : [];
    const quote = include ? { open: [88.50, 88.80], high: [89.20, 89.20], low: [88.40, 88.70],
      close: [88.80, 89.05], volume: [10000, 12000] } : { open: [], high: [], low: [], close: [], volume: [] };
    return Response.json({ chart: { result: [{ timestamp, indicators: { quote: [quote] } }] } });
  });
  const store = getStore();
  await store.set(STATE_KEY, { last: {}, breaks: {}, recent: [], checked: 'seeded', setupDay: '2026-12-01', setups: [] });
  await store.set('stock-event-reminders', { 'rbi-mpc-2026-12': 1 });
  assert.equal((await runAlerts({ now: at('09:44') })).alerts.length, 0);
  const dry = await runAlerts({ now: at('09:45'), dry: true });
  assert.equal(dry.alerts[0].kind, 'plan-confirmed');
  assert.equal(posted.length, 0);
  const sent = await runAlerts({ now: at('09:45') });
  assert.equal(sent.alerts[0].delivered, true);
  assert.match(posted[0], /IDFCFIRSTB\s+89\.05\s+89\.05\s+87\.01\s+92\.95\s+—/);
  assert.match(posted[0], /Bid, ask and depth unavailable/);
  assert.equal((await runAlerts({ now: at('09:50') })).alerts.length, 0);
  assert.equal(posted.length, 1);
});
