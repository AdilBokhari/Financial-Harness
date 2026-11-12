import { useCallback, useEffect, useRef, useState } from 'react';
import type { MarketEvent, StreamStatus } from './types';

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...init,
    credentials: 'same-origin',
    signal: init?.signal ?? AbortSignal.timeout(45000),
    headers: { ...(init?.body ? { 'Content-Type': 'application/json' } : {}), ...init?.headers },
  });
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith('/auth/')) window.dispatchEvent(new Event('meridian-session-expired'));
    const body = await response.json().catch(() => ({}));
    const detail = typeof body.detail === 'string' ? body.detail
      : Array.isArray(body.detail) ? body.detail.map((item: { msg?: string }) => item.msg ?? 'Invalid input.').join(' ')
      : `Request failed (${response.status}).`;
    throw new Error(detail);
  }
  return response.json() as Promise<T>;
}

export function usePoll<T>(path: string | null, interval: number | null = 30000) {
  const [result, setResult] = useState<{ path: string; value: T } | null>(null);
  const [failure, setFailure] = useState<{ path: string; message: string } | null>(null);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(false);
  const reload = useCallback(() => setRevision(n => n + 1), []);
  useEffect(() => {
    if (!path) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const controller = new AbortController();
    const load = async () => {
      setLoading(true);
      try {
        const value = await api<T>(path, { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(45000)]) });
        if (!cancelled) {
          setResult({ path, value });
          setFailure(null);
        }
      } catch (error) {
        if (!cancelled) setFailure({ path, message: error instanceof Error ? error.message : 'Data unavailable.' });
      } finally {
        if (!cancelled) {
          setLoading(false);
          if (interval !== null) timer = setTimeout(load, interval);
        }
      }
    };
    void load();
    return () => { cancelled = true; clearTimeout(timer); controller.abort(); };
  }, [path, interval, revision]);
  return {
    data: result?.path === path ? result.value : null,
    error: failure?.path === path ? failure.message : null,
    loading, reload,
  };
}

export function useStream(symbol: string, onEvent: (event: MarketEvent) => void, onWatchlist: () => void, revision = 0) {
  const events = useRef(onEvent);
  const watches = useRef(onWatchlist);
  useEffect(() => { events.current = onEvent; watches.current = onWatchlist; });
  const [status, setStatus] = useState<StreamStatus | null>(null);
  useEffect(() => {
    let closed = false;
    let socket: WebSocket;
    let timer: ReturnType<typeof setTimeout>;
    let attempts = 0;
    const pending = new Map<string, MarketEvent>();
    const flush = setInterval(() => {
      pending.forEach(event => events.current(event));
      pending.clear();
    }, 100);
    const connect = () => {
      const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
      socket = new WebSocket(`${protocol}//${location.host}/api/stream?symbol=${encodeURIComponent(symbol)}`);
      socket.onmessage = event => {
        const data = JSON.parse(event.data);
        if (data.type === 'status' || data.type === 'heartbeat') {
          const next = data.type === 'heartbeat' ? data.status : data;
          setStatus(next);
          if (next.state === 'connected') attempts = 0;
        } else if (data.type === 'market') {
          const tick: MarketEvent = data.event;
          pending.set(`${tick.S}:${tick.T}`, tick);
        } else if (data.type === 'watchlist') {
          watches.current();
        } else if (data.type === 'error') {
          setStatus({ state: 'error', message: data.message, symbols: [], limit: 30, last_event: null });
        }
      };
      socket.onclose = event => {
        if (closed || event.code === 1008) return;
        setStatus({ state: 'reconnecting', message: 'Connection lost. Reconnecting automatically…', symbols: [], limit: 30, last_event: null });
        timer = setTimeout(connect, Math.min(1000 * 2 ** attempts++, 30000));
      };
      socket.onerror = () => socket.close();
    };
    connect();
    return () => { closed = true; clearTimeout(timer); clearInterval(flush); socket?.close(); };
  }, [symbol, revision]);
  return status;
}
