import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { loadAlertFilters, matchesFilter } from '../src/alert-filters.ts';
import { handleMessage } from '../src/watch.ts';
import { getStore } from '../src/store.ts';
import { sendStockCards } from '../src/telegram.ts';
import { tradeTables } from '../src/trade-table.ts';

test('commands persist separate price and industry filters and route per chat', async t => {
  const directory = await mkdtemp(join(tmpdir(), 'alert-filters-'));
  const env = { DATA_DIR: directory, TELEGRAM_CHAT_ID: '123', TELEGRAM_BOT_TOKEN: 'test',
    TELEGRAM_API_BASE: 'https://mock-telegram.invalid', UPSTASH_REDIS_REST_URL: '', KV_REST_API_URL: '', VERCEL: '' };
  for (const [key, value] of Object.entries(env)) {
    const old = process.env[key];
    process.env[key] = value;
    t.after(() => { if (old === undefined) delete process.env[key]; else process.env[key] = old; });
  }
  t.after(() => rm(directory, { recursive: true, force: true }));
  const replies: string[] = [];
  const reply = async (_id: number, html: string) => { replies.push(html); };
  assert.equal(await handleMessage(123, '/filters price 100-500', reply), true);
  await handleMessage(123, '/filters industry Banking, IT', reply);
  await handleMessage(456, '/filters industry pharma', reply);
  await handleMessage(123, '/filters price 500 100', reply);
  assert.match(replies.at(-1)!, /lower price first/);
  const filters = await loadAlertFilters();
  assert.deepEqual(filters['123'], { price: { min: 100, max: 500 }, industries: ['Banking', 'IT'] });
  assert.equal(matchesFilter({ sym: 'MAHABANK', price: 100 }, filters['123']), true);
  assert.equal(matchesFilter({ sym: 'TCS', price: 500 }, filters['123']), true);
  assert.equal(matchesFilter({ sym: 'TCS', price: 500.01 }, filters['123']), false);
  assert.equal(matchesFilter({ sym: 'TCS' }, filters['123']), false);
  assert.equal(matchesFilter({ sym: 'NIFTY', price: 300 }, filters['123']), false);
  assert.equal(matchesFilter({ sym: 'MARKET' }, filters['123']), true);
  assert.equal(matchesFilter({ sym: 'SHUKRAMED', price: 90 }, filters['456']), true);
  await getStore().set('stock-telegram-subscribers', { ids: [456], cmds: 3, offset: 0 });
  const delivered: Record<string, string> = {};
  t.mock.method(globalThis, 'fetch', async (input: string, init: RequestInit) => {
    const url = new URL(input);
    assert.equal(url.host, 'mock-telegram.invalid');
    if (url.pathname.endsWith('/sendMessage')) {
      const body = JSON.parse(String(init.body));
      delivered[String(body.chat_id)] = body.text;
    }
    return Response.json({ ok: true, result: [] });
  });
  const notices = [{ sym: 'MAHABANK', price: 120, text: 'bank' }, { sym: 'SHUKRAMED', price: 90, text: 'pharma' },
    { sym: 'TRENT', price: 400, text: 'retail' }, { sym: 'MARKET', text: 'event' }];
  assert.equal((await sendStockCards(notices, cards => cards.map(card => card.text).join(', '))).sent, 2);
  assert.deepEqual(delivered, { '123': 'bank, event', '456': 'pharma, event' });
  await handleMessage(123, '/filters price off', reply);
  assert.deepEqual((await loadAlertFilters())['123'], { industries: ['Banking', 'IT'] });
  await handleMessage(123, '/filters reset', reply);
  assert.equal((await loadAlertFilters())['123'], undefined);
});

test('Telegram trade table prints missing values and escapes symbols', () => {
  const table = tradeTables([{ sym: 'M&M', price: 116, entry: 110, stop: 105, target: 120, exit: 116 },
    { sym: 'TRENT', price: 400, entry: 400, stop: 397 }]);
  assert.match(table, /<pre>Symbol\s+Price\s+Entry\s+SL\s+Target\s+Exit/);
  assert.match(table, /M&amp;M\s+116\.00\s+110\.00\s+105\.00\s+120\.00\s+116\.00/);
  assert.match(table, /TRENT\s+400\.00\s+400\.00\s+397\.00\s+—\s+—/);
});
