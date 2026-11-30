import { test } from 'node:test';
import assert from 'node:assert/strict';
import { discoverySymbols } from '../src/universe.ts';

test('discovery accepts recent bounded ticker lists and rejects stale or future reports', () => {
  const now = Date.parse('2026-12-01T09:20:00+05:30');
  const report = { date: '2026-11-30', intraday_symbols: ['M&M', 'M&M', 'NEWCO', '../../BAD', 123] };
  assert.deepEqual(discoverySymbols(report, now), ['M&M', 'NEWCO']);
  assert.deepEqual(discoverySymbols({ ...report, date: '2026-11-20' }, now), []);
  assert.deepEqual(discoverySymbols({ ...report, date: '2026-12-02' }, now), []);
});
