import type { Bar } from './types.ts';

export const QUARTER = 15 * 60_000;
const DAY = 24 * 60 * 60_000, IST_OFFSET = 330 * 60_000;
const OPEN = (9 * 60 + 15) * 60_000, CLOSE = (15 * 60 + 30) * 60_000;
const MIN_RVOL = 1.25, PRESSURE = 0.35;
const clock = (t: number) => (t + IST_OFFSET) % DAY;
export const sessionDate = (t: number) => new Date(t + IST_OFFSET).toISOString().slice(0, 10);

type Direction = 'buy' | 'sell';
type PaperPlan = { dir: Direction; signal: number; entry: number; stop: number; target: number };
export type CandleState = { last?: number; headDay?: string; heads?: Direction[]; active?: PaperPlan };
type Notice =
  | { kind: 'pre-momentum'; dir: Direction; bar: Bar; rvol: number; trigger: number; invalid: number }
  | { kind: 'paper-entry'; plan: PaperPlan; bar: Bar; rvol: number }
  | { kind: 'paper-exit'; plan: PaperPlan; time: number; price: number | null; reason: string; bar?: Bar };

export function completedRegularBars(bars: Bar[], now: number) {
  const unique = new Map<number, Bar>();
  for (const bar of bars) {
    const { t, o, h, l, c, v } = bar, slot = clock(t);
    if ([t, o, h, l, c, v].every(Number.isFinite) && t + QUARTER <= now
      && slot >= OPEN && slot < CLOSE && (slot - OPEN) % QUARTER === 0
      && 0 < l && l <= Math.min(o, c) && h >= Math.max(o, c) && v >= 0) {
      unique.set(t, bar);
    }
  }
  return [...unique.values()].sort((a, b) => a.t - b.t);
}

function relativeVolume(bar: Bar, earlier: Bar[]) {
  const samples = earlier.filter(prior => clock(prior.t) === clock(bar.t)).slice(-10).map(prior => prior.v).sort((a, b) => a - b);
  if (samples.length < 3) return null;
  const middle = Math.floor(samples.length / 2);
  const baseline = samples.length % 2 ? samples[middle] : (samples[middle - 1] + samples[middle]) / 2;
  return baseline > 0 ? bar.v / baseline : null;
}

function exitOn(plan: PaperPlan, bar: Bar): { price: number; reason: string } | undefined {
  const side = plan.dir === 'buy' ? 1 : -1;
  const low = side === 1 ? bar.l : -bar.h, high = side === 1 ? bar.h : -bar.l;
  if (side * bar.o <= side * plan.stop) return { price: bar.o, reason: 'stop gap' };
  if (side * bar.o >= side * plan.target) return { price: bar.o, reason: 'target gap' };
  if (low <= side * plan.stop) return { price: plan.stop, reason: 'stop' };
  if (high >= side * plan.target) return { price: plan.target, reason: 'target' };
  if (clock(bar.t) === CLOSE - QUARTER) return { price: bar.c, reason: 'session close' };
}

export function advanceCandle(raw: Bar[], now: number, previousState: CandleState = {}, seed = false): { state: CandleState; notice?: Notice } {
  const state = { ...previousState };
  const closed = completedRegularBars(raw, now);
  const bar = closed.at(-1), prev = closed.at(-2);
  if (!bar || bar.t <= (state.last ?? 0)) return { state };

  if (state.active) {
    const plan = state.active;
    const session = sessionDate(plan.signal);
    for (const next of closed) {
      if (next.t <= (state.last ?? plan.signal)) continue;
      if (sessionDate(next.t) !== session || next.t !== (state.last ?? plan.signal) + QUARTER) break;
      state.last = next.t;
      const exit = exitOn(plan, next);
      if (exit) {
        delete state.active;
        // Also consume any later candles seen in this run. An exit alert takes priority.
        state.last = bar.t;
        return { state, notice: { kind: 'paper-exit', plan, time: next.t, bar: next, ...exit } };
      }
    }
    if (sessionDate(now) !== session) {
      delete state.active;
      state.last = bar.t;
      return { state, notice: { kind: 'paper-exit', plan, time: now, price: null, reason: 'exit unobserved after missing session data' } };
    }
    return { state };
  }

  state.last = bar.t;
  // Newly confirmed entries get at least one full candle before the session closes.
  if (seed || !prev || bar.t - prev.t !== QUARTER || sessionDate(bar.t) !== sessionDate(now)
      || now - (bar.t + QUARTER) > QUARTER || clock(bar.t) >= CLOSE - QUARTER) return { state };

  const span = bar.h - bar.l;
  const score = span ? (2 * (2 * bar.c - bar.h - bar.l) + bar.c - bar.o) / (3 * span) : 0;
  const dir = score >= PRESSURE ? 'buy' : score <= -PRESSURE ? 'sell' : undefined;
  const rvol = relativeVolume(bar, closed.slice(0, -1));
  if (!dir || rvol === null || rvol < MIN_RVOL) return { state };
  const up = dir === 'buy';
  const trigger = up ? prev.h : prev.l, invalid = up ? bar.l : bar.h;
  if (up ? bar.c > trigger : bar.c < trigger) {
    const target = bar.c + 2 * (bar.c - invalid);
    if (target <= 0) return { state };
    const plan = { dir, signal: bar.t, entry: bar.c, stop: invalid, target };
    state.active = plan;
    return { state, notice: { kind: 'paper-entry', plan, bar, rvol } };
  }
  const proximity = Math.abs(bar.c - trigger);
  if (proximity > (prev.h - prev.l) * 0.25 || !(up ? bar.c > prev.c : bar.c < prev.c)) return { state };
  const day = sessionDate(bar.t);
  const heads = state.headDay === day ? (state.heads ?? []) : [];
  if (heads.includes(dir)) return { state };
  state.headDay = day;
  state.heads = [...heads, dir];
  return { state, notice: { kind: 'pre-momentum', dir, bar, rvol, trigger, invalid } };
}
