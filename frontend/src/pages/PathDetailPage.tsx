import { useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, ArrowRight, Bell, Check, CheckCircle2, Clock, ChevronDown, ChevronUp } from 'lucide-react';
import { problemUrl } from '../lib/api';
import { useCachedQuery } from '../lib/cache';
import { prefetchRoute } from '../lib/routePreload';
import { useApp } from '../context/AppContext';
import { CardsSkeleton } from '../components/Skeleton';
import type { TransferItem } from '../types';
import { transferWait } from '../lib/transferWait';

interface MilestoneDetail {
  index: number;
  id: string;
  title: string;
  description: string;
  estimated_hours: number;
  graduation_project: string | null;
  solved: number;
  total: number;
  pct: number;
  is_complete: boolean;
  prereqs_met: boolean;
  prereq_names: string[];
  missing: string[];
  next_problem: { lang: string; topic_slug: string; problem_id: string; title: string; status: string } | null;
  remaining_open: number;
  topics: Array<{ lang: string; lang_name: string; slug: string; title: string; first_problem_id: string | null }>;
  selected_problems: Array<{
    lang: string;
    lang_name: string;
    topic_slug: string;
    problem_id: string;
    title: string;
    judge_mode: string;
    status: string;
    transfer: TransferItem | null;
  }>;
  transfers: TransferItem[];
}

interface PathDetailRes {
  id: string;
  title: string;
  subtitle: string;
  icon: string;
  estimated_hours: number;
  milestones: MilestoneDetail[];
  optional_problems: Array<{
    lang: string;
    lang_name: string;
    topic_slug: string;
    problem_id: string;
    title: string;
    status: string;
  }>;
}

