import type { History } from './types';

export type Source = { id: string; label: string; url: string; provider: string; as_of: string | null; fetched_at: string; stale: boolean };
export type Fact = { value: number; unit: string; start: string | null; end: string; filed: string; source_id: string; tag: string };
export type FiscalRow = { start: string; end: string; values: Record<string, Fact | number | null> };
export type FinancialData = {
  symbol: string; available: boolean; company?: { name: string; sic_description?: string; fiscal_year_end?: string; filings: { form: string; filed: string; period: string; url: string }[] };
  annual: FiscalRow[]; quarterly: FiscalRow[]; latest_shares?: Fact | null;
  valuation: { price: number | null; price_at: string | null; fiscal_end: string | null; shares_as_of: string | null; annual_pe: number | null; estimated_market_cap: number | null; price_to_annual_sales: number | null };
  stale?: boolean; fetched_at?: string;
};
export type ComparisonData = {
  symbols: string[]; period: string; aligned_start: number | null; aligned_end: number | null;
  rows: { symbol: string; name: string; price?: number; aligned_return_percent?: number; revenue?: number; revenue_growth_percent?: number; net_margin_percent?: number; annual_pe?: number; fiscal_end?: string }[];
  series: { symbol: string; points: { time: number; value: number }[] }[];
};
export type Evidence = { kind: 'financials' | 'technical' | 'comparison' | 'quote' | 'search' | 'job'; title: string; data: Record<string, unknown>; sources: Source[]; assumptions: string[]; warnings: string[] };
export type Trace = { name: string; arguments: Record<string, unknown>; status: 'running' | 'complete' | 'error'; error?: string; title?: string };
export type Answer = { summary: string; source_ids: string[]; assumptions: string[]; limitations: string[] };
export type Message = {
  id: string; role: 'user' | 'assistant'; created: string; text?: string; symbol?: string;
  status?: 'complete' | 'cancelled' | 'error'; answer?: Answer | null; error?: string;
  artifacts?: Evidence[]; sources?: Source[]; traces?: Trace[]; model?: string;
  usage?: { model_calls: number; tool_calls: number; input_tokens: number; output_tokens: number }; elapsed_seconds?: number;
};
export type Conversation = { id: string; title: string; created: string; updated: string; messages: Message[] };
export type AssistantStatus = { configured: boolean; model: string; sec_configured: boolean; permissions: string; tools: string[]; max_tool_calls: number; timeout_seconds: number };
export type TechnicalData = { symbol: string; range: string; history: History; summary: { price_return_percent: number | null; rsi14: number | null; macd_histogram: number | null } };
