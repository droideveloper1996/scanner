import { test } from 'node:test';
import assert from 'node:assert/strict';
import { advanceCandle } from '../src/candle-alerts.ts';
import { dueEvents } from '../src/events.ts';
import type { Bar } from '../src/types.ts';

const ts = (day: number, clock: string) => Date.parse(`2026-11-${day}T${clock}:00+05:30`);
const bar = (day: number, clock: string, o: number, h: number, l: number, c: number, v: number): Bar =>
  ({ t: ts(day, clock), o, h, l, c, v });
const baseline = [24, 25, 26].flatMap(day => ['09:30', '09:45'].map(clock => bar(day, clock, 100, 103, 99, 102, 100)));
const first = bar(30, '09:15', 100, 103, 99, 101, 100);
const early = bar(30, '09:30', 100, 103, 99, 102.8, 160);
const confirm = bar(30, '09:45', 102.8, 107, 102, 106, 150);
const start = [...baseline, first, early];

test('pre-momentum alerts once, completed follow-through creates an entry', () => {
  const pre = advanceCandle(start, ts(30, '09:46'));
  assert.equal(pre.notice?.kind, 'pre-momentum');
  assert.equal(advanceCandle(start, ts(30, '09:50'), pre.state).notice, undefined);
  assert.equal(advanceCandle([...start, confirm], ts(30, '09:54'), pre.state).notice, undefined);
  const entry = advanceCandle([...start, confirm], ts(30, '10:01'), pre.state);
  assert.equal(entry.notice?.kind, 'paper-entry');
  assert.equal(entry.state.active?.target, 114);
  assert.equal(entry.state.active?.stop, 102);
});

test('active long uses stop first on an ambiguous later candle and never replays it', () => {
  const entered = advanceCandle([...start, confirm], ts(30, '10:01'));
  const later = [...start, confirm, bar(30, '10:00', 106, 116, 100, 110, 200)];
  const exit = advanceCandle(later, ts(30, '10:16'), entered.state);
  assert.equal(exit.notice?.kind, 'paper-exit');
  if (exit.notice?.kind !== 'paper-exit') throw new Error('expected exit');
  assert.equal(exit.notice.reason, 'stop');
  assert.equal(exit.notice.price, 102);
  assert.equal(exit.state.active, undefined);
  assert.equal(advanceCandle(later, ts(30, '10:21'), exit.state).notice, undefined);
});

test('same-time volume and a recent completed bar are required', () => {
  assert.equal(advanceCandle([first, early, confirm], ts(30, '10:01')).notice, undefined);
  assert.equal(advanceCandle([...start, confirm], ts(30, '11:00')).notice, undefined);
});

test('event reminders only match the lead window and reject duplicates and unknown symbols', () => {
  const macro = { id: 'mpc', symbol: '*', date: '2026-12-02', name: 'RBI MPC', source: 'https://www.rbi.org.in/' };
  const stock = { ...macro, id: 'tcs', symbol: 'TCS' };
  const events = [macro, stock];
  assert.deepEqual(dueEvents(events, '2026-11-30', new Set(['INFY']), {}).map(x => x.id), ['mpc']);
  assert.deepEqual(dueEvents(events, '2026-12-01', new Set(['TCS']), { mpc: 1 }).map(x => x.id), ['tcs']);
  assert.deepEqual(dueEvents(events, '2026-12-03', new Set(['TCS']), {}), []);
});


test('short pressure uses an adverse gap exit', () => {
  const prep = bar(30, '09:30', 103, 104, 100, 100.3, 155);
  const below = bar(30, '09:45', 100.3, 101, 95, 96, 160);
  const history = [...baseline, first, prep, below];
  const entered = advanceCandle(history, ts(30, '10:01'));
  assert.equal(entered.state.active?.dir, 'sell');
  assert.equal(entered.state.active?.target, 86);
  const exit = advanceCandle([...history, bar(30, '10:00', 105, 109, 104, 107, 200)],
    ts(30, '10:16'), entered.state);
  if (exit.notice?.kind !== 'paper-exit') throw new Error('expected exit');
  assert.equal(exit.notice.reason, 'stop gap');
  assert.equal(exit.notice.price, 105);
});

test('paper plans expire at close and missing bars cannot manufacture an exit', () => {
  const entry = bar(30, '15:00', 103, 108, 102, 106, 150);
  const nearClose = { last: entry.t, active: { dir: 'buy' as const, signal: entry.t, entry: 106, stop: 102, target: 114 } };
  const last = bar(30, '15:15', 106, 108, 104, 105, 100);
  const exit = advanceCandle([entry, last], ts(30, '15:31'), nearClose);
  if (exit.notice?.kind !== 'paper-exit') throw new Error('expected exit');
  assert.equal(exit.notice.reason, 'session close');
  assert.equal(exit.notice.price, 105);
  const reopening = bar(1, '09:15', 106, 108, 104, 105, 100);
  reopening.t = Date.parse('2026-12-01T09:15:00+05:30');
  const unobserved = advanceCandle([entry, reopening], reopening.t + 900_000, nearClose);
  if (unobserved.notice?.kind !== 'paper-exit') throw new Error('expected exit');
  assert.equal(unobserved.notice.price, null);
});
