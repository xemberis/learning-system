import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, Bell, ChevronDown, ChevronUp, Shuffle, Search, X } from 'lucide-react';
import { api, problemUrl } from '../lib/api';
import { useCachedQuery } from '../lib/cache';
import { useApp } from '../context/AppContext';
import { CourseBadge } from '../components/BrandIcons';
import { CardsSkeleton } from '../components/Skeleton';
import type { DiagnosticBadge, TransferItem } from '../types';

interface MistakesRes {
  counts: { wrong_total: number; wrong_matched: number; due_total: number; ready_transfers: number };
  queue_scopes: { mixed: string[]; due: string[] };
  available_langs: string[];
  wrong: {
    page: number;
    pages: number;
    items: Array<{
      lang: string;
      lang_name: string;
      topic_slug: string | null;
      topic_title: string;
      problem_id: string;
      title: string;
      ts: string;
      available: boolean;
      can_grade: boolean;
      code: string | null;
      ai_feedback: string | null;
      badges: DiagnosticBadge[];
    }>;
  };
  due: {
    page: number;
    pages: number;
    items: Array<{
      lang: string;
      lang_name: string;
      topic_slug: string | null;
      problem_id: string;
      title: string;
      interval_days: number;
      next_due_date: string | null;
      overdue_days: number;
      available: boolean;
      can_grade: boolean;
    }>;
  };
  weak_topics: Array<{
    lang: string;
    lang_name: string;
    topic_slug: string;
    topic_title: string;
    count: number;
    first_problem_id: string;
    first_title: string;
    can_grade: boolean;
  }>;
  repeated_misses: Array<{
    lang: string;
    lang_name: string;
    topic_slug: string;
    topic_title: string;
    problem_id: string;
    title: string;
    misses: number;
    has_lesson: boolean;
  }>;
  ready_transfers: TransferItem[];
}

