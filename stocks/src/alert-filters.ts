import { getStore } from './store.ts';
import { INDEXES } from './universe.ts';

const groups: Record<string, string> = {
  Banking: 'HDFCBANK ICICIBANK SBIN AXISBANK KOTAKBANK PNB BANKBARODA CANBK UNIONBANK IDFCFIRSTB FEDERALBNK YESBANK BANDHANBNK MAHABANK',
  Financials: 'BAJFINANCE HUDCO RECLTD PFC IREDA JIOFIN IRFC',
  IT: 'INFY TCS HCLTECH WIPRO PERSISTENT KPITTECH NETWEB',
  Pharma: 'SUNPHARMA GLAND BIOCON DRREDDY CIPLA SYNCOMF SHUKRAMED',
  Auto: 'MARUTI M&M HEROMOTOCO JAMNAAUTO MOTHERSON TMPV TMCV EICHERMOT GREAVESCOT',
  Energy: 'RELIANCE ONGC COALINDIA IOC BPCL GAIL CASTROLIND',
  Power: 'NTPC POWERGRID NHPC SJVN TATAPOWER ADANIPOWER IEX',
  Industrials: 'LT BEL HAL BHEL WAAREEENER PREMIERENE SUZLON',
  Metals: 'TATASTEEL SAIL NMDC VEDL NATIONALUM HINDCOPPER JSWSTEEL HINDALCO',
  Infrastructure: 'ADANIPORTS GPPL GMRAIRPORT RVNL IRB NBCC',
  Consumer: 'ITC TITAN HINDUNILVR SWIGGY MEESHO ETERNAL NYKAA LGEINDIA INDHOTEL TRIDENT TRENT MILKYMIST',
  Telecom: 'BHARTIARTL IDEA',
  Chemicals: 'AETHER GRAUWEIL',
  Cement: 'ULTRACEMCO',
};
// Local screening categories. A name outside this map has no industry classification.
const industries = new Map(Object.entries(groups).flatMap(([group, symbols]) =>
  symbols.split(' ').map(symbol => [symbol, group] as const)));
const canonical = new Map(Object.keys(groups).map(name => [name.toLowerCase(), name]));
const aliases: Record<string, string> = { tech: 'IT', technology: 'IT', banks: 'Banking', healthcare: 'Pharma', automobiles: 'Auto' };
const KEY = 'stock-alert-filters';
export type Filters = { price?: { min: number; max: number }; industries?: string[] };
export type FilterBook = Record<string, Filters>;
export type StockCard = { sym: string; price?: number; text: string };
export const loadAlertFilters = async () => (await getStore().get<FilterBook>(KEY)) ?? {};

export function matchesFilter(card: Pick<StockCard, 'sym' | 'price'>, filters?: Filters) {
  if (card.sym === 'MARKET' || (!filters?.price && !filters?.industries?.length)) return true;
  if (INDEXES.has(card.sym)) return false;
  if (filters.price) {
    const { min, max } = filters.price;
    if (card.price === undefined || !Number.isFinite(card.price) || card.price < min || card.price > max) return false;
  }
  const industry = industries.get(card.sym);
  return !filters.industries?.length || (industry !== undefined && filters.industries.includes(industry));
}

const commands = '<code>/filters price 100 500</code> · price range in rupees\n' +
  '<code>/filters industry Banking, IT</code> · one or more industries\n' +
  '<code>/filters price off</code> or <code>/filters industry off</code> · clear one filter\n' +
  '<code>/filters reset</code> · clear both';
const options = 'Industries: ' + Object.keys(groups).join(', ') + '.';
const number = (value: number) => value.toLocaleString('en-IN', { maximumFractionDigits: 2 });

export async function updateFilters(chat: number, input: string) {
  const store = getStore(), book = await loadAlertFilters(), id = String(chat);
  const current = { ...(book[id] ?? {}) };
  const [, rawCommand = '', rawValue = ''] = input.trim().match(/^(\S*)(?:\s+([\s\S]*))?$/) ?? [];
  const command = rawCommand.toLowerCase(), value = rawValue.trim();
  if (command === 'industries' && !value) return options;
  if (command === 'reset' && !value) {
    delete current.price;
    delete current.industries;
  } else if (command === 'price') {
    if (value.toLowerCase() === 'off') delete current.price;
    else {
      const match = value.match(/^(\d+(?:\.\d{1,2})?)(?:\s*[-–]\s*|\s+)(\d+(?:\.\d{1,2})?)$/);
      if (!match) return 'Use <code>/filters price 100 500</code> or <code>/filters price off</code>.';
      const min = Number(match[1]), max = Number(match[2]);
      if (!Number.isFinite(max) || min > max) return 'Use a price range with the lower price first.';
      current.price = { min, max };
    }
  } else if (command === 'industry') {
    if (value.toLowerCase() === 'off') delete current.industries;
    else {
      const names = value.toLowerCase().split(',').map(name => name.trim())
        .map(name => canonical.get(name) ?? (Object.hasOwn(aliases, name) ? aliases[name] : undefined));
      if (names.some(name => !name)) return options + '\n\nUse <code>/filters industry Banking, IT</code>.';
      current.industries = [...new Set(names.filter((name): name is string => name !== undefined))];
    }
  } else if (command) return commands + '\n\n' + options;

  if (command) {
    if (current.price || current.industries?.length) book[id] = current;
    else delete book[id];
    await store.set(KEY, book);
  }
  return '<b>Your stock alert filters</b>\n' +
    'Price: ' + (current.price ? '₹' + number(current.price.min) + '–₹' + number(current.price.max) : 'Any') + '\n' +
    'Industry: ' + (current.industries?.join(', ') || 'Any') + '\n\n' + commands;
}
