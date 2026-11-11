import { memo, useEffect, useRef, useState } from 'react';
import { Activity, ArrowRight, Check, CircleStop, Code2, Download, FlaskConical, Info, LoaderCircle, Plus, RefreshCw, RotateCcw, Trash2 } from 'lucide-react';
import { api, usePoll } from './api';
import { EvidenceChart, Sources, formatNumber } from './EvidenceCard';
import type { Source } from './researchTypes';
import { seriesPalette } from './chartTheme';

type Kind = 'projection' | 'risk' | 'scenario' | 'python';
type Result = {
  summary: string; metrics: { label: string; value: number | null; unit: string }[];
  rows: Record<string, string | number | boolean | null>[];
  series: { label: string; points: { date: string; value: number }[] }[];
  assumptions: string[]; warnings: string[];
};
type Job = {
  id: string; title: string; status: 'queued' | 'running' | 'retrying' | 'complete' | 'failed' | 'cancelled';
  input: { kind: Kind; symbols: string[]; horizon: number; investment: number; annual_return: number; shock_percent: number };
  created: string; updated: string; progress: number; stage: string; attempts: number; max_attempts: number;
  error: string | null; result?: Result | null; code?: string | null; sources?: Source[];
  dataset?: { prices: { date: string }[]; fetched_at: string } | null;
  events: { at: string; message: string }[]; logs?: { stdout: string; stderr: string }; sandbox_id?: string;
};
type Status = { configured: boolean; queue_connected: boolean; worker_online: boolean; timeout_seconds: number; python_example: string };
const live = (job: Job) => ['queued', 'running', 'retrying'].includes(job.status);
const presets: { kind: Kind; title: string; description: string }[] = [
  { kind: 'projection', title: 'Bootstrap projection', description: 'Resample observed returns into 500 hypothetical paths.' },
  { kind: 'risk', title: 'Historical risk', description: 'Volatility, drawdown, return quantiles and correlations.' },
  { kind: 'scenario', title: 'What-if scenario', description: 'Explore an assumed growth rate and immediate price shock.' },
  { kind: 'python', title: 'Custom Python', description: 'Run your own calculation on the supplied price dataset.' },
];
const display = (v: unknown) => v == null ? '—' : typeof v === 'number' ? v.toLocaleString('en-US', { maximumFractionDigits: 4 }) : String(v);