export function MistakesPage() {
  const { bootstrap, effectiveOffline, toast } = useApp();
  const navigate = useNavigate();

  const [tab, setTab] = useState<'due' | 'wrong' | 'weak'>('wrong');
  const [scope, setScope] = useState('all');
  const [filterLang, setFilterLang] = useState('');
  const [query, setQuery] = useState('');
  const [debouncedQuery, setDebouncedQuery] = useState('');
  const [onlyAvailable, setOnlyAvailable] = useState(false);
  const [wrongPage, setWrongPage] = useState(1);
  const [duePage, setDuePage] = useState(1);
  const [expandedPid, setExpandedPid] = useState<string | null>(null);

  useEffect(() => {
    const t = setTimeout(() => setDebouncedQuery(query), 150);
    return () => clearTimeout(t);
  }, [query]);

  const qs = new URLSearchParams({
    lang: filterLang,
    query: debouncedQuery,
    only_available: String(onlyAvailable),
    pause_ai: String(effectiveOffline),
    wrong_page: String(wrongPage),
    due_page: String(duePage),
  });
  const { data, loading } = useCachedQuery<MistakesRes>(`/api/mistakes?${qs.toString()}`, { staleMs: 12000 });

  useEffect(() => {
    if (data && data.counts.due_total > 0 && data.counts.wrong_total === 0) {
      setTab('due');
    }
  }, [data?.counts.due_total, data?.counts.wrong_total]);

  const startQueue = async (queue: 'mixed' | 'due') => {
    const params = new URLSearchParams({
      queue,
      pause_ai: String(effectiveOffline),
    });
    if (scope !== 'all') params.set('scope', scope);
    const res = await api.get<{
      next: { lang: string; topic_slug: string; problem_id: string; lane: string } | null;
    }>(`/api/mistakes/next?${params.toString()}`);
    if (res.next) {
      navigate(
        problemUrl(res.next.lang, res.next.problem_id, {
          queue,
          scope: scope === 'all' ? undefined : scope,
          lane: res.next.lane,
        }),
      );
    } else {
      toast('当前范围没有可复习的题目');
    }
  };

  if (loading && !data) return <CardsSkeleton />;
  if (!data) return null;

  const langOptions = [{ id: 'all', name: '全部' }, ...(bootstrap?.languages || [])];
  const hasWrongFilters = Boolean(query.trim() || filterLang || onlyAvailable);
  const canStartQueue = (queue: 'mixed' | 'due') => {
    const scopes = data.queue_scopes[queue];
    return scope === 'all' ? scopes.length > 0 : scopes.includes(scope);
  };
  const canStartMixed = canStartQueue('mixed');

  return (
    <div className="page-enter space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3 border-b border-[#102821]/8 pb-4">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold tracking-tight text-[#13221F]">错题与复习</h1>
          <p className="mt-1 text-sm text-[#536863] tabular-nums">
            错题 {data.counts.wrong_total} 道 · 到期复习 {data.counts.due_total} 道
            {data.counts.ready_transfers > 0 ? ` · 异日复测开放 ${data.counts.ready_transfers} 道` : ''}
          </p>
        </div>
        {data.ready_transfers.length > 0 && (
          <button
            type="button"
            onClick={() => navigate(problemUrl(data.ready_transfers[0].lang, data.ready_transfers[0].problem_id))}
            className="btn-tactile inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-[#EAF4EE] px-3.5 py-2 text-xs font-semibold text-[#144435] hover:bg-[#D8ECE0]"
          >
            <Bell className="h-3.5 w-3.5 text-[#1F6852]" />
            <span>去完成 48h 异日复测</span>
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        )}
      </header>

      {/* Compact Queue Launch Bar with 1-Click Scope Pills */}
      <div className="studio-card flex flex-wrap items-center justify-between gap-3 rounded-xl px-4 py-3">
        <div className="flex flex-wrap items-center gap-1.5">
          {langOptions.map((l) => (
            <button
              key={l.id}
              type="button"
              onClick={() => setScope(l.id)}
              className={`rounded-full px-3 py-1 text-xs font-semibold transition-colors ${
                scope === l.id
                  ? 'bg-[#1F6852] text-white'
                  : 'bg-[#F0F4F2] text-[#536863] hover:bg-[#EAF4EE] hover:text-[#144435]'
              }`}
            >
              {l.name}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {!canStartMixed && (data.counts.wrong_total > 0 || data.counts.due_total > 0) && (
            <span className="text-xs text-[#536863]">当前范围没有可复习的题目</span>
          )}
          <button
            type="button"
            disabled={!canStartMixed}
            onClick={() => startQueue('mixed')}
            className="btn-tactile inline-flex items-center gap-1.5 rounded-lg bg-[#1F6852] px-4 py-1.5 text-xs font-semibold text-white shadow-xs hover:bg-[#144435] disabled:opacity-45"
          >
            <Shuffle className="h-3.5 w-3.5" />
            开始混合复习
          </button>
          {data.counts.due_total > 0 && (
            <button
              type="button"
              disabled={!canStartQueue('due')}
              onClick={() => startQueue('due')}
              className="btn-tactile inline-flex items-center gap-1 rounded-lg border border-[#102821]/12 bg-white px-3.5 py-1.5 text-xs font-semibold text-[#144435] enabled:hover:bg-[#EAF4EE] disabled:opacity-45"
            >
              <span>从最早到期开始</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Segmented Pill Tabs (mobile-safe horizontal scroll) */}
      <div className="max-w-full overflow-x-auto">
        <div className="inline-flex rounded-xl bg-[#E9EFEC] p-1" role="tablist">
          {[
            { id: 'wrong', label: `错题重做 (${data.counts.wrong_total})` },
            { id: 'due', label: `到期复习 (${data.counts.due_total})` },
            { id: 'weak', label: `弱项专练 (${data.weak_topics.length})` },
          ].map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={tab === t.id}
              onClick={() => setTab(t.id as typeof tab)}
              className={`shrink-0 whitespace-nowrap rounded-lg px-3.5 py-2 text-xs font-semibold transition-colors tabular-nums ${
                tab === t.id ? 'bg-white text-[#144435] shadow-2xs' : 'text-[#536863] hover:text-[#13221F]'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {/* TAB: Wrong */}
      {tab === 'wrong' && (
        <div className="space-y-4">
          <div className="studio-card flex flex-wrap items-center gap-3 rounded-xl p-3">
            <div className="flex min-w-[200px] flex-1 items-center gap-2 rounded-lg border border-[#102821]/12 bg-[#F8FAF9] px-3 py-1.5 transition-[border-color,background-color,box-shadow] duration-150 focus-within:border-[#1F6852] focus-within:bg-white focus-within:ring-2 focus-within:ring-[#1F6852]/15">
              <Search className="h-3.5 w-3.5 shrink-0 text-[#536863]" />
              <input
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setWrongPage(1);
                }}
                placeholder="搜索题名、专题或题号（空格组合关键词）…"
                className="min-w-0 flex-1 bg-transparent text-xs text-[#13221F] placeholder-[#5C706B] focus:outline-none"
              />
              {query && (
                <button
                  type="button"
                  onClick={() => {
                    setQuery('');
                    setDebouncedQuery('');
                    setWrongPage(1);
                  }}
                  aria-label="清空错题搜索"
                  className="rounded p-0.5 text-[#536863] transition-colors hover:bg-[#EAF4EE] hover:text-[#13221F]"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
            {data.available_langs.length > 1 && (
              <div className="flex flex-wrap gap-1">
                <button
                  type="button"
                  onClick={() => {
                    setFilterLang('');
                    setWrongPage(1);
                  }}
                  className={`rounded-lg px-2.5 py-1 text-xs font-semibold transition-colors ${
                    filterLang === '' ? 'bg-[#EAF4EE] text-[#144435]' : 'text-[#536863] hover:bg-[#F4F6F5]'
                  }`}
                >
                  全部
                </button>
                {data.available_langs.map((l) => (
                  <button
                    key={l}
                    type="button"
                    onClick={() => {
                      setFilterLang(l);
                      setWrongPage(1);
                    }}
                    className={`rounded-lg px-2.5 py-1 text-xs font-semibold transition-colors ${
                      filterLang === l ? 'bg-[#EAF4EE] text-[#144435]' : 'text-[#536863] hover:bg-[#F4F6F5]'
                    }`}
                  >
                    {l}
                  </button>
                ))}
              </div>
            )}
            <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-[#536863]">
              <input
                type="checkbox"
                checked={onlyAvailable}
                onChange={(e) => {
                  setOnlyAvailable(e.target.checked);
                  setWrongPage(1);
                }}
                className="accent-[#1F6852]"
              />
              仅看可重做
            </label>
          </div>

          {data.wrong.items.length === 0 ? (
            <div className="studio-card rounded-xl p-10 text-center text-sm text-[#536863] space-y-3">
              <div>{hasWrongFilters ? '没有匹配的错题记录。' : '当前没有待改错题，状态很稳。'}</div>
              {hasWrongFilters ? (
                <button
                  type="button"
                  onClick={() => {
                    setQuery('');
                    setDebouncedQuery('');
                    setFilterLang('');
                    setOnlyAvailable(false);
                    setWrongPage(1);
                  }}
                  className="btn-tactile rounded-lg border border-[#102821]/12 bg-white px-3.5 py-1.5 text-xs font-semibold text-[#144435] hover:bg-[#EAF4EE]"
                >
                  清除筛选条件
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => navigate('/catalog')}
                  className="btn-tactile inline-flex items-center gap-1 rounded-lg border border-[#102821]/12 bg-white px-3.5 py-1.5 text-xs font-semibold text-[#144435] hover:bg-[#EAF4EE]"
                >
                  <span>去题库挑选新题</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          ) : (
            <div className="space-y-2.5">
              {data.wrong.items.map((m) => {
                const key = `${m.lang}:${m.problem_id}`;
                const expanded = expandedPid === key;
                return (
                  <div key={key} className="studio-card rounded-xl p-4">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <CourseBadge lang={m.lang} size="xs" />
                          <span className="break-words font-bold text-[#13221F]">{m.title}</span>
                          {m.badges.map((b) => (
                            <span
                              key={b.code}
                              className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                                b.tone === 'danger'
                                  ? 'bg-[#FFF0F1] text-[#C83E4D]'
                                  : b.tone === 'warn'
                                    ? 'bg-[#FFF8E8] text-[#7A4D0B]'
                                    : 'bg-[#EAF4EE] text-[#144435]'
                              }`}
                            >
                              {b.label}
                            </span>
                          ))}
                        </div>
                        <div className="mt-1 break-words text-xs text-[#536863] tabular-nums">
                          {m.topic_title} · 上次提交：{m.ts}
                        </div>
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        {!bootstrap?.public_deploy && m.code !== null && (
                          <button
                            type="button"
                            onClick={() => setExpandedPid(expanded ? null : key)}
                            className="inline-flex items-center gap-1 rounded-lg border border-[#102821]/10 px-2.5 py-1.5 text-xs font-medium text-[#536863] transition-colors hover:bg-[#F4F6F5]"
                          >
                            上次作答
                            {expanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                          </button>
                        )}
                        <button
                          type="button"
                          disabled={!m.available}
                          onClick={() =>
                            navigate(
                              problemUrl(m.lang, m.problem_id, {
                                queue: 'wrong',
                                scope: filterLang || undefined,
                                q: query || undefined,
                              }),
                            )
                          }
                          className="btn-tactile inline-flex items-center gap-1 rounded-lg bg-[#1F6852] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#144435] disabled:opacity-45"
                        >
                          <span>再做</span>
                          <ArrowRight className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>

                    {expanded && m.code !== null && (
                      <div className="mt-3 space-y-2 border-t border-[#102821]/8 pt-3">
                        <pre className="custom-scroll max-h-48 overflow-auto rounded-lg bg-[#101917] p-3 font-mono text-xs text-[#E4EFEA]">
                          {m.code}
                        </pre>
                        {m.ai_feedback && (
                          <div className="break-words rounded-lg border border-[#EAD29B] bg-[#FFFDF7] p-3 text-xs leading-5 text-[#7A4D0B]">
                            {m.ai_feedback}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}

              {data.wrong.pages > 1 && (
                <div className="flex items-center justify-between pt-2 text-xs tabular-nums">
                  <button
                    type="button"
                    disabled={wrongPage <= 1}
                    onClick={() => setWrongPage((p) => Math.max(1, p - 1))}
                    className="rounded-lg border border-[#102821]/10 bg-white px-3 py-1.5 transition-colors hover:bg-[#F4F6F5] disabled:opacity-40"
                  >
                    上一页
                  </button>
                  <span className="text-[#536863]">
                    第 {data.wrong.page} / {data.wrong.pages} 页
                  </span>
                  <button
                    type="button"
                    disabled={wrongPage >= data.wrong.pages}
                    onClick={() => setWrongPage((p) => p + 1)}
                    className="rounded-lg border border-[#102821]/10 bg-white px-3 py-1.5 transition-colors hover:bg-[#F4F6F5] disabled:opacity-40"
                  >
                    下一页
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* TAB: Due */}
      {tab === 'due' && (
        <div className="space-y-2.5">
          {data.due.items.length === 0 ? (
            <div className="studio-card rounded-xl p-10 text-center text-sm text-[#536863] space-y-3">
              <div>今日暂无到期复习题。</div>
              <button
                type="button"
                onClick={() => navigate('/paths')}
                className="btn-tactile inline-flex items-center gap-1 rounded-lg border border-[#102821]/12 bg-white px-3.5 py-1.5 text-xs font-semibold text-[#144435] hover:bg-[#EAF4EE]"
              >
                <span>按学习路径继续推进</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : (
            data.due.items.map((r) => (
              <div
                key={`${r.lang}:${r.problem_id}`}
                className="studio-card flex flex-wrap items-center justify-between gap-3 rounded-xl p-4"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <CourseBadge lang={r.lang} size="xs" />
                    <span className="min-w-0 break-words font-bold text-[#13221F]">{r.title}</span>
                  </div>
                  <div className="mt-1 text-xs text-[#536863] tabular-nums">
                    复习间隔 {r.interval_days} 天
                    {r.overdue_days > 0 ? ` · 逾期 ${r.overdue_days} 天` : ' · 今天到期'}
                  </div>
                </div>
                <button
                  type="button"
                  disabled={!r.available}
                  onClick={() => navigate(problemUrl(r.lang, r.problem_id, { queue: 'due' }))}
                  className="btn-tactile inline-flex shrink-0 items-center gap-1 rounded-lg bg-[#1F6852] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#144435] disabled:opacity-45"
                >
                  <span>复习</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
            ))
          )}
        </div>
      )}

      {/* TAB: Weak Topics */}
      {tab === 'weak' && (
        <div className="space-y-4">
          {data.repeated_misses.length > 0 && (
            <div className="overflow-hidden rounded-xl border border-[#F2C7CC] bg-[#FFF8F8]">
              <div className="border-b border-[#F2C7CC]/70 px-4 py-2.5 text-xs font-bold text-[#9D2E3C]">
                反复卡住（连续未通过 ≥ 2 次）
              </div>
              <div className="divide-y divide-[#F2C7CC]/60">
                {data.repeated_misses.map((item) => (
                  <div
                    key={`${item.lang}:${item.problem_id}`}
                    className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="break-words font-bold text-[#13221F]">{item.title}</div>
                      <div className="mt-0.5 break-words text-[#536863] tabular-nums">
                        {item.topic_title} · 连续未通过 {item.misses} 次
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() =>
                        navigate(
                          problemUrl(item.lang, item.problem_id, {
                            queue: 'wrong',
                            open_lesson: item.has_lesson ? '1' : undefined,
                          }),
                        )
                      }
                      className="btn-tactile shrink-0 rounded-lg bg-[#1F6852] px-3 py-1.5 font-semibold text-white hover:bg-[#144435]"
                    >
                      {item.has_lesson ? '看讲解并重做' : '重做'}
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {data.weak_topics.length === 0 ? (
            <div className="studio-card rounded-xl p-10 text-center text-sm text-[#536863]">
              暂无明显薄弱专题。
            </div>
          ) : (
            <div className="space-y-2.5">
              {data.weak_topics.map((g) => (
                <div
                  key={`${g.lang}/${g.topic_slug}`}
                  className="studio-card flex flex-wrap items-center justify-between gap-3 rounded-xl p-4"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <CourseBadge lang={g.lang} size="xs" />
                      <span className="min-w-0 break-words font-bold text-[#13221F]">{g.topic_title}</span>
                    </div>
                    <div className="mt-1 break-words text-xs text-[#536863] tabular-nums">
                      {g.count} 道错题 · 从「{g.first_title}」开始
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() =>
                      navigate(
                        problemUrl(g.lang, g.first_problem_id, {
                          queue: 'wrong',
                          scope: g.lang,
                          topic: g.topic_slug,
                          open_lesson: !g.can_grade ? '1' : undefined,
                        }),
                      )
                    }
                    className="btn-tactile inline-flex shrink-0 items-center gap-1 rounded-lg border border-[#1F6852]/40 px-3.5 py-1.5 text-xs font-semibold text-[#144435] hover:bg-[#EAF4EE]"
                  >
                    <span>{g.can_grade ? '专练本专题' : '先看讲义'}</span>
                    <ArrowRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
