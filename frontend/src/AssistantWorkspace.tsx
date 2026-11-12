import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowUp, BookOpen, Check, ChevronDown, CircleStop, FileText, History, Info, LoaderCircle, MessageSquare, Plus, RefreshCw, Sparkles, Trash2 } from 'lucide-react';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { api, usePoll } from './api';
import { EvidenceCard, Sources } from './EvidenceCard';
import type { AssistantStatus, Conversation, Evidence, Message, Trace } from './researchTypes';

const titleOf = (name: string) => ({ search_nasdaq: 'Searching Nasdaq', stock_quote: 'Reading IEX snapshot', technical_analysis: 'Calculating technicals', company_financials: 'Reading SEC financials', compare_stocks: 'Comparing companies', start_analysis: 'Queuing isolated analysis', analysis_result: 'Reading saved analysis' })[name] ?? name;

function AnswerText({ message }: { message: Message }) {
  const sources = message.sources ?? [];
  const allowed = new Set(sources.map(s => s.url));
  const text = (message.answer?.summary ?? '').replace(/\[((?:s_[a-zA-Z0-9_]+)(?:\s*,\s*s_[a-zA-Z0-9_]+)*)\]/g, (_full, keys: string) =>
    keys.split(',').map(key => {
      const i = sources.findIndex(s => s.id === key.trim());
      return i >= 0 ? `[${i + 1}](${sources[i].url})` : '[source unavailable]';
    }).join(' '));
  return <div className="answer-markdown"><Markdown remarkPlugins={[remarkGfm]} skipHtml components={{
    a: ({ href, children }) => href && allowed.has(href) ? <a href={href} target="_blank" rel="noreferrer noopener">{children}</a> : <span>{children}</span>,
    img: () => null,
  }}>{text}</Markdown></div>;
}

function ToolTrace({ traces, expanded = false }: { traces: Trace[]; expanded?: boolean }) {
  return traces.length ? <details className="tool-traces" open={expanded || undefined}><summary><History size={12} />{traces.length} permitted tool call{traces.length > 1 ? 's' : ''}</summary>{traces.map((trace, i) => <div key={`${trace.name}-${i}`} className={`trace-row ${trace.status}`}>
    {trace.status === 'running' ? <LoaderCircle size={12} className="spin" /> : trace.status === 'complete' ? <Check size={12} /> : <Info size={12} />}<span>{titleOf(trace.name)}<small>{trace.error ?? JSON.stringify(trace.arguments)}</small></span><b>{trace.status}</b>
  </div>)}</details> : null;
}

