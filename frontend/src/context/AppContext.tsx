import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { fetchCached, invalidateCache, useCachedQuery } from '../lib/cache';
import { ToastViewport, type ToastItem } from '../components/Toast';
import type { BootstrapData, PendingSavePayload } from '../types';

interface AppContextValue {
  bootstrap: BootstrapData | null;
  refreshBootstrap: () => Promise<void>;
  pauseAi: boolean;
  setPauseAi: (v: boolean) => void;
  effectiveOffline: boolean;
  pendingSaves: Record<string, PendingSavePayload>;
  rememberPending: (item: PendingSavePayload) => void;
  forgetPending: (key: string) => void;
  cmdOpen: boolean;
  setCmdOpen: (v: boolean) => void;
  shortcutsOpen: boolean;
  setShortcutsOpen: (v: boolean) => void;
  zenMode: boolean;
  setZenMode: (v: boolean) => void;
  editorTheme: 'dark' | 'light';
  setEditorTheme: (v: 'dark' | 'light') => void;
  toast: (message: string, tone?: ToastItem['tone']) => void;
}

const AppContext = createContext<AppContextValue | null>(null);

export function AppProvider({ children }: { children: React.ReactNode }) {
  const { data: bootstrap, refresh } = useCachedQuery<BootstrapData>('/api/bootstrap', { staleMs: 30000 });

  const [pauseAi, setPauseAi] = useState<boolean>(() => {
    try {
      return sessionStorage.getItem('ls_pause_ai') === '1';
    } catch {
      return false;
    }
  });
  const [editorTheme, setEditorTheme] = useState<'dark' | 'light'>(() => {
    try {
      return localStorage.getItem('ls_editor_theme') === 'light' ? 'light' : 'dark';
    } catch {
      return 'dark';
    }
  });
  const [pendingSaves, setPendingSaves] = useState<Record<string, PendingSavePayload>>({});
  const pendingSequence = useRef(0);
  const [cmdOpen, setCmdOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [zenMode, setZenMode] = useState(false);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const toastIdRef = useRef(1);

  const toast = useCallback((message: string, tone: ToastItem['tone'] = 'info') => {
    const id = toastIdRef.current++;
    setToasts((prev) => [...prev.slice(-2), { id, message, tone }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 2600);
  }, []);

  const refreshBootstrap = useCallback(async () => {
    invalidateCache(['/api/bootstrap']);
    await refresh(true);
  }, [refresh]);

  useEffect(() => {
    fetchCached<BootstrapData>('/api/bootstrap', { staleMs: 30000, silent: true }).catch(() => {});
  }, []);

  useEffect(() => {
    try {
      sessionStorage.setItem('ls_pause_ai', pauseAi ? '1' : '0');
    } catch {
      /* ignore */
    }
  }, [pauseAi]);

  useEffect(() => {
    try {
      localStorage.setItem('ls_editor_theme', editorTheme);
    } catch {
      /* ignore */
    }
  }, [editorTheme]);

  // Global Ctrl+K / Cmd+K shortcut for Command Palette
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setCmdOpen((prev) => !prev);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const rememberPending = useCallback((item: PendingSavePayload) => {
    const key = item.recovery_id
      ? JSON.stringify([item.lang, item.pid, item.recovery_id])
      : `legacy:${++pendingSequence.current}`;
    setPendingSaves((prev) => ({ ...prev, [key]: item }));
  }, []);

  const forgetPending = useCallback((key: string) => {
    setPendingSaves((prev) => {
      const next = { ...prev };
      delete next[key];
      return next;
    });
  }, []);

  const effectiveOffline = Boolean(bootstrap?.ai_disabled || pauseAi);

  return (
    <AppContext.Provider
      value={{
        bootstrap,
        refreshBootstrap,
        pauseAi,
        setPauseAi,
        effectiveOffline,
        pendingSaves,
        rememberPending,
        forgetPending,
        cmdOpen,
        setCmdOpen,
        shortcutsOpen,
        setShortcutsOpen,
        zenMode,
        setZenMode,
        editorTheme,
        setEditorTheme,
        toast,
      }}
    >
      {children}
      <ToastViewport items={toasts} />
    </AppContext.Provider>
  );
}

export function useApp() {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('useApp must be used within AppProvider');
  return ctx;
}
