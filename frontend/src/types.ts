export type Asset = { symbol: string; name: string; exchange: string };
export type Snapshot = {
  symbol: string;
  price: number | null;
  timestamp: string | null;
  change: number | null;
  change_percent: number | null;
  previous_close: number | null;
  open: number | null;
  high: number | null;
  low: number | null;
  volume: number | null;
  session_date: string | null;
  bid: number | null;
  ask: number | null;
  quote_timestamp: string | null;
};
export type Bar = {
  time: number; open: number; high: number; low: number; close: number; volume: number;
  sma20: number | null; sma50: number | null; ema20: number | null;
  rsi: number | null; macd: number | null; signal: number | null; histogram: number | null;
};
export type History = {
  symbol: string; asset: Asset; range: string; timeframe: string; bars: Bar[];
  fetched_at: string; empty_reason: string | null; feed: string; adjustment: string;
};
export type StreamStatus = {
  state: string; message: string; last_event: string | null; symbols: string[];
  limit: number; configured?: boolean; catalog_stale?: boolean; catalog_error?: string;
};
export type Clock = { timestamp: string; is_open: boolean; next_open: string; next_close: string };
export type Watchlist = { symbols: string[]; assets: Asset[]; limit: number };
export type MarketEvent = {
  T: string; S: string; t: string; p?: number; bp?: number; ap?: number;
  o?: number; h?: number; l?: number; c?: number; v?: number;
};
