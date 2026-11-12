import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { ArrowLeft, ArrowRight, ChartNoAxesCombined, Check, Eye, EyeOff, FlaskConical, Info, LoaderCircle, LockKeyhole, Sparkles } from 'lucide-react';
import { api } from './api';
import './auth.css';

export type User = { id: string; email: string; name: string };
type Session = { user: User };
const CHANGE_KEY = 'meridian-auth-change-v1';
const Dashboard = lazy(() => import('./App'));

function announceSession() {
  try { localStorage.setItem(CHANGE_KEY, `${Date.now()}-${Math.random()}`); } catch { /* optional tab sync */ }
}

function LoginPage({ authenticated }: { authenticated: (user: User) => void }) {
  const [mode, setMode] = useState<'choice' | 'login' | 'signup'>('choice');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmation, setConfirmation] = useState('');
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const changeMode = (next: typeof mode) => { setMode(next); setError(null); setPassword(''); setConfirmation(''); setVisible(false); };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy || mode === 'choice') return;
    setError(null);
    if (mode === 'signup' && password !== confirmation) { setError('The passwords do not match.'); return; }
    setBusy(true);
    try {
      const result = await api<Session>(`/auth/${mode}`, {
        method: 'POST', body: JSON.stringify({ email: email.trim(), password, ...(mode === 'signup' ? { name: name.trim() } : {}) }),
      });
      announceSession();
      authenticated(result.user);
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not connect. Please retry.'); }
    finally { setBusy(false); }
  };

  const sample = () => { setMode('login'); setEmail('temp@mail.com'); setPassword('12345678'); setError(null); setVisible(false); };
  return <div className="auth-page">
    <header className="auth-header"><a className="brand" href="/" aria-label="Meridian home"><span className="brand-symbol">m</span><span>meridian<span className="brand-period">.</span></span></a><span className="auth-header-note"><LockKeyhole size={14} />Your research workspace</span></header>
    <div className="auth-layout">
      <section className="auth-story" aria-label="About Meridian">
        <span className="auth-kicker"><span />FINANCIAL HARNESS</span>
        <h1>A clearer view.<br />A better question.<br /><span>Your own space.</span></h1>
        <p>Explore Nasdaq stocks, connect the evidence and keep your research together.</p>
        <div className="auth-benefits">
          <div><ChartNoAxesCombined size={20} /><span><b>Follow the market</b><span>Live IEX prices and interactive stock charts.</span></span></div>
          <div><Sparkles size={20} /><span><b>Research with context</b><span>Your conversations, follow-ups and saved evidence.</span></span></div>
          <div><FlaskConical size={20} /><span><b>Explore the possibilities</b><span>Comparisons, calculations and what-if scenarios.</span></span></div>
        </div>
        <div className="auth-story-footer"><Check size={14} />Separate research history for every account</div>
      </section>
      <section className="auth-card" aria-labelledby="auth-title">
        {mode === 'choice' ? <>
          <span className="auth-card-icon"><LockKeyhole size={23} /></span>
          <span className="auth-kicker">WELCOME TO MERIDIAN</span>
          <h2 id="auth-title">Make room for<br />your next insight.</h2>
          <p>Log in to pick up your research, or create an account to start your own workspace.</p>
          <button className="auth-primary" onClick={() => changeMode('login')}>Log in<ArrowRight size={17} /></button>
          <button className="auth-secondary" onClick={() => changeMode('signup')}>Create an account<ArrowRight size={17} /></button>
        </> : <>
          <button className="auth-back" disabled={busy} onClick={() => changeMode('choice')}><ArrowLeft size={14} />Welcome</button>
          <div className="auth-tabs" role="group" aria-label="Choose login or signup"><button disabled={busy} aria-pressed={mode === 'login'} className={mode === 'login' ? 'selected' : ''} onClick={() => changeMode('login')}>Log in</button><button disabled={busy} aria-pressed={mode === 'signup'} className={mode === 'signup' ? 'selected' : ''} onClick={() => changeMode('signup')}>Sign up</button></div>
          <h2 id="auth-title">{mode === 'login' ? 'Welcome back.' : 'Your research starts here.'}</h2>
          <p>{mode === 'login' ? 'Log in to open your dashboard and saved chats.' : 'Create an account for your own chats and analyses.'}</p>
          <form onSubmit={event => void submit(event)}>
            <fieldset disabled={busy}>
              {mode === 'signup' && <label htmlFor="auth-name">Name<input id="auth-name" value={name} onChange={event => setName(event.target.value)} required maxLength={80} autoComplete="name" placeholder="Your name" /></label>}
              <label htmlFor="auth-email">Email address<input id="auth-email" type="email" value={email} onChange={event => setEmail(event.target.value)} required maxLength={254} autoComplete="username" placeholder="you@example.com" /></label>
              <label htmlFor="auth-password">Password<span className="auth-password"><input id="auth-password" type={visible ? 'text' : 'password'} value={password} onChange={event => setPassword(event.target.value)} required minLength={8} maxLength={128} autoComplete={mode === 'signup' ? 'new-password' : 'current-password'} placeholder={mode === 'signup' ? 'At least 8 characters' : 'Enter your password'} /><button type="button" aria-label={visible ? 'Hide password' : 'Show password'} aria-pressed={visible} onClick={() => setVisible(value => !value)}>{visible ? <EyeOff size={17} /> : <Eye size={17} />}</button></span></label>
              {mode === 'signup' && <label htmlFor="auth-confirmation">Confirm password<input id="auth-confirmation" type={visible ? 'text' : 'password'} value={confirmation} onChange={event => setConfirmation(event.target.value)} required minLength={8} maxLength={128} autoComplete="new-password" placeholder="Enter your password again" /></label>}
              {error && <div className="auth-error" role="alert"><Info size={16} /><span>{error}</span></div>}
              <button type="submit" className="auth-primary">{busy ? <><LoaderCircle size={17} className="spin" />{mode === 'login' ? 'Logging in…' : 'Creating account…'}</> : <>{mode === 'login' ? 'Log in' : 'Create account'}<ArrowRight size={17} /></>}</button>
            </fieldset>
          </form>
        </>}
        <div className="auth-demo"><div><b>Try the sample account</b><span>Email <code>temp@mail.com</code></span><span>Password <code>12345678</code></span></div><button disabled={busy} onClick={sample}>Use sample login<ArrowRight size={14} /></button></div>
        <p className="auth-local-note"><LockKeyhole size={12} />Accounts and history are saved on this local app.</p>
      </section>
    </div>
    <footer className="auth-footer"><span>Nasdaq research, brought together.</span><span>Market data · Company research · Analysis</span></footer>
  </div>;
}

