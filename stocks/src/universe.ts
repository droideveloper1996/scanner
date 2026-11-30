import { readFileSync } from 'node:fs';

/** NSE names the scanner watches (same list as the Markets Desk Levels page). Set ALERT_STOCKS="RELIANCE,TCS" to change. */
export const NAMES: Record<string, string> = {
  NIFTY: 'Nifty 50', BANKNIFTY: 'Bank Nifty', RELIANCE: 'Reliance Industries', HDFCBANK: 'HDFC Bank', ICICIBANK: 'ICICI Bank', INFY: 'Infosys',
  TCS: 'Tata Consultancy Services', SBIN: 'State Bank of India', BHARTIARTL: 'Bharti Airtel', ITC: 'ITC', LT: 'Larsen & Toubro', AXISBANK: 'Axis Bank',
  BAJFINANCE: 'Bajaj Finance', MARUTI: 'Maruti Suzuki', SUNPHARMA: 'Sun Pharma', TITAN: 'Titan Company', HINDUNILVR: 'Hindustan Unilever', 'M&M': 'Mahindra & Mahindra',
  NTPC: 'NTPC', ADANIPORTS: 'Adani Ports', BEL: 'Bharat Electronics', TATASTEEL: 'Tata Steel', WAAREEENER: 'Waaree Energies', PREMIERENE: 'Premier Energies',
  SUZLON: 'Suzlon Energy', NETWEB: 'Netweb Technologies', PERSISTENT: 'Persistent Systems', KPITTECH: 'KPIT Technologies', HCLTECH: 'HCL Technologies',
  HEROMOTOCO: 'Hero MotoCorp', JAMNAAUTO: 'Jamna Auto', CASTROLIND: 'Castrol India', KOTAKBANK: 'Kotak Mahindra Bank', GLAND: 'Gland Pharma',
  LGEINDIA: 'LG Electronics India', MEESHO: 'Meesho', AETHER: 'Aether Industries', GPPL: 'Gujarat Pipavav Port', HAL: 'Hindustan Aeronautics',
  GREAVESCOT: 'Greaves Cotton', TRENT: 'Trent', SHUKRAMED: 'Shukra Medtech',
  MILKYMIST: 'Milky Mist Dairy Food', MAHABANK: 'Bank of Maharashtra',
  SYNCOMF: 'Syncom Formulations', GRAUWEIL: 'Grauer & Weil', INDHOTEL: 'Indian Hotels', SWIGGY: 'Swiggy',
};
/** Liquid NSE names that usually trade under ₹500 (Abhishek, 24 Oct 2026). The price filter is applied live, so names that cross ₹500 drop out of the under-₹500 section on their own. */
export const UNDER500: Record<string, string> = {
  ONGC: 'ONGC', COALINDIA: 'Coal India', POWERGRID: 'Power Grid', IOC: 'Indian Oil', BPCL: 'BPCL', GAIL: 'GAIL', SAIL: 'SAIL', NMDC: 'NMDC',
  BHEL: 'BHEL', PNB: 'Punjab National Bank', BANKBARODA: 'Bank of Baroda', CANBK: 'Canara Bank', UNIONBANK: 'Union Bank', IDFCFIRSTB: 'IDFC First Bank',
  FEDERALBNK: 'Federal Bank', YESBANK: 'Yes Bank', BANDHANBNK: 'Bandhan Bank', IRFC: 'IRFC', RVNL: 'RVNL', NHPC: 'NHPC', SJVN: 'SJVN', IREDA: 'IREDA',
  HUDCO: 'HUDCO', RECLTD: 'REC', PFC: 'Power Finance Corp', ETERNAL: 'Eternal (Zomato)', NYKAA: 'Nykaa', IDEA: 'Vodafone Idea', TATAPOWER: 'Tata Power',
  ADANIPOWER: 'Adani Power', VEDL: 'Vedanta', ASHOKLEY: 'Ashok Leyland', MOTHERSON: 'Samvardhana Motherson', BIOCON: 'Biocon', WIPRO: 'Wipro',
  JIOFIN: 'Jio Financial', GMRAIRPORT: 'GMR Airports', NBCC: 'NBCC', NATIONALUM: 'NALCO', HINDCOPPER: 'Hindustan Copper', IEX: 'IEX', TRIDENT: 'Trident',
};
Object.assign(NAMES, UNDER500);
export const INDEXES = new Set(['NIFTY', 'BANKNIFTY']);
export function discoverySymbols(report: unknown, now = Date.now()): string[] {
  if (!report || typeof report !== 'object' || !('date' in report) || typeof report.date !== 'string'
      || !('intraday_symbols' in report) || !Array.isArray(report.intraday_symbols)) return [];
  const today = new Date(now + 330 * 60_000).toISOString().slice(0, 10);
  const age = (Date.parse(today) - Date.parse(report.date)) / 86_400_000;
  if (!Number.isFinite(age) || age < 0 || age > 7) return [];
  return [...new Set(report.intraday_symbols.filter(
    (symbol): symbol is string => typeof symbol === 'string' && /^[A-Z0-9&-]{1,20}$/.test(symbol),
  ))].slice(0, 8);
}

export function readDiscovery(): unknown {
  try {
    const report = process.env.NSE_DISCOVERY_REPORT || new URL('../nse-paper/data/discovery/latest.json', import.meta.url);
    return JSON.parse(readFileSync(report, 'utf8'));
  } catch { return null; }
}

export function watchList(report = readDiscovery()): string[] {
  const configured = process.env.ALERT_STOCKS;
  if (configured) return [...new Set(configured.split(',').map(symbol => symbol.trim().toUpperCase()).filter(Boolean))].slice(0, 120);
  return [...new Set([...Object.keys(NAMES), ...discoverySymbols(report)])].slice(0, 120);
}
