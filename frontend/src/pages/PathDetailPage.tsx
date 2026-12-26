import { useEffect, useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, ArrowRight, Bell, CheckCircle2, Clock, ChevronDown, ChevronUp } from 'lucide-react';
import { problemUrl } from '../lib/api';
import { useCachedQuery } from '../lib/cache';
import { prefetchRoute } from '../lib/routePreload';
import { useApp } from '../context/AppContext';
import { CardsSkeleton } from '../components/Skeleton';
import type { TransferItem } from '../types';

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
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { effectiveOffline } = useApp();

  const detailUrl = `/api/paths/${encodeURIComponent(pathId)}?pause_ai=${effectiveOffline ? 'true' : 'false'}`;
  const { data, loading } = useCachedQuery<PathDetailRes>(detailUrl, { staleMs: 15000 });

  const [activeId, setActiveId] = useState<string>('');
  const [probFilter, setProbFilter] = useState<'all' | 'pending' | 'wrong'>('all');
  const [showOptional, setShowOptional] = useState(false);

  useEffect(() => {
    if (!data) return;
    const focus = searchParams.get('focus');
    if (focus && data.milestones.some((m) => m.id === focus)) {
      setActiveId(focus);
    } else if (!activeId || !data.milestones.some((m) => m.id === activeId)) {
      const firstPending = data.milestones.find((m) => !m.is_complete) || data.milestones[0];
      setActiveId(firstPending?.id || '');
    }
  }, [data, searchParams, activeId]);

  if (loading && !data) return <CardsSkeleton />;
  if (!data) return <div className="py-16 text-center text-sm text-[#C83E4D]">路径不存在。</div>;

  const activeMilestone = data.milestones.find((m) => m.id === activeId) || data.milestones[0];
  const totalSolved = data.milestones.reduce((s, m) => s + m.solved, 0);
  const totalAll = data.milestones.reduce((s, m) => s + m.total, 0);

  const visibleSelected = activeMilestone
    ? activeMilestone.selected_problems.filter((p) =>
        probFilter === 'all' ? true : probFilter === 'wrong' ? p.status === 'wrong' : p.status !== 'solved',
      )
    : [];

  return (
    <div className="page-enter space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[#122B24]/8 pb-4">
        <div className="space-y-1.5">
          <button
            type="button"
            onClick={() => navigate('/paths')}
            className="inline-flex items-center gap-1 text-xs font-semibold text-[#657975] hover:text-[#154A3A]"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            全部学习路径
          </button>
          <h1 className="text-2xl font-bold tracking-tight text-[#152522]">{data.title}</h1>
          <p className="text-sm text-[#657975]">{data.subtitle}</p>
        </div>
        <div className="rounded-xl border border-[#122B24]/10 bg-white px-3.5 py-2 text-xs font-semibold text-[#154A3A] tabular-nums">
          总进度 {totalSolved}/{totalAll} 题 · ~{data.estimated_hours}h
        </div>
      </div>

      {/* Mobile Horizontal Pill Stepper */}
      <div className="flex gap-2 overflow-x-auto pb-1 lg:hidden">
        {data.milestones.map((m) => {
          const selected = activeMilestone?.id === m.id;
          return (
            <button
              key={m.id}
              type="button"
              onClick={() => {
                setActiveId(m.id);
                setProbFilter('all');
              }}
              className={`shrink-0 rounded-xl border px-3 py-2 text-left text-xs transition-colors ${
                selected
                  ? 'border-[#1F6852] bg-[#1F6852] text-white'
                  : m.is_complete
                    ? 'border-[#B8DCCB] bg-[#EAF4EE] text-[#154A3A]'
                    : 'border-[#122B24]/10 bg-white text-[#152522]'
              }`}
            >
              <div className="font-bold">
                {m.is_complete ? '✓' : m.index + 1}. {m.title}
              </div>
              <div className={`mt-0.5 text-[11px] tabular-nums ${selected ? 'text-white/80' : 'text-[#657975]'}`}>
                {m.solved}/{m.total}
              </div>
            </button>
          );
        })}
      </div>

      {/* Desktop Connected Visual Roadmap + Detail Workspace */}
      <div className="grid gap-5 lg:grid-cols-12">
        <aside className="hidden lg:col-span-4 lg:block">
          <div className="studio-card sticky top-5 rounded-2xl p-3">
            <div className="px-2 pb-2 text-[11px] font-bold tracking-wider text-[#7A8C88] uppercase">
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
                      onClick={() => {
                        setActiveId(m.id);
                        setProbFilter('all');
                      }}
                      className={`relative flex w-full items-start gap-3 rounded-xl px-2.5 py-2.5 text-left transition-colors ${
                        selected ? 'bg-[#EAF4EE] text-[#154A3A]' : 'text-[#152522] hover:bg-[#F5F7F6]'
                      }`}
                    >
                      <span
                        className={`relative z-10 mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full text-xs font-bold transition-all ${
                          m.is_complete
                            ? 'bg-[#138A6E] text-white'
                            : selected
                              ? 'bg-[#1F6852] text-white ring-4 ring-[#1F6852]/20'
                              : 'border border-[#CFDAD4] bg-white text-[#657975]'
                        }`}
                      >
                        {m.is_complete ? '✓' : m.index + 1}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-xs font-bold">{m.title}</div>
                        <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[11px] text-[#657975] tabular-nums">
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
                              <Clock className="h-3 w-3" /> {waitTr.hours_remaining}h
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
          <section className="studio-card rounded-2xl p-6 space-y-5 lg:col-span-8">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="text-xs font-semibold text-[#1F6852] tabular-nums">
                  里程碑 {activeMilestone.index + 1} / {data.milestones.length} · 预计 {activeMilestone.estimated_hours}h
                </div>
                <h2 className="mt-1 text-xl font-bold tracking-tight text-[#152522]">{activeMilestone.title}</h2>
              </div>
              <span className="rounded-full bg-[#EAF4EE] px-3 py-1 text-xs font-bold text-[#154A3A] tabular-nums">
                {activeMilestone.solved}/{activeMilestone.total} ({activeMilestone.pct}%)
              </span>
            </div>

            <p className="text-sm leading-6 text-[#435753]">{activeMilestone.description}</p>

            <div className="h-2 w-full overflow-hidden rounded-full bg-[#E5EEE9]">
              <div
                className="h-full rounded-full bg-[#1F6852] transition-[width] duration-300"
                style={{ width: `${Math.min(100, activeMilestone.pct)}%` }}
              />
            </div>

            {!activeMilestone.prereqs_met && activeMilestone.prereq_names.length > 0 && (
              <div className="rounded-xl border border-[#B8DCCB] bg-[#EAF4EE]/70 px-3.5 py-2 text-xs text-[#154A3A]">
                建议先完成：{activeMilestone.prereq_names.join('、')}（可跳过，保留自由选择权）
              </div>
            )}

            {activeMilestone.next_problem && !activeMilestone.is_complete && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#1F6852]/25 bg-[#EAF4EE]/70 px-4 py-3.5">
                <div className="text-xs text-[#154A3A]">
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
                  className="inline-flex items-center gap-1.5 rounded-xl bg-[#1F6852] px-4 py-2 text-xs font-semibold text-white shadow-xs hover:bg-[#154A3A]"
                >
                  {activeMilestone.next_problem.status === 'wrong' ? '重做这道题' : '开始下一题'}
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
            )}

            {activeMilestone.topics.length > 0 && (
              <div>
                <div className="mb-2 text-xs font-bold text-[#657975]">包含的知识点</div>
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
                      className="rounded-xl border border-[#122B24]/12 bg-white px-3 py-1.5 text-xs font-medium text-[#152522] hover:border-[#1F6852]/40 hover:bg-[#EAF4EE] disabled:opacity-45"
                    >
                      {t.lang_name} · {t.title} →
                    </button>
                  ))}
                </div>
              </div>
            )}

            {activeMilestone.selected_problems.length > 0 && (
              <div className="space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs font-bold text-[#657975]">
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
                        className={`rounded-md px-2 py-0.5 font-semibold ${
                          probFilter === k ? 'bg-white text-[#154A3A] shadow-2xs' : 'text-[#657975]'
                        }`}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                </div>
                {visibleSelected.length === 0 ? (
                  <div className="rounded-xl border border-[#122B24]/8 bg-[#F9FBFA] py-6 text-center text-xs text-[#657975]">
                    当前筛选下没有题目。
                  </div>
                ) : (
                  <div className="grid gap-2 sm:grid-cols-2">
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
                        className="flex items-center justify-between gap-2 rounded-xl border border-[#122B24]/10 bg-[#F9FBFA] px-3.5 py-2.5 text-left text-xs transition-colors hover:border-[#1F6852]/40 hover:bg-white"
                      >
                        <span className="truncate font-semibold text-[#152522]">{p.title}</span>
                        <span
                          className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                            p.transfer?.status === 'ready'
                              ? 'bg-[#1F6852] text-white'
                              : p.status === 'solved'
                                ? 'bg-[#EAF4EE] text-[#126B57]'
                                : p.status === 'wrong'
                                  ? 'bg-[#FFF0F1] text-[#C83E4D]'
                                  : 'bg-[#ECEFED] text-[#657975]'
                          }`}
                        >
                          {p.transfer?.status === 'ready'
                            ? '复测开放'
                            : p.transfer?.status === 'waiting_48h'
                              ? `倒计时 ${p.transfer.hours_remaining}h`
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
              <div className="rounded-xl border border-[#122B24]/10 bg-[#F9FBFA] px-4 py-3 text-xs leading-5 text-[#435753]">
                <strong className="text-[#152522]">毕业项目：</strong>
                {activeMilestone.graduation_project}
              </div>
            )}
          </section>
        )}
      </div>

      {data.optional_problems.length > 0 && (
        <div className="studio-card rounded-2xl">
          <button
            type="button"
            onClick={() => setShowOptional((v) => !v)}
            className="flex w-full items-center justify-between px-5 py-3.5 text-xs font-bold text-[#152522]"
          >
            <span>补基础 · 选练题（{data.optional_problems.length} 题，不计入主进度）</span>
            {showOptional ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
          </button>
          {showOptional && (
            <div className="grid gap-2 border-t border-[#122B24]/8 p-4 sm:grid-cols-2 lg:grid-cols-3">
              {data.optional_problems.map((p) => (
                <button
                  key={p.problem_id}
                  type="button"
                  onClick={() =>
                    navigate(problemUrl(p.lang, p.problem_id, { return_to: 'path_detail', path: data.id }))
                  }
                  className="flex items-center justify-between gap-2 rounded-xl border border-[#122B24]/10 px-3 py-2 text-left text-xs hover:bg-[#EAF4EE]"
                >
                  <span className="truncate font-medium">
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
