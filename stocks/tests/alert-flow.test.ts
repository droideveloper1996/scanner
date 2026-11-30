import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { runAlerts, STATE_KEY } from '../src/alerts.ts';
import { getStore } from '../src/store.ts';
import type { Bar } from '../src/types.ts';

test('runner delivers event, momentum, entry and exit once through the existing sender', async t => {
  const env = {
    DATA_DIR: await mkdtemp(join(tmpdir(), 'stock-alert-flow-')),
    TELEGRAM_API_BASE: 'https://mock-telegram.invalid',
    TELEGRAM_BOT_TOKEN: 'test-only',
    TELEGRAM_CHAT_ID: '123',
    ALERT_STOCKS: 'TCS',
    YAHOO_API_BASE: 'https://mock-yahoo.invalid',
    UPSTASH_REDIS_REST_URL: '', KV_REST_API_URL: '', VERCEL: '',
  };
  for (const [key, value] of Object.entries(env)) {
    const previous = process.env[key];
    process.env[key] = value;
    t.after(() => { if (previous === undefined) delete process.env[key]; else process.env[key] = previous; });
  }
  t.after(() => rm(env.DATA_DIR, { recursive: true, force: true }));
  const ts = (day: number, clock: string) => Date.parse(`2026-11-${day}T${clock}:00+05:30`);
  const candles: Bar[] = [24, 25, 26].flatMap(day => ['09:30', '09:45'].map(clock =>
    ({ t: ts(day, clock), o: 100, h: 103, l: 99, c: 102, v: 100 })));
  candles.push({ t: ts(30, '09:15'), o: 100, h: 103, l: 99, c: 101, v: 100 });
  candles.push({ t: ts(30, '09:30'), o: 100, h: 103, l: 99, c: 102.8, v: 160 });
  const posted: string[] = [];
  t.mock.method(globalThis, 'fetch', async (input: URL | string, init: RequestInit) => {
    const url = new URL(input);
    if (url.host === 'mock-telegram.invalid') {
      if (url.pathname.endsWith('/sendMessage')) posted.push(JSON.parse(String(init.body)).text);
      return Response.json({ ok: true, result: [] });
    }
    assert.equal(url.host, 'mock-yahoo.invalid');
    const isQuarter = url.searchParams.get('interval') === '15m';
    if (isQuarter) assert.equal(url.searchParams.get('range'), '1mo');
    const rows = isQuarter ? candles : [];
    return Response.json({ chart: { result: [{
      timestamp: rows.map(row => row.t / 1000),
      indicators: { quote: [{
        open: rows.map(row => row.o), high: rows.map(row => row.h),
        low: rows.map(row => row.l), close: rows.map(row => row.c), volume: rows.map(row => row.v),
      }] },
    }] } });
  });
  const store = getStore();
  await store.set(STATE_KEY, { last: {}, breaks: {}, recent: [], checked: 'seeded', setupDay: '2026-11-30', setups: [] });

  const dry = await runAlerts({ now: ts(30, '09:46'), dry: true });
  assert.deepEqual(dry.alerts.map(x => x.kind), ['pre-event', 'pre-momentum']);
  assert.deepEqual(posted, []);
  assert.equal(await store.get('stock-event-reminders'), null);

  const watch = await runAlerts({ now: ts(30, '09:46') });
  assert.deepEqual(watch.alerts.map(x => x.kind), ['pre-event', 'pre-momentum']);
  assert.equal(posted.length, 2);
  assert.match(posted[0], /RBI Monetary Policy Committee/);
  assert.match(posted[1], /Wait for a 15m close above ₹103.00/);
  assert.equal((await runAlerts({ now: ts(30, '09:51') })).alerts.length, 0);

  candles.push({ t: ts(30, '09:45'), o: 102.8, h: 107, l: 102, c: 106, v: 150 });
  assert.deepEqual((await runAlerts({ now: ts(30, '10:01') })).alerts.map(x => x.kind), ['paper-entry']);
  assert.match(posted.at(-1)!, /TCS\s+106\.00\s+106\.00\s+102\.00\s+114\.00\s+—/);
  candles.push({ t: ts(30, '10:00'), o: 106, h: 116, l: 100, c: 110, v: 200 });
  assert.deepEqual((await runAlerts({ now: ts(30, '10:16') })).alerts.map(x => x.kind), ['paper-exit']);
  assert.match(posted.at(-1)!, /TCS\s+110\.00\s+106\.00\s+102\.00\s+114\.00\s+102\.00/);
  assert.equal((await runAlerts({ now: ts(30, '10:21') })).alerts.length, 0);
  assert.equal(posted.length, 4);
});
