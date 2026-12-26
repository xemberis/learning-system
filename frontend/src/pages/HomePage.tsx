import { useNavigate } from 'react-router-dom';
import { ArrowRight, Bell, Sparkles, Search, Compass, BookMarked, BarChart3 } from 'lucide-react';
import { useApp } from '../context/AppContext';
import { api, problemUrl } from '../lib/api';
import { useCachedQuery } from '../lib/cache';
import { prefetchRoute } from '../lib/routePreload';
import { CourseBadge } from '../components/BrandIcons';
import { HomeSkeleton } from '../components/Skeleton';
import type { TransferItem } from '../types';

interface PathCard {
  id: string;
  title: string;
  subtitle: string;
  icon: string;
  estimated_hours: number;
  solved: number;
  total: number;
  pct: number;
}

interface HomeData {
  totals: {
    problems: number;
    solved: number;
    wrong: number;
    attempted: number;
    historical_attempted: number;
    saved_wrong: number;
    due: number;
  };
  next_action: {
    lang: string;
    topic_slug: string;
    problem_id: string;
    title: string;
    difficulty: number;
    reason_code: string;
    reason_detail: string;
    behavior_cue?: string;
  } | null;
  diagnostic: {
    total_correct: number;
    total_questions: number;
    recommendation: { path: string; milestone: string; message: string };
  } | null;
  streak: number;
  achievements: { earned: number; total: number };
  pilot: { id: string; title: string; solved: number; total: number; pct: number } | null;
  transfers: TransferItem[];
  paths: PathCard[];
  languages: Array<{
    id: string;
    name: string;
    icon: string;
    tagline: string;
    total: number;
    solved: number;
    wrong: number;
    attempted: number;
    historical_solved: number;
    pass_rate_attempted: number;
    pct: number;
  }>;
}

const CORE_PATH_ORDER = ['agent_mastery', 'people_analytics', 'ai_product'];

function pickFeaturedPaths(paths: PathCard[]): PathCard[] {
  const started = paths
    .filter((p) => p.solved > 0)
    .sort((a, b) => b.solved - a.solved || b.pct - a.pct);
  const chosen: PathCard[] = [...started.slice(0, 3)];
  const seen = new Set(chosen.map((p) => p.id));
  for (const id of CORE_PATH_ORDER) {
    if (chosen.length >= 3) break;
    const found = paths.find((p) => p.id === id);
    if (found && !seen.has(found.id)) {
      chosen.push(found);
      seen.add(found.id);
    }
  }
  for (const p of paths) {
    if (chosen.length >= 3) break;
    if (!seen.has(p.id)) {
      chosen.push(p);
      seen.add(p.id);
    }
  }
  return chosen;
}

