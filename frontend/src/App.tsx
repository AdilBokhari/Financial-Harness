import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import {
  Activity, ArrowDownRight, ArrowUpRight, ArrowUpRight as OpenIcon, CandlestickChart,
  Check, ChevronDown, Clock3, Download, Globe2, Info, LayoutDashboard, LineChart,
  ListFilter, LoaderCircle, Plus, Radio, RefreshCw, Search, Sparkles, Star, Table2, X, FlaskConical, LogOut,
} from 'lucide-react';
import { api, usePoll, useStream } from './api';
import { MarketChart } from './MarketChart';
import type { Asset, Clock, History, MarketEvent, Snapshot, StreamStatus, Watchlist } from './types';
import type { User } from './Auth';

const AssistantWorkspace = lazy(() => import('./AssistantWorkspace'));
const AnalysisWorkspace = lazy(() => import('./AnalysisWorkspace'));

const cash = (n?: number | null) => n == null ? '—' : n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const number = (n?: number | null) => n == null ? '—' : Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 2 }).format(n);
const pct = (n?: number | null) => n == null ? '—' : `${n >= 0 ? '+' : ''}${n.toFixed(2)}%`;
const etDate = (date?: string | null, time = false) => date ? new Date(date).toLocaleString('en-US', {
  timeZone: 'America/New_York', month: 'short', day: 'numeric',
  ...(time ? { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false } : {}),
}) : '—';
const tones: Record<string, string> = { AAPL: 'stone', MSFT: 'blue', NVDA: 'green', AMZN: 'orange', GOOGL: 'blue', QQQ: 'purple', TSLA: 'red', META: 'blue' };
function AssetMark({ symbol, small = false }: { symbol: string; small?: boolean }) {
  return <span className={`asset-mark ${tones[symbol] ?? 'stone'} ${small ? 'small' : ''}`}>{symbol.slice(0, symbol.length > 4 ? 2 : 1)}</span>;
}

