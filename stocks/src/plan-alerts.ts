import { readFileSync } from 'node:fs';
import { completedRegularBars, QUARTER, sessionDate } from './candle-alerts.ts';
import type { Bar } from './types.ts';

export type WatchPlan = { symbol: string; trigger: number; stop: number; target: number; max_price?: number };
type Phase = 'watch' | 'retest' | 'confirmed' | 'invalid';
export type PlanState = { key: string; session: string; last?: number; phase: Phase };
export type PlanNotice = { kind: 'plan-retest' | 'plan-confirmed' | 'plan-invalid'; bar: Bar; retest: boolean };

const { round_trip_cost: COST, min_net_reward_risk: MIN_NET_R, max_entry_gap_r: MAX_GAP_R } =
  JSON.parse(readFileSync(new URL('../plan-rules.json', import.meta.url), 'utf8'));

export function netRewardRisk(plan: WatchPlan, price: number) {
  const cost = price * COST;
  return (plan.target - price - cost) / (price - plan.stop + cost);
}

export function maximumReference(plan: WatchPlan) {
  const rewardLimit = (plan.target + MIN_NET_R * plan.stop) / ((1 + MIN_NET_R) * (1 + COST));
  const gapLimit = plan.trigger + MAX_GAP_R * (plan.trigger - plan.stop);
  // Round down so the displayed amount is also acceptable.
  return Math.floor(Math.min(rewardLimit, gapLimit, plan.max_price ?? Infinity) * 100) / 100;
}

function validPlan(value: unknown): value is WatchPlan {
  if (!value || typeof value !== 'object') return false;
  const p = value as WatchPlan;
  return typeof p.symbol === 'string' && /^[A-Z0-9&-]{1,20}$/.test(p.symbol)
    && [p.trigger, p.stop, p.target].every(Number.isFinite)
    && 0 < p.stop && p.stop < p.trigger && p.trigger < p.target
    && (p.max_price === undefined || (Number.isFinite(p.max_price) && p.max_price > p.trigger))
    && maximumReference(p) > p.trigger;
}

export function loadPlans(today: string, report: unknown): { pinned: WatchPlan[]; discovered: WatchPlan[]; source: string } {
  let specified: unknown;
  try {
    const config = JSON.parse(readFileSync(new URL('../paper-plans.json', import.meta.url), 'utf8'));
    specified = config?.[today];
  } catch (error) {
    console.error('Pinned paper plans unavailable: ' + (error as Error).name);
  }
  if (Array.isArray(specified)) return { pinned: specified.filter(validPlan), discovered: [], source: today };
  const feed = report as { date?: unknown; paper_plans?: unknown };
  if (!feed || typeof feed.date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(feed.date)
      || !Array.isArray(feed.paper_plans)) return { pinned: [], discovered: [], source: '' };
  const age = (Date.parse(today) - Date.parse(feed.date)) / 86_400_000;
  return { pinned: [], discovered: age >= 1 && age <= 7 ? feed.paper_plans.filter(validPlan).slice(0, 8) : [], source: feed.date };
}

export function advancePlan(plan: WatchPlan, bars: Bar[], now: number, key: string, previous?: PlanState):
  { state: PlanState; notice?: PlanNotice } {
  const today = sessionDate(now);
  const state: PlanState = previous?.key === key ? { ...previous } : { key, session: today, phase: 'watch' };
  const marketClose = Date.parse(today + 'T15:30:00+05:30');
  if (state.session !== today || now >= marketClose || state.phase === 'confirmed' || state.phase === 'invalid') return { state };
  const completed = completedRegularBars(bars, now).filter(bar => sessionDate(bar.t) === today);
  const max = maximumReference(plan);
  let notice: PlanNotice | undefined;
  for (const bar of completed) {
    if (bar.t <= (state.last ?? 0)) continue;
    state.last = bar.t;
    const fresh = now - (bar.t + QUARTER) <= QUARTER;
    if (bar.c <= plan.stop) {
      state.phase = 'invalid';
      if (fresh) notice = { kind: 'plan-invalid', bar, retest: false };
      break;
    }
    const retest = state.phase === 'retest';
    if (retest) {
      const touched = bar.l <= plan.trigger * 1.0025;
      if (!touched) continue;
      // A close below the trigger leaves the setup waiting for a fresh reclaim.
      if (bar.c > plan.trigger && bar.c <= max && fresh) {
        state.phase = 'confirmed';
        notice = { kind: 'plan-confirmed', bar, retest: true };
        break;
      }
      continue;
    }
    if (bar.o > max || bar.c > max) {
      state.phase = 'retest';
      if (fresh) notice = { kind: 'plan-retest', bar, retest: false };
      continue;
    }
    if (bar.c > plan.trigger && fresh) {
      state.phase = 'confirmed';
      notice = { kind: 'plan-confirmed', bar, retest: false };
      break;
    }
  }
  return { state, notice };
}
