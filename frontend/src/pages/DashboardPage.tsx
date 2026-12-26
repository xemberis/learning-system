import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Bell,
  Download,
  Upload,
  FileText,
  Brain,
  BarChart3,
  Flame,
  CheckCircle2,
  AlertCircle,
  Activity,
} from 'lucide-react';
import { api, problemUrl } from '../lib/api';
import { invalidateLearningCaches, useCachedQuery } from '../lib/cache';
import { useApp } from '../context/AppContext';
import { CourseBadge } from '../components/BrandIcons';
import { MarkdownView } from '../components/MarkdownView';
import { DashboardSkeleton } from '../components/Skeleton';
import type { TransferItem } from '../types';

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
      option_accuracy: number | null;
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
        <span className="absolute text-[10.5px] font-bold text-[#154A3A] tabular-nums">{pctStr(rate)}</span>
      </div>
      <div className="text-xs font-medium text-[#435753]">{label}</div>
    </div>
  );
}

function TrendChart14d({ data }: { data: Array<{ date: string; attempts: number; passed: number }> }) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const maxVal = Math.max(4, ...data.map((d) => d.attempts));
  const yTicks = [0, Math.round(maxVal / 2), maxVal];
  const chartH = 132;
  const barW = 24;
  const gap = 14;
  const padL = 30;
  const padR = 12;
  const padT = 12;
  const padB = 24;
  const totalW = padL + padR + data.length * (barW + gap);
  const hovered = hoverIdx !== null ? data[hoverIdx] : null;

  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-bold text-[#152522]">近 14 天提交趋势</h2>
        <div className="text-xs text-[#657975] tabular-nums">
          {hovered ? (
            <span>
              <strong>{hovered.date}</strong> · 提交 <strong>{hovered.attempts}</strong> · 通过{' '}
              <strong className="text-[#154A3A]">{hovered.passed}</strong>
            </span>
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
        <svg viewBox={`0 0 ${totalW} ${chartH + padT + padB}`} className="h-40 w-full min-w-[440px]">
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
                <text x={padL - 8} y={y + 4} textAnchor="end" fontSize="10" fill="#7A8C88">
                  {t}
                </text>
              </g>
            );
          })}
          {data.map((d, idx) => {
            const x = padL + idx * (barW + gap) + gap / 2;
            const totalH = d.attempts ? Math.max(4, (d.attempts / maxVal) * chartH) : 0;
            const passH = d.passed ? Math.max(4, (d.passed / maxVal) * chartH) : 0;
            const isHover = hoverIdx === idx;
            return (
              <g
                key={d.date}
                onMouseEnter={() => setHoverIdx(idx)}
                onMouseLeave={() => setHoverIdx(null)}
                className="cursor-pointer"
              >
                <rect
                  x={x - 4}
                  y={padT}
                  width={barW + 8}
                  height={chartH}
                  rx={6}
                  fill={isHover ? 'rgba(31,104,82,0.06)' : 'transparent'}
                />
                {totalH > 0 && (
                  <rect x={x} y={padT + chartH - totalH} width={barW} height={totalH} rx={5} fill="#C8DFD4" />
                )}
                {passH > 0 && (
                  <rect
                    x={x}
                    y={padT + chartH - passH}
                    width={barW}
                    height={passH}
                    rx={5}
                    fill={isHover ? '#154A3A' : '#1F6852'}
                  />
                )}
                <text
                  x={x + barW / 2}
                  y={padT + chartH + 16}
                  textAnchor="middle"
                  fontSize="10"
                  fontWeight={isHover ? 700 : 400}
                  fill={isHover ? '#154A3A' : '#7A8C88'}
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

export function DashboardPage() {
  const { bootstrap, effectiveOffline } = useApp();
  const navigate = useNavigate();

  // Converged to 3 focused tabs
  const [tab, setTab] = useState<'overview' | 'validity' | 'data'>('overview');
  const dashUrl = `/api/dashboard?pause_ai=${effectiveOffline ? 'true' : 'false'}`;
  const { data, loading, refresh } = useCachedQuery<DashboardRes>(dashUrl, { staleMs: 15000 });

  const [selectedDay, setSelectedDay] = useState<string | null>(null);
  const [hoverDay, setHoverDay] = useState<{ date: string; count: number } | null>(null);
  const [dayItems, setDayItems] = useState<
    Array<{
      id: number;
      lang: string;
      lang_name: string;
      problem_id: string;
      title: string;
      passed: boolean;
      ts: string;
      available: boolean;
    }>
  >([]);
  const [achFilter, setAchFilter] = useState<'earned' | 'approaching' | 'all'>('earned');

  const [reportDays, setReportDays] = useState<number>(7);
  const [reportMd, setReportMd] = useState<string>('');
  const [importText, setImportText] = useState<string>('');
  const [importPreview, setImportPreview] = useState<Record<string, number> | null>(null);
  const [importMsg, setImportMsg] = useState<string>('');

  const openDay = async (day: string) => {
    setSelectedDay(day);
    if (bootstrap?.public_deploy) return;
    try {
      const res = await api.get<{ items: typeof dayItems }>(
        `/api/dashboard/day-attempts?day=${encodeURIComponent(day)}`,
      );
      setDayItems(res.items || []);
    } catch {
      setDayItems([]);
    }
  };

  const generateReport = async (days: number) => {
    setReportDays(days);
    const res = await api.get<{ markdown: string }>(`/api/reports?days=${days}&format=json`);
    setReportMd(res.markdown);
  };

  const handleFilePick = async (file: File | null) => {
    if (!file) return;
    setImportMsg('');
    setImportPreview(null);
    const text = await file.text();
    setImportText(text);
    try {
      const res = await api.post<{ counts: Record<string, number> }>('/api/data/import/preview', { content: text });
      setImportPreview(res.counts);
    } catch (e) {
      setImportMsg(e instanceof Error ? e.message : '导入文件无效');
    }
  };

  const confirmImport = async () => {
    if (!importText) return;
    try {
      const res = await api.post<{ duplicate: boolean; stats: Record<string, number> | null }>(
        '/api/data/import/confirm',
        { content: importText },
      );
      if (res.duplicate) {
        setImportMsg('这个进度库已导入过相同内容，已跳过重复导入。');
      } else if (res.stats) {
        setImportMsg(`导入完成：答题 ${res.stats.attempts} 条 · 复习 ${res.stats.review_state} 题。`);
        invalidateLearningCaches();
        refresh(true);
      }
    } catch (e) {
      setImportMsg(e instanceof Error ? e.message : '导入失败');
    }
  };

  if (loading && !data) return <DashboardSkeleton />;
  if (!data) return null;

  const readyTransfers = data.validity.transfers.items.filter((t) => t.status === 'ready');

  const heatMap = new Map(data.heatmap.map((h) => [h.date, h]));
  const today = new Date();
  const heatWeeks: Array<Array<{ date: string; count: number }>> = [];
  for (let w = 12; w >= 0; w--) {
    const col: Array<{ date: string; count: number }> = [];
    for (let dow = 0; dow < 7; dow++) {
      const d = new Date(today);
      d.setDate(today.getDate() - (w * 7 + (6 - dow)));
      const iso = d.toISOString().slice(0, 10);
      col.push({ date: iso, count: heatMap.get(iso)?.attempts || 0 });
    }
    heatWeeks.push(col);
  }

  const scTotal =
    data.validity.uncertainty.self_check_hit +
    data.validity.uncertainty.self_check_uncertain +
    data.validity.uncertainty.self_check_miss;

  return (
    <div className="page-enter space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3 border-b border-[#122B24]/8 pb-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-[#152522]">学习面板</h1>
          <p className="mt-1 text-xs text-[#657975]">提交趋势、自我校准、异日迁移与报告导出。</p>
        </div>

        {/* 3 Clean Segmented Tabs */}
        <div className="overflow-x-auto">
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
                  className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg px-3 py-1.5 text-xs font-semibold transition-all ${
                    tab === t.id ? 'bg-white text-[#154A3A] shadow-2xs' : 'text-[#657975] hover:text-[#152522]'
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

      {/* Single Unified 4-Col KPI Strip (Replaces 4 separate cards) */}
      <div className="studio-card grid grid-cols-2 divide-x divide-y divide-[#122B24]/8 overflow-hidden rounded-2xl sm:grid-cols-4 sm:divide-y-0">
        <div className="p-4">
          <div className="flex items-center gap-1.5 text-xs text-[#657975]">
            <Flame className="h-3.5 w-3.5 text-[#D28A17]" /> 连续打卡
          </div>
          <div className="mt-1.5 text-xl font-bold text-[#8A5A0C] tabular-nums">{data.overview.streak} 天</div>
        </div>
        <div className="p-4">
          <div className="flex items-center gap-1.5 text-xs text-[#657975]">
            <Activity className="h-3.5 w-3.5 text-[#1F6852]" /> 累计提交
          </div>
          <div className="mt-1.5 text-xl font-bold text-[#152522] tabular-nums">{data.overview.total_attempts}</div>
        </div>
        <div className="p-4">
          <div className="flex items-center gap-1.5 text-xs text-[#657975]">
            <CheckCircle2 className="h-3.5 w-3.5 text-[#138A6E]" /> 已通过
          </div>
          <div className="mt-1.5 text-xl font-bold text-[#154A3A] tabular-nums">{data.overview.grand_solved}</div>
        </div>
        <div className="p-4">
          <div className="flex items-center gap-1.5 text-xs text-[#657975]">
            <AlertCircle className="h-3.5 w-3.5 text-[#C83E4D]" /> 待改错题
          </div>
          <div className="mt-1.5 text-xl font-bold text-[#C83E4D] tabular-nums">{data.overview.grand_wrong}</div>
        </div>
      </div>

      {readyTransfers.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[#1F6852]/25 bg-[#EAF4EE] px-4 py-2.5 text-xs text-[#154A3A]">
          <span className="inline-flex items-center gap-2 font-semibold">
            <Bell className="h-4 w-4 text-[#1F6852]" />
            {readyTransfers.length} 道 48 小时异日复测已开放
          </span>
          <div className="flex flex-wrap gap-2">
            {readyTransfers.map((t) => (
              <button
                key={t.problem_id}
                type="button"
                onClick={() => navigate(problemUrl(t.lang, t.problem_id))}
                className="rounded-lg bg-[#1F6852] px-3 py-1 font-semibold text-white hover:bg-[#154A3A]"
              >
                开始 {t.title.split('·')[0].trim()} →
              </button>
            ))}
          </div>
        </div>
      )}

      {/* TAB 1: Overview & Activity */}
      {tab === 'overview' && (
        <div className="space-y-4">
          <div className="studio-card rounded-2xl p-5">
            <TrendChart14d data={data.trend_14d} />
          </div>

          <div className="grid gap-4 lg:grid-cols-12">
            {/* 13-week Heatmap */}
            <div className="studio-card rounded-2xl p-5 space-y-3 lg:col-span-7">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-bold text-[#152522]">13 周学习热力图</h2>
                <span className="text-[11px] text-[#657975] tabular-nums">
                  {hoverDay ? `${hoverDay.date} · ${hoverDay.count} 次` : '点击有记录日期回看'}
                </span>
              </div>

              <div className="flex items-start gap-2 overflow-x-auto pb-1">
                <div className="flex h-[112px] flex-col justify-between py-0.5 text-[10px] text-[#7A8C88]">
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
                                  : '#154A3A';
                        return (
                          <button
                            key={cell.date}
                            type="button"
                            onMouseEnter={() => setHoverDay(cell)}
                            onMouseLeave={() => setHoverDay(null)}
                            onClick={() => cell.count > 0 && openDay(cell.date)}
                            aria-label={`${cell.date} ${cell.count} 次提交`}
                            className={`h-3 w-3 rounded-[3px] transition-transform hover:scale-110 ${
                              selectedDay === cell.date ? 'ring-2 ring-[#154A3A] ring-offset-1' : ''
                            }`}
                            style={{ backgroundColor: bg }}
                          />
                        );
                      })}
                    </div>
                  ))}
                </div>
              </div>

              {selectedDay && !bootstrap?.public_deploy && (
                <div className="space-y-1.5 border-t border-[#122B24]/8 pt-3">
                  <div className="text-xs font-bold text-[#152522]">{selectedDay} 的提交</div>
                  {dayItems.length === 0 ? (
                    <div className="text-xs text-[#657975]">当天暂无提交。</div>
                  ) : (
                    dayItems.map((it) => (
                      <div
                        key={it.id}
                        className="flex items-center justify-between rounded-lg bg-[#F9FBFA] px-3 py-1.5 text-xs"
                      >
                        <span className="inline-flex items-center gap-2 truncate">
                          <span className={`h-2 w-2 shrink-0 rounded-full ${it.passed ? 'bg-[#138A6E]' : 'bg-[#C83E4D]'}`} />
                          <span className="truncate">
                            {it.lang_name} · {it.title}
                          </span>
                        </span>
                        {it.available && (
                          <button
                            type="button"
                            onClick={() => navigate(problemUrl(it.lang, it.problem_id))}
                            className="shrink-0 font-semibold text-[#154A3A] hover:underline"
                          >
                            打开 →
                          </button>
                        )}
                      </div>
                    ))
                  )}
                </div>
              )}
            </div>

            {/* Compact Language Progress */}
            <div className="studio-card rounded-2xl p-5 space-y-3 lg:col-span-5">
              <h2 className="text-sm font-bold text-[#152522]">各课程进度</h2>
              <div className="space-y-3">
                {data.languages.map((l) => (
                  <div key={l.id} className="space-y-1">
                    <div className="flex items-center justify-between text-xs">
                      <span className="inline-flex items-center gap-2 font-semibold text-[#152522]">
                        <CourseBadge lang={l.id} size="xs" />
                        {l.name}
                      </span>
                      <span className="text-[#657975] tabular-nums">
                        <strong className="text-[#154A3A]">{l.solved}</strong>/{l.total}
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

          {/* Concise Recent Activity */}
          {data.recent.length > 0 && (
            <div className="studio-card rounded-2xl p-5 space-y-2">
              <h2 className="text-sm font-bold text-[#152522]">最近提交</h2>
              {data.recent.slice(0, 8).map((r, i) => (
                <div
                  key={i}
                  className="flex items-center justify-between border-b border-[#122B24]/6 py-2 text-xs last:border-0"
                >
                  <span className="inline-flex items-center gap-2 truncate">
                    <span className={`h-2 w-2 shrink-0 rounded-full ${r.passed ? 'bg-[#138A6E]' : 'bg-[#C83E4D]'}`} />
                    <span className="truncate">
                      {r.lang_name} · {r.title}
                    </span>
                  </span>
                  <span className="shrink-0 text-[#657975] tabular-nums">{r.ts}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 2: Validity & Calibration */}
      {tab === 'validity' && (
        <div className="space-y-4">
          <div className="studio-card rounded-2xl p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h2 className="text-sm font-bold text-[#152522]">48 小时异日迁移</h2>
                <p className="mt-0.5 text-xs text-[#657975]">
                  选项正确率 {pctStr(data.validity.transfers.option_accuracy)} · 核心依据达标率{' '}
                  {pctStr(data.validity.transfers.key_rubric_accuracy)}
                </p>
              </div>
              <div className="flex flex-wrap gap-5">
                <MiniGauge rate={data.validity.transfers.return_rate} label="48h 返场率" />
                <MiniGauge rate={data.validity.strategy_replay.coverage_rate} label="诊断覆盖率" />
              </div>
            </div>

            <div className="grid gap-2.5 md:grid-cols-3">
              {data.validity.transfers.items.map((t) => (
                <div
                  key={t.problem_id}
                  className="rounded-xl border border-[#122B24]/8 bg-[#F9FBFA] p-3.5 text-xs space-y-1.5"
                >
                  <div className="font-bold text-[#152522]">{t.title}</div>
                  <div className="text-[#657975] tabular-nums">
                    前置 {t.prereqs_done}/{t.prereqs_total} · 复测 {t.transfer_attempts} 次
                  </div>
                  <div className="flex items-center justify-between pt-1">
                    <span
                      className={`rounded-full px-2 py-0.5 font-semibold ${
                        t.status === 'completed'
                          ? 'bg-[#EAF4EE] text-[#126B57]'
                          : t.status === 'ready'
                            ? 'bg-[#1F6852] text-white'
                            : t.status === 'waiting_48h'
                              ? 'bg-[#FFF8E8] text-[#7A4D0B]'
                              : 'bg-[#E9EFEC] text-[#657975]'
                      }`}
                    >
                      {t.status === 'completed'
                        ? '已完成'
                        : t.status === 'ready'
                          ? '已开放'
                          : t.status === 'waiting_48h'
                            ? `倒计时 ${t.hours_remaining}h`
                            : '待前置'}
                    </span>
                    <button
                      type="button"
                      onClick={() => navigate(problemUrl(t.lang, t.problem_id))}
                      className="font-semibold text-[#154A3A] hover:underline"
                    >
                      打开 →
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <div className="studio-card rounded-2xl p-5 space-y-3">
              <h2 className="text-sm font-bold text-[#152522]">自我把握度校准</h2>
              <div className="grid grid-cols-2 gap-2.5 text-xs tabular-nums">
                <div className="rounded-xl bg-[#F9FBFA] p-3">
                  <div className="text-lg font-bold text-[#154A3A]">{data.validity.calibration.rated_count}</div>
                  <div className="text-[#657975]">已评把握次数</div>
                </div>
                <div className="rounded-xl bg-[#F9FBFA] p-3">
                  <div className="text-lg font-bold text-[#C83E4D]">
                    {data.validity.calibration.overconfident_count}
                  </div>
                  <div className="text-[#657975]">高把握偏差</div>
                </div>
                <div className="rounded-xl bg-[#F9FBFA] p-3">
                  <div className="text-lg font-bold text-[#154A3A]">
                    {data.validity.calibration.brier_score ?? '—'}
                  </div>
                  <div className="text-[#657975]">Brier 校准误差</div>
                </div>
                <div className="rounded-xl bg-[#F9FBFA] p-3">
                  <div className="text-lg font-bold text-[#154A3A]">
                    {pctStr(data.validity.calibration.evidence_anchor_rate)}
                  </div>
                  <div className="text-[#657975]">证据原句锚定率</div>
                </div>
              </div>
              {!data.validity.calibration.sufficient && (
                <p className="text-xs text-[#657975]">
                  样本不足 {data.validity.calibration.min_samples} 次，暂不下趋势结论。
                </p>
              )}
            </div>

            <div className="studio-card rounded-2xl p-5 space-y-3">
              <h2 className="text-sm font-bold text-[#152522]">复习健康与不确定留存</h2>
              <div className="grid grid-cols-3 gap-2 text-center text-xs tabular-nums">
                <div className="rounded-xl bg-[#F9FBFA] p-2.5">
                  <div className="text-base font-bold text-[#154A3A]">{data.review_health.total_pool}</div>
                  <div className="text-[#657975]">复习池</div>
                </div>
                <div className="rounded-xl bg-[#F9FBFA] p-2.5">
                  <div className="text-base font-bold text-[#B56E08]">{data.review_health.total_due}</div>
                  <div className="text-[#657975]">已到期</div>
                </div>
                <div className="rounded-xl bg-[#F9FBFA] p-2.5">
                  <div className="text-base font-bold text-[#154A3A]">{data.review_health.avg_interval} 天</div>
                  <div className="text-[#657975]">平均间隔</div>
                </div>
              </div>
              {scTotal > 0 && (
                <div className="space-y-1">
                  <div className="flex justify-between text-[11px] text-[#657975] tabular-nums">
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
              <p className="text-xs text-[#657975]">{data.validity.strategy_replay.honesty_note}</p>
            </div>
          </div>

          {data.rubric_trends.length > 0 && (
            <div className="studio-card rounded-2xl p-5 space-y-2.5">
              <h2 className="text-sm font-bold text-[#152522]">开放题能力维度（近 30 天）</h2>
              {data.rubric_trends.map((r) => (
                <div key={r.label} className="flex items-center gap-3 text-xs tabular-nums">
                  <span className="w-20 shrink-0 font-medium">{r.label}</span>
                  <div className="h-2 flex-1 overflow-hidden rounded-full bg-[#E5EEE9]">
                    <div
                      className="h-full rounded-full"
                      style={{
                        width: `${Math.min(100, r.avg)}%`,
                        backgroundColor: r.avg < 50 ? '#C83E4D' : r.avg < 70 ? '#B56E08' : '#1F6852',
                      }}
                    />
                  </div>
                  <span className="w-20 text-right text-[#657975]">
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
          <div className="studio-card rounded-2xl p-5 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-bold text-[#152522] tabular-nums">
                成就徽章（{data.achievements.summary.earned}/{data.achievements.summary.total}）
              </h2>
              <div className="inline-flex rounded-xl bg-[#EFF3F1] p-0.5 text-xs">
                {([
                  ['earned', '已解锁'],
                  ['approaching', '接近达成'],
                  ['all', '全部'],
                ] as const).map(([k, lbl]) => (
                  <button
                    key={k}
                    type="button"
                    onClick={() => setAchFilter(k)}
                    className={`rounded-lg px-2.5 py-1 font-semibold ${
                      achFilter === k ? 'bg-white text-[#154A3A] shadow-2xs' : 'text-[#657975]'
                    }`}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
            </div>
            <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
              {data.achievements.items
                .filter((a) => achFilter === 'all' || a.state === achFilter)
                .map((a) => (
                  <div
                    key={a.id}
                    className={`rounded-xl border p-3 text-center ${
                      a.state === 'earned'
                        ? 'border-[#B8DCCB] bg-[#F4FAF6]'
                        : a.state === 'approaching'
                          ? 'border-[#F0D7A2] bg-[#FFFDF6]'
                          : 'border-[#122B24]/8 bg-[#F9FBFA] opacity-55'
                    }`}
                  >
                    <div className="text-xl">{a.icon}</div>
                    <div className="mt-1 text-xs font-bold text-[#152522]">{a.title}</div>
                    <div className="mt-0.5 text-[11px] text-[#657975]">{a.description}</div>
                  </div>
                ))}
              {data.achievements.items.filter((a) => achFilter === 'all' || a.state === achFilter).length === 0 && (
                <div className="col-span-full py-4 text-center text-xs text-[#657975]">
                  当前筛选下暂无成就，切换到「全部」查看解锁条件。
                </div>
              )}
            </div>
          </div>

          <div className="studio-card rounded-2xl p-5 space-y-3">
            <h2 className="text-sm font-bold text-[#152522]">学习报告导出</h2>
            <p className="text-xs text-[#657975]">{data.caliber_note}</p>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => generateReport(7)}
                className="rounded-xl bg-[#1F6852] px-4 py-2 text-xs font-semibold text-white hover:bg-[#154A3A]"
              >
                预览近 7 天周报
              </button>
              <button
                type="button"
                onClick={() => generateReport(30)}
                className="rounded-xl border border-[#122B24]/15 bg-white px-4 py-2 text-xs font-semibold text-[#152522] hover:bg-[#EAF4EE]"
              >
                预览近 30 天月报
              </button>
              <a
                href={`/api/reports?days=${reportDays}&format=md`}
                className="inline-flex items-center gap-1.5 rounded-xl border border-[#122B24]/12 bg-[#F9FBFA] px-3.5 py-2 text-xs font-semibold text-[#154A3A] hover:bg-[#EAF4EE]"
              >
                <Download className="h-3.5 w-3.5" /> Markdown
              </a>
              <a
                href={`/api/reports?days=${reportDays}&format=html`}
                className="inline-flex items-center gap-1.5 rounded-xl border border-[#122B24]/12 bg-[#F9FBFA] px-3.5 py-2 text-xs font-semibold text-[#154A3A] hover:bg-[#EAF4EE]"
              >
                <Download className="h-3.5 w-3.5" /> HTML
              </a>
            </div>
            {reportMd && (
              <div className="mt-3 rounded-xl border border-[#122B24]/8 bg-[#F9FBFA] p-4">
                <MarkdownView content={reportMd} />
              </div>
            )}
          </div>

          {!bootstrap?.public_deploy && (
            <div className="grid gap-4 lg:grid-cols-2">
              <div className="studio-card rounded-2xl p-5 space-y-3">
                <h2 className="text-sm font-bold text-[#152522]">脱敏研究数据导出</h2>
                <p className="text-xs text-[#657975]">
                  仅导出结构化校准、三态评分与迁移指标，不含代码原文或个人文本。
                </p>
                <div className="flex flex-wrap gap-2">
                  <a
                    href="/api/data/research-export?format=csv"
                    className="inline-flex items-center gap-1.5 rounded-xl bg-[#1F6852] px-4 py-2 text-xs font-semibold text-white hover:bg-[#154A3A]"
                  >
                    <Download className="h-3.5 w-3.5" /> CSV
                  </a>
                  <a
                    href="/api/data/research-export?format=jsonl"
                    className="inline-flex items-center gap-1.5 rounded-xl border border-[#122B24]/15 bg-white px-4 py-2 text-xs font-semibold text-[#154A3A] hover:bg-[#EAF4EE]"
                  >
                    <Download className="h-3.5 w-3.5" /> JSONL
                  </a>
                </div>
              </div>

              <div className="studio-card rounded-2xl p-5 space-y-3">
                <h2 className="text-sm font-bold text-[#152522]">跨机进度备份与恢复</h2>
                <div className="flex flex-wrap items-center gap-2">
                  <a
                    href="/api/data/export"
                    className="inline-flex items-center gap-1.5 rounded-xl border border-[#122B24]/15 bg-white px-4 py-2 text-xs font-semibold text-[#154A3A] hover:bg-[#EAF4EE]"
                  >
                    <Download className="h-3.5 w-3.5" /> 导出 JSON
                  </a>
                  <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-[#122B24]/15 bg-[#F9FBFA] px-4 py-2 text-xs font-semibold text-[#152522] hover:bg-[#EAF4EE]">
                    <Upload className="h-3.5 w-3.5" />
                    导入 JSON
                    <input
                      type="file"
                      accept=".json,application/json"
                      className="hidden"
                      onChange={(e) => handleFilePick(e.target.files?.[0] || null)}
                    />
                  </label>
                </div>

                {importPreview && (
                  <div className="rounded-xl border border-[#B8DCCB] bg-[#F4FAF6] p-3 text-xs space-y-2">
                    <div className="font-semibold text-[#154A3A] tabular-nums">
                      预览：答题 {importPreview.attempts} 条 · 复习 {importPreview.review_state} 题
                    </div>
                    <button
                      type="button"
                      onClick={confirmImport}
                      className="rounded-lg bg-[#1F6852] px-3.5 py-1.5 font-semibold text-white hover:bg-[#154A3A]"
                    >
                      确认合并导入
                    </button>
                  </div>
                )}
                {importMsg && <div className="text-xs font-medium text-[#154A3A]">{importMsg}</div>}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
