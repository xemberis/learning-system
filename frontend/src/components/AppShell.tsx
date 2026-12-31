import React, { useEffect, useRef, useState } from 'react';
import { NavLink, useLocation, useNavigate } from 'react-router-dom';
import {
  Home,
  Search,
  Route,
  BookMarked,
  BarChart3,
  Menu,
  X,
  WifiOff,
  Wifi,
  ShieldAlert,
  PanelLeftClose,
  PanelLeftOpen,
  Keyboard,
} from 'lucide-react';
import { useApp } from '../context/AppContext';
import { subscribeNetworkPending } from '../lib/cache';
import { prefetchRoute } from '../lib/routePreload';
import { useDialogA11y } from '../lib/useDialogA11y';
import { CourseBadge } from './BrandIcons';
import { CommandPalette } from './CommandPalette';
import { PendingBanner } from './PendingBanner';
import { ShortcutsModal } from './ShortcutsModal';

function isTypingTarget(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el) return false;
  const tag = el.tagName;
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable) {
    return true;
  }
  return Boolean(el.closest?.('.cm-editor'));
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const {
    bootstrap,
    pauseAi,
    setPauseAi,
    setCmdOpen,
    setShortcutsOpen,
    zenMode,
    setZenMode,
  } = useApp();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [netPending, setNetPending] = useState(0);
  const location = useLocation();
  const navigate = useNavigate();
  const gChordAtRef = useRef<number>(0);
  const mobileDrawerRef = useRef<HTMLDivElement | null>(null);

  const isPractice = location.pathname.startsWith('/practice/');
  const [manualCollapse, setManualCollapse] = useState<boolean | null>(null);
  const collapsed = manualCollapse !== null ? manualCollapse : isPractice;
  const hideChrome = isPractice && zenMode;

  useDialogA11y(mobileOpen && !hideChrome, mobileDrawerRef, setMobileOpen);

  useEffect(() => {
    setManualCollapse(null);
    if (!isPractice && zenMode) {
      setZenMode(false);
    }
  }, [isPractice, zenMode, setZenMode]);

  useEffect(() => subscribeNetworkPending(setNetPending), []);

  useEffect(() => {
    if (!mobileOpen) return;
    const desktop = window.matchMedia('(min-width: 64rem)');
    const closeHiddenDrawer = () => {
      if (desktop.matches) setMobileOpen(false);
    };
    desktop.addEventListener('change', closeHiddenDrawer);
    return () => desktop.removeEventListener('change', closeHiddenDrawer);
  }, [mobileOpen]);

  // Global keyboard-first shortcuts: '[', '?', and Linear-style 'G' chords (G H / G P / G M / G C / G D)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (isTypingTarget(e.target)) return;

      const key = e.key.toLowerCase();
      const now = Date.now();

      // Second key of G chord
      if (now - gChordAtRef.current < 800) {
        gChordAtRef.current = 0;
        if (key === 'h') {
          e.preventDefault();
          navigate('/');
          return;
        }
        if (key === 'p') {
          e.preventDefault();
          navigate('/paths');
          return;
        }
        if (key === 'm') {
          e.preventDefault();
          navigate('/mistakes');
          return;
        }
        if (key === 'c') {
          e.preventDefault();
          navigate('/catalog');
          return;
        }
        if (key === 'd') {
          e.preventDefault();
          navigate('/dashboard');
          return;
        }
      }

      if (key === 'g') {
        gChordAtRef.current = now;
        return;
      }
      if (e.key === '[') {
        e.preventDefault();
        setManualCollapse((prev) => !(prev !== null ? prev : isPractice));
        return;
      }
      if (e.key === '?') {
        e.preventDefault();
        setShortcutsOpen(true);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [isPractice, navigate, setShortcutsOpen]);

  const effectiveOffline = Boolean(bootstrap?.ai_disabled || pauseAi);

  const navItems = [
    { to: '/', label: '主页', icon: Home, end: true },
    { to: '/paths', label: '学习路径', icon: Route },
    {
      to: '/mistakes',
      label: '错题与复习',
      icon: BookMarked,
      badge: (bootstrap?.counts.due || 0) + (bootstrap?.counts.wrong || 0),
    },
    { to: '/catalog', label: '找题与草稿', icon: Search },
    { to: '/dashboard', label: '学习面板', icon: BarChart3 },
  ];

  const renderSidebar = (isSlim: boolean) => (
    <div className="flex h-full flex-col justify-between bg-[#FBFCFB] px-2.5 py-3.5 select-none">
      <div className="space-y-4">
        {/* Brand Row */}
        <div className={`flex items-center ${isSlim ? 'justify-center' : 'justify-between px-1'}`}>
          <button
            type="button"
            title="回到主页 (G H)"
            onMouseEnter={() => prefetchRoute('/', effectiveOffline)}
            onClick={() => {
              navigate('/');
              setMobileOpen(false);
            }}
            className="flex min-w-0 items-center gap-2.5 text-left"
          >
            <div className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-[#143D32] font-mono text-xs font-extrabold text-white ring-1 ring-inset ring-white/15">
              &gt;_
            </div>
            {!isSlim && (
              <div className="min-w-0">
                <div className="truncate text-[13px] font-bold tracking-tight text-[#13221F]">学习工作台</div>
                <div className="text-[10.5px] text-[#5C706B] tabular-nums">v{bootstrap?.version || '0.6.5'}</div>
              </div>
            )}
          </button>
          <button
            type="button"
            className="rounded-lg p-1.5 text-[#536863] transition-colors hover:bg-[#EAF4EE] lg:hidden"
            onClick={() => setMobileOpen(false)}
            aria-label="关闭侧栏"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Ctrl+K Search Trigger */}
        <button
          type="button"
          title="命令面板：搜题 / 快捷操作 (Ctrl+K)"
          data-focus-peer="commands"
          onClick={() => {
            setCmdOpen(true);
            setMobileOpen(false);
          }}
          className={`flex w-full items-center rounded-lg border border-[#102821]/10 bg-white text-xs text-[#536863] shadow-2xs transition-colors hover:border-[#1F6852]/40 hover:text-[#144435] ${
            isSlim ? 'justify-center p-2' : 'justify-between px-2.5 py-1.5'
          }`}
        >
          <span className="inline-flex min-w-0 items-center gap-2">
            <Search className="h-3.5 w-3.5 shrink-0" />
            {!isSlim && <span className="truncate">搜题 / 命令</span>}
          </span>
          {!isSlim && (
            <kbd className="shrink-0 rounded-md border border-[#102821]/10 bg-[#F4F6F5] px-1.5 py-0.5 font-mono text-[10px] text-[#5C706B]">
              Ctrl K
            </kbd>
          )}
        </button>

        {/* Primary 5 Nav */}
        <nav className="space-y-0.5" aria-label="主导航">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                title={item.label}
                onMouseEnter={() => prefetchRoute(item.to, effectiveOffline)}
                onFocus={() => prefetchRoute(item.to, effectiveOffline)}
                onClick={() => setMobileOpen(false)}
                className={({ isActive }) =>
                  `relative flex items-center rounded-lg text-[13px] font-medium transition-colors ${
                    isSlim ? 'justify-center p-2.5' : 'justify-between gap-2 px-2.5 py-2'
                  } ${
                    isActive
                      ? 'bg-[#EAF4EE] font-semibold text-[#144435]'
                      : 'text-[#3B504B] hover:bg-[#EEF4F1] hover:text-[#13221F]'
                  }`
                }
              >
                <span className="inline-flex min-w-0 flex-1 items-center gap-2.5">
                  <Icon className="h-4 w-4 shrink-0" />
                  {!isSlim && <span className="truncate">{item.label}</span>}
                </span>
                {item.badge ? (
                  isSlim ? (
                    <span className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-[#1F6852]" />
                  ) : (
                    <span className="shrink-0 rounded-full bg-[#1F6852] px-1.5 py-0.5 text-[10.5px] font-semibold text-white tabular-nums">
                      {item.badge}
                    </span>
                  )
                ) : null}
              </NavLink>
            );
          })}
        </nav>

        {/* Courses */}
        <div className="space-y-0.5 border-t border-[#102821]/8 pt-3">
          {!isSlim && (
            <div className="px-2 pb-1 text-[10.5px] font-semibold tracking-wider text-[#5C706B] uppercase">
              课程
            </div>
          )}
          {(bootstrap?.languages || []).map((lang) => {
            const active =
              location.pathname.startsWith(`/practice/${lang.id}/`) || location.pathname === `/course/${lang.id}`;
            return (
              <button
                key={lang.id}
                type="button"
                title={`${lang.name} (${lang.total ?? ''} 题)`}
                onMouseEnter={() => prefetchRoute(`/course/${lang.id}`, effectiveOffline)}
                onFocus={() => prefetchRoute(`/course/${lang.id}`, effectiveOffline)}
                onClick={() => {
                  navigate(`/course/${lang.id}`);
                  setMobileOpen(false);
                }}
                className={`flex w-full items-center rounded-lg text-left text-[13px] font-medium transition-colors ${
                  isSlim ? 'justify-center p-2' : 'justify-between gap-2 px-2.5 py-1.5'
                } ${
                  active
                    ? 'bg-[#EAF4EE] font-semibold text-[#144435]'
                    : 'text-[#3B504B] hover:bg-[#EEF4F1] hover:text-[#13221F]'
                }`}
              >
                <span className="inline-flex min-w-0 flex-1 items-center gap-2.5">
                  <CourseBadge lang={lang.id} size="sm" />
                  {!isSlim && <span className="truncate">{lang.name}</span>}
                </span>
                {!isSlim && <span className="shrink-0 text-[11px] text-[#5C706B] tabular-nums">{lang.total ?? ''}</span>}
              </button>
            );
          })}
        </div>
      </div>

      {/* Compact Single-Row Footer */}
      <div
        className={`flex items-center border-t border-[#102821]/8 pt-3 ${
          isSlim ? 'flex-col gap-2' : 'justify-between gap-1'
        }`}
      >
        {!bootstrap?.ai_disabled ? (
          <button
            type="button"
            title={pauseAi ? 'AI 已暂停（点击恢复）' : 'AI 开启中（点击暂停）'}
            onClick={() => setPauseAi(!pauseAi)}
            className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-[11px] font-medium text-[#3B504B] transition-colors hover:bg-[#EAF4EE]"
          >
            {pauseAi ? (
              <WifiOff className="h-3.5 w-3.5 text-[#B56E08]" />
            ) : (
              <Wifi className="h-3.5 w-3.5 text-[#1F6852]" />
            )}
            {!isSlim && <span>{pauseAi ? '离线' : 'AI'}</span>}
          </button>
        ) : (
          <span title="离线本机判题模式" className="inline-flex items-center gap-1.5 px-2 py-1 text-[11px] text-[#536863]">
            <WifiOff className="h-3.5 w-3.5 text-[#B56E08]" />
            {!isSlim && <span>离线</span>}
          </span>
        )}

        <div className={`flex items-center ${isSlim ? 'flex-col gap-1.5' : 'gap-0.5'}`}>
          <button
            type="button"
            onClick={() => setShortcutsOpen(true)}
            title="键盘快捷键 (?)"
            aria-label="键盘快捷键"
            data-focus-peer="shortcuts"
            className="rounded-lg p-1.5 text-[#536863] transition-colors hover:bg-[#EAF4EE] hover:text-[#144435]"
          >
            <Keyboard className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={() => setManualCollapse(!collapsed)}
            title={collapsed ? '展开侧边栏 ([)' : '收拢侧边栏 ([)'}
            aria-label={collapsed ? '展开侧边栏' : '收拢侧边栏'}
            data-focus-peer="navigation"
            className="hidden rounded-lg p-1.5 text-[#536863] transition-colors hover:bg-[#EAF4EE] hover:text-[#144435] lg:inline-flex"
          >
            {collapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
          </button>
        </div>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen w-full bg-[#F4F6F5] text-[#13221F]">
      {netPending > 0 && (
        <div className="pointer-events-none fixed inset-x-0 top-0 z-50 h-[2px] overflow-hidden bg-[#1F6852]/15">
          <div className="top-progress-runner h-full w-1/3 bg-[#1F6852]" />
        </div>
      )}

      {!hideChrome && (
        <aside
          className={`sticky top-0 hidden h-screen shrink-0 border-r border-[#102821]/8 transition-[width] duration-150 ease-[cubic-bezier(0.23,1,0.32,1)] lg:block ${
            collapsed ? 'w-[64px]' : 'w-[216px]'
          }`}
        >
          {renderSidebar(collapsed)}
        </aside>
      )}

      {mobileOpen && !hideChrome && (
        <div
          className="scrim-in fixed inset-0 z-40 flex bg-black/30 lg:hidden"
          onClick={() => setMobileOpen(false)}
          role="dialog"
          aria-modal="true"
          aria-label="导航菜单"
        >
          <div
            ref={mobileDrawerRef}
            tabIndex={-1}
            className="drawer-in-left h-full w-[252px] max-w-[82vw] border-r border-[#102821]/10 bg-[#FBFCFB] shadow-xl focus:outline-none"
            onClick={(e) => e.stopPropagation()}
          >
            {renderSidebar(false)}
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        {!hideChrome && (
          <header className="sticky top-0 z-30 flex items-center justify-between gap-2 border-b border-[#102821]/8 bg-white/95 px-3 py-2.5 lg:hidden">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#102821]/12 bg-white px-2.5 py-1.5 text-xs font-semibold text-[#13221F] transition-colors hover:bg-[#F4F6F5]"
              aria-label="打开导航菜单"
              data-focus-peer="navigation"
            >
              <Menu className="h-4 w-4" />
              <span>菜单</span>
            </button>
            <button
              type="button"
              onClick={() => navigate('/')}
              className="truncate rounded-lg px-2 py-1 text-sm font-bold tracking-tight text-[#144435]"
            >
              学习工作台
            </button>
            <button
              type="button"
              onClick={() => setCmdOpen(true)}
              className="rounded-lg border border-[#102821]/12 bg-white p-2 text-[#3B504B] transition-colors hover:bg-[#F4F6F5]"
              aria-label="搜索练习"
              data-focus-peer="commands"
            >
              <Search className="h-4 w-4" />
            </button>
          </header>
        )}

        <main
          className={`mx-auto w-full flex-1 ${
            hideChrome
              ? 'max-w-none px-3 py-2'
              : isPractice
                ? 'max-w-[1720px] px-3 py-2.5 lg:px-4'
                : 'max-w-[1160px] px-4 py-6 lg:px-8'
          }`}
        >
          {bootstrap?.public_deploy && (
            <div className="mb-4 flex items-start gap-2.5 rounded-xl border border-[#F2C7CC] bg-[#FFF5F5] px-4 py-2.5 text-xs text-[#9D2E3C]">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
              <div>
                <strong>当前为公开部署模式</strong>：代码执行、本机草稿、进度导入导出与按日回看已禁用。
              </div>
            </div>
          )}
          <PendingBanner />
          {children}
        </main>
      </div>

      <CommandPalette />
      <ShortcutsModal />
    </div>
  );
}
