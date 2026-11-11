import { useEffect, useMemo, useRef, useState } from 'react';
import { Activity, ArrowUpRight, BarChart3, ExternalLink, FileText, Info } from 'lucide-react';
import { ColorType, createChart, LineSeries, type UTCTimestamp } from 'lightweight-charts';
import { MarketChart } from './MarketChart';
import { chartTheme, seriesPalette } from './chartTheme';
import type { ComparisonData, Evidence, Fact, FinancialData, FiscalRow, Source, TechnicalData } from './researchTypes';

const palette = seriesPalette;
export const formatNumber = (value: number | null | undefined, kind = 'number') => {
  if (value == null || !Number.isFinite(value)) return '—';
  if (kind === 'percent') return `${value.toFixed(2)}%`;
  if (kind === 'ratio') return `${value.toFixed(2)}×`;
  if (kind === 'price') return `$${value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  return `${kind === 'usd' ? '$' : ''}${Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 2 }).format(value)}`;
};
export const valueOf = (row: FiscalRow | undefined, key: string): number | null => {
  const value = row?.values[key];
  return typeof value === 'number' ? value : value?.value ?? null;
};

export function EvidenceChart({ series, percent = false, valueKind = 'usd' }: { series: { symbol: string; points: { time: number; value: number }[] }[]; percent?: boolean; valueKind?: string }) {
  const el = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!el.current || !series.some(s => s.points.length)) return;
    const chart = createChart(el.current, {
      autoSize: true, layout: { background: { type: ColorType.Solid, color: chartTheme.background }, textColor: chartTheme.text, fontFamily: 'DM Sans, Segoe UI, sans-serif', fontSize: 10, attributionLogo: true },
      grid: { horzLines: { color: chartTheme.grid }, vertLines: { visible: false } },
      crosshair: { vertLine: { color: chartTheme.crosshair, labelBackgroundColor: chartTheme.crosshairLabel }, horzLine: { color: chartTheme.crosshair, labelBackgroundColor: chartTheme.crosshairLabel } },
      timeScale: { borderVisible: false, rightOffset: 2 }, rightPriceScale: { borderVisible: false },
      localization: { priceFormatter: (value: number) => percent ? `${value.toFixed(1)}%` : formatNumber(value, valueKind) },
    });
    series.forEach((item, index) => {
      const line = chart.addSeries(LineSeries, { color: palette[index % palette.length], lineWidth: 2,
        priceLineVisible: false, lastValueVisible: true, title: item.symbol,
        priceFormat: { type: 'custom', formatter: (value: number) => percent ? `${value.toFixed(1)}%` : formatNumber(value, 'usd') } });
      line.setData(item.points.map(p => ({ ...p, time: p.time as UTCTimestamp })));
    });
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [series, percent, valueKind]);
  return <div className="evidence-chart" ref={el} aria-label={percent ? 'Interactive aligned stock price return chart' : 'Interactive evidence line chart'} />;
}

export function Sources({ sources }: { sources: Source[] }) {
  return sources.length ? <details className="source-list"><summary><FileText size={13} />{sources.length} source{sources.length === 1 ? '' : 's'} · reporting dates & provenance</summary>
    <div>{sources.map((s, i) => <a key={s.id} href={s.url} target="_blank" rel="noreferrer noopener"><span className="source-number">{i + 1}</span><span><b>{s.label}</b><small>{s.provider} · As of {s.as_of?.slice(0, 10) ?? 'not specified'} · Retrieved {s.fetched_at.slice(0, 16).replace('T', ' ')} UTC{s.stale ? ' · CACHED / REFRESH FAILED' : ''}</small></span><ExternalLink size={12} /></a>)}</div>
  </details> : null;
}

function Financials({ data, sources }: { data: FinancialData; sources: Source[] }) {
  const [statement, setStatement] = useState('income');
  const [metric, setMetric] = useState('revenue');
  const latest = data.annual[0];
  const rows = data.annual.slice(0, 4);
  const chart = useMemo(() => [{ symbol: metric === 'revenue' ? 'Revenue' : metric === 'net_income' ? 'Net income' : 'Operating cash flow', points: [...data.annual].reverse().flatMap(row => {
    const value = valueOf(row, metric);
    return value == null ? [] : [{ time: Date.parse(`${row.end}T12:00:00Z`) / 1000, value }];
  }) }], [data.annual, metric]);
  const fields = statement === 'income'
    ? [['revenue', 'Revenue', 'usd'], ['operating_income', 'Operating income', 'usd'], ['net_income', 'Net income', 'usd'], ['diluted_eps', 'Diluted EPS', 'price'], ['revenue_growth_percent', 'Revenue growth YoY', 'percent'], ['net_margin_percent', 'Net margin', 'percent']]
    : statement === 'balance' ? [['assets', 'Total assets', 'usd'], ['liabilities', 'Total liabilities', 'usd'], ['equity', 'Stockholders’ equity', 'usd'], ['cash', 'Cash & equivalents', 'usd']]
    : [['operating_cash_flow', 'Operating cash flow', 'usd'], ['capex', 'PP&E purchases', 'usd'], ['free_cash_flow', 'Free cash flow', 'usd']];
  const renderFact = (row: FiscalRow, key: string, kind: string) => {
    const fact = row.values[key];
    const text = formatNumber(valueOf(row, key), kind);
    if (fact && typeof fact === 'object') {
      const src = sources.find(s => s.id === (fact as Fact).source_id);
      return src ? <a href={src.url} target="_blank" rel="noreferrer noopener" title={`${fact.tag} · Filed ${fact.filed} · ${fact.unit}`}>{text}</a> : text;
    }
    return text;
  };
  if (!data.available) return <div className="research-empty"><Info size={22} /><b>Operating-company financials unavailable</b><p>ETFs and some listings do not have supported SEC company facts. Missing values are not estimated.</p></div>;
  return <div className="financial-content">
    <div className="company-caption">{data.company?.name} {data.company?.sic_description && <span>· {data.company.sic_description}</span>}{data.stale && <b>Cached SEC data</b>}</div>
    <div className="research-metrics">
      <div><span>Annual revenue</span><b>{formatNumber(valueOf(latest, 'revenue'), 'usd')}</b><small>FY ended {latest.end}</small></div>
      <div><span>Revenue growth</span><b>{formatNumber(valueOf(latest, 'revenue_growth_percent'), 'percent')}</b><small>vs prior fiscal year</small></div>
      <div><span>Net margin</span><b>{formatNumber(valueOf(latest, 'net_margin_percent'), 'percent')}</b><small>Same annual period</small></div>
      <div><span>P/E · annual basis</span><b>{formatNumber(data.valuation.annual_pe, 'ratio')}</b><small>Latest FY EPS · not TTM</small></div>
    </div>
    <div className="evidence-controls"><span>Annual performance · USD</span><select aria-label="Annual financial chart metric" value={metric} onChange={e => setMetric(e.target.value)}><option value="revenue">Revenue</option><option value="net_income">Net income</option><option value="operating_cash_flow">Operating cash flow</option></select></div>
    {chart[0].points.length > 0 && <EvidenceChart series={chart} />}
    <div className="statement-tabs">{[['income', 'Income statement'], ['balance', 'Balance sheet'], ['cash', 'Cash flow']].map(([key, label]) => <button key={key} className={statement === key ? 'active' : ''} onClick={() => setStatement(key)}>{label}</button>)}</div>
    <div className="research-table"><table><thead><tr><th>Reported / calculated</th>{rows.map(r => <th key={r.end}>FY ended<br />{r.end}</th>)}</tr></thead><tbody>{fields.map(([key, label, kind]) => <tr key={key}><th>{label}</th>{rows.map(row => <td key={row.end}>{renderFact(row, key, kind)}</td>)}</tr>)}</tbody></table></div>
    <details className="earnings-details"><summary>Directly reported quarterly earnings <span>{data.quarterly.length} periods</span></summary><div className="research-table"><table><thead><tr><th>Period ended</th><th>Revenue</th><th>Net income</th><th>Diluted EPS</th></tr></thead><tbody>{data.quarterly.map(row => <tr key={row.end}><th>{row.end}</th><td>{renderFact(row, 'revenue', 'usd')}</td><td>{renderFact(row, 'net_income', 'usd')}</td><td>{renderFact(row, 'diluted_eps', 'price')}</td></tr>)}</tbody></table></div><p>Only directly reported three-month periods. Missing Q4 or custom-taxonomy figures are not reconstructed.</p></details>
    <details className="valuation-details"><summary>Valuation basis & recent filings</summary><p>IEX price {formatNumber(data.valuation.price, 'price')} at {data.valuation.price_at ?? 'unavailable'}. Annual diluted EPS period ended {data.valuation.fiscal_end ?? 'unavailable'}. Reported shares as of {data.valuation.shares_as_of ?? 'unavailable'}.</p><p>Estimated market cap: {formatNumber(data.valuation.estimated_market_cap, 'usd')} · Price / annual sales: {formatNumber(data.valuation.price_to_annual_sales, 'ratio')}. These estimates can be affected by subsequent splits and share-class changes.</p>{data.company?.filings.map(f => <a key={f.url} href={f.url} target="_blank" rel="noreferrer noopener">{f.form} · filed {f.filed}<ArrowUpRight size={12} /></a>)}</details>
  </div>;
}

function Comparison({ data }: { data: ComparisonData }) {
  return <div>
    <div className="comparison-legend">{data.symbols.map((symbol, i) => <span key={symbol}><i style={{ background: palette[i] }} />{symbol}</span>)}<small>{data.period} · Aligned price return · dividends excluded</small></div>
    {data.series.length > 0 && <EvidenceChart series={data.series} percent />}
    <div className="research-table"><table><thead><tr><th>Metric</th>{data.rows.map(row => <th key={row.symbol}>{row.symbol}</th>)}</tr></thead><tbody>
      {[['price', 'IEX last price', 'price'], ['aligned_return_percent', 'Common-date price return', 'percent'], ['revenue', 'Annual revenue', 'usd'], ['revenue_growth_percent', 'Annual revenue growth', 'percent'], ['net_margin_percent', 'Annual net margin', 'percent'], ['annual_pe', 'P/E · annual EPS', 'ratio']].map(([key, label, kind]) => <tr key={key}><th>{label}</th>{data.rows.map(row => <td key={row.symbol}>{formatNumber(row[key as keyof typeof row] as number | undefined, kind)}</td>)}</tr>)}
      <tr><th>Annual period ended</th>{data.rows.map(row => <td key={row.symbol}>{row.fiscal_end ?? '—'}</td>)}</tr>
    </tbody></table></div><p className="evidence-footnote">Fiscal year ends can differ. Chart series use the same observation dates and start at 0%. Missing fundamentals remain blank.</p>
  </div>;
}

export function EvidenceCard({ artifact, compact = false }: { artifact: Evidence; compact?: boolean }) {
  const [expanded, setExpanded] = useState(!compact || artifact.kind === 'comparison' || artifact.kind === 'job');
  const technical = artifact.kind === 'technical' ? artifact.data as unknown as TechnicalData : null;
  return <section className={`evidence-card evidence-${artifact.kind}`}>
    <button className="evidence-heading" onClick={() => setExpanded(v => !v)} aria-expanded={expanded}><span>{artifact.kind === 'financials' ? <FileText size={16} /> : artifact.kind === 'comparison' ? <BarChart3 size={16} /> : <Activity size={16} />}<b>{artifact.title}</b></span><span>{expanded ? 'Collapse' : 'View evidence'}</span></button>
    {expanded && <div className="evidence-body">
      {artifact.kind === 'job' && <div className="job-evidence"><p>{String(artifact.data.summary ?? `Background analysis ${artifact.data.status ?? 'queued'}. Results are saved in Analysis lab.`)}</p><a className="analysis-open-link" href={`#analysis/${encodeURIComponent(String(artifact.data.id))}`}>Open analysis & results <ArrowUpRight size={14} /></a></div>}
      {artifact.kind === 'financials' && <Financials data={artifact.data as unknown as FinancialData} sources={artifact.sources} />}
      {artifact.kind === 'comparison' && <Comparison data={artifact.data as unknown as ComparisonData} />}
      {technical && <><div className="technical-mini-metrics"><span>Price return <b>{formatNumber(technical.summary.price_return_percent, 'percent')}</b></span><span>RSI 14 <b>{formatNumber(technical.summary.rsi14)}</b></span><span>MACD histogram <b>{technical.summary.macd_histogram?.toFixed(3) ?? '—'}</b></span></div>{technical.history.bars.length ? <MarketChart history={technical.history} mode="candles" sma20 sma50={false} ema20={false} oscillator="rsi" /> : <p>No observed bars in this period.</p>}</>}
      {artifact.kind === 'quote' && <div className="research-metrics"><div><span>IEX last price</span><b>{formatNumber(artifact.data.price as number | null, 'price')}</b><small>{artifact.data.timestamp as string ?? 'No observation'}</small></div><div><span>Change vs prior close</span><b>{formatNumber(artifact.data.change_percent as number | null, 'percent')}</b></div><div><span>IEX bid</span><b>{formatNumber(artifact.data.bid as number | null, 'price')}</b></div><div><span>IEX ask</span><b>{formatNumber(artifact.data.ask as number | null, 'price')}</b></div></div>}
      {artifact.kind === 'search' && <div className="search-evidence-results">{(artifact.data.assets as { symbol: string; name: string }[]).map(a => <span key={a.symbol}><b>{a.symbol}</b>{a.name}</span>)}</div>}
      {artifact.warnings.length > 0 && <div className="evidence-warnings">{artifact.warnings.map(w => <p key={w}><Info size={12} />{w}</p>)}</div>}
      <Sources sources={artifact.sources} />
      <details className="evidence-assumptions"><summary>Calculation basis & assumptions</summary><ul>{artifact.assumptions.map(a => <li key={a}>{a}</li>)}</ul></details>
    </div>}
  </section>;
}
