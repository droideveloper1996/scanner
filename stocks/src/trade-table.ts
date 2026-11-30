export type TradeRow = {
  sym: string;
  price?: number;
  entry?: number;
  stop?: number;
  target?: number;
  exit?: number | null;
};

const titles = ['Symbol', 'Price', 'Entry', 'SL', 'Target', 'Exit'];
const amount = (value?: number | null) => value == null ? '—' : value.toFixed(2);
const escape = (value: string) => value.replace(/[&<>]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[char]!);

export function tradeTables(rows: TradeRow[]) {
  const tables: string[] = [];
  for (let start = 0; start < rows.length; start += 24) {
    const cells = rows.slice(start, start + 24)
      .map(row => [row.sym, amount(row.price), amount(row.entry), amount(row.stop), amount(row.target), amount(row.exit)]);
    const widths = titles.map((title, index) => Math.max(title.length, ...cells.map(row => row[index].length)));
    const line = (row: string[]) => row.map((cell, index) => index === 0
      ? cell.padEnd(widths[index]) : cell.padStart(widths[index])).join('  ');
    const separator = widths.map(width => '─'.repeat(width)).join('  ');
    tables.push('<pre>' + escape([line(titles), separator, ...cells.map(line)].join('\n')) + '</pre>');
  }
  return tables.join('\n\n');
}
