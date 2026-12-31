import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Search,
  X,
  FileCode2,
  Compass,
  BookOpen,
  BarChart3,
  FlaskConical,
  Shuffle,
  Sun,
  Moon,
  Wifi,
  WifiOff,
  Keyboard,
} from 'lucide-react';
import { useApp } from '../context/AppContext';
import { api, problemUrl } from '../lib/api';
import { fetchCached } from '../lib/cache';
import { useDialogA11y } from '../lib/useDialogA11y';
import { CourseBadge } from './BrandIcons';

interface CatalogRow {
  lang: string;
  lang_name: string;
  problem_id: string;
  title: string;
  topic: string;
  status: string;
  saved_at: string | null;
  available: boolean;
}

const QUICK_ROUTES = [
  { label: '主页工作台', path: '/', icon: Compass, keywords: 'home zhuye' },
  { label: '学习路径', path: '/paths', icon: BookOpen, keywords: 'paths luxian' },
  { label: '错题与复习', path: '/mistakes', icon: FileCode2, keywords: 'mistakes review fuxi cuoti' },
  { label: '学习面板与效度校准', path: '/dashboard', icon: BarChart3, keywords: 'dashboard analytics mianban' },
  { label: '学习诊断（2 分钟离线）', path: '/diagnostic', icon: FlaskConical, keywords: 'diagnostic zhenduan' },
];