function AssistantMessage({ message }: { message: Message }) {
  return <article className={`assistant-message ${message.status ?? ''}`}>
    <div className="message-author"><span className="assistant-emblem"><Sparkles size={14} /></span><b>Meridian</b><span>Research assistant</span><time>{new Date(message.created).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</time></div>
    {message.answer && <AnswerText message={message} />}
    {message.error && <div className="assistant-error" role="alert"><Info size={15} />{message.error}</div>}
    <ToolTrace traces={message.traces ?? []} />
    <div className="message-evidence">{message.artifacts?.map((artifact, i) => <EvidenceCard key={i} artifact={artifact} compact />)}</div>
    <Sources sources={message.sources ?? []} />
    {message.answer && <div className="answer-notes">
      {message.answer.assumptions.length > 0 && <details><summary>Assumptions & calculation basis</summary><ul>{message.answer.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul></details>}
      {message.answer.limitations.length > 0 && <details><summary><Info size={12} /> Limitations & missing data</summary><ul>{message.answer.limitations.map((a, i) => <li key={i}>{a}</li>)}</ul></details>}
    </div>}
    <div className="message-metadata">{message.model} · {message.elapsed_seconds ?? 0}s · {message.usage?.tool_calls ?? 0} tools · {message.usage?.model_calls ?? 0} model calls{message.status !== 'complete' && <span> · {message.status}</span>}</div>
  </article>;
}

function CompanyResearch({ symbol }: { symbol: string }) {
  const result = usePoll<Evidence>(`/research/${encodeURIComponent(symbol)}`, 600000);
  return <div className="company-research-panel"><div className="company-research-intro"><span><FileText size={18} /><b>{symbol} company research</b></span><button className="icon-button" onClick={result.reload} aria-label="Refresh company financials"><RefreshCw size={15} className={result.loading ? 'spin' : ''} /></button></div>
    <p className="company-research-subtitle">Reported SEC financials, filing links and transparent valuation. No Gemini request is needed for this view.</p>
    {result.error && <div className="assistant-error" role="alert"><Info size={15} />{result.error}<button className="text-button" onClick={result.reload}>Retry</button></div>}
    {!result.data && !result.error && <div className="research-loading"><LoaderCircle className="spin" size={23} /><b>Reading {symbol} filings</b><span>Matching the issuer and aligning fiscal periods…</span></div>}
    {result.data && <EvidenceCard key={symbol} artifact={result.data} />}
  </div>;
}

export default function AssistantWorkspace({ symbol, userId }: { symbol: string; userId: string }) {
  const storageKey = `meridian-conversation-v2:${userId}`;
  const [tab, setTab] = useState<'assistant' | 'company'>('assistant');
  const [active, setActive] = useState<string | null>(() => {
    try { const key = localStorage.getItem(storageKey); return key && /^[a-f0-9]{32}$/.test(key) ? key : null; } catch { return null; }
  });
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState('');
  const [traces, setTraces] = useState<Trace[]>([]);
  const [artifacts, setArtifacts] = useState<Evidence[]>([]);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);
  const busyRef = useRef(false);
  const controller = useRef<AbortController | null>(null);
  const messagesEl = useRef<HTMLDivElement>(null);
  const list = usePoll<{ conversations: Conversation[] }>('/conversations', 30000);
  const status = usePoll<AssistantStatus>('/assistant/status', 30000);

  useEffect(() => {
    try { if (active) localStorage.setItem(storageKey, active); else localStorage.removeItem(storageKey); } catch { /* optional storage */ }
  }, [active, storageKey]);
  useEffect(() => {
    if (!active) { setMessages([]); return; }
    let cancelled = false;
    setLoading(true);
    api<Conversation>(`/conversations/${active}`).then(data => {
      if (!cancelled && !busyRef.current) setMessages(data.messages);
    }).catch(e => { if (!cancelled) setError(e.message); }).finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [active]);
  useEffect(() => () => controller.current?.abort(), []);
  useEffect(() => {
    if (messagesEl.current) messagesEl.current.scrollTop = messagesEl.current.scrollHeight;
  }, [messages.length, active]);

  const newChat = () => { if (busyRef.current) return; setActive(null); setMessages([]); setError(null); setTraces([]); setArtifacts([]); setHistoryOpen(false); setDeleteTarget(null); setTab('assistant'); };
  const send = useCallback(async (question?: string) => {
    const text = (question ?? draft).trim();
    if (!text || busyRef.current || loading || deleting) return;
    busyRef.current = true; setBusy(true); setError(null); setDraft(''); setTraces([]); setArtifacts([]); setProgress('Starting research…');
    const abort = new AbortController(); controller.current = abort;
    let key = active;
    try {
      if (!key) {
        const convo = await api<Conversation>('/conversations', { method: 'POST' });
        key = convo.id; setActive(key);
      }
      const response = await fetch(`/api/conversations/${key}/messages`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, symbol }), signal: abort.signal,
      });
      if (!response.ok) {
        if (response.status === 401) window.dispatchEvent(new Event('meridian-session-expired'));
        const data = await response.json().catch(() => ({}));
        throw new Error(typeof data.detail === 'string' ? data.detail : 'Could not start research.');
      }
      if (!response.body) throw new Error('Streaming response is unavailable in this browser.');
      const reader = response.body.getReader();
      const decoder = new TextDecoder(); let buffer = ''; let completed = false;
      const event = (line: string) => {
        if (!line.trim()) return;
        const item = JSON.parse(line);
        if (item.type === 'user' || item.type === 'done') {
          setMessages(current => current.some(m => m.id === item.message.id) ? current : [...current, item.message]);
          if (item.type === 'done') completed = true;
        } else if (item.type === 'progress') setProgress(item.message);
        else if (item.type === 'artifact') setArtifacts(current => [...current, item.artifact]);
        else if (item.type === 'tool') setTraces(current => {
          const index = current.findIndex(t => t.name === item.trace.name && JSON.stringify(t.arguments) === JSON.stringify(item.trace.arguments));
          return index < 0 ? [...current, item.trace] : current.map((t, i) => i === index ? item.trace : t);
        });
      };
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let index;
        while ((index = buffer.indexOf('\n')) >= 0) { event(buffer.slice(0, index)); buffer = buffer.slice(index + 1); }
      }
      buffer += decoder.decode(); if (buffer.trim()) event(buffer);
      if (!completed) throw new Error('The connection ended before the answer completed. Reload the conversation to see saved results.');
      list.reload();
    } catch (e) {
      setError(e instanceof Error && e.name === 'AbortError' ? 'Connection stopped. Partial research remains saved locally.' : e instanceof Error ? e.message : 'Research failed.');
      setDraft(text);
    } finally {
      busyRef.current = false; setBusy(false); controller.current = null; setProgress('');
    }
  }, [draft, active, symbol, loading, deleting, list.reload]);

  const stop = async () => {
    if (!active) return;
    try { await api(`/conversations/${active}/cancel`, { method: 'POST' }); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not stop research.'); }
  };
  const deleteThread = async (key: string) => {
    if (busyRef.current || deleting) return;
    setDeleting(true); setError(null);
    try {
      await api(`/conversations/${key}`, { method: 'DELETE' });
      if (active === key) newChat();
      setDeleteTarget(null); list.reload();
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not delete research.'); }
    finally { setDeleting(false); }
  };
  const suggestions = [
    { title: 'Understand a company', text: `Summarize ${symbol}'s latest reported financial performance and annual valuation.` },
    { title: 'Compare growth & momentum', text: 'Compare AAPL and MSFT on annual revenue growth and 3-month price momentum.' },
    { title: 'Read the technicals', text: `Explain ${symbol}'s RSI, moving averages and MACD over the last month.` },
    { title: 'Run a Python analysis', text: `Run a historical risk analysis for ${symbol} and ${symbol === 'MSFT' ? 'AAPL' : 'MSFT'} with an equal-weight $10,000 portfolio.` },
  ];
  return <div className="research-workspace">
    <div className="research-page-heading"><div><div className="eyebrow">EVIDENCE BEFORE ANSWERS</div><h1>Research assistant<span>.</span></h1><p>Company filings, market context and calculations, in one conversation.</p></div><span className="read-only-badge"><span className="status-dot on" />RESEARCH + PYTHON</span></div>
    <div className="research-top-tabs"><button className={tab === 'assistant' ? 'active' : ''} onClick={() => setTab('assistant')}><Sparkles size={15} />Assistant</button><button className={tab === 'company' ? 'active' : ''} onClick={() => setTab('company')}><BookOpen size={15} />Company research</button><span>Dashboard context <b>{symbol}</b></span></div>
    {tab === 'company' ? <CompanyResearch symbol={symbol} /> : <div className="assistant-layout">
      <aside className={`conversation-sidebar ${historyOpen ? 'is-open' : ''}`}><button className="new-conversation" onClick={newChat} disabled={busy}><Plus size={15} />New research</button><div className="conversation-label">SAVED ON THIS MACHINE</div>
        {list.error && <p className="conversation-list-error">{list.error}<button className="text-button" onClick={list.reload}>Retry</button></p>}
        {!list.data?.conversations.length && <p className="no-conversations">Your conversations will appear here.</p>}
        {list.data?.conversations.map(c => <div className="conversation-row" key={c.id}><button disabled={busy || deleting} className={`conversation-item ${active === c.id ? 'active' : ''}`} onClick={() => { setActive(c.id); setError(null); setHistoryOpen(false); }}><MessageSquare size={13} /><span>{c.title}<small>{new Date(c.updated).toLocaleDateString([], { month: 'short', day: 'numeric' })}</small></span></button><button className="delete-thread icon-button" disabled={busy || deleting} aria-label={`Delete research thread: ${c.title}`} onClick={() => setDeleteTarget(c.id)}><Trash2 size={13} /></button>{deleteTarget === c.id && <div className="delete-thread-confirm" role="group" aria-label="Confirm thread deletion"><p>Delete this thread and all its messages? Saved analyses remain in Analysis lab.</p><button disabled={deleting} onClick={() => void deleteThread(c.id)}>{deleting ? 'Deleting…' : 'Delete thread'}</button><button disabled={deleting} onClick={() => setDeleteTarget(null)}>Keep thread</button></div>}</div>)}
        <div className="harness-policy"><FileText size={16} /><b>Research you can inspect</b><p>Seven permitted MCP tools. Dated sources and isolated Python analysis. No trading.</p><span>{status.data?.model ?? 'Gemini'}<br />Up to {status.data?.max_tool_calls ?? 8} calls per question</span></div>
      </aside>
      <section className="chat-panel" aria-label="Research conversation">
        <div className="chat-heading"><button className="conversation-mobile-toggle" onClick={() => setHistoryOpen(v => !v)}><History size={14} />History<ChevronDown size={12} /></button><span><Sparkles size={14} />Meridian research</span><b>{status.data?.configured ? 'Gemini configured' : 'Gemini key required'}</b></div>
        {status.data && !status.data.configured && <div className="assistant-error"><Info size={15} />Add GEMINI_API_KEY to the local .env and restart the app.</div>}
        {status.data && !status.data.sec_configured && <div className="assistant-error"><Info size={15} />SEC_USER_AGENT needs an application name and contact email for company research.</div>}
        <div className="conversation-messages" ref={messagesEl}>
          {!messages.length && !busy && !loading && <div className="assistant-welcome"><div className="welcome-emblem"><Sparkles size={25} /></div><span className="eyebrow">YOUR RESEARCH, CONNECTED</span><h2>Start with a better question.</h2><p>Explore a company's performance, compare its peers, or understand what the chart is showing—with the evidence attached.</p><div className="suggestion-grid">{suggestions.map(s => <button key={s.title} onClick={() => void send(s.text)} disabled={!status.data?.configured}><span>{s.title}<ArrowUp size={13} /></span><p>{s.text}</p></button>)}</div></div>}
          {loading && !messages.length && <div className="research-loading"><LoaderCircle size={22} className="spin" />Opening saved research…</div>}
          {messages.map(message => message.role === 'user' ? <article key={message.id} className="user-message"><div>You <span>{message.symbol && `Context · ${message.symbol}`}</span></div><p>{message.text}</p></article> : <AssistantMessage key={message.id} message={message} />)}
          {busy && <div className="research-in-progress" role="status"><div><LoaderCircle size={16} className="spin" /><b>{progress}</b></div><ToolTrace traces={traces} expanded />{artifacts.length > 0 && <span>{artifacts.length} evidence result{artifacts.length > 1 ? 's' : ''} gathered · preparing the answer</span>}</div>}
          {error && <div className="assistant-error" role="alert"><Info size={15} /><span>{error}</span>{active && !busy && <button className="text-button" onClick={() => void api<Conversation>(`/conversations/${active}`).then(c => { setMessages(c.messages); setError(null); }).catch(e => setError(e.message))}>Reload saved results</button>}</div>}
        </div>
        <form className="chat-composer" onSubmit={e => { e.preventDefault(); void send(); }}><textarea value={draft} onChange={e => setDraft(e.target.value)} maxLength={3000} rows={2} disabled={busy} placeholder={`Ask about ${symbol}, compare Nasdaq stocks, or explore company filings…`} aria-label="Research question" onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); void send(); } }} />
          <div className="composer-bottom"><span><span className="composer-context">{symbol}</span>Nasdaq listings · IEX + SEC<span className="composer-count">{draft.length}/3000</span></span>{busy ? <button type="button" className="stop-research" onClick={() => void stop()}><CircleStop size={15} />Stop</button> : <button className="send-research" type="submit" aria-label="Send research question" disabled={!draft.trim() || !status.data?.configured || loading}><ArrowUp size={17} /></button>}</div></form>
        <div className="assistant-privacy"><Info size={11} /><span>Questions and fetched evidence are sent to Gemini. History is saved locally. Check sources and assumptions before relying on an answer.</span></div>
      </section>
    </div>}
  </div>;
}
