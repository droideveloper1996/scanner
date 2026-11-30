import { test } from 'node:test';
import assert from 'node:assert/strict';
import { advancePlan, loadPlans, maximumReference, netRewardRisk } from '../src/plan-alerts.ts';
import type { Bar } from '../src/types.ts';

const plan = { symbol: 'IDFCFIRSTB', trigger: 88.99, stop: 87.01, target: 92.95 };
const at = (clock: string, day = '2026-12-01') => Date.parse(day + 'T' + clock + ':00+05:30');
const candle = (clock: string, o: number, h: number, l: number, c: number): Bar => ({ t: at(clock), o, h, l, c, v: 1000 });

test('waits for a completed close, ignoring a trigger wick', () => {
  const bars = [candle('09:15', 88.50, 89.20, 88.40, 88.80), candle('09:30', 88.80, 89.20, 88.70, 89.05)];
  const early = advancePlan(plan, bars, at('09:44'), 'plan');
  assert.equal(early.notice, undefined);
  const closed = advancePlan(plan, bars, at('09:45'), 'plan', early.state);
  assert.equal(closed.notice?.kind, 'plan-confirmed');
  assert.equal(closed.notice?.retest, false);
  assert.equal(advancePlan(plan, bars, at('09:50'), 'plan', closed.state).notice, undefined);
});

test('rejects an expensive gap and confirms only a later eligible retest', () => {
  const gap = candle('09:15', 90.40, 90.70, 90.00, 90.40);
  const noPullback = candle('09:30', 90.40, 90.50, 89.60, 89.70);
  const retest = candle('09:45', 89.70, 89.80, 89.02, 89.15);
  const first = advancePlan(plan, [gap], at('09:30'), 'plan');
  assert.equal(first.notice?.kind, 'plan-retest');
  const stillWaiting = advancePlan(plan, [gap, noPullback], at('09:45'), 'plan', first.state);
  assert.equal(stillWaiting.notice, undefined);
  const reclaim = advancePlan(plan, [gap, noPullback, retest], at('10:00'), 'plan', stillWaiting.state);
  assert.equal(reclaim.notice?.kind, 'plan-confirmed');
  assert.equal(reclaim.notice?.retest, true);
  assert.ok(netRewardRisk(plan, retest.c) >= 1.5);
  assert.ok(netRewardRisk(plan, gap.c) < 1.5);
});

test('invalidated plans do not re-arm and stale candles do not send new entries', () => {
  const fail = candle('09:15', 88.00, 88.10, 86.90, 87.00);
  const crossed = candle('09:30', 88.90, 89.30, 88.80, 89.05);
  const state = advancePlan(plan, [fail], at('09:30'), 'plan');
  assert.equal(state.notice?.kind, 'plan-invalid');
  assert.equal(advancePlan(plan, [fail, crossed], at('09:45'), 'plan', state.state).notice, undefined);
  assert.equal(advancePlan(plan, [crossed], at('11:00'), 'plan').notice, undefined);
});

test('retains the three original plans and accepts the five higher-price plans', () => {
  const pinned = loadPlans('2026-12-01', null).pinned;
  assert.deepEqual(pinned.slice(0, 3).map(item => item.symbol), ['IDFCFIRSTB', 'VMM', 'PWL']);
  assert.equal(pinned.length, 8);
  assert.ok(pinned.slice(3).every(item => item.trigger >= 150));
  assert.ok(maximumReference(pinned.at(-1)!) > 2500);
  assert.ok(pinned.every(item => maximumReference(item) > item.trigger));
  assert.equal(loadPlans('2026-12-02', { date: '2026-12-01', paper_plans: [plan] }).discovered.length, 1);
  assert.equal(loadPlans('2026-12-02', { date: '2026-11-01', paper_plans: [plan] }).discovered.length, 0);
});

test('a plan never sends an entry after the regular close', () => {
  const last = candle('15:15', 88.95, 89.30, 88.90, 89.05);
  assert.equal(advancePlan(plan, [last], at('15:30'), 'plan').notice, undefined);
});
