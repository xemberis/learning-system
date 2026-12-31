import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowRight,
  Award,
  Bell,
  BookCheck,
  Code2,
  Cpu,
  Database,
  Download,
  Flag,
  Layers,
  Sprout,
  Target,
  TrendingUp,
  Trophy,
  Upload,
  FileText,
  Brain,
  BarChart3,
  Flame,
  CheckCircle2,
  AlertCircle,
  Activity,
  Loader2,
  X,
} from 'lucide-react';
import { api, problemUrl } from '../lib/api';
import { invalidateLearningCaches, subscribeDashboardRefresh, useCachedQuery } from '../lib/cache';
import { useApp } from '../context/AppContext';
import { CourseBadge } from '../components/BrandIcons';
import { MarkdownView } from '../components/MarkdownView';
import { DashboardSkeleton } from '../components/Skeleton';
import type { TransferItem } from '../types';
import { transferWait } from '../lib/transferWait';

interface DashboardRes {
  caliber_note: string;
  overview: {
    streak: number;
    total_attempts: number;
    grand_solved: number;
    grand_wrong: number;
    history_total: number;
    current_total: number;
  };
  trend_14d: Array<{ date: string; attempts: number; passed: number }>;
  languages: Array<{
    id: string;
    name: string;
    icon: string;
    solved: number;
    wrong: number;
    total: number;
    attempts: number;
    pct: number;
  }>;
  review_health: {
    total_pool: number;
    total_due: number;
    due_today: number;
    wrong_due: number;
    avg_interval: number;
    buckets: { '1_3': number; '4_7': number; '7_plus': number };
    high_risk_count: number;
  };
  rubric_trends: Array<{ label: string; avg: number; count: number }>;
  funnel: { shown: number; clicked: number; completed: number };
  validity: {
    has_observations: boolean;
    calibration: {
      rated_count: number;
      unrated_count: number;
      sufficient: boolean;
      min_samples: number;
      brier_score: number | null;
      overconfident_count: number;
      underconfident_count: number;
      calibrated_count: number;
      uncertain_item_rate: number | null;
      evidence_anchor_rate: number | null;
      anchor_count: number;
      anchor_total: number;
    };
    transfers: {
      items: TransferItem[];
      ready_count: number;
      waiting_count: number;
      completed_count: number;
      unlocked_total: number;
      returned_count: number;
      return_rate: number | null;
      transfer_pass_rate: number | null;
      option_hits: number;
      option_total: number;
      option_accuracy: number | null;
      key_rubric_hits: number;
      key_rubric_total: number;
      key_rubric_accuracy: number | null;
    };
    uncertainty: {
      self_check_hit: number;
      self_check_uncertain: number;
      self_check_miss: number;
      self_check_uncertain_rate: number | null;
      open_scored_total: number;
      open_needs_review: number;
      open_must_pass_failed: number;
      open_boundary_rate: number | null;
      skip_total: number;
    };
    strategy_replay: {
      coverage_rate: number | null;
      honesty_note: string;
    };
  };
  achievements: {
    summary: { earned: number; total: number };
    items: Array<{
      id: string;
      title: string;
      icon: string;
      description: string;
      state: 'earned' | 'approaching' | 'locked';
      progress: number;
    }>;
  };
  heatmap: Array<{ date: string; attempts: number; passed: number }>;
  recent: Array<{
    lang: string;
    lang_name: string;
    topic_slug: string | null;
    problem_id: string;
    title: string;
    passed: boolean;
    ts: string;
  }>;
}

const pctStr = (v: number | null | undefined) => (v == null ? '—' : `${Math.round(v * 100)}%`);

function renderAchievementIcon(id: string) {
  const cls = 'h-4 w-4';
  if (id === 'streak_30') return <Trophy className={cls} />;
  if (id.startsWith('streak_')) return <Flame className={cls} />;
  if (id === 'first_solve') return <Sprout className={cls} />;
  if (id === 'solve_200') return <Award className={cls} />;
  if (id.startsWith('solve_')) return <BookCheck className={cls} />;
  if (id.startsWith('python_')) return <Code2 className={cls} />;
  if (id.startsWith('sql_')) return <Database className={cls} />;
  if (id.startsWith('r_')) return <BarChart3 className={cls} />;
  if (id.startsWith('agent_')) return <Cpu className={cls} />;
  if (id === 'path_first_milestone') return <Flag className={cls} />;
  if (id === 'path_agent_done') return <Target className={cls} />;
  if (id === 'path_pa_done') return <TrendingUp className={cls} />;
  if (id === 'no_mistakes') return <CheckCircle2 className={cls} />;
  if (id === 'multi_lang') return <Layers className={cls} />;
  return <Award className={cls} />;
}

function MiniGauge({ rate, label }: { rate: number | null | undefined; label: string }) {
  const pct = rate == null ? 0 : Math.round(rate * 100);
  const size = 52;
  const stroke = 5;
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const dash = c - (pct / 100) * c;
  return (
    <div className="flex items-center gap-2.5">
      <div className="relative grid h-[52px] w-[52px] shrink-0 place-items-center">
        <svg width={size} height={size} className="-rotate-90">
          <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="#E5EEE9" strokeWidth={stroke} />
          {rate != null && (
            <circle
              cx={size / 2}
              cy={size / 2}
              r={r}
              fill="none"
              stroke="#1F6852"
              strokeWidth={stroke}
              strokeLinecap="round"
              strokeDasharray={c}
              strokeDashoffset={dash}
            />
          )}
        </svg>
        <span className="absolute text-[10.5px] font-bold text-[#144435] tabular-nums">{pctStr(rate)}</span>
      </div>
      <div className="text-xs font-medium text-[#3B504B]">{label}</div>
    </div>
  );
}