const ResultView = memo(function ResultView({ job }: { job: Job }) {
  const result = job.result;
  if (!result) return null;
  const columns = [...new Set(result.rows.flatMap(row => Object.keys(row)))];
  const series = result.series.map(s => ({ symbol: s.label, points: s.points.map(p => ({ time: Date.parse(`${p.date}T12:00:00Z`) / 1000, value: p.value })) }));
  return <div className="analysis-result">
    <p className="analysis-summary">{result.summary}</p>
    {!!result.metrics.length && <div className="research-metrics analysis-metrics">{result.metrics.map(m => <div key={m.label}><span>{m.label}</span><b>{m.unit === 'USD' ? formatNumber(m.value, 'price') : m.unit === '%' ? formatNumber(m.value, 'percent') : display(m.value)}</b><small>{m.unit === 'USD' ? 'USD' : m.unit}</small></div>)}</div>}
    {!!series.length && <><div className="comparison-legend">{series.map((s, i) => <span key={s.symbol}><i style={{ background: seriesPalette[i % seriesPalette.length] }} />{s.symbol}</span>)}</div><EvidenceChart series={series} valueKind={job.input.kind === 'python' ? '' : 'usd'} /></>}
    {!!columns.length && <div className="research-table analysis-table"><table><thead><tr>{columns.map(c => <th key={c}>{c.replaceAll('_', ' ')}</th>)}</tr></thead><tbody>{result.rows.map((row, i) => <tr key={i}>{columns.map(c => <td key={c}>{display(row[c])}</td>)}</tr>)}</tbody></table></div>}
    {!!result.warnings.length && <div className="evidence-warnings">{result.warnings.map((w, i) => <p key={i}><Info size={13} />{w}</p>)}</div>}
    <details className="analysis-basis" open><summary>Assumptions & calculation basis</summary><ul>{result.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul></details>
  </div>;
});

function JobDetail({ id, changed, requestDelete }: { id: string; changed: () => void; requestDelete: (job: Job) => void }) {
  const [pollInterval, setPollInterval] = useState<number | null>(2500);
  const state = usePoll<Job>(`/analyses/${id}`, pollInterval);
  useEffect(() => {
    setPollInterval(state.data && !live(state.data) ? null : 2500);
  }, [state.data?.status]);
  const [acting, setActing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const job = state.data;
  const act = async (action: 'cancel' | 'retry') => {
    setActing(true); setError(null);
    try { await api(`/analyses/${id}/${action}`, { method: 'POST' }); state.reload(); changed(); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not update analysis.'); }
    finally { setActing(false); }
  };
  return <section className="analysis-detail" aria-label="Saved analysis">
    {state.error && <div className="assistant-error" role="alert">{state.error}<button onClick={state.reload} className="text-button">Retry</button></div>}
    {!job && !state.error && <div className="research-loading"><LoaderCircle className="spin" size={22} />Opening saved analysis…</div>}
    {job && <>
      <div className="analysis-detail-heading"><div><span className="eyebrow">SAVED ANALYSIS · {job.input.kind.toUpperCase()}</span><h2>{job.title}</h2><p>{new Date(job.created).toLocaleString()} · Attempt {job.attempts}/{job.max_attempts}</p></div><span className={`job-status ${job.status}`}>{job.status === 'running' ? <LoaderCircle className="spin" size={13} /> : job.status === 'complete' ? <Check size={13} /> : null}{job.status}</span></div>
      <div className="analysis-actions">{live(job) && <button disabled={acting} onClick={() => void act('cancel')}><CircleStop size={14} />Cancel analysis</button>}{['failed', 'cancelled'].includes(job.status) && <button disabled={acting} onClick={() => void act('retry')}><RotateCcw size={14} />Retry saved inputs</button>}<a href={`/api/analyses/${id}/download/result`} download><Download size={13} />Full JSON</a>{job.result?.rows.length ? <a href={`/api/analyses/${id}/download/csv`} download><Download size={13} />Table CSV</a> : null}{job.dataset && <a href={`/api/analyses/${id}/download/dataset`} download>Dataset JSON</a>}{job.code && <a href={`/api/analyses/${id}/download/script`} download>Python script</a>}</div>
      <button className="analysis-delete-action" disabled={acting} onClick={() => requestDelete(job)}><Trash2 size={14} />Delete analysis</button>
      {error && <div className="assistant-error" role="alert">{error}</div>}
      {live(job) && <div className="analysis-progress" role="status"><div><LoaderCircle className="spin" size={15} /><b>{job.stage}</b><span>{job.progress}%</span></div><progress max={100} value={job.progress} /><p>You can leave this page. The worker continues, and results stay saved locally.</p></div>}
      {job.error && <div className="assistant-error" role="alert"><Info size={15} />{job.error}</div>}
      {job.status === 'cancelled' && <p className="analysis-muted">Cancelled. No result from this attempt will be published. An active sandbox is cleaned up by the worker or its timeout.</p>}
      <ResultView job={job} />
      {job.dataset && <p className="analysis-dataset-note">{job.dataset.prices.length} common daily observations · {job.dataset.prices[0]?.date} to {job.dataset.prices.at(-1)?.date} · Fetched {new Date(job.dataset.fetched_at).toLocaleString()} · IEX / split adjusted</p>}
      <Sources sources={job.sources ?? []} />
      <details className="analysis-audit"><summary><Activity size={13} />Execution timeline</summary>{job.events.map((e, i) => <div key={i}><time>{new Date(e.at).toLocaleTimeString()}</time><span>{e.message}</span></div>)}</details>
      {job.code && <details className="analysis-audit"><summary><Code2 size={13} />Inspect executed Python</summary><pre>{job.code}</pre></details>}
      {job.logs && <details className="analysis-audit"><summary>Sandbox stdout & stderr</summary><pre>{job.logs.stdout || '(no stdout)'}{job.logs.stderr ? `\nSTDERR\n${job.logs.stderr}` : ''}</pre></details>}
      <p className="analysis-muted">E2B sandbox · no app credentials · outbound internet disabled{job.sandbox_id ? ` · ${job.sandbox_id}` : ''}</p>
    </>}
  </section>;
}

export default function AnalysisWorkspace({ symbol, requestedId }: { symbol: string; requestedId: string | null }) {
  const [selected, setSelected] = useState<string | null>(requestedId);
  const [kind, setKind] = useState<Kind>('projection');
  const [symbols, setSymbols] = useState(symbol);
  const [investment, setInvestment] = useState('10000');
  const [horizon, setHorizon] = useState('63');
  const [annual, setAnnual] = useState('8');
  const [shock, setShock] = useState('-10');
  const [code, setCode] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Job | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const deleteDialog = useRef<HTMLDialogElement>(null);
  const list = usePoll<{ analyses: Job[] }>('/analyses', 5000);
  const status = usePoll<Status>('/analyses/status', 15000);
  useEffect(() => { if (requestedId) setSelected(requestedId); }, [requestedId]);
  useEffect(() => { if (status.data?.python_example) setCode(current => current || status.data!.python_example); }, [status.data?.python_example]);
  useEffect(() => {
    if (deleteTarget) deleteDialog.current?.showModal();
    else deleteDialog.current?.close();
  }, [deleteTarget]);
  const requestDelete = (job: Job) => { setDeleteError(null); setDeleteTarget(job); };
  const deleteAnalysis = async () => {
    if (!deleteTarget || deleting) return;
    setDeleting(true); setDeleteError(null);
    try {
      await api(`/analyses/${deleteTarget.id}`, { method: 'DELETE' });
      if (selected === deleteTarget.id) setSelected(null);
      if (location.hash === `#analysis/${deleteTarget.id}`) window.history.replaceState(null, '', location.pathname + location.search);
      setDeleteTarget(null); list.reload();
    } catch (e) { setDeleteError(e instanceof Error ? e.message : 'Could not delete analysis.'); }
    finally { setDeleting(false); }
  };

  const submit = async () => {
    if (submitting) return;
    setSubmitting(true); setError(null);
    try {
      const tickers = symbols.toUpperCase().split(/[\s,]+/).filter(Boolean);
      if (!tickers.length || tickers.length > 3 || new Set(tickers).size !== tickers.length) throw new Error('Enter one to three distinct Nasdaq symbols.');
      const job = await api<Job>('/analyses', { method: 'POST', body: JSON.stringify({ kind, symbols: tickers,
        investment: Number(investment), horizon: Number(horizon), annual_return: Number(annual),
        shock_percent: Number(shock), code: kind === 'python' ? code : '' }) });
      setSelected(job.id); list.reload();
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not create analysis.'); }
    finally { setSubmitting(false); }
  };
  return <div className="research-workspace analysis-workspace">
    <div className="research-page-heading"><div><div className="eyebrow">FROM QUESTION TO CALCULATION</div><h1>Analysis lab<span>.</span></h1><p>Explore possibilities. Inspect the Python. Keep the evidence.</p></div><span className="read-only-badge"><FlaskConical size={13} />ISOLATED EXECUTION</span></div>
    <div className="analysis-service-status"><span><i className={status.data?.configured ? 'ready' : ''} />E2B {status.data?.configured ? 'configured' : 'key required'}</span><span><i className={status.data?.queue_connected ? 'ready' : ''} />Queue {status.data?.queue_connected ? 'connected' : 'offline'}</span><span><i className={status.data?.worker_online ? 'ready' : ''} />Worker {status.data?.worker_online ? 'online' : 'waiting / offline'}</span><small>Live market inputs · saved local results</small></div>
    {status.error && <div className="assistant-error" role="alert">{status.error}</div>}
    <div className="analysis-layout"><aside className="analysis-sidebar"><button className="new-conversation" onClick={() => { setSelected(null); setError(null); }}><Plus size={15} />New analysis</button><div className="conversation-label">SAVED ON THIS MACHINE</div>{list.error && <div className="assistant-error">{list.error}<button className="text-button" onClick={list.reload}>Retry</button></div>}{!list.data?.analyses.length && <p className="no-conversations">Your analyses will appear here.</p>}{list.data?.analyses.map(j => <div className="analysis-list-row" key={j.id}><button className={`analysis-list-item ${selected === j.id ? 'active' : ''}`} onClick={() => setSelected(j.id)}><span><b>{j.title}</b><small>{j.input.symbols.join(' · ')} · {new Date(j.created).toLocaleDateString()}</small></span><i className={`job-state-dot ${j.status}`} aria-label={j.status} /></button><button className="icon-button analysis-delete-icon" aria-label={`Delete analysis: ${j.title}`} onClick={() => requestDelete(j)}><Trash2 size={14} /></button></div>)}<p className="analysis-sidebar-note">Jobs continue when you leave. No trades are placed. Model-generated scripts execute only in E2B.</p></aside>
      {selected ? <JobDetail key={selected} id={selected} changed={list.reload} requestDelete={requestDelete} /> : <section className="analysis-create"><div className="analysis-create-intro"><FlaskConical size={22} /><div><h2>Make the assumptions explicit.</h2><p>Start with a preset, or write a Python calculation. Each job saves its data, script and result.</p></div></div>
        <div className="analysis-presets">{presets.map(p => <button key={p.kind} className={kind === p.kind ? 'active' : ''} onClick={() => setKind(p.kind)}><span>{p.title}{kind === p.kind && <Check size={14} />}</span><p>{p.description}</p></button>)}</div>
        <form onSubmit={e => { e.preventDefault(); void submit(); }}><div className="analysis-form-grid"><label>Nasdaq symbols<input value={symbols} onChange={e => setSymbols(e.target.value)} placeholder="AAPL, MSFT, NVDA" maxLength={50} required /><small>One to three distinct listings · equal weights</small></label><label>Initial investment · USD<input type="number" min={1} max={100000000} step="any" value={investment} onChange={e => setInvestment(e.target.value)} required /></label>{kind !== 'risk' && <label>Horizon · trading observations<input type="number" min={5} max={252} step={1} value={horizon} onChange={e => setHorizon(e.target.value)} required /><small>5–252 observations · 63 ≈ one quarter</small></label>}{kind === 'scenario' && <><label>Assumed annual return · %<input type="number" min={-90} max={100} step="any" value={annual} onChange={e => setAnnual(e.target.value)} required /></label><label>Immediate price shock · %<input type="number" min={-90} max={200} step="any" value={shock} onChange={e => setShock(e.target.value)} required /></label></>}</div>
        {kind === 'python' && <div className="python-editor"><div><label htmlFor="analysis-python-code">Python script</label><button type="button" className="text-button" onClick={() => setCode(status.data?.python_example ?? '')}><RefreshCw size={12} />Reset example</button></div><p>Read <code>/home/user/data.json</code>; write <code>/home/user/result.json</code>. Standard library, NumPy and pandas are available. No network access or package installs.</p><textarea id="analysis-python-code" value={code} onChange={e => setCode(e.target.value)} spellCheck={false} rows={17} maxLength={16000} required /><details><summary>Dataset & output schema</summary><pre>{`Input: {symbols: ["AAPL"], prices: [{date: "YYYY-MM-DD", AAPL: 123.45}], input: {...}}
Output: {summary: "...", metrics: [{label: "...", value: 1.2, unit: "%"}],
 rows: [{symbol: "AAPL", value: 1.2}],
 series: [{label: "Series", points: [{date: "YYYY-MM-DD", value: 1.2}]}],
 assumptions: ["..."], warnings: ["..."]}
Use finite numbers; dates must be unique and ascending. Max 6 series,
1000 rows/points per series, 16 metrics, 20 columns, 2 MB result.json.`}</pre></details></div>}
        <div className="analysis-disclosure"><Info size={15} /><p>Uses up to one year of common daily IEX closes. Presets run in an E2B cloud sandbox using your account credits. Projections are hypothetical experiments; what-if results follow your assumptions. Data and scripts leave this machine for execution.</p></div>
        {status.data && !status.data.configured && <div className="assistant-error">Add E2B_API_KEY to .env, then recreate the app and worker.</div>}{status.data && (!status.data.queue_connected || !status.data.worker_online) && <p className="analysis-muted">The queue or worker is not ready. Submitted jobs remain saved and start when services recover.</p>}
        {error && <div className="assistant-error" role="alert">{error}</div>}<button className="analysis-submit" type="submit" disabled={submitting || !status.data?.configured}>{submitting ? <LoaderCircle className="spin" size={16} /> : <FlaskConical size={16} />}{submitting ? 'Saving analysis…' : 'Run isolated analysis'}<ArrowRight size={16} /></button>
        </form></section>}
    </div>
    <dialog ref={deleteDialog} className="analysis-delete-dialog" aria-labelledby="analysis-delete-title" onCancel={e => { if (deleting) e.preventDefault(); else setDeleteTarget(null); }} onClick={e => { if (e.target === deleteDialog.current && !deleting) setDeleteTarget(null); }}>
      <Trash2 size={23} /><h2 id="analysis-delete-title">Delete this analysis?</h2><p><b>{deleteTarget?.title}</b></p><p>This permanently removes its saved data, script, logs and result. Any running work will be stopped. Research conversations remain saved.</p>
      {deleteError && <div className="assistant-error" role="alert">{deleteError}</div>}
      <div className="analysis-delete-confirm-actions"><button autoFocus disabled={deleting} onClick={() => setDeleteTarget(null)}>Keep analysis</button><button className="confirm-delete-analysis" disabled={deleting} onClick={() => void deleteAnalysis()}>{deleting ? <LoaderCircle size={14} className="spin" /> : <Trash2 size={14} />}{deleting ? 'Deleting…' : 'Delete analysis'}</button></div>
    </dialog>
  </div>;
}