export function CommandPalette() {
  const {
    cmdOpen,
    setCmdOpen,
    bootstrap,
    pauseAi,
    setPauseAi,
    effectiveOffline,
    editorTheme,
    setEditorTheme,
    setShortcutsOpen,
    toast,
  } = useApp();
  const navigate = useNavigate();
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<CatalogRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const listRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);

  useDialogA11y(cmdOpen, dialogRef, setCmdOpen, 'commands');

  useEffect(() => {
    if (!cmdOpen) return;
    const activeEl = listRef.current?.querySelector<HTMLElement>('[data-cmd-active="true"]');
    activeEl?.scrollIntoView({ block: 'nearest' });
  }, [activeIndex, cmdOpen]);

  useEffect(() => {
    if (!cmdOpen) {
      setQuery('');
      setActiveIndex(0);
      return;
    }
    const timer = setTimeout(async () => {
      setLoading(true);
      try {
        const res = await fetchCached<{ items: CatalogRow[] }>(
          `/api/catalog?query=${encodeURIComponent(query)}&page_size=10`,
          { staleMs: 15000, silent: true },
        );
        setResults(res.items || []);
        setActiveIndex(0);
      } catch {
        setResults([]);
      } finally {
        setLoading(false);
      }
    }, 80);
    return () => clearTimeout(timer);
  }, [cmdOpen, query]);

  const quickActions = useMemo(() => {
    const all = [
      {
        id: 'mixed-review',
        label: '开始混合复习',
        keywords: 'review mixed fuxi 复习 错题',
        icon: Shuffle,
        run: async () => {
          try {
            const res = await api.get<{
              next: { lang: string; problem_id: string; lane: string } | null;
            }>(`/api/mistakes/next?queue=mixed&pause_ai=${effectiveOffline}`);
            if (res.next) {
              navigate(problemUrl(res.next.lang, res.next.problem_id, { queue: 'mixed', lane: res.next.lane }));
            } else {
              toast('当前没有待复习题目', 'info');
            }
          } catch {
            navigate('/mistakes');
          }
        },
      },
      {
        id: 'toggle-editor-theme',
        label: editorTheme === 'dark' ? '切换编辑器为浅色主题' : '切换编辑器为深色主题',
        keywords: 'theme dark light zhuti 主题 浅色 深色',
        icon: editorTheme === 'dark' ? Sun : Moon,
        run: () => {
          const next = editorTheme === 'dark' ? 'light' : 'dark';
          setEditorTheme(next);
          toast(next === 'dark' ? '已切换深色编辑器' : '已切换浅色编辑器', 'info');
        },
      },
      ...(!bootstrap?.ai_disabled
        ? [
            {
              id: 'toggle-ai',
              label: pauseAi ? '恢复 AI 服务' : '暂停 AI 服务（切离线）',
              keywords: 'ai offline pause 离线 暂停',
              icon: pauseAi ? Wifi : WifiOff,
              run: () => {
                setPauseAi(!pauseAi);
                toast(!pauseAi ? '已切换离线模式' : '已恢复 AI 服务', 'info');
              },
            },
          ]
        : []),
      {
        id: 'shortcuts',
        label: '查看键盘快捷键 (?)',
        keywords: 'shortcut keymap 快捷键 帮助',
        icon: Keyboard,
        run: () => setShortcutsOpen(true),
      },
    ];
    const q = query.trim().toLowerCase();
    if (!q) return all;
    return all.filter((a) => a.label.toLowerCase().includes(q) || a.keywords.toLowerCase().includes(q));
  }, [query, effectiveOffline, editorTheme, pauseAi, bootstrap?.ai_disabled, navigate, setEditorTheme, setPauseAi, setShortcutsOpen, toast]);

  const filteredRoutes = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return QUICK_ROUTES;
    return QUICK_ROUTES.filter((r) => r.label.toLowerCase().includes(q) || r.keywords.includes(q));
  }, [query]);

  const selectableItems = useMemo(() => {
    const out: Array<
      | { kind: 'action'; action: (typeof quickActions)[number] }
      | { kind: 'route'; path: string }
      | { kind: 'problem'; item: CatalogRow }
    > = [];
    quickActions.forEach((action) => out.push({ kind: 'action', action }));
    filteredRoutes.forEach((r) => out.push({ kind: 'route', path: r.path }));
    results.forEach((item) => {
      if (item.available) out.push({ kind: 'problem', item });
    });
    return out;
  }, [quickActions, filteredRoutes, results]);

  const triggerSelected = (idx: number) => {
    const target = selectableItems[idx];
    if (!target) return;
    setCmdOpen(false);
    if (target.kind === 'action') {
      target.action.run();
    } else if (target.kind === 'route') {
      navigate(target.path);
    } else {
      navigate(problemUrl(target.item.lang, target.item.problem_id));
    }
  };

  if (!cmdOpen) return null;

  const routeOffset = quickActions.length;
  const probOffset = routeOffset + filteredRoutes.length;
  const problemIndexMap = new Map<string, number>();
  let nextSelectableIdx = probOffset;
  results.forEach((item) => {
    if (item.available) {
      problemIndexMap.set(`${item.lang}:${item.problem_id}`, nextSelectableIdx++);
    }
  });

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/35 px-4 pt-10 sm:pt-20"
      onClick={() => setCmdOpen(false)}
      role="dialog"
      aria-modal="true"
      aria-label="全局搜索与快捷命令"
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="w-full max-w-xl overflow-hidden rounded-xl border border-[#102821]/15 bg-white shadow-2xl focus:outline-none"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2.5 border-b border-[#102821]/8 px-4 py-3">
          <Search className="h-4 w-4 shrink-0 text-[#1F6852]" />
          <input
            ref={inputRef}
            data-autofocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.nativeEvent.isComposing) return;
              if (e.key === 'ArrowDown') {
                e.preventDefault();
                setActiveIndex((i) => (selectableItems.length ? (i + 1) % selectableItems.length : 0));
              } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                setActiveIndex((i) =>
                  selectableItems.length ? (i - 1 + selectableItems.length) % selectableItems.length : 0,
                );
              } else if (e.key === 'Enter') {
                e.preventDefault();
                triggerSelected(activeIndex);
              }
            }}
            placeholder="搜索题目、专题、页面，或输入快捷操作（如「主题」「复习」）…"
            className="min-w-0 flex-1 bg-transparent text-sm text-[#13221F] placeholder-[#5C706B] focus:outline-none"
          />
          {query && (
            <button
              type="button"
              onClick={() => {
                setQuery('');
                inputRef.current?.focus();
              }}
              className="rounded-md px-1.5 py-0.5 text-[11px] font-medium text-[#536863] transition-colors hover:bg-[#EEF4F1] hover:text-[#13221F]"
              aria-label="清空搜索词"
            >
              清空
            </button>
          )}
          <button
            type="button"
            onClick={() => setCmdOpen(false)}
            className="rounded-lg p-1 text-[#536863] transition-colors hover:bg-[#EAF4EE]"
            aria-label="关闭命令面板"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div ref={listRef} className="custom-scroll max-h-[62vh] overflow-y-auto p-2 sm:max-h-[430px]">
          {quickActions.length > 0 && (
            <div className="mb-2">
              <div className="px-2.5 py-1 text-[11px] font-semibold text-[#5C706B]">快捷操作</div>
              {quickActions.map((act, idx) => {
                const Icon = act.icon;
                const active = activeIndex === idx;
                return (
                  <button
                    key={act.id}
                    type="button"
                    data-cmd-active={active ? 'true' : undefined}
                    onMouseEnter={() => setActiveIndex(idx)}
                    onClick={() => triggerSelected(idx)}
                    className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm transition-colors ${
                      active ? 'bg-[#EAF4EE] font-semibold text-[#144435]' : 'text-[#13221F] hover:bg-[#F4F6F5]'
                    }`}
                  >
                    <Icon className="h-4 w-4 shrink-0 text-[#1F6852]" />
                    <span className="truncate">{act.label}</span>
                  </button>
                );
              })}
            </div>
          )}

          {filteredRoutes.length > 0 && (
            <div className="mb-2">
              <div className="px-2.5 py-1 text-[11px] font-semibold text-[#5C706B]">页面跳转</div>
              {filteredRoutes.map((r, idx) => {
                const Icon = r.icon;
                const flatIdx = routeOffset + idx;
                const active = activeIndex === flatIdx;
                return (
                  <button
                    key={r.path}
                    type="button"
                    data-cmd-active={active ? 'true' : undefined}
                    onMouseEnter={() => setActiveIndex(flatIdx)}
                    onClick={() => triggerSelected(flatIdx)}
                    className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm transition-colors ${
                      active ? 'bg-[#EAF4EE] font-semibold text-[#144435]' : 'text-[#13221F] hover:bg-[#F4F6F5]'
                    }`}
                  >
                    <Icon className="h-4 w-4 shrink-0 text-[#1F6852]" />
                    <span className="truncate">{r.label}</span>
                  </button>
                );
              })}
            </div>
          )}

          <div className="px-2.5 py-1 text-[11px] font-semibold text-[#5C706B]">
            {loading ? '搜索中…' : `匹配练习（${results.length}）`}
          </div>
          {results.length === 0 && !loading ? (
            <div className="px-3 py-5 text-center text-xs text-[#536863]">没有匹配的练习</div>
          ) : (
            results.map((item) => {
              const rowKey = `${item.lang}:${item.problem_id}`;
              const flatIdx = problemIndexMap.get(rowKey);
              const active = flatIdx !== undefined && activeIndex === flatIdx;
              return (
                <button
                  key={rowKey}
                  type="button"
                  disabled={!item.available}
                  data-cmd-active={active ? 'true' : undefined}
                  onMouseEnter={() => flatIdx !== undefined && setActiveIndex(flatIdx)}
                  onClick={() => {
                    setCmdOpen(false);
                    navigate(problemUrl(item.lang, item.problem_id));
                  }}
                  className={`flex w-full items-center justify-between gap-3 rounded-lg px-2.5 py-2 text-left transition-colors disabled:opacity-50 ${
                    active ? 'bg-[#EAF4EE]' : 'hover:bg-[#F4F6F5]'
                  }`}
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <CourseBadge lang={item.lang} size="xs" />
                    <div className="min-w-0">
                      <div className="truncate text-sm font-medium text-[#13221F]">{item.title}</div>
                      <div className="truncate text-xs text-[#536863]">
                        {item.topic}
                        {item.saved_at ? ` · 有草稿 (${item.saved_at})` : ''}
                      </div>
                    </div>
                  </div>
                  <span
                    className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-medium ${
                      item.status === 'solved'
                        ? 'bg-[#EAF4EE] text-[#126B57]'
                        : item.status === 'wrong'
                          ? 'bg-[#FFF0F1] text-[#C83E4D]'
                          : 'bg-[#EEF3F0] text-[#536863]'
                    }`}
                  >
                    {item.status === 'solved' ? '已通过' : item.status === 'wrong' ? '待改' : '未尝试'}
                  </span>
                </button>
              );
            })
          )}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#102821]/8 bg-[#F8FAF9] px-4 py-2 text-[11px] text-[#5C706B]">
          <span>↑↓ 选择 · Enter 执行 · Esc 关闭</span>
          <span>按 ? 查看全部快捷键</span>
        </div>
      </div>
    </div>
  );
}