function TrendChart14d({ data }: { data: Array<{ date: string; attempts: number; passed: number }> }) {
  const [activeIdx, setActiveIdx] = useState<number | null>(null);
  const [focusedIdx, setFocusedIdx] = useState<number | null>(null);
  const totalAttempts = data.reduce((sum, d) => sum + d.attempts, 0);
  const maxVal = Math.max(4, ...data.map((d) => d.attempts));
  const yTicks = [0, Math.round(maxVal / 2), maxVal];
  const chartH = 148;
  const barW = 36;
  const gap = 28;
  const padL = 32;
  const padR = 16;
  const padT = 12;
  const padB = 24;
  const totalW = padL + padR + data.length * (barW + gap);
  const hovered = activeIdx !== null ? data[activeIdx] : null;

  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-bold text-[#13221F]">近 14 天提交趋势</h2>
        <div className="text-xs text-[#536863] tabular-nums">
          {hovered ? (
            <span>
              <strong>{hovered.date}</strong> · 提交 <strong>{hovered.attempts}</strong> · 通过{' '}
              <strong className="text-[#144435]">{hovered.passed}</strong>
            </span>
          ) : totalAttempts === 0 ? (
            <span className="text-[11px] text-[#5C706B]">近 14 天暂无提交记录</span>
          ) : (
            <span className="inline-flex items-center gap-3 text-[11px]">
              <span className="inline-flex items-center gap-1">
                <span className="h-2.5 w-2.5 rounded-xs bg-[#C8DFD4]" /> 总提交
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="h-2.5 w-2.5 rounded-xs bg-[#1F6852]" /> 通过
              </span>
            </span>
          )}
        </div>
      </div>

      <div className="w-full overflow-x-auto">
        <svg viewBox={`0 0 ${totalW} ${chartH + padT + padB}`} className="h-auto max-h-[210px] w-full min-w-[540px]">
          {yTicks.map((t) => {
            const y = padT + chartH - (t / maxVal) * chartH;
            return (
              <g key={t}>
                <line
                  x1={padL}
                  x2={totalW - padR}
                  y1={y}
                  y2={y}
                  stroke="#E6EEEA"
                  strokeDasharray={t === 0 ? undefined : '3 3'}
                />
                <text x={padL - 8} y={y + 4} textAnchor="end" fontSize="10" fill="#5C706B">
                  {t}
                </text>
              </g>
            );
          })}
          {data.map((d, idx) => {
            const x = padL + idx * (barW + gap) + gap / 2;
            const totalH = d.attempts ? Math.max(4, (d.attempts / maxVal) * chartH) : 0;
            const passH = d.passed ? Math.max(4, (d.passed / maxVal) * chartH) : 0;
            const isHover = activeIdx === idx;
            const isFocused = focusedIdx === idx;
            const toggleDay = () => setActiveIdx((cur) => (cur === idx ? null : idx));
            return (
              <g
                key={d.date}
                role="button"
                tabIndex={0}
                aria-label={`${d.date} 提交 ${d.attempts} 次，通过 ${d.passed} 次`}
                onMouseEnter={() => setActiveIdx(idx)}
                onMouseLeave={() => setActiveIdx(null)}
                onFocus={() => {
                  setActiveIdx(idx);
                  setFocusedIdx(idx);
                }}
                onBlur={() => {
                  setActiveIdx(null);
                  setFocusedIdx(null);
                }}
                aria-pressed={isHover}
                onClick={toggleDay}
                onKeyDown={(e) => {
                  if (e.key !== 'Enter' && e.key !== ' ') return;
                  e.preventDefault();
                  if (!e.repeat) toggleDay();
                }}
                className="cursor-pointer focus:outline-none"
              >
                <rect
                  x={x - 4}
                  y={padT}
                  width={barW + 8}
                  height={chartH}
                  rx={6}
                  fill={isHover ? 'rgba(31,104,82,0.06)' : 'transparent'}
                  stroke={isFocused ? '#1F6852' : 'none'}
                  strokeWidth={isFocused ? 1.5 : 0}
                />
                {totalH > 0 && (
                  <rect x={x} y={padT + chartH - totalH} width={barW} height={totalH} rx={4} fill="#C8DFD4" />
                )}
                {passH > 0 && (
                  <rect
                    x={x}
                    y={padT + chartH - passH}
                    width={barW}
                    height={passH}
                    rx={4}
                    fill={isHover ? '#144435' : '#1F6852'}
                  />
                )}
                <text
                  x={x + barW / 2}
                  y={padT + chartH + 16}
                  textAnchor="middle"
                  fontSize="10"
                  fontWeight={isHover ? 700 : 400}
                  fill={isHover ? '#144435' : '#5C706B'}
                >
                  {d.date.slice(8)}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
}

const archiveFields = [
  ['attempts', '答题记录'],
  ['review_state', '复习记录'],
  ['rubric_scores', '评分记录'],
  ['learning_events', '学习事件'],
  ['problems_status', '题目状态'],
  ['meta', '元数据'],
] as const;
type ArchiveCounts = Record<(typeof archiveFields)[number][0], number>;
type ImportSelection = { id: number; name: string } & (
  | { phase: 'loading' }
  | { phase: 'ready' | 'saving'; content: string; counts: ArchiveCounts }
);
type DayAttempt = {
  id: number;
  lang: string;
  lang_name: string;
  problem_id: string;
  title: string;
  passed: boolean;
  available: boolean;
};
type DayAttemptsPage = { items: DayAttempt[]; has_more: boolean };
type DayReview = { day: string; page: number } & (
  | { phase: 'loading' | 'error' }
  | { phase: 'ready'; result: DayAttemptsPage }
);

export function DashboardPage() {
  const { bootstrap, effectiveOffline } = useApp();
  const navigate = useNavigate();

  // Converged to 3 focused tabs
  const [tab, setTab] = useState<'overview' | 'validity' | 'data'>('overview');
  const dashUrl = `/api/dashboard?pause_ai=${effectiveOffline ? 'true' : 'false'}`;
  const { data, loading, error, refresh } = useCachedQuery<DashboardRes>(dashUrl, { staleMs: 15000 });

  const [dayReview, setDayReview] = useState<DayReview | null>(null);
  const selectedDay = useRef<{ day: string; page: number } | null>(null);
  const dayRequestId = useRef(0);
  const [hoverDay, setHoverDay] = useState<{ date: string; count: number } | null>(null);
  const [achFilter, setAchFilter] = useState<'earned' | 'approaching' | 'all'>('earned');

  const [reportDays, setReportDays] = useState<number>(7);
  const [reportMd, setReportMd] = useState<string>('');
  const [reportBusy, setReportBusy] = useState<number | null>(null);
  const selectionId = useRef(0);
  const [selection, setSelection] = useState<ImportSelection | null>(null);
  const [importMsg, setImportMsg] = useState<string>('');
  const importBusy = selection?.phase === 'saving';

  const openDay = useCallback(async (day: string, page = 1) => {
    if (bootstrap?.public_deploy) return;
    const id = ++dayRequestId.current;
    selectedDay.current = { day, page };
    setDayReview({ day, page, phase: 'loading' });
    try {
      const result = await api.get<DayAttemptsPage>(
        `/api/dashboard/day-attempts?day=${encodeURIComponent(day)}&page=${page}`,
      );
      if (id === dayRequestId.current) setDayReview({ day, page, phase: 'ready', result });
    } catch {
      if (id === dayRequestId.current) setDayReview({ day, page, phase: 'error' });
    }
  }, [bootstrap?.public_deploy]);

  const closeDay = () => {
    dayRequestId.current++;
    selectedDay.current = null;
    setDayReview(null);
  };

  useEffect(() => subscribeDashboardRefresh(() => {
    refresh(true);
    const selection = selectedDay.current;
    if (selection) openDay(selection.day, selection.page);
  }), [refresh, openDay]);

  const generateReport = async (days: number) => {
    setReportDays(days);
    setReportBusy(days);
    try {
      const res = await api.get<{ markdown: string }>(`/api/reports?days=${days}&format=json`);
      setReportMd(res.markdown);
    } finally {
      setReportBusy(null);
    }
  };

  const cancelImport = () => {
    if (importBusy) return;
    selectionId.current++;
    setSelection(null);
    setImportMsg('');
  };

  const handleFilePick = async (file: File | null) => {
    if (importBusy) return;
    if (!file) return cancelImport();
    const id = ++selectionId.current;
    const name = file.name;
    setImportMsg('');
    setSelection({ id, name, phase: 'loading' });
    try {
      const content = await file.text();
      if (id !== selectionId.current) return;
      const { counts } = await api.post<{ counts: ArchiveCounts }>('/api/data/import/preview', { content });
      if (id !== selectionId.current) return;
      if (!counts || archiveFields.some(([key]) => !Number.isSafeInteger(counts[key]) || counts[key] < 0)) {
        throw new Error('文件预览不完整，请重新选择文件。');
      }
      setSelection({ id, name, phase: 'ready', content, counts });
    } catch (e) {
      if (id !== selectionId.current) return;
      setSelection(null);
      setImportMsg(e instanceof Error ? e.message : '导入文件无效');
    }
  };

  const confirmImport = async () => {
    if (selection?.phase !== 'ready' || selection.id !== selectionId.current) return;
    // Consume the preview synchronously, before a second click or file change can reuse it.
    selectionId.current++;
    setSelection({ ...selection, phase: 'saving' });
    try {
      const res = await api.post<{ duplicate: boolean; stats: Record<string, number> | null }>(
        '/api/data/import/confirm',
        { content: selection.content },
      );
      if (res.duplicate) {
        setImportMsg('这个进度库已导入过相同内容，已跳过重复导入。');
      } else if (res.stats) {
        const skipped = res.stats.review_state_skipped;
        const warning = skipped ? ` 已跳过 ${skipped} 条无效的复习记录，原始记录仍在备份中。` : '';
        setImportMsg(`导入完成，已处理答题 ${res.stats.attempts} 条、复习 ${res.stats.review_state} 题。${warning}`);
        invalidateLearningCaches();
        refresh(true);
      }
    } catch (e) {
      setImportMsg(e instanceof Error ? e.message : '导入失败');
    } finally {
      setSelection(null);
    }
  };

  const overviewError = error ? (
    <div
      role="alert"
      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#E5C687] bg-[#FFFBF2] px-3 py-2 text-xs text-[#704A0B]"
    >
      <span>学习面板概要加载失败，已保存的作答不受影响。</span>
      <button
        type="button"
        className="btn-tactile font-semibold underline"
        onClick={() => refresh(true)}
      >
        重试加载概要
      </button>
    </div>
  ) : null;
  if (loading && !data) return <DashboardSkeleton />;
  if (!data) return overviewError;

  const readyTransfers = data.validity.transfers.items.filter((t) => t.status === 'ready');

  const heatMap = new Map(data.heatmap.map((h) => [h.date, h]));
  const lastTrendDay = data.trend_14d.at(-1)?.date;
  const heatWeeks: Array<Array<{ date: string; count: number }>> = [];
  if (lastTrendDay) {
    // Use the server's current calendar day. UTC arithmetic here only walks date keys.
    const calendarEnd = new Date(`${lastTrendDay}T00:00:00Z`);
    for (let w = 12; w >= 0; w--) {
      const col: Array<{ date: string; count: number }> = [];
      for (let dow = 0; dow < 7; dow++) {
        const day = new Date(calendarEnd);
        day.setUTCDate(calendarEnd.getUTCDate() - (w * 7 + (6 - dow)));
        const iso = day.toISOString().slice(0, 10);
        col.push({ date: iso, count: heatMap.get(iso)?.attempts || 0 });
      }
      heatWeeks.push(col);
    }
  }

  const scTotal =
    data.validity.uncertainty.self_check_hit +
    data.validity.uncertainty.self_check_uncertain +
    data.validity.uncertainty.self_check_miss;

  return (
    <div className="page-enter space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3 border-b border-[#102821]/8 pb-4">
        <div className="min-w-0">
          <h1 className="text-xl font-bold tracking-tight text-[#13221F]">学习面板</h1>
          <p className="mt-1 text-xs text-[#536863]">提交趋势、自我校准、异日迁移与报告导出。</p>
        </div>

        {/* 3 Clean Segmented Tabs */}
        <div className="max-w-full overflow-x-auto">
          <div className="inline-flex rounded-xl bg-[#E9EFEC] p-1" role="tablist">
            {[
              { id: 'overview', label: '概览与轨迹', icon: BarChart3 },
              { id: 'validity', label: '效度与校准', icon: Brain },
              { id: 'data', label: '成就与导出', icon: FileText },
            ].map((t) => {
              const Icon = t.icon;
              return (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  aria-selected={tab === t.id}
                  onClick={() => setTab(t.id as typeof tab)}
                  className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${
                    tab === t.id ? 'bg-white text-[#144435] shadow-2xs' : 'text-[#536863] hover:text-[#13221F]'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {t.label}
                </button>
              );
            })}
          </div>
        </div>
      </header>

      {overviewError}

      {/* Single Unified 4-Col KPI Strip */}
      <div className="studio-card grid grid-cols-2 divide-x divide-y divide-[#102821]/8 overflow-hidden rounded-xl sm:grid-cols-4 sm:divide-y-0">
        <div className="p-4">
          <div className="flex items-center gap-1.5 text-xs text-[#536863]">
            <Flame className="h-3.5 w-3.5 text-[#D28A17]" /> 连续打卡
          </div>
          <div className="mt-1.5 text-xl font-bold text-[#8A5A0C] tabular-nums">{data.overview.streak} 天</div>
        </div>
        <div className="p-4">
          <div className="flex items-center gap-1.5 text-xs text-[#536863]">
            <Activity className="h-3.5 w-3.5 text-[#1F6852]" /> 累计提交
          </div>
          <div className="mt-1.5 text-xl font-bold text-[#13221F] tabular-nums">{data.overview.total_attempts}</div>
        </div>
        <div className="p-4">
          <div className="flex items-center gap-1.5 text-xs text-[#536863]">
            <CheckCircle2 className="h-3.5 w-3.5 text-[#138A6E]" /> 已通过
          </div>
          <div className="mt-1.5 text-xl font-bold text-[#144435] tabular-nums">{data.overview.grand_solved}</div>
        </div>
        <div className="p-4">
          <div className="flex items-center gap-1.5 text-xs text-[#536863]">
            <AlertCircle className="h-3.5 w-3.5 text-[#C83E4D]" /> 待改错题
          </div>
          <div className="mt-1.5 text-xl font-bold text-[#C83E4D] tabular-nums">{data.overview.grand_wrong}</div>
        </div>
      </div>

      {readyTransfers.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#1F6852]/25 bg-[#EAF4EE] px-4 py-2.5 text-xs text-[#144435]">
          <span className="inline-flex items-center gap-2 font-semibold">
            <Bell className="h-4 w-4 shrink-0 text-[#1F6852]" />
            {readyTransfers.length} 道 48 小时异日复测已开放
          </span>
          <div className="flex max-w-full flex-wrap gap-2">
            {readyTransfers.map((t) => (
              <button
                key={t.problem_id}
                type="button"
                onClick={() => navigate(problemUrl(t.lang, t.problem_id))}
                className="btn-tactile inline-flex max-w-full items-center gap-1 rounded-lg bg-[#1F6852] px-3 py-1 font-semibold text-white hover:bg-[#144435]"
              >
                <span className="truncate">开始 {t.title.split('·')[0].trim()}</span>
                <ArrowRight className="h-3 w-3 shrink-0" />
              </button>
            ))}
          </div>
        </div>
      )}

      {/* TAB 1: Overview & Activity */}
      {tab === 'overview' && (
        <div className="space-y-4">
          <div className="studio-card rounded-xl p-5">
            <TrendChart14d data={data.trend_14d} />
          </div>

          <div className="grid gap-4 lg:grid-cols-12 lg:items-start">
            {/* 13-week Heatmap */}
            <div className="studio-card rounded-xl p-5 space-y-3 lg:col-span-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-bold text-[#13221F]">13 周学习热力图</h2>
                <span className="text-[11px] text-[#536863] tabular-nums">
                  {hoverDay ? `${hoverDay.date} · ${hoverDay.count} 次` : '点击有记录日期回看'}
                </span>
              </div>

              <div className="flex items-start gap-2 overflow-x-auto pb-1">
                <div className="flex h-[134px] flex-col justify-between py-0.5 text-[10px] text-[#5C706B]">
                  <span>一</span>
                  <span>三</span>
                  <span>五</span>
                </div>
                <div className="flex gap-1.5">
                  {heatWeeks.map((week, wi) => (
                    <div key={wi} className="flex flex-col gap-1.5">
                      {week.map((cell) => {
                        const bg =
                          cell.count === 0
                            ? '#E9EFEA'
                            : cell.count <= 2
                              ? '#C2E2D2'
                              : cell.count <= 5
                                ? '#7CC4A5'
                                : cell.count <= 10
                                  ? '#369374'
                                  : '#144435';
                        return (
                          <button
                            key={cell.date}
                            type="button"
                            tabIndex={cell.count > 0 ? 0 : -1}
                            aria-disabled={cell.count === 0}
                            onMouseEnter={() => setHoverDay(cell)}
                            onMouseLeave={() => setHoverDay(null)}
                            onClick={() => cell.count > 0 && openDay(cell.date)}
                            aria-label={`${cell.date} ${cell.count} 次提交`}
                            className={`h-3.5 w-3.5 rounded-[3px] transition-opacity ${
                              cell.count > 0 ? 'cursor-pointer hover:opacity-80' : 'cursor-default'
                            } ${
                              dayReview?.day === cell.date ? 'ring-2 ring-[#144435] ring-offset-1' : ''
                            }`}
                            style={{ backgroundColor: bg }}
                          />
                        );
                      })}
                    </div>
                  ))}
                </div>
              </div>

              <div className="flex items-center justify-end gap-1.5 text-[10.5px] text-[#5C706B]">
                <span>少</span>
                {['#E9EFEA', '#C2E2D2', '#7CC4A5', '#369374', '#144435'].map((c) => (
                  <span key={c} className="h-2.5 w-2.5 rounded-[2px]" style={{ backgroundColor: c }} />
                ))}
                <span>多</span>
              </div>

              {dayReview && !bootstrap?.public_deploy && (
                <div className="space-y-1.5 border-t border-[#102821]/8 pt-3">
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-xs font-bold text-[#13221F] tabular-nums">{dayReview.day} 的提交</div>
                    <button
                      type="button"
                      onClick={closeDay}
                      aria-label="收起当日提交"
                      className="rounded p-0.5 text-[#536863] transition-colors hover:bg-[#EAF4EE] hover:text-[#13221F]"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  {dayReview.phase === 'loading' && (
                    <div className="text-xs text-[#536863]" role="status">正在加载当日提交…</div>
                  )}
                  {dayReview.phase === 'error' && (
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[#536863]">
                      <span role="status">暂时无法读取这天的提交。</span>
                      <button
                        type="button"
                        className="rounded px-2 py-1.5 font-semibold text-[#144435] hover:bg-[#EAF4EE]"
                        onClick={() => void openDay(dayReview.day, dayReview.page)}
                      >
                        重试
                      </button>
                    </div>
                  )}
                  {dayReview.phase === 'ready' && dayReview.result.items.length === 0 && (
                    <div className="text-xs text-[#536863]">当天暂无提交。</div>
                  )}
                  {dayReview.phase === 'ready' && dayReview.result.items.map((it) => (
                      <div
                        key={it.id}
                        className="flex items-center justify-between gap-2 rounded-lg bg-[#F8FAF9] px-3 py-1.5 text-xs"
                      >
                        <span className="inline-flex min-w-0 flex-1 items-center gap-2">
                          <span className={`h-2 w-2 shrink-0 rounded-full ${it.passed ? 'bg-[#138A6E]' : 'bg-[#C83E4D]'}`} />
                          <span className="truncate">
                            {it.lang_name} · {it.title}
                          </span>
                        </span>
                        {it.available && (
                          <button
                            type="button"
                            onClick={() => navigate(problemUrl(it.lang, it.problem_id))}
                            className="inline-flex shrink-0 items-center gap-0.5 font-semibold text-[#144435] hover:underline"
                          >
                            <span>打开</span>
                            <ArrowRight className="h-3 w-3" />
                          </button>
                        )}
                      </div>
                  ))}
                  {dayReview.phase === 'ready' && (dayReview.page > 1 || dayReview.result.has_more) && (
                    <div className="flex flex-wrap items-center justify-between gap-2 pt-2 text-xs text-[#536863]">
                      <span className="tabular-nums">第 {dayReview.page} 页</span>
                      <div className="flex flex-wrap gap-1.5">
                        <button
                          type="button"
                          disabled={dayReview.page === 1}
                          onClick={() => void openDay(dayReview.day, dayReview.page - 1)}
                          className="rounded px-2.5 py-1.5 font-semibold text-[#144435] hover:bg-[#EAF4EE] disabled:opacity-50"
                        >
                          上一页
                        </button>
                        <button
                          type="button"
                          disabled={!dayReview.result.has_more}
                          onClick={() => void openDay(dayReview.day, dayReview.page + 1)}
                          className="rounded px-2.5 py-1.5 font-semibold text-[#144435] hover:bg-[#EAF4EE] disabled:opacity-50"
                        >
                          下一页
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Compact Language Progress */}
            <div className="studio-card rounded-xl p-5 space-y-3 lg:col-span-7">
              <h2 className="text-sm font-bold text-[#13221F]">各课程进度</h2>
              <div className="space-y-3">
                {data.languages.map((l) => (
                  <div key={l.id} className="space-y-1">
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <span className="inline-flex min-w-0 items-center gap-2 font-semibold text-[#13221F]">
                        <CourseBadge lang={l.id} size="xs" />
                        <span className="truncate">{l.name}</span>
                      </span>
                      <span className="shrink-0 text-[#536863] tabular-nums">
                        <strong className="text-[#144435]">{l.solved}</strong>/{l.total}
                      </span>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#E5EEE9]">
                      <div className="h-full rounded-full bg-[#1F6852]" style={{ width: `${Math.min(100, l.pct)}%` }} />
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>

          {/* Concise Recent Activity (with clean empty state) */}
          <div className="studio-card rounded-xl p-5 space-y-2">
            <h2 className="text-sm font-bold text-[#13221F]">最近提交</h2>
            {data.recent.length === 0 ? (
              <div className="flex flex-wrap items-center justify-between gap-3 py-3 text-xs text-[#536863]">
                <span>暂无提交记录，完成第一道练习后会在这里展示轨迹。</span>
                <button
                  type="button"
                  onClick={() => navigate('/catalog')}
                  className="btn-tactile inline-flex items-center gap-1 rounded-lg border border-[#102821]/12 bg-white px-3 py-1.5 font-semibold text-[#144435] hover:bg-[#EAF4EE]"
                >
                  <span>去题库开始练习</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
            ) : (
              data.recent.slice(0, 8).map((r, i) => (
                <div
                  key={i}
                  className="flex items-center justify-between gap-3 border-b border-[#102821]/6 py-2 text-xs last:border-0"
                >
                  <span className="inline-flex min-w-0 flex-1 items-center gap-2">
                    <span className={`h-2 w-2 shrink-0 rounded-full ${r.passed ? 'bg-[#138A6E]' : 'bg-[#C83E4D]'}`} />
                    <span className="truncate">
                      {r.lang_name} · {r.title}
                    </span>
                  </span>
                  <span className="shrink-0 text-[#536863] tabular-nums">{r.ts}</span>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {/* TAB 2: Validity & Calibration */}
      {tab === 'validity' && (
        <div className="space-y-4">
          <div className="studio-card overflow-hidden rounded-xl">
            <div className="flex flex-wrap items-center justify-between gap-4 p-5">
              <div className="min-w-0">
                <h2 className="text-sm font-bold text-[#13221F]">48 小时异日迁移</h2>
                <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs tabular-nums text-[#3B504B]">
                  <span>
                    选项正确率 {pctStr(data.validity.transfers.option_accuracy)}
                    {data.validity.transfers.option_total > 0 &&
                      `（${data.validity.transfers.option_hits}/${data.validity.transfers.option_total} 题）`}
                  </span>
                  <span>
                    核心依据达标率 {pctStr(data.validity.transfers.key_rubric_accuracy)}
                    {data.validity.transfers.key_rubric_total > 0 &&
                      `（${data.validity.transfers.key_rubric_hits}/${data.validity.transfers.key_rubric_total} 题）`}
                  </span>
                </div>
                <p className="mt-1 text-xs text-[#536863]">
                  已返场 {data.validity.transfers.returned_count} 题。每题只看最近一次复测，缺少评分的项目不计入对应比例。
                </p>
              </div>
              <div className="flex flex-wrap gap-5">
                <MiniGauge rate={data.validity.transfers.return_rate} label="48h 返场率" />
                <MiniGauge rate={data.validity.strategy_replay.coverage_rate} label="诊断覆盖率" />
              </div>
            </div>

            <div className="grid divide-y divide-[#102821]/8 border-t border-[#102821]/8 md:grid-cols-3 md:divide-x md:divide-y-0">
              {data.validity.transfers.items.map((t) => (
                <div key={t.problem_id} className="space-y-1.5 bg-[#FAFDFB]/60 p-4 text-xs">
                  <div className="break-words font-bold text-[#13221F]">{t.title}</div>
                  <div className="text-[#536863] tabular-nums">
                    前置 {t.prereqs_done}/{t.prereqs_total} · 复测 {t.transfer_attempts} 次
                  </div>
                  <div className="flex items-center justify-between gap-2 pt-1">
                    <span
                      className={`rounded-full px-2 py-0.5 font-semibold tabular-nums ${
                        t.status === 'completed'
                          ? 'bg-[#EAF4EE] text-[#126B57]'
                          : t.status === 'ready'
                            ? 'bg-[#1F6852] text-white'
                            : t.status === 'waiting_48h'
                              ? 'bg-[#FFF8E8] text-[#7A4D0B]'
                              : 'bg-[#E9EFEC] text-[#536863]'
                      }`}
                    >
                      {t.status === 'completed'
                        ? '已完成'
                        : t.status === 'ready'
                          ? '已开放'
                          : t.status === 'waiting_48h'
                            ? `倒计时 ${transferWait(t.hours_remaining)}`
                            : '待前置'}
                    </span>
                    <button
                      type="button"
                      onClick={() => navigate(problemUrl(t.lang, t.problem_id))}
                      className="inline-flex shrink-0 items-center gap-0.5 font-semibold text-[#144435] hover:underline"
                    >
                      <span>打开</span>
                      <ArrowRight className="h-3 w-3" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <div className="studio-card rounded-xl p-5 space-y-3">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="text-sm font-bold text-[#13221F]">自我把握度校准</h2>
                <span className="text-xs text-[#536863]">近 30 天 · 按作答去重</span>
              </div>
              <dl className="divide-y divide-[#102821]/10 text-sm tabular-nums">
                {[
                  ['已评把握度', `${data.validity.calibration.rated_count} 次`],
                  ['高把握但未通过或有不确定项', `${data.validity.calibration.overconfident_count} 次`],
                  ['Brier 误差', data.validity.calibration.brier_score?.toFixed(3) ?? '暂无评分'],
                  ['自评附有证据原句', data.validity.calibration.anchor_total
                    ? `${data.validity.calibration.anchor_count} / ${data.validity.calibration.anchor_total} 次 · ${pctStr(data.validity.calibration.evidence_anchor_rate)}`
                    : '暂无记录'],
                ].map(([label, value]) => (
                  <div key={label} className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 py-2">
                    <dt className="text-[#3B504B]">{label}</dt>
                    <dd className="ml-auto break-words font-semibold text-[#144435]">{value}</dd>
                  </div>
                ))}
              </dl>
              <p className="text-xs leading-5 text-[#536863]">
                Brier 误差越小，把握度与结果越接近。这里将通过且没有不确定项计为成功。
                {!data.validity.calibration.sufficient && (
                  <span className="block">已评不足 {data.validity.calibration.min_samples} 次，暂不判断趋势。</span>
                )}
              </p>
            </div>

            <div className="studio-card rounded-xl p-5 space-y-3">
              <h2 className="text-sm font-bold text-[#13221F]">复习健康与不确定留存</h2>
              <div className="grid grid-cols-3 divide-x divide-[#102821]/8 rounded-lg border border-[#102821]/8 bg-[#F8FAF9] text-center text-xs tabular-nums">
                <div className="p-2.5">
                  <div className="text-base font-bold text-[#144435]">{data.review_health.total_pool}</div>
                  <div className="text-[#536863]">复习池</div>
                </div>
                <div className="p-2.5">
                  <div className="text-base font-bold text-[#B56E08]">{data.review_health.total_due}</div>
                  <div className="text-[#536863]">已到期</div>
                </div>
                <div className="p-2.5">
                  <div className="text-base font-bold text-[#144435]">{data.review_health.avg_interval} 天</div>
                  <div className="text-[#536863]">平均间隔</div>
                </div>
              </div>
              {scTotal > 0 && (
                <div className="space-y-1">
                  <div className="flex justify-between text-[11px] text-[#536863] tabular-nums">
                    <span>命中 {data.validity.uncertainty.self_check_hit}</span>
                    <span>不确定 {data.validity.uncertainty.self_check_uncertain}</span>
                    <span>待补 {data.validity.uncertainty.self_check_miss}</span>
                  </div>
                  <div className="flex h-2 w-full overflow-hidden rounded-full bg-[#ECEFED]">
                    <div
                      className="bg-[#1F6852]"
                      style={{ width: `${(data.validity.uncertainty.self_check_hit / scTotal) * 100}%` }}
                    />
                    <div
                      className="bg-[#E0A43B]"
                      style={{ width: `${(data.validity.uncertainty.self_check_uncertain / scTotal) * 100}%` }}
                    />
                    <div
                      className="bg-[#D4626E]"
                      style={{ width: `${(data.validity.uncertainty.self_check_miss / scTotal) * 100}%` }}
                    />
                  </div>
                </div>
              )}
              <p className="text-xs leading-5 text-[#536863]">全部历史回放 · {data.validity.strategy_replay.honesty_note}</p>
            </div>
          </div>

          {data.rubric_trends.length > 0 && (
            <div className="studio-card rounded-xl p-5 space-y-2.5">
              <h2 className="text-sm font-bold text-[#13221F]">开放题能力维度（近 30 天）</h2>
              {data.rubric_trends.map((r) => (
                <div key={r.label} className="flex items-center gap-3 text-xs tabular-nums">
                  <span className="min-w-[80px] max-w-[140px] shrink-0 truncate font-medium text-[#13221F]">
                    {r.label}
                  </span>
                  <div className="h-2 flex-1 overflow-hidden rounded-full bg-[#E5EEE9]">
                    <div
                      className="h-full rounded-full"
                      style={{
                        width: `${Math.min(100, r.avg)}%`,
                        backgroundColor: r.avg < 50 ? '#C83E4D' : r.avg < 70 ? '#B56E08' : '#1F6852',
                      }}
                    />
                  </div>
                  <span className="w-20 shrink-0 text-right text-[#536863]">
                    {Math.round(r.avg)} 分 ({r.count})
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 3: Achievements, Reports & Export */}
      {tab === 'data' && (
        <div className="space-y-4">
          <div className="studio-card overflow-hidden rounded-xl">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#102821]/8 px-5 py-4">
              <h2 className="text-sm font-bold text-[#13221F] tabular-nums">
                成就徽章（{data.achievements.summary.earned}/{data.achievements.summary.total}）
              </h2>
              <div className="inline-flex rounded-lg bg-[#EFF3F1] p-0.5 text-xs">
                {([
                  ['earned', '已解锁'],
                  ['approaching', '接近达成'],
                  ['all', '全部'],
                ] as const).map(([k, lbl]) => (
                  <button
                    key={k}
                    type="button"
                    onClick={() => setAchFilter(k)}
                    className={`rounded-md px-2.5 py-1 font-semibold transition-colors ${
                      achFilter === k ? 'bg-white text-[#144435] shadow-2xs' : 'text-[#536863]'
                    }`}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
            </div>
            <div className="grid gap-px bg-[#102821]/8 sm:grid-cols-2 lg:grid-cols-4">
              {data.achievements.items
                .filter((a) => achFilter === 'all' || a.state === achFilter)
                .map((a) => (
                  <div
                    key={a.id}
                    className={`flex items-start gap-3 p-4 ${
                      a.state === 'earned'
                        ? 'bg-[#F5FAF7]'
                        : a.state === 'approaching'
                          ? 'bg-[#FFFDF6]'
                          : 'bg-white'
                    }`}
                  >
                    <span
                      className={`mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-lg ${
                        a.state === 'earned'
                          ? 'bg-[#EAF4EE] text-[#144435]'
                          : a.state === 'approaching'
                            ? 'bg-[#FFF5DC] text-[#8A5A0C]'
                            : 'bg-[#F0F4F2] text-[#5C706B]'
                      }`}
                    >
                      {renderAchievementIcon(a.id)}
                    </span>
                    <div className={`min-w-0 flex-1 ${a.state === 'locked' ? 'opacity-65' : ''}`}>
                      <div className="break-words text-xs font-bold text-[#13221F]">{a.title}</div>
                      <div className="mt-0.5 break-words text-[11px] leading-4 text-[#536863]">{a.description}</div>
                    </div>
                  </div>
                ))}
              {data.achievements.items.filter((a) => achFilter === 'all' || a.state === achFilter).length === 0 && (
                <div className="col-span-full bg-white px-5 py-8 text-center text-xs text-[#536863] space-y-2">
                  <div>当前筛选下暂无成就。</div>
                  {achFilter !== 'all' && (
                    <button
                      type="button"
                      onClick={() => setAchFilter('all')}
                      className="btn-tactile rounded-lg border border-[#102821]/12 bg-white px-3 py-1 font-semibold text-[#144435] hover:bg-[#EAF4EE]"
                    >
                      查看全部解锁条件
                    </button>
                  )}
                </div>
              )}
            </div>
          </div>

          <div className="studio-card rounded-xl p-5 space-y-3">
            <h2 className="text-sm font-bold text-[#13221F]">学习报告导出</h2>
            <p className="text-xs text-[#536863]">{data.caliber_note}</p>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={reportBusy !== null}
                onClick={() => generateReport(7)}
                className="btn-tactile inline-flex items-center gap-1.5 rounded-lg bg-[#1F6852] px-4 py-2 text-xs font-semibold text-white hover:bg-[#144435] disabled:opacity-65"
              >
                {reportBusy === 7 && <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />}
                <span>{reportBusy === 7 ? '生成周报中…' : '预览近 7 天周报'}</span>
              </button>
              <button
                type="button"
                disabled={reportBusy !== null}
                onClick={() => generateReport(30)}
                className="btn-tactile inline-flex items-center gap-1.5 rounded-lg border border-[#102821]/15 bg-white px-4 py-2 text-xs font-semibold text-[#13221F] hover:bg-[#EAF4EE] disabled:opacity-65"
              >
                {reportBusy === 30 && <Loader2 className="h-3.5 w-3.5 animate-spin text-[#1F6852]" aria-hidden="true" />}
                <span>{reportBusy === 30 ? '生成月报中…' : '预览近 30 天月报'}</span>
              </button>
              <a
                href={`/api/reports?days=${reportDays}&format=md`}
                className="inline-flex items-center gap-1.5 rounded-lg border border-[#102821]/12 bg-[#F8FAF9] px-3.5 py-2 text-xs font-semibold text-[#144435] transition-colors hover:bg-[#EAF4EE]"
              >
                <Download className="h-3.5 w-3.5" /> Markdown
              </a>
              <a
                href={`/api/reports?days=${reportDays}&format=html`}
                className="inline-flex items-center gap-1.5 rounded-lg border border-[#102821]/12 bg-[#F8FAF9] px-3.5 py-2 text-xs font-semibold text-[#144435] transition-colors hover:bg-[#EAF4EE]"
              >
                <Download className="h-3.5 w-3.5" /> HTML
              </a>
            </div>
            {reportMd && (
              <div className="mt-3 rounded-lg border border-[#102821]/8 bg-[#F8FAF9] p-4">
                <MarkdownView content={reportMd} />
              </div>
            )}
          </div>

          {!bootstrap?.public_deploy && (
            <div className="grid gap-4 lg:grid-cols-2">
              <div className="studio-card rounded-xl p-5 space-y-3">
                <h2 className="text-sm font-bold text-[#13221F]">脱敏研究数据导出</h2>
                <p className="text-xs leading-5 text-[#536863]">
                  导出校准、三态评分与迁移指标，排除代码和作答原文。文件保留题号、作答编号和精确时间，分享前请核对。目录外题目用本次导出的代号表示。
                </p>
                <div className="flex flex-wrap gap-2">
                  <a
                    href="/api/data/research-export?format=csv"
                    className="btn-tactile inline-flex items-center gap-1.5 rounded-lg bg-[#1F6852] px-4 py-2 text-xs font-semibold text-white hover:bg-[#144435]"
                  >
                    <Download className="h-3.5 w-3.5" /> CSV
                  </a>
                  <a
                    href="/api/data/research-export?format=jsonl"
                    className="btn-tactile inline-flex items-center gap-1.5 rounded-lg border border-[#102821]/15 bg-white px-4 py-2 text-xs font-semibold text-[#144435] hover:bg-[#EAF4EE]"
                  >
                    <Download className="h-3.5 w-3.5" /> JSONL
                  </a>
                </div>
              </div>

              <div className="studio-card rounded-xl p-5 space-y-3">
                <h2 className="text-sm font-bold text-[#13221F]">跨机进度备份与恢复</h2>
                <div className="flex flex-wrap items-center gap-2">
                  <a
                    href="/api/data/export"
                    className="btn-tactile inline-flex items-center gap-1.5 rounded-lg border border-[#102821]/15 bg-white px-4 py-2 text-xs font-semibold text-[#144435] hover:bg-[#EAF4EE]"
                  >
                    <Download className="h-3.5 w-3.5" /> 导出 JSON
                  </a>
                  <label className="btn-tactile inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-[#102821]/15 bg-[#F8FAF9] px-4 py-2 text-xs font-semibold text-[#13221F] hover:bg-[#EAF4EE] focus-within:ring-2 focus-within:ring-[#1F6852] has-disabled:opacity-65">
                    <Upload className="h-3.5 w-3.5" />
                    导入 JSON
                    <input
                      type="file"
                      accept=".json,application/json"
                      className="sr-only"
                      disabled={importBusy}
                      onClick={cancelImport}
                      onChange={(e) => {
                        const file = e.currentTarget.files?.[0] ?? null;
                        e.currentTarget.value = '';
                        void handleFilePick(file);
                      }}
                    />
                  </label>
                </div>

                {selection && (
                  <div className="space-y-3 rounded-lg border border-[#B8DCCB] bg-[#F4FAF6] p-3 text-xs">
                    <div role="status" className="break-all font-semibold text-[#144435]">
                      {selection.phase === 'loading' ? '正在预览' : '文件预览'} · <bdi>{selection.name}</bdi>
                    </div>
                    {selection.phase !== 'loading' && (
                      <>
                        <dl className="grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-3">
                          {archiveFields.map(([key, label]) => (
                            <div key={key} className="flex flex-wrap items-baseline justify-between gap-1">
                              <dt className="text-[#425D54]">{label}</dt>
                              <dd className="font-bold tabular-nums text-[#144435]">{selection.counts[key]}</dd>
                            </div>
                          ))}
                        </dl>
                        <p className="leading-relaxed text-[#425D54]">以上是文件内的记录数。合并时会去重，实际新增可能更少。</p>
                      </>
                    )}
                    <div className="flex flex-wrap items-center gap-2">
                      {selection.phase !== 'loading' && (
                        <button
                          type="button"
                          disabled={importBusy}
                          onClick={confirmImport}
                          className="btn-tactile inline-flex items-center gap-1.5 rounded-lg bg-[#1F6852] px-3.5 py-2 font-semibold text-white hover:bg-[#144435] disabled:opacity-65"
                        >
                          {importBusy && <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />}
                          <span>{importBusy ? '正在导入…' : '确认合并导入'}</span>
                        </button>
                      )}
                      <button type="button" disabled={importBusy} onClick={cancelImport}
                        className="rounded-lg px-3 py-2 font-semibold text-[#144435] hover:bg-[#EAF4EE] disabled:opacity-65">
                        取消导入
                      </button>
                    </div>
                  </div>
                )}
                {importMsg && <div role="status" className="text-xs font-medium text-[#144435]">{importMsg}</div>}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
