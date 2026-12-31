/** Lightweight zero-dependency SWR client cache with in-flight deduplication & hover prefetching. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from './api';

interface CacheEntry<T = unknown> {
  data: T;
  updatedAt: number;
}

const store = new Map<string, CacheEntry>();
const inflight = new Map<string, Promise<unknown>>();
const listeners = new Set<() => void>();
const dashboardRefreshListeners = new Set<() => void>();

let activeRequests = 0;
const netListeners = new Set<(count: number) => void>();

function bumpNetwork(delta: number) {
  activeRequests = Math.max(0, activeRequests + delta);
  netListeners.forEach((fn) => fn(activeRequests));
}

export function subscribeNetworkPending(listener: (count: number) => void): () => void {
  netListeners.add(listener);
  listener(activeRequests);
  return () => {
    netListeners.delete(listener);
  };
}

export function getCached<T>(url: string): T | undefined {
  return store.get(url)?.data as T | undefined;
}

export function isFresh(url: string, staleMs: number): boolean {
  const hit = store.get(url);
  return Boolean(hit && Date.now() - hit.updatedAt < staleMs);
}

export async function fetchCached<T>(
  url: string,
  options?: { staleMs?: number; force?: boolean; silent?: boolean },
): Promise<T> {
  const staleMs = options?.staleMs ?? 15000;
  if (!options?.force && isFresh(url, staleMs)) {
    return store.get(url)!.data as T;
  }
  const pending = inflight.get(url);
  if (pending) {
    return pending as Promise<T>;
  }
  const silent = Boolean(options?.silent);
  if (!silent) bumpNetwork(1);
  const req = api
    .get<T>(url)
    .then((data) => {
      if (inflight.get(url) === req) {
        store.set(url, { data, updatedAt: Date.now() });
        listeners.forEach((fn) => fn());
      }
      return data;
    })
    .finally(() => {
      if (inflight.get(url) === req) inflight.delete(url);
      if (!silent) bumpNetwork(-1);
    });
  inflight.set(url, req);
  return req;
}

export function prefetchUrl(url: string, staleMs = 20000): void {
  if (isFresh(url, staleMs) || inflight.has(url)) return;
  fetchCached(url, { staleMs, silent: true }).catch(() => {
    /* ignore prefetch failures */
  });
}

export function invalidateCache(prefixes?: string[]): void {
  if (!prefixes || prefixes.length === 0) {
    store.clear();
  } else {
    for (const key of Array.from(store.keys())) {
      if (prefixes.some((p) => key.startsWith(p))) {
        store.delete(key);
      }
    }
  }
  listeners.forEach((fn) => fn());
}

export function invalidateLearningCaches(): void {
  invalidateCache([
    '/api/bootstrap',
    '/api/home',
    '/api/paths',
    '/api/mistakes',
    '/api/dashboard',
    '/api/diagnostic',
    '/api/catalog',
    '/api/courses/',
    '/api/problems/',
  ]);
}

export function refreshDashboardAfterPendingSave(): void {
  const prefix = '/api/dashboard';
  invalidateCache([prefix]);
  // A request started before the write might still return the old history.
  for (const url of inflight.keys()) {
    if (url.startsWith(prefix)) inflight.delete(url);
  }
  dashboardRefreshListeners.forEach((listener) => listener());
}

export function subscribeDashboardRefresh(listener: () => void): () => void {
  dashboardRefreshListeners.add(listener);
  return () => { dashboardRefreshListeners.delete(listener); };
}

export function useCachedQuery<T>(
  url: string | null,
  options?: { staleMs?: number },
): {
  data: T | null;
  loading: boolean;
  error: string;
  refresh: (force?: boolean) => Promise<void>;
  setData: React.Dispatch<React.SetStateAction<T | null>>;
} {
  const staleMs = options?.staleMs ?? 15000;
  const [data, setData] = useState<T | null>(() => (url ? (getCached<T>(url) ?? null) : null));
  const [loading, setLoading] = useState<boolean>(() => Boolean(url && !getCached<T>(url)));
  const [error, setError] = useState<string>('');
  const urlRef = useRef(url);
  const requestId = useRef(0);
  urlRef.current = url;

  const refresh = useCallback(
    async (force = false) => {
      const target = urlRef.current;
      if (!target) return;
      const id = ++requestId.current;
      const cached = getCached<T>(target);
      if (cached !== undefined) {
        setData(cached);
        setLoading(false);
        if (!force && isFresh(target, staleMs)) return;
      } else {
        setLoading(true);
      }
      setError('');
      try {
        const fresh = await fetchCached<T>(target, { staleMs, force });
        if (urlRef.current === target && id === requestId.current) {
          setData(fresh);
        }
      } catch (e) {
        if (urlRef.current === target && id === requestId.current) {
          setError(e instanceof Error ? e.message : '加载失败');
        }
      } finally {
        if (urlRef.current === target && id === requestId.current) {
          setLoading(false);
        }
      }
    },
    [staleMs],
  );

  useEffect(() => {
    if (!url) {
      setData(null);
      setLoading(false);
      return;
    }
    const cached = getCached<T>(url);
    if (cached !== undefined) {
      setData(cached);
      setLoading(false);
    } else {
      setData(null);
      setLoading(true);
    }
    refresh(false);
  }, [url, refresh]);

  return { data, loading, error, refresh, setData };
}
