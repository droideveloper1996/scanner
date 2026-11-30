import { readFile } from 'node:fs/promises';

export type CalendarEvent = { id: string; date: string; symbol: string; name: string; source: string };

function validDate(date: string) {
  const time = Date.parse(date);
  return Number.isFinite(time) && new Date(time).toISOString().slice(0, 10) === date;
}

export async function loadEvents(): Promise<CalendarEvent[]> {
  const entries: unknown = JSON.parse(await readFile(new URL('../events.json', import.meta.url), 'utf8'));
  if (!Array.isArray(entries)) throw new Error('Expected an event list in stocks/events.json');
  const ids = new Set<string>();
  return entries.map((event, index) => {
    if (!event || typeof event !== 'object' || typeof event.id !== 'string' || !/^[\w-]{1,80}$/.test(event.id)
      || ids.has(event.id) || typeof event.date !== 'string' || !validDate(event.date)
      || typeof event.symbol !== 'string' || !/^(\*|[A-Z0-9&-]+)$/.test(event.symbol)
      || typeof event.name !== 'string' || !event.name.trim() || event.name.length > 160
      || typeof event.source !== 'string' || event.source.length > 500 || !/^https:\/\//.test(event.source)) {
      throw new Error(`Invalid event at index ${index} in stocks/events.json`);
    }
    ids.add(event.id);
    return event as CalendarEvent;
  });
}

export function dueEvents(events: CalendarEvent[], today: string, symbols: Set<string>, sent: Record<string, number>) {
  const now = Date.parse(today);
  return events.filter(event => {
    const days = (Date.parse(event.date) - now) / 86_400_000;
    return (event.symbol === '*' || symbols.has(event.symbol))
      && days >= 0 && days <= 2 && !Object.hasOwn(sent, event.id);
  });
}