export function HomePage() {
  const { bootstrap, effectiveOffline, refreshBootstrap, setCmdOpen } = useApp();
  const navigate = useNavigate();
  const homeUrl = `/api/home?pause_ai=${effectiveOffline ? 'true' : 'false'}`;
  const { data, loading } = useCachedQuery<HomeData>(homeUrl, { staleMs: 15000 });

  const dismissSecurity = async () => {
    await api.post('/api/security-notice/dismiss');
    refreshBootstrap();
  };

  if (loading && !data) return <HomeSkeleton />;
  if (!data) {
    return <div className="py-16 text-center text-sm text-[#C83E4D]">无法加载首页数据，请刷新重试。</div>;
  }

  const readyTransfers = data.transfers.filter((t) => t.status === 'ready');
  const overallPct = data.totals.problems ? Math.round((data.totals.solved / data.totals.problems) * 100) : 0;
  const isFirstTime = data.totals.historical_attempted === 0 && data.totals.due === 0;
  const featuredPaths = pickFeaturedPaths(data.paths);

  const openRecommendation = (it: NonNullable<HomeData['next_action']>) => {
    const queue =
      it.reason_code === 'review_due'
        ? 'due'
        : it.reason_code === 'wrong_retry' || it.reason_code === 'path_blocking'
          ? 'wrong'
          : undefined;
    navigate(problemUrl(it.lang, it.problem_id, queue ? { queue } : undefined));
  };

  return (
    <div className="page-enter space-y-6">
      {/* Clean Single-Line Header */}
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-[#122B24]/8 pb-4">
        <div className="flex flex-wrap items-baseline gap-3">
          <h1 className="text-xl font-bold tracking-tight text-[#152522]">今日工作台</h1>
          <span className="text-xs text-[#657975] tabular-nums">
            连续 {data.streak} 天 · 已通过 {data.totals.solved}/{data.totals.problems} 题
          </span>
        </div>
        <button
          type="button"
          onClick={() => setCmdOpen(true)}
          className="inline-flex items-center gap-2 rounded-xl border border-[#122B24]/12 bg-white px-3 py-1.5 text-xs font-semibold text-[#152522] shadow-2xs hover:border-[#1F6852]/40"
        >
          <Search className="h-3.5 w-3.5 text-[#1F6852]" />
          搜题 / 跳转
          <kbd className="hidden rounded border border-[#122B24]/10 bg-[#F5F7F6] px-1.5 py-0.5 font-mono text-[10px] text-[#7A8C88] sm:inline">
            Ctrl K
          </kbd>
        </button>
      </header>

      {/* First-run security notice */}
      {bootstrap && !bootstrap.public_deploy && !bootstrap.security_notice_seen && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#B8DCCB] bg-[#EAF4EE] px-4 py-2.5 text-xs text-[#154A3A]">
          <span>
            <strong>本机学习提示：</strong>沙箱适合单人本机学习，请勿暴露至公网。
          </span>
          <button
            type="button"
            onClick={dismissSecurity}
            className="rounded-lg bg-[#1F6852] px-3 py-1 font-semibold text-white hover:bg-[#154A3A]"
          >
            知道了
          </button>
        </div>
      )}

      {/* 48h Delayed Transfer Banner (only when ready) */}
      {readyTransfers.length > 0 && (
        <section className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#1F6852]/25 bg-[#EAF4EE]/80 px-4 py-3">
          <div className="flex items-center gap-2.5 text-xs font-semibold text-[#154A3A]">
            <Bell className="h-4 w-4 shrink-0 text-[#1F6852]" />
            <span>{readyTransfers.length} 道 48 小时异日复测已开放（独立迁移检验）</span>
          </div>
          <div className="flex flex-wrap gap-2">
            {readyTransfers.map((t) => (
              <button
                key={t.problem_id}
                type="button"
                onClick={() => navigate(problemUrl(t.lang, t.problem_id))}
                className="inline-flex items-center gap-1 rounded-xl bg-[#1F6852] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#154A3A]"
              >
                开始 {t.title.split('·')[0].trim()} <ArrowRight className="h-3.5 w-3.5" />
              </button>
            ))}
          </div>
        </section>
      )}

      {/* Focused 2-Card Hero Row (1 Spotlight + 1 Unified Status Card) */}
      <section className="grid gap-4 lg:grid-cols-12">
        {/* Left 8 Cols: Spotlight Action */}
        <div
          className="relative flex flex-col justify-between overflow-hidden rounded-2xl p-6 text-white shadow-md lg:col-span-8"
          style={{
            background: 'linear-gradient(135deg, #12392E 0%, #1C5B49 58%, #164839 100%)',
          }}
        >
          <div className="pointer-events-none absolute -right-12 -top-12 h-44 w-44 rounded-full bg-white/5 blur-2xl" />

          {isFirstTime ? (
            <>
              <div>
                <div className="inline-flex items-center gap-1.5 rounded-full bg-white/12 px-2.5 py-0.5 text-[11px] font-semibold text-[#C8EFE0]">
                  <Compass className="h-3.5 w-3.5" />
                  {data.diagnostic ? '诊断推荐起点' : '起步建议'}
                </div>
                <h2 className="mt-3 text-xl font-bold tracking-tight">
                  {data.diagnostic
                    ? `按诊断起点开始（答对 ${data.diagnostic.total_correct}/${data.diagnostic.total_questions}）`
                    : '2 分钟离线诊断，定位最合适的学习起点'}
                </h2>
                <p className="mt-1.5 max-w-xl text-sm text-white/80">
                  {data.diagnostic
                    ? data.diagnostic.recommendation.message
                    : '6 道快速题了解当前基础，仅做推荐，不限制后续自由选课。'}
                </p>
              </div>
              <div className="mt-5 flex flex-wrap gap-2.5">
                {data.diagnostic ? (
                  <>
                    <button
                      type="button"
                      onClick={() =>
                        navigate(
                          `/paths/${data.diagnostic!.recommendation.path}?focus=${data.diagnostic!.recommendation.milestone}`,
                        )
                      }
                      className="inline-flex items-center gap-1.5 rounded-xl bg-white px-4 py-2 text-xs font-bold text-[#144335] hover:bg-[#EAF4EE]"
                    >
                      进入推荐路径 <ArrowRight className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => navigate('/diagnostic')}
                      className="rounded-xl border border-white/25 bg-white/10 px-4 py-2 text-xs font-semibold text-white hover:bg-white/15"
                    >
                      查看解析
                    </button>
                  </>
                ) : (
                  <>
                    <button
                      type="button"
                      onMouseEnter={() => prefetchRoute('/diagnostic', effectiveOffline)}
                      onClick={() => navigate('/diagnostic')}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-white px-4 py-2 text-xs font-bold text-[#144335] hover:bg-[#EAF4EE]"
                    >
                      开始学习诊断 <ArrowRight className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onMouseEnter={() => prefetchRoute('/course/python', effectiveOffline)}
                      onClick={() => navigate('/course/python')}
                      className="rounded-xl border border-white/25 bg-white/10 px-4 py-2 text-xs font-semibold text-white hover:bg-white/15"
                    >
                      直接练 Python
                    </button>
                  </>
                )}
              </div>
            </>
          ) : (
            <>
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-white/14 px-2.5 py-0.5 text-[11px] font-semibold text-[#CCF2E2]">
                    <Sparkles className="h-3 w-3" />
                    下一步建议
                  </span>
                  {data.next_action && (
                    <span className="rounded-full bg-black/20 px-2.5 py-0.5 text-[11px] text-white/80 tabular-nums">
                      难度 {data.next_action.difficulty}/5
                    </span>
                  )}
                </div>

                {data.next_action ? (
                  <>
                    <h2 className="mt-3 text-xl font-bold tracking-tight">{data.next_action.title}</h2>
                    <p className="mt-1 text-sm text-white/80">
                      {data.next_action.behavior_cue || data.next_action.reason_detail}
                    </p>
                  </>
                ) : (
                  <p className="mt-3 text-sm text-white/85">
                    {effectiveOffline ? '当前没有可推荐的离线题。' : '当前题库已全部通过！'}
                  </p>
                )}
              </div>

              {data.next_action && (
                <div className="mt-5 flex flex-wrap items-center gap-2.5">
                  <button
                    type="button"
                    onMouseEnter={() => prefetchRoute('/practice/', effectiveOffline)}
                    onClick={() => openRecommendation(data.next_action!)}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-white px-5 py-2 text-xs font-bold text-[#144335] hover:bg-[#EAF4EE]"
                  >
                    立即开始 <ArrowRight className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    onMouseEnter={() => prefetchRoute('/catalog', effectiveOffline)}
                    onClick={() => navigate('/catalog')}
                    className="rounded-xl border border-white/20 bg-white/8 px-3.5 py-2 text-xs font-semibold text-white/90 hover:bg-white/14"
                  >
                    自选题目
                  </button>
                </div>
              )}
            </>
          )}
        </div>

        {/* Right 4 Cols: Single Unified Status Card (replaces 4 fragmented tiles) */}
        <div className="studio-card flex flex-col justify-between divide-y divide-[#122B24]/8 rounded-2xl p-5 lg:col-span-4">
          <div className="pb-3.5">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-[#657975]">总体进度</span>
              <span className="font-bold text-[#154A3A] tabular-nums">{overallPct}%</span>
            </div>
            <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-[#E5EEE9]">
              <div className="h-full rounded-full bg-[#1F6852]" style={{ width: `${overallPct}%` }} />
            </div>
          </div>

          <button
            type="button"
            onMouseEnter={() => prefetchRoute('/mistakes', effectiveOffline)}
            onClick={() => navigate('/mistakes')}
            className="flex items-center justify-between py-3.5 text-left transition-colors hover:text-[#154A3A]"
          >
            <span className="inline-flex items-center gap-2 text-xs font-semibold text-[#435753]">
              <BookMarked className="h-4 w-4 text-[#1F6852]" />
              错题与到期复习
            </span>
            <span className="text-xs font-bold tabular-nums">
              <span className="text-[#C83E4D]">{data.totals.wrong}</span>
              <span className="mx-1 text-[#B0BEB8]">/</span>
              <span className="text-[#154A3A]">{data.totals.due}</span>
            </span>
          </button>

          <button
            type="button"
            onMouseEnter={() => prefetchRoute('/dashboard', effectiveOffline)}
            onClick={() => navigate('/dashboard')}
            className="flex items-center justify-between pt-3.5 text-left transition-colors hover:text-[#154A3A]"
          >
            <span className="inline-flex items-center gap-2 text-xs font-semibold text-[#435753]">
              <BarChart3 className="h-4 w-4 text-[#1F6852]" />
              学习面板与校准
            </span>
            <span className="text-xs font-semibold text-[#1F6852]">查看 →</span>
          </button>
        </div>
      </section>

      {/* Converged Learning Paths: Strictly 1 Clean Row of 3 Cards (Zero Orphan Row!) */}
      <section>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-sm font-bold tracking-tight text-[#152522]">常用学习路径</h2>
          <button
            type="button"
            onMouseEnter={() => prefetchRoute('/paths', effectiveOffline)}
            onClick={() => navigate('/paths')}
            className="text-xs font-semibold text-[#1F6852] hover:underline tabular-nums"
          >
            查看全部 {data.paths.length} 条路径 →
          </button>
        </div>
        <div className="grid gap-3 md:grid-cols-3">
          {featuredPaths.map((p) => (
            <button
              key={p.id}
              type="button"
              onMouseEnter={() => prefetchRoute(`/paths/${p.id}`, effectiveOffline)}
              onClick={() => navigate(`/paths/${p.id}`)}
              className="studio-card-hover flex flex-col justify-between rounded-2xl p-4 text-left"
            >
              <div>
                <div className="flex items-center justify-between gap-2">
                  <div className="truncate text-sm font-bold text-[#152522]">{p.title}</div>
                  <span className="shrink-0 rounded-full bg-[#EAF4EE] px-2 py-0.5 text-[11px] font-bold text-[#154A3A] tabular-nums">
                    {p.solved}/{p.total}
                  </span>
                </div>
                <p className="mt-1 truncate text-xs text-[#657975]">
                  {p.subtitle} · ~{p.estimated_hours}h
                </p>
              </div>
              <div className="mt-3.5 h-1.5 w-full overflow-hidden rounded-full bg-[#E6EEEA]">
                <div className="h-full rounded-full bg-[#1F6852]" style={{ width: `${Math.min(100, p.pct)}%` }} />
              </div>
            </button>
          ))}
        </div>
      </section>

      {/* Compact Single-Row Language Quick-Launch */}
      <section>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-sm font-bold tracking-tight text-[#152522]">按语言快速练习</h2>
          <button
            type="button"
            onMouseEnter={() => prefetchRoute('/catalog', effectiveOffline)}
            onClick={() => navigate('/catalog')}
            className="text-xs font-semibold text-[#1F6852] hover:underline"
          >
            全部题库 →
          </button>
        </div>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {data.languages.map((lang) => (
            <button
              key={lang.id}
              type="button"
              onMouseEnter={() => prefetchRoute(`/course/${lang.id}`, effectiveOffline)}
              onClick={() => navigate(`/course/${lang.id}`)}
              className="studio-card-hover rounded-2xl px-4 py-3 text-left"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="flex min-w-0 items-center gap-2">
                  <CourseBadge lang={lang.id} size="sm" />
                  <span className="truncate text-sm font-bold text-[#152522]">{lang.name}</span>
                </span>
                <span className="shrink-0 text-xs font-semibold text-[#657975] tabular-nums">
                  {lang.solved}/{lang.total}
                </span>
              </div>
              <div className="mt-2.5 h-1 w-full overflow-hidden rounded-full bg-[#E6EEEA]">
                <div className="h-full rounded-full bg-[#1F6852]" style={{ width: `${Math.min(100, lang.pct)}%` }} />
              </div>
            </button>
          ))}
        </div>
      </section>
    </div>
  );
}