export default function Auth() {
  const [user, setUser] = useState<User | null>(null);
  const [checking, setChecking] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [loggingOut, setLoggingOut] = useState(false);
  const sessionRevision = useRef(0);
  const refresh = useCallback(async (signal?: AbortSignal) => {
    const revision = ++sessionRevision.current;
    const current = () => !signal?.aborted && revision === sessionRevision.current;
    try {
      const response = await fetch('/api/auth/me', { credentials: 'same-origin', cache: 'no-store',
        signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(15000)]) : AbortSignal.timeout(15000) });
      if (!current()) return;
      if (response.status === 401) { setUser(null); setError(null); }
      else if (response.ok) { const session: Session = await response.json(); if (current()) { setUser(session.user); setError(null); } }
      else throw new Error('Could not check your session.');
    } catch { if (current()) setError('Cannot reach the app. Check the local server and retry.'); }
    finally { if (current()) setChecking(false); }
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    void refresh(controller.signal);
    const expired = () => { sessionRevision.current++; setUser(null); setChecking(false); setError(null); };
    const changed = (event: StorageEvent) => {
      if (event.key === CHANGE_KEY) { setUser(null); setChecking(true); void refresh(controller.signal); }
    };
    const focused = () => { void refresh(controller.signal); };
    window.addEventListener('meridian-session-expired', expired);
    window.addEventListener('storage', changed);
    window.addEventListener('focus', focused);
    return () => { controller.abort(); window.removeEventListener('meridian-session-expired', expired); window.removeEventListener('storage', changed); window.removeEventListener('focus', focused); };
  }, [refresh]);
  const logout = async () => {
    setLoggingOut(true); setError(null);
    try {
      await api('/auth/logout', { method: 'POST' });
      sessionRevision.current++;
      setUser(null);
      window.history.replaceState(null, '', location.pathname + location.search);
      announceSession();
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not log out. Please retry.'); }
    finally { setLoggingOut(false); }
  };
  if (checking) return <div className="auth-check" role="status"><LoaderCircle className="spin" size={26} /><span>Opening your workspace…</span></div>;
  if (!user && error) return <div className="auth-check"><Info size={25} /><p role="alert">{error}</p><button className="auth-secondary" onClick={() => { setChecking(true); void refresh(); }}>Retry connection</button></div>;
  if (!user) return <LoginPage authenticated={next => { sessionRevision.current++; setUser(next); setChecking(false); setError(null); }} />;
  return <>{error && <div className="auth-session-error" role="alert">{error}<button onClick={() => setError(null)}>Dismiss</button></div>}<Suspense fallback={<div className="auth-check" role="status"><LoaderCircle className="spin" size={26} /><span>Opening your dashboard…</span></div>}><Dashboard key={user.id} user={user} logout={() => void logout()} loggingOut={loggingOut} /></Suspense></>;
}