function SearchDialog({ open, close, select, watchlist }: {
  open: boolean; close: () => void; select: (asset: Asset) => void; watchlist: string[];
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [query, setQuery] = useState('');
  const [debounced, setDebounced] = useState('');
  const [index, setIndex] = useState(0);
  useEffect(() => {
    if (open) { dialog.current?.showModal(); setQuery(''); setDebounced(''); setIndex(0); }
    else dialog.current?.close();
  }, [open]);
  useEffect(() => { const timer = setTimeout(() => { setDebounced(query); setIndex(0); }, 250); return () => clearTimeout(timer); }, [query]);
  const results = usePoll<{ assets: Asset[]; total: number; stale: boolean }>(open ? `/assets?q=${encodeURIComponent(debounced)}` : null, 300000);
  const assets = results.data?.assets ?? [];
  return <dialog ref={dialog} className="search-dialog" onCancel={close} onClick={event => { if (event.target === dialog.current) close(); }}>
    <div className="search-input-row"><Search size={21} /><input autoFocus value={query} placeholder="Search ticker or company name…"
      aria-label="Search Nasdaq listings" role="combobox" aria-expanded={assets.length > 0}
      aria-controls="search-results" aria-activedescendant={assets[index] ? `result-${assets[index].symbol}` : undefined}
      onChange={event => setQuery(event.target.value)} onKeyDown={event => {
        if (event.key === 'ArrowDown') { event.preventDefault(); setIndex(i => Math.min(i + 1, assets.length - 1)); }
        if (event.key === 'ArrowUp') { event.preventDefault(); setIndex(i => Math.max(i - 1, 0)); }
        if (event.key === 'Enter' && assets[index]) select(assets[index]);
      }} /><button className="icon-button" aria-label="Close search" onClick={close}><X size={19} /></button></div>
    <div className="search-caption"><span>NASDAQ LISTINGS ONLY</span><span>{results.data ? `${results.data.total.toLocaleString()} listings` : 'Alpaca directory'}</span></div>
    <div id="search-results" role="listbox" className="search-results" aria-label="Matching Nasdaq listings">
      {results.error ? <div className="search-empty">{results.error}<button className="text-button" onClick={results.reload}>Retry search</button></div>
        : !results.data ? <div className="search-empty"><LoaderCircle className="spin" size={20} /> Loading Nasdaq directory…</div>
        : !assets.length ? <div className="search-empty">No active Nasdaq listings match “{debounced}”.</div>
        : assets.map((asset, i) => <button id={`result-${asset.symbol}`} key={asset.symbol} role="option" aria-selected={index === i}
          className={`search-result ${index === i ? 'highlighted' : ''}`} onClick={() => select(asset)}>
          <AssetMark symbol={asset.symbol} small /><span className="result-name"><b>{asset.symbol}</b><span>{asset.name}</span></span>
          {watchlist.includes(asset.symbol) ? <Star size={15} className="star-filled" /> : <OpenIcon size={16} />}<span className="exchange-label">NASDAQ</span>
        </button>)}
    </div>
    <div className="search-footer"><span>↑ ↓ to navigate · Enter to open · Esc to close</span>{results.data?.stale && <span>Cached directory</span>}</div>
  </dialog>;
}

export default function App({ user, logout, loggingOut }: { user: User; logout: () => void; loggingOut: boolean }) {
  const [view, setView] = useState<'market' | 'research' | 'analysis'>('market');
  const [analysisId, setAnalysisId] = useState<string | null>(null);
  const navigateView = (next: 'market' | 'research' | 'analysis') => {
    if (next !== 'analysis' && location.hash.startsWith('#analysis/')) {
      window.history.replaceState(null, '', location.pathname + location.search);
      setAnalysisId(null);
    }
    setView(next);
  };
  useEffect(() => {
    const navigate = () => {
      const match = /^#analysis\/([a-f0-9]{32})$/.exec(location.hash);
      if (match) { setAnalysisId(match[1]); setView('analysis'); }
    };
    navigate(); window.addEventListener('hashchange', navigate);
    return () => window.removeEventListener('hashchange', navigate);
  }, []);
  const [symbol, setSymbol] = useState(() => {
    try { return localStorage.getItem('meridian-symbol') || 'AAPL'; } catch { return 'AAPL'; }
  });
  const [range, setRange] = useState('1M');
  const [searchOpen, setSearchOpen] = useState(false);
  const [mode, setMode] = useState<'candles' | 'line'>('candles');
  const [table, setTable] = useState(false);
  const [sma20, setSma20] = useState(true);
  const [sma50, setSma50] = useState(false);
  const [ema20, setEma20] = useState(false);
  const [oscillator, setOscillator] = useState<'rsi' | 'macd' | 'none'>('rsi');
  const [notice, setNotice] = useState<string | null>(null);
  const [mutating, setMutating] = useState(false);
  const [now, setNow] = useState(Date.now());
  const [streamRevision, setStreamRevision] = useState(0);
  const [live, setLive] = useState<Record<string, Partial<Snapshot> & { daily_received_at?: number }>>({});
  const watch = usePoll<Watchlist>('/watchlist', 60000);
  const asset = usePoll<Asset>(`/assets/${encodeURIComponent(symbol)}`, 3600000);
  const history = usePoll<History>(`/stocks/${encodeURIComponent(symbol)}/bars?range=${range}`, 60000);
  const clock = usePoll<Clock>('/clock', 30000);
  const serverStatus = usePoll<StreamStatus>('/status', 15000);
  const symbols = [...new Set([...(watch.data?.symbols ?? []), symbol])].sort();
  const snapshots = usePoll<{ snapshots: Record<string, Snapshot>; fetched_at: string }>(`/snapshots?symbols=${encodeURIComponent(symbols.join(','))}`, 30000);
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 10000); return () => clearInterval(t); }, []);
  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); setSearchOpen(v => !v); }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, []);
  useEffect(() => { try { localStorage.setItem('meridian-symbol', symbol); } catch { /* storage is optional */ } }, [symbol]);

  const onEvent = useCallback((event: MarketEvent) => {
    if (event.S === symbol && ['b', 'u', 'd'].includes(event.T)) history.reload();
    setLive(current => {
      const old = current[event.S] ?? {};
      let patch: Partial<Snapshot> & { daily_received_at?: number } = {};
      if (event.T === 't' && event.p && (!old.timestamp || Date.parse(event.t) >= Date.parse(old.timestamp))) {
        patch = { price: event.p, timestamp: event.t };
      } else if (event.T === 'q' && (!old.quote_timestamp || Date.parse(event.t) >= Date.parse(old.quote_timestamp))) {
        patch = { bid: event.bp || null, ask: event.ap || null, quote_timestamp: event.t };
      } else if (event.T === 'd') {
        patch = { open: event.o, high: event.h, low: event.l, volume: event.v, session_date: event.t, daily_received_at: Date.now() };
      } else return current;
      // Keep live state bounded as the user browses listings.
      const entries = Object.entries({ ...current, [event.S]: { ...old, ...patch } });
      return Object.fromEntries(entries.slice(-60));
    });
  }, [symbol, history.reload]);
  const stream = useStream(symbol, onEvent, watch.reload, streamRevision);
  const status = stream ?? serverStatus.data;
  const resolve = (ticker: string): Partial<Snapshot> => {
    const fetched: Partial<Snapshot> = snapshots.data?.snapshots[ticker] ?? {};
    const update = live[ticker] ?? {};
    const merged: Partial<Snapshot> = { ...fetched };
    if (update.timestamp && (!fetched.timestamp || Date.parse(update.timestamp) >= Date.parse(fetched.timestamp))) {
      merged.price = update.price; merged.timestamp = update.timestamp;
    }
    if (update.quote_timestamp && (!fetched.quote_timestamp || Date.parse(update.quote_timestamp) >= Date.parse(fetched.quote_timestamp))) {
      merged.bid = update.bid; merged.ask = update.ask; merged.quote_timestamp = update.quote_timestamp;
    }
    if (update.session_date && (!fetched.session_date || (
      Date.parse(update.session_date) >= Date.parse(fetched.session_date)
      && (update.daily_received_at ?? 0) >= Date.parse(snapshots.data?.fetched_at ?? '1970-01-01')
    ))) {
      merged.open = update.open; merged.high = update.high; merged.low = update.low;
      merged.volume = update.volume; merged.session_date = update.session_date;
    }
    if (merged.price != null && merged.previous_close) {
      merged.change = merged.price - merged.previous_close;
      merged.change_percent = merged.change / merged.previous_close * 100;
    }
    return merged;
  };
  const quote = resolve(symbol);
  const lastBar = history.data?.bars.at(-1);
  const company = asset.data?.name ?? history.data?.asset.name ?? symbol;
  const saved = watch.data?.symbols.includes(symbol) ?? false;
  const open = clock.data?.is_open;
  const marketOpen = open === true && clock.data != null && now - Date.parse(clock.data.timestamp) < 90000;
  const oldPrice = quote.timestamp ? now - Date.parse(quote.timestamp) > 120000 : true;
  const latestDay = quote.session_date ? etDate(quote.session_date) : null;
  const primaryError = notice ?? watch.error ?? asset.error ?? snapshots.error ?? clock.error;

  const refresh = () => { watch.reload(); asset.reload(); snapshots.reload(); history.reload(); clock.reload(); serverStatus.reload(); setStreamRevision(n => n + 1); setNotice(null); };
  const select = (item: Asset) => { setSymbol(item.symbol); setSearchOpen(false); setNotice(null); };
  const mutate = async (ticker: string, remove: boolean) => {
    setMutating(true); setNotice(null);
    try {
      await api(remove ? `/watchlist/${encodeURIComponent(ticker)}` : '/watchlist',
        { method: remove ? 'DELETE' : 'POST', ...(remove ? {} : { body: JSON.stringify({ symbol: ticker }) }) });
      watch.reload();
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not update watchlist.'); }
    finally { setMutating(false); }
  };
  const download = () => {
    if (!history.data?.bars.length) return;
    const fields = ['open', 'high', 'low', 'close', 'volume', 'sma20', 'sma50', 'ema20', 'rsi', 'macd', 'signal', 'histogram'] as const;
    const csv = ['timestamp_utc,symbol,feed,adjustment,' + fields.join(','), ...history.data.bars.map(b =>
      [new Date(b.time * 1000).toISOString(), symbol, 'iex', 'split', ...fields.map(f => b[f] ?? '')].join(','))].join('\r\n');
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8;' }));
    const a = document.createElement('a'); a.href = url; a.download = `${symbol}-${range}-iex.csv`; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  return <div className="app-shell">
    <header className="topbar">
      <a className="brand" href="/" aria-label="Meridian home"><span className="brand-symbol">m</span><span>meridian<span className="brand-period">.</span></span></a>
      <div className="topbar-divider" /><span className="workspace-name">Market workspace<ChevronDown size={13} /></span>
      <button className="global-search" onClick={() => setSearchOpen(true)}><Search size={16} /><span>Search Nasdaq listings</span><kbd>Ctrl K</kbd></button>
      <div className="topbar-right"><div className="account-control"><span className="avatar" aria-hidden="true">{user.name.slice(0, 2).toUpperCase()}</span><span className="account-identity"><b>{user.name}</b><span title={user.email}>{user.email}</span></span><button className="logout-button" onClick={logout} disabled={loggingOut} aria-label="Log out">{loggingOut ? <LoaderCircle size={15} className="spin" /> : <LogOut size={15} />}<span>{loggingOut ? 'Logging out…' : 'Log out'}</span></button></div></div>
    </header>

    <div className="workspace">
      <aside className="sidebar">
        <div className="sidebar-heading">WORKSPACE</div>
        <button className={`nav-item ${view === 'market' ? 'active' : ''}`} onClick={() => navigateView('market')}><LayoutDashboard size={17} /><span>Market desk</span>{view === 'market' && <span className="nav-dot" />}</button>
        <button className={`nav-item ${view === 'research' ? 'active' : ''}`} onClick={() => navigateView('research')}><Sparkles size={17} /><span>Research assistant</span>{view === 'research' && <span className="nav-dot" />}</button>
        <button className={`nav-item ${view === 'analysis' ? 'active' : ''}`} onClick={() => navigateView('analysis')}><FlaskConical size={17} /><span>Analysis lab</span>{view === 'analysis' && <span className="nav-dot" />}</button>
        <div className="watchlist-heading"><span>YOUR WATCHLIST <b>{watch.data?.symbols.length ?? '—'}</b></span><button className="icon-button" onClick={() => setSearchOpen(true)} aria-label="Find a Nasdaq symbol"><Plus size={17} /></button></div>
        <div className="watchlist-columns"><span>Symbol / company</span><span>Price / change</span></div>
        <div className="watchlist" aria-label="Saved Nasdaq watchlist">
          {!watch.data && !watch.error && <div className="sidebar-empty"><LoaderCircle size={19} className="spin" /> Loading watchlist…</div>}
          {watch.error && !watch.data && <div className="sidebar-empty">{watch.error}<button className="text-button" onClick={watch.reload}>Retry</button></div>}
          {watch.data?.assets.map(item => {
            const data = resolve(item.symbol);
            return <div className={`watchlist-item ${item.symbol === symbol ? 'selected' : ''}`} key={item.symbol}>
              <button className="watchlist-select" onClick={() => setSymbol(item.symbol)} aria-pressed={item.symbol === symbol}>
                <AssetMark symbol={item.symbol} small /><span className="watchlist-name"><b>{item.symbol}</b><span>{item.name}</span></span>
                <span className="watchlist-values"><b>{cash(data.price)}</b><span className={(data.change_percent ?? 0) >= 0 ? 'positive' : 'negative'}>{pct(data.change_percent)}</span></span>
              </button>
              <button className="remove-watch" disabled={mutating} aria-label={`Remove ${item.symbol} from watchlist`} onClick={() => void mutate(item.symbol, true)}><X size={12} /></button>
            </div>;
          })}
          {watch.data && !watch.data.assets.length && <div className="sidebar-empty">Your watchlist is empty. Find a Nasdaq listing to get started.</div>}
        </div>
        <button className="add-symbol" onClick={() => setSearchOpen(true)}><Plus size={15} /> Find a symbol</button>
        <div className="sidebar-bottom"><div className="feed-card"><div><Radio size={16} /><b>Your market connection</b></div><p>Nasdaq listings.<br />Real-time IEX observations.</p><span className="feed-pill">ALPACA · IEX FEED</span></div>
          <div className="sidebar-footer"><span className={`status-dot ${status?.state === 'connected' ? 'on' : ''}`} />{status?.state === 'connected' ? 'Stream connected' : 'Connecting / unavailable'}<span>v0.2</span></div>
        </div>
      </aside>

      <main>
        {view === 'analysis' ? <Suspense fallback={<div className="research-loading"><LoaderCircle size={23} className="spin" />Opening analysis lab…</div>}><AnalysisWorkspace symbol={symbol} requestedId={analysisId} /></Suspense> : view === 'research' ? <Suspense fallback={<div className="research-loading"><LoaderCircle size={23} className="spin" />Opening research workspace…</div>}><AssistantWorkspace symbol={symbol} userId={user.id} /></Suspense> : <>
        <div className="page-heading"><div><div className="eyebrow">THE BIG PICTURE, IN FOCUS</div><h1>Market desk<span>.</span></h1><p>A clearer view of the companies you follow.</p></div>
          <div className="page-heading-right"><div className={`market-badge ${marketOpen ? 'is-open' : ''}`}><span className="status-dot" />{clock.data && now - Date.parse(clock.data.timestamp) < 90000 ? (marketOpen ? 'Market open' : 'Market closed') : 'Market status unavailable'}</div>
            <span className="market-clock"><Clock3 size={12} />{new Date(now).toLocaleTimeString('en-US', { timeZone: 'America/New_York', hour: '2-digit', minute: '2-digit', hour12: false })} New York</span></div>
        </div>

        {primaryError && <div role="alert" className="error-banner"><Info size={17} /><span>{primaryError}</span><button onClick={refresh}>Retry</button><button className="icon-button" aria-label="Dismiss notice" onClick={() => setNotice(null)} disabled={!notice}><X size={15} /></button></div>}
        {status?.state === 'error' && <div role="alert" className="error-banner"><Radio size={16} /><span>{status.message}</span></div>}
        {serverStatus.data?.catalog_stale && <div className="info-banner"><Info size={15} />Using a cached Nasdaq directory while Alpaca is unavailable.</div>}

        <div className="overview-cards">
          {(watch.data?.assets.slice(0, 3) ?? []).map(item => {
            const data = resolve(item.symbol); const up = (data.change_percent ?? 0) >= 0;
            return <button className={`overview-card ${item.symbol === symbol ? 'current' : ''}`} key={item.symbol} onClick={() => setSymbol(item.symbol)}>
              <div className="overview-top"><span>{item.symbol}<span>NASDAQ</span></span><OpenIcon size={15} /></div>
              <div className="overview-bottom"><div><strong>${cash(data.price)}</strong><span className={up ? 'positive' : 'negative'}>{up ? <ArrowUpRight size={14} /> : <ArrowDownRight size={14} />}{pct(data.change_percent)} <em>vs prev. close</em></span></div><Activity size={32} className="overview-activity" aria-hidden="true" /></div>
              <div className="overview-name">{item.name}</div>
            </button>;
          })}
        </div>

        <div className="desk-grid">
          <section className="chart-card" aria-label="Stock chart">
            <div className="stock-header"><div className="stock-title"><AssetMark symbol={symbol} /><div><h2>{symbol}<span>NASDAQ</span></h2><p>{company}</p></div></div>
              <button className={`watch-button ${saved ? 'saved' : ''}`} disabled={mutating || !asset.data || !watch.data} onClick={() => void mutate(symbol, saved)}><Star size={15} fill={saved ? 'currentColor' : 'none'} /><span>{saved ? 'Watching' : 'Watch'}</span></button></div>
            <div className="stock-price-row"><div className="stock-price"><strong>{quote.price == null ? '—' : `$${cash(quote.price)}`}</strong><span className={`price-change ${(quote.change ?? 0) >= 0 ? 'positive' : 'negative'}`}>{quote.change != null && ((quote.change >= 0) ? <ArrowUpRight size={18} /> : <ArrowDownRight size={18} />)}{quote.change == null ? 'No IEX price yet' : `${quote.change >= 0 ? '+' : '−'}$${cash(Math.abs(quote.change))} (${pct(quote.change_percent)})`}</span></div>
              <span className="price-freshness"><span className={`status-dot ${!oldPrice && status?.state === 'connected' ? 'on' : ''}`} />{quote.timestamp ? `${marketOpen && oldPrice ? 'No recent IEX trade · ' : 'Last trade · '}${etDate(quote.timestamp, true)} ET` : 'Awaiting IEX observation'}</span></div>

            <div className="chart-toolbar"><div className="range-buttons" aria-label="Chart range">{['1D', '1W', '1M', '3M', '6M', '1Y'].map(value => <button key={value} aria-pressed={range === value} className={range === value ? 'active' : ''} onClick={() => setRange(value)}>{value}</button>)}</div>
              <div className="chart-tools"><span className="interval-label">{history.data?.timeframe ?? (range === '1D' ? '1Min' : range === '1W' ? '15Min' : '1Day')}</span><div className="button-pair"><button title="Candlestick chart" aria-label="Candlestick chart" aria-pressed={mode === 'candles' && !table} className={mode === 'candles' && !table ? 'active' : ''} onClick={() => { setMode('candles'); setTable(false); }}><CandlestickChart size={16} /></button><button title="Line chart" aria-label="Line chart" aria-pressed={mode === 'line' && !table} className={mode === 'line' && !table ? 'active' : ''} onClick={() => { setMode('line'); setTable(false); }}><LineChart size={16} /></button><button title="OHLC data table" aria-label="OHLC data table" aria-pressed={table} className={table ? 'active' : ''} onClick={() => setTable(true)}><Table2 size={15} /></button></div>
                <button className="icon-button" title="Refresh market data" aria-label="Refresh market data" onClick={refresh}><RefreshCw size={15} className={history.loading ? 'spin' : ''} /></button><button className="icon-button" title="Download chart data as CSV" aria-label="Download chart data as CSV" disabled={!history.data?.bars.length} onClick={download}><Download size={15} /></button></div></div>
            <div className="indicator-toolbar"><span><ListFilter size={13} /> Indicators</span>
              <button className={sma20 ? 'enabled gold' : ''} aria-pressed={sma20} onClick={() => setSma20(v => !v)}><i />SMA 20{sma20 && <Check size={11} />}</button>
              <button className={sma50 ? 'enabled purple' : ''} aria-pressed={sma50} onClick={() => setSma50(v => !v)}><i />SMA 50{sma50 && <Check size={11} />}</button>
              <button className={ema20 ? 'enabled blue' : ''} aria-pressed={ema20} onClick={() => setEma20(v => !v)}><i />EMA 20{ema20 && <Check size={11} />}</button>
              <select aria-label="Lower chart indicator" value={oscillator} onChange={event => setOscillator(event.target.value as typeof oscillator)}><option value="rsi">RSI (14)</option><option value="macd">MACD (12, 26, 9)</option><option value="none">Volume only</option></select></div>

            {history.error && <div className="chart-error" role="alert"><Info size={16} />{history.error}<button className="text-button" onClick={history.reload}>Retry</button>{history.data && <span>Showing the last retrieved chart.</span>}</div>}
            {!history.data ? <div className="chart-placeholder">{history.error ? <Activity size={32} /> : <LoaderCircle size={27} className="spin" />}<b>{history.error ? 'Chart unavailable' : `Loading ${symbol} market history`}</b><span>{history.error ? 'Check the connection message and retry.' : 'Fetching observed IEX prices and calculating indicators…'}</span></div>
              : !history.data.bars.length ? <div className="chart-placeholder"><Activity size={32} /><b>No observations in this range</b><span>{history.data.empty_reason}</span><button className="text-button" onClick={() => setRange('1Y')}>Try a longer range</button></div>
              : table ? <div className="data-table"><table><caption>Most recent 100 observed bars · New York time · split-adjusted</caption><thead><tr>{['Time (ET)', 'Open', 'High', 'Low', 'Close', 'IEX vol.'].map(h => <th key={h}>{h}</th>)}</tr></thead><tbody>{history.data.bars.slice(-100).reverse().map(b => <tr key={b.time}><td>{etDate(new Date(b.time * 1000).toISOString(), history.data?.timeframe !== '1Day')}</td><td>{cash(b.open)}</td><td>{cash(b.high)}</td><td>{cash(b.low)}</td><td className={b.close >= b.open ? 'positive' : 'negative'}>{cash(b.close)}</td><td>{b.volume.toLocaleString()}</td></tr>)}</tbody></table></div>
              : <MarketChart history={history.data} mode={mode} sma20={sma20} sma50={sma50} ema20={ema20} oscillator={oscillator} />}
            <div className="chart-footer"><span><span className={`status-dot ${history.data && !history.error ? 'on' : ''}`} />IEX · USD · {history.data?.bars.length ?? 0} bars · Regular session</span><span>Chart fetched {history.data ? etDate(history.data.fetched_at, true) + ' ET' : '—'}</span></div>
          </section>

          <aside className="details-column">
            <section className="details-card"><div className="card-heading"><h3>Session overview</h3><Activity size={15} /></div><div className="session-caption">{latestDay ? `${latestDay} · IEX observations` : 'No session data available'}</div>
              <dl className="metrics-list"><div><dt>Open</dt><dd>${cash(quote.open)}</dd></div><div><dt>Previous close</dt><dd>${cash(quote.previous_close)}</dd></div><div><dt>Session high</dt><dd>${cash(quote.high)}</dd></div><div><dt>Session low</dt><dd>${cash(quote.low)}</dd></div><div><dt>IEX volume</dt><dd>{number(quote.volume)}</dd></div></dl>
              <div className="bid-ask"><div><span>IEX BID</span><b>${cash(quote.bid)}</b></div><div><span>IEX ASK</span><b>${cash(quote.ask)}</b></div></div><div className="quote-time">Quote: {etDate(quote.quote_timestamp, true)} ET</div>
            </section>
            <section className="details-card technical-card"><div className="card-heading"><h3>Technical snapshot</h3><LineChart size={15} /></div><p className="technical-period">{history.data?.timeframe ?? '—'} bars · Latest chart observation</p>
              <div className="rsi-heading"><span>Relative strength <small>RSI 14</small></span><strong>{lastBar?.rsi == null ? '—' : lastBar.rsi.toFixed(1)}</strong></div>
              <div className="rsi-meter"><i /><i /><i />{lastBar?.rsi != null && <span style={{ left: `${Math.min(100, Math.max(0, lastBar.rsi))}%` }} />}</div><div className="rsi-labels"><span>Oversold &lt;30</span><span>Overbought &gt;70</span></div>
              <div className="technical-row"><span>Price / SMA 20</span><b className={lastBar?.sma20 == null ? '' : lastBar.close >= lastBar.sma20 ? 'positive' : 'negative'}>{lastBar?.sma20 == null ? 'Insufficient data' : lastBar.close >= lastBar.sma20 ? 'Above average' : 'Below average'}</b></div>
              <div className="technical-row"><span>MACD histogram</span><b className={(lastBar?.histogram ?? 0) >= 0 ? 'positive' : 'negative'}>{lastBar?.histogram == null ? '—' : lastBar.histogram.toFixed(3)}</b></div>
              <div className="technical-note"><Info size={13} /><span>Indicators describe observed prices. They are not predictions.</span></div>
            </section>
            <section className="source-card"><Globe2 size={18} /><h3>Know your data</h3><p>Nasdaq is the listing exchange. IEX is the source of these live prices and volumes, representing one trading venue.</p><a href="https://docs.alpaca.markets/us/docs/market-data-faq" target="_blank" rel="noreferrer">About the IEX feed <OpenIcon size={13} /></a></section>
          </aside>
        </div>

        <footer className="page-footer"><span><Info size={13} />Market research workspace · No order execution</span><span>Data: Alpaca IEX <i>·</i> Charts by <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">TradingView</a></span></footer>
        {clock.data && <div className="next-session">{marketOpen ? `Regular session closes ${etDate(clock.data.next_close, true)} ET` : `Next regular session opens ${etDate(clock.data.next_open, true)} ET`} · Candles refresh on IEX bar updates and every minute. Trades and quotes stream as received.</div>}
        </>}
      </main>
    </div>
    <SearchDialog open={searchOpen} close={() => setSearchOpen(false)} select={select} watchlist={watch.data?.symbols ?? []} />
  </div>;
}