export function PathDetailPage() {
  const { pathId = '' } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const { effectiveOffline } = useApp();

  const detailUrl = `/api/paths/${encodeURIComponent(pathId)}?pause_ai=${effectiveOffline ? 'true' : 'false'}`;
  const { data, loading } = useCachedQuery<PathDetailRes>(detailUrl, { staleMs: 15000 });

  const [probFilter, setProbFilter] = useState<'all' | 'pending' | 'wrong'>('all');
  const [showOptional, setShowOptional] = useState(false);

  if (loading && !data) return <CardsSkeleton />;
  if (!data) return <div className="py-16 text-center text-sm text-[#C83E4D]">路径不存在。</div>;

  // Use the URL for both deep links and manual selection so history restores the same exercise.
  const focus = searchParams.get('focus');
  const activeMilestone = data.milestones.find((m) => m.id === focus)
    ?? data.milestones.find((m) => !m.is_complete)
    ?? data.milestones[0];
  const selectMilestone = (id: string) => {
    setProbFilter('all');
    if (id === focus) return;
    const next = new URLSearchParams(searchParams);
    next.set('focus', id);
    setSearchParams(next, { preventScrollReset: true });
  };
  const totalSolved = data.milestones.reduce((s, m) => s + m.solved, 0);
  const totalAll = data.milestones.reduce((s, m) => s + m.total, 0);

  const visibleSelected = activeMilestone
    ? activeMilestone.selected_problems.filter((p) =>
        probFilter === 'all' ? true : probFilter === 'wrong' ? p.status === 'wrong' : p.status !== 'solved',
      )
    : [];

  return (
    <div className="page-enter space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[#102821]/8 pb-4">
        <div className="min-w-0 flex-1 space-y-1.5">
          <button
            type="button"
            onClick={() => navigate('/paths')}
            className="inline-flex items-center gap-1 text-xs font-semibold text-[#536863] transition-colors hover:text-[#144435]"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            全部学习路径
          </button>
          <h1 className="break-words text-2xl font-bold tracking-tight text-[#13221F]">{data.title}</h1>
          <p className="break-words text-sm text-[#536863]">{data.subtitle}</p>
        </div>
        <div className="shrink-0 rounded-lg border border-[#102821]/10 bg-white px-3.5 py-2 text-xs font-semibold text-[#144435] tabular-nums">
          总进度 {totalSolved}/{totalAll} 题 · ~{data.estimated_hours}h
        </div>
      </div>

      {data.milestones.length === 0 ? (
        <div className="studio-card rounded-xl p-10 text-center text-sm text-[#536863]">
          该路径暂无里程碑配置。
        </div>
      ) : (
        <>
          {/* Mobile Horizontal Pill Stepper */}
          <div className="flex gap-2 overflow-x-auto pb-1 lg:hidden">
            {data.milestones.map((m) => {
              const selected = activeMilestone?.id === m.id;
              return (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => selectMilestone(m.id)}
                  className={`shrink-0 rounded-lg border px-3 py-2 text-left text-xs transition-colors ${
                    selected
                      ? 'border-[#1F6852] bg-[#1F6852] text-white'
                      : m.is_complete
                        ? 'border-[#B8DCCB] bg-[#EAF4EE] text-[#144435]'
                        : 'border-[#102821]/10 bg-white text-[#13221F]'
                  }`}
                >
                  <div className="flex items-center gap-1 font-bold">
                    {m.is_complete ? <Check className="h-3.5 w-3.5 shrink-0" /> : <span>{m.index + 1}.</span>}
                    <span className="max-w-[180px] truncate">{m.title}</span>
                  </div>
                  <div className={`mt-0.5 text-[11px] tabular-nums ${selected ? 'text-white/80' : 'text-[#536863]'}`}>
                    {m.solved}/{m.total}
                  </div>
                </button>
              );
            })}
          </div>

          {/* Desktop Connected Visual Roadmap + Detail Workspace */}
          <div className="grid gap-5 lg:grid-cols-12 lg:items-start">
            <aside className="hidden lg:col-span-4 lg:block">
              <div className="studio-card sticky top-5 rounded-xl p-3">
                <div className="px-2 pb-2 text-[11px] font-bold tracking-wider text-[#5C706B] uppercase">
                  学习路线图 ({data.milestones.length})
                </div>
                <div className="relative">
                  {data.milestones.map((m, i) => {
                    const selected = activeMilestone?.id === m.id;
                    const isLast = i === data.milestones.length - 1;
                    const readyTr = m.transfers.find((t) => t.status === 'ready');
                    const waitTr = m.transfers.find((t) => t.status === 'waiting_48h');
                    return (
                      <div key={m.id} className="relative">
                        {!isLast && (
                          <span
                            aria-hidden="true"
                            className={`absolute left-[22px] top-8 bottom-0 w-[2px] ${
                              m.is_complete ? 'bg-[#1F6852]' : 'bg-[#E2EBE6]'
                            }`}
                          />
                        )}
                        <button
                          type="button"
                          onClick={() => selectMilestone(m.id)}
                          className={`relative flex w-full items-start gap-3 rounded-lg px-2.5 py-2.5 text-left transition-colors ${
                            selected ? 'bg-[#EAF4EE] text-[#144435]' : 'text-[#13221F] hover:bg-[#F4F6F5]'
                          }`}
                        >
                          <span
                            className={`relative z-10 mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full text-xs font-bold transition-colors ${
                              m.is_complete
                                ? 'bg-[#138A6E] text-white'
                                : selected
                                  ? 'bg-[#1F6852] text-white ring-4 ring-[#1F6852]/20'
                                  : 'border border-[#CFDAD4] bg-white text-[#536863]'
                            }`}
                          >
                            {m.is_complete ? <Check className="h-3.5 w-3.5" /> : m.index + 1}
                          </span>
                          <div className="min-w-0 flex-1">
                            <div className="truncate text-xs font-bold">{m.title}</div>
                            <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[11px] text-[#536863] tabular-nums">
                              <span>
                                {m.solved}/{m.total} 题 · ~{m.estimated_hours}h
                              </span>
                              {readyTr && (
                                <span className="inline-flex items-center gap-0.5 font-semibold text-[#1F6852]">
                                  <Bell className="h-3 w-3" /> 复测开放
                                </span>
                              )}
                              {!readyTr && waitTr && (
                                <span className="inline-flex items-center gap-0.5 text-[#B56E08]">
                                  <Clock className="h-3 w-3" /> {transferWait(waitTr.hours_remaining)}
                                </span>
                              )}
                            </div>
                          </div>
                        </button>
                      </div>
                    );
                  })}
                </div>
              </div>
            </aside>

            {activeMilestone && (
              <section className="studio-card min-w-0 rounded-xl p-5 sm:p-6 space-y-5 lg:col-span-8">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="text-xs font-semibold text-[#1F6852] tabular-nums">
                      里程碑 {activeMilestone.index + 1} / {data.milestones.length} · 预计 {activeMilestone.estimated_hours}h
                    </div>
                    <h2 className="mt-1 break-words text-xl font-bold tracking-tight text-[#13221F]">
                      {activeMilestone.title}
                    </h2>
                  </div>
                  <span className="shrink-0 rounded-full bg-[#EAF4EE] px-3 py-1 text-xs font-bold text-[#144435] tabular-nums">
                    {activeMilestone.solved}/{activeMilestone.total} ({activeMilestone.pct}%)
                  </span>
                </div>

                <p className="break-words text-sm leading-6 text-[#3B504B]">{activeMilestone.description}</p>

                <div className="h-2 w-full overflow-hidden rounded-full bg-[#E5EEE9]">
                  <div
                    className="h-full rounded-full bg-[#1F6852] transition-[width] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)]"
                    style={{ width: `${Math.min(100, activeMilestone.pct)}%` }}
                  />
                </div>

                {!activeMilestone.prereqs_met && activeMilestone.prereq_names.length > 0 && (
                  <div className="rounded-lg border border-[#B8DCCB] bg-[#EAF4EE]/70 px-3.5 py-2 text-xs leading-5 text-[#144435]">
                    建议先完成：{activeMilestone.prereq_names.join('、')}（可跳过，保留自由选择权）
                  </div>
                )}

                {activeMilestone.next_problem && !activeMilestone.is_complete && (
                  <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#1F6852]/25 bg-[#EAF4EE]/70 px-4 py-3.5">
                    <div className="min-w-0 flex-1 break-words text-xs leading-5 text-[#144435]">
                      下一题：<strong className="text-sm">{activeMilestone.next_problem.title}</strong> ·{' '}
                      {activeMilestone.next_problem.status === 'wrong' ? '上次未通过' : '尚未作答'}
                    </div>
                    <button
                      type="button"
                      onMouseEnter={() => prefetchRoute('/practice/', effectiveOffline)}
                      onClick={() =>
                        navigate(
                          problemUrl(activeMilestone.next_problem!.lang, activeMilestone.next_problem!.problem_id, {
                            return_to: 'path_detail',
                            path: data.id,
                            milestone: activeMilestone.id,
                          }),
                        )
                      }
                      className="btn-tactile inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-[#1F6852] px-4 py-2 text-xs font-semibold text-white shadow-xs hover:bg-[#144435]"
                    >
                      <span>{activeMilestone.next_problem.status === 'wrong' ? '重做这道题' : '开始下一题'}</span>
                      <ArrowRight className="h-3.5 w-3.5" />
                    </button>
                  </div>
                )}

                {activeMilestone.topics.length > 0 && (
                  <div>
                    <div className="mb-2 text-xs font-bold text-[#536863]">包含的知识点</div>
                    <div className="flex flex-wrap gap-2">
                      {activeMilestone.topics.map((t) => (
                        <button
                          key={`${t.lang}/${t.slug}`}
                          type="button"
                          disabled={!t.first_problem_id}
                          onMouseEnter={() => prefetchRoute('/practice/', effectiveOffline)}
                          onClick={() =>
                            t.first_problem_id &&
                            navigate(
                              problemUrl(t.lang, t.first_problem_id, {
                                return_to: 'path_detail',
                                path: data.id,
                                milestone: activeMilestone.id,
                              }),
                            )
                          }
                          className="inline-flex max-w-full items-center gap-1.5 rounded-lg border border-[#102821]/12 bg-white px-3 py-1.5 text-left text-xs font-medium text-[#13221F] transition-colors hover:border-[#1F6852]/40 hover:bg-[#EAF4EE] disabled:opacity-45"
                        >
                          <span className="break-words">
                            {t.lang_name} · {t.title}
                          </span>
                          <ArrowRight className="h-3 w-3 shrink-0 text-[#1F6852]" />
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {activeMilestone.selected_problems.length > 0 && (
                  <div className="space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="text-xs font-bold text-[#536863]">
                        本阶段精选练习（{visibleSelected.length}/{activeMilestone.selected_problems.length}）
                      </div>
                      <div className="inline-flex rounded-lg bg-[#EFF3F1] p-0.5 text-[11px]">
                        {[
                          ['all', '全部'],
                          ['pending', '未完成'],
                          ['wrong', '待改'],
                        ].map(([k, lbl]) => (
                          <button
                            key={k}
                            type="button"
                            onClick={() => setProbFilter(k as typeof probFilter)}
                            className={`rounded-md px-2 py-0.5 font-semibold transition-colors ${
                              probFilter === k ? 'bg-white text-[#144435] shadow-2xs' : 'text-[#536863]'
                            }`}
                          >
                            {lbl}
                          </button>
                        ))}
                      </div>
                    </div>
                    {visibleSelected.length === 0 ? (
                      <div className="rounded-lg border border-[#102821]/8 bg-[#F8FAF9] py-6 text-center text-xs text-[#536863]">
                        当前筛选下没有题目。
                      </div>
                    ) : (
                      <div className="overflow-hidden rounded-lg border border-[#102821]/10 bg-white divide-y divide-[#102821]/6">
                        {visibleSelected.map((p) => (
                          <button
                            key={p.problem_id}
                            type="button"
                            onMouseEnter={() => prefetchRoute('/practice/', effectiveOffline)}
                            onClick={() =>
                              navigate(
                                problemUrl(p.lang, p.problem_id, {
                                  return_to: 'path_detail',
                                  path: data.id,
                                  milestone: activeMilestone.id,
                                }),
                              )
                            }
                            className="flex w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left text-xs transition-colors hover:bg-[#F4F8F6]"
                          >
                            <span className="min-w-0 flex-1 break-words font-semibold text-[#13221F]">{p.title}</span>
                            <span
                              className={`shrink-0 whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold tabular-nums ${
                                p.transfer?.status === 'ready'
                                  ? 'bg-[#1F6852] text-white'
                                  : p.status === 'solved'
                                    ? 'bg-[#EAF4EE] text-[#126B57]'
                                    : p.status === 'wrong'
                                      ? 'bg-[#FFF0F1] text-[#C83E4D]'
                                      : 'bg-[#ECEFED] text-[#536863]'
                              }`}
                            >
                              {p.transfer?.status === 'ready'
                                ? '复测开放'
                                : p.transfer?.status === 'waiting_48h'
                                  ? `倒计时 ${transferWait(p.transfer.hours_remaining)}`
                                  : p.status === 'solved'
                                    ? '已通过'
                                    : p.status === 'wrong'
                                      ? '待改'
                                      : '未尝试'}
                            </span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {activeMilestone.graduation_project && (
                  <div className="rounded-lg border border-[#102821]/10 bg-[#F8FAF9] px-4 py-3 text-xs leading-5 text-[#3B504B]">
                    <strong className="text-[#13221F]">毕业项目：</strong>
                    {activeMilestone.graduation_project}
                  </div>
                )}
              </section>
            )}
          </div>
        </>
      )}

      {data.optional_problems.length > 0 && (
        <div className="studio-card overflow-hidden rounded-xl">
          <button
            type="button"
            onClick={() => setShowOptional((v) => !v)}
            className="flex w-full items-center justify-between px-5 py-3.5 text-xs font-bold text-[#13221F] transition-colors hover:bg-[#F8FAF9]"
          >
            <span>补基础 · 选练题（{data.optional_problems.length} 题，不计入主进度）</span>
            {showOptional ? <ChevronUp className="h-4 w-4 shrink-0" /> : <ChevronDown className="h-4 w-4 shrink-0" />}
          </button>
          {showOptional && (
            <div className="divide-y divide-[#102821]/6 border-t border-[#102821]/8">
              {data.optional_problems.map((p) => (
                <button
                  key={p.problem_id}
                  type="button"
                  onClick={() =>
                    navigate(
                      problemUrl(p.lang, p.problem_id, {
                        return_to: 'path_detail',
                        path: data.id,
                        milestone: activeMilestone?.id,
                      }),
                    )
                  }
                  className="flex w-full items-center justify-between gap-2 px-5 py-2.5 text-left text-xs transition-colors hover:bg-[#F4F8F6]"
                >
                  <span className="min-w-0 flex-1 break-words font-medium text-[#13221F]">
                    {p.lang_name} · {p.title}
                  </span>
                  {p.status === 'solved' && <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[#138A6E]" />}
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
