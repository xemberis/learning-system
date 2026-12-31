import { useNavigate } from 'react-router-dom';
import { ArrowRight, Bell, Compass, BookMarked, BarChart3 } from 'lucide-react';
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
  const { bootstrap, effectiveOffline, refreshBootstrap } = useApp();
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
      <header className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 border-b border-[#102821]/8 pb-4">
        <h1 className="text-xl font-bold tracking-tight text-[#13221F]">今日工作台</h1>
        <span className="text-xs text-[#536863] tabular-nums">
          连续 {data.streak} 天 · 已通过 {data.totals.solved}/{data.totals.problems} 题
        </span>
      </header>

      {/* First-run security notice */}
      {bootstrap && !bootstrap.public_deploy && !bootstrap.security_notice_seen && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#B8DCCB] bg-[#EAF4EE] px-4 py-2.5 text-xs text-[#144435]">
          <span className="min-w-0 flex-1 break-words leading-5">
            <strong>本机学习提示：</strong>沙箱适合单人本机学习，请勿暴露至公网。
          </span>
          <button
            type="button"
            onClick={dismissSecurity}
            className="btn-tactile shrink-0 rounded-lg bg-[#1F6852] px-3 py-1 font-semibold text-white hover:bg-[#144435]"
          >
            知道了
          </button>
        </div>
      )}

      {/* 48h Delayed Transfer Banner (only when ready) */}
      {readyTransfers.length > 0 && (
        <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#1F6852]/25 bg-[#EAF4EE]/80 px-4 py-3">
          <div className="flex min-w-0 items-center gap-2.5 text-xs font-semibold text-[#144435]">
            <Bell className="h-4 w-4 shrink-0 text-[#1F6852]" />
            <span className="break-words">{readyTransfers.length} 道 48 小时异日复测已开放（独立迁移检验）</span>
          </div>
          <div className="flex max-w-full flex-wrap gap-2">
            {readyTransfers.map((t) => (
              <button
                key={t.problem_id}
                type="button"
                onClick={() => navigate(problemUrl(t.lang, t.problem_id))}
                className="btn-tactile inline-flex max-w-full items-center gap-1 rounded-lg bg-[#1F6852] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#144435]"
              >
                <span className="truncate">开始 {t.title.split('·')[0].trim()}</span>
                <ArrowRight className="h-3.5 w-3.5 shrink-0" />
              </button>
            ))}
          </div>
        </section>
      )}

      {/* Focused 2-Card Hero Row (1 Grounded Spotlight + 1 Unified Status Card) */}
      <section className="grid gap-4 lg:grid-cols-12">
        {/* Left 8 Cols: Spotlight Action */}
        <div className="flex flex-col justify-between rounded-xl border border-[#1E5646] bg-[#143D32] p-6 text-white shadow-sm lg:col-span-8">
          {isFirstTime ? (
            <>
              <div className="min-w-0">
                <div className="inline-flex items-center gap-1.5 rounded-md bg-white/10 px-2.5 py-0.5 text-[11px] font-semibold text-[#CDEFE1]">
                  <Compass className="h-3.5 w-3.5 shrink-0" />
                  <span>{data.diagnostic ? '诊断推荐起点' : '起步建议'}</span>
                </div>
                <h2 className="mt-3 break-words text-xl font-bold tracking-tight">
                  {data.diagnostic
                    ? `按诊断起点开始（答对 ${data.diagnostic.total_correct}/${data.diagnostic.total_questions}）`
                    : '2 分钟离线诊断，定位最合适的学习起点'}
                </h2>
                <p className="mt-1.5 max-w-xl break-words text-sm leading-6 text-white/80">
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
                      className="btn-tactile inline-flex items-center gap-1.5 rounded-lg bg-white px-4 py-2 text-xs font-bold text-[#143D32] hover:bg-[#EAF4EE]"
                    >
                      <span>进入推荐路径</span>
                      <ArrowRight className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => navigate('/diagnostic')}
                      className="btn-tactile rounded-lg border border-white/25 bg-white/8 px-4 py-2 text-xs font-semibold text-white hover:bg-white/14"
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
                      className="btn-tactile inline-flex items-center gap-1.5 rounded-lg bg-white px-4 py-2 text-xs font-bold text-[#143D32] hover:bg-[#EAF4EE]"
                    >
                      <span>开始学习诊断</span>
                      <ArrowRight className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onMouseEnter={() => prefetchRoute('/course/python', effectiveOffline)}
                      onClick={() => navigate('/course/python')}
                      className="btn-tactile rounded-lg border border-white/25 bg-white/8 px-4 py-2 text-xs font-semibold text-white hover:bg-white/14"
                    >
                      直接练 Python
                    </button>
                  </>
                )}
              </div>
            </>
          ) : (
            <>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex items-center gap-1.5 rounded-md bg-white/10 px-2.5 py-0.5 text-[11px] font-semibold text-[#CDEFE1]">
                    <Compass className="h-3.5 w-3.5 shrink-0" />
                    <span>下一步建议</span>
                  </span>
                  {data.next_action && (
                    <span className="rounded-md bg-black/20 px-2 py-0.5 text-[11px] text-white/80 tabular-nums">
                      难度 {data.next_action.difficulty}/5
                    </span>
                  )}
                </div>

                {data.next_action ? (
                  <>
                    <h2 className="mt-3 break-words text-xl font-bold tracking-tight">{data.next_action.title}</h2>
                    <p className="mt-1.5 break-words text-sm leading-6 text-white/80">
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
                    className="btn-tactile inline-flex items-center gap-1.5 rounded-lg bg-white px-5 py-2 text-xs font-bold text-[#143D32] hover:bg-[#EAF4EE]"
                  >
                    <span>立即开始</span>
                    <ArrowRight className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    onMouseEnter={() => prefetchRoute('/catalog', effectiveOffline)}
                    onClick={() => navigate('/catalog')}
                    className="btn-tactile rounded-lg border border-white/25 bg-white/8 px-3.5 py-2 text-xs font-semibold text-white/95 hover:bg-white/14"
                  >
                    自选题目
                  </button>
                </div>
              )}
            </>
          )}
        </div>

        {/* Right 4 Cols: Single Unified Status Card */}
        <div className="studio-card flex flex-col justify-between divide-y divide-[#102821]/8 rounded-xl p-5 lg:col-span-4">
          <div className="pb-3.5">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-[#536863]">总体进度</span>
              <span className="font-bold text-[#144435] tabular-nums">{overallPct}%</span>
            </div>
            <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-[#E5EEE9]">
              <div className="h-full rounded-full bg-[#1F6852]" style={{ width: `${overallPct}%` }} />
            </div>
          </div>

          <button
            type="button"
            onMouseEnter={() => prefetchRoute('/mistakes', effectiveOffline)}
            onClick={() => navigate('/mistakes')}
            className="flex items-center justify-between gap-2 py-3.5 text-left transition-colors hover:text-[#144435]"
          >
            <span className="inline-flex min-w-0 items-center gap-2 text-xs font-semibold text-[#3B504B]">
              <BookMarked className="h-4 w-4 shrink-0 text-[#1F6852]" />
              <span className="truncate">错题与到期复习</span>
            </span>
            <span className="shrink-0 text-xs font-bold tabular-nums">
              <span className="text-[#C83E4D]">{data.totals.wrong}</span>
              <span className="mx-1 text-[#9FB0AA]">/</span>
              <span className="text-[#144435]">{data.totals.due}</span>
            </span>
          </button>

          <button
            type="button"
            onMouseEnter={() => prefetchRoute('/dashboard', effectiveOffline)}
            onClick={() => navigate('/dashboard')}
            className="flex items-center justify-between gap-2 pt-3.5 text-left transition-colors hover:text-[#144435]"
          >
            <span className="inline-flex min-w-0 items-center gap-2 text-xs font-semibold text-[#3B504B]">
              <BarChart3 className="h-4 w-4 shrink-0 text-[#1F6852]" />
              <span className="truncate">学习面板与校准</span>
            </span>
            <span className="inline-flex shrink-0 items-center gap-1 text-xs font-semibold text-[#1F6852]">
              <span>查看</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </span>
          </button>
        </div>
      </section>

      {/* Converged Learning Paths: 1 Clean Row of 3 Cards */}
      <section>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-bold tracking-tight text-[#13221F]">常用学习路径</h2>
          <button
            type="button"
            onMouseEnter={() => prefetchRoute('/paths', effectiveOffline)}
            onClick={() => navigate('/paths')}
            className="inline-flex items-center gap-1 text-xs font-semibold text-[#1F6852] hover:underline tabular-nums"
          >
            <span>查看全部 {data.paths.length} 条路径</span>
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
        {featuredPaths.length === 0 ? (
          <div className="studio-card rounded-xl p-6 text-center text-xs text-[#536863]">暂无可用学习路径。</div>
        ) : (
          <div className="grid gap-3 md:grid-cols-3">
            {featuredPaths.map((p) => (
              <button
                key={p.id}
                type="button"
                onMouseEnter={() => prefetchRoute(`/paths/${p.id}`, effectiveOffline)}
                onClick={() => navigate(`/paths/${p.id}`)}
                className="studio-card-hover flex flex-col justify-between rounded-xl p-4 text-left"
              >
                <div className="min-w-0">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 flex-1 break-words text-sm font-bold text-[#13221F]">{p.title}</div>
                    <span className="shrink-0 rounded-full bg-[#EAF4EE] px-2 py-0.5 text-[11px] font-bold text-[#144435] tabular-nums">
                      {p.solved}/{p.total}
                    </span>
                  </div>
                  <p className="mt-1.5 line-clamp-2 break-words text-xs leading-5 text-[#536863]">
                    {p.subtitle} · ~{p.estimated_hours}h
                  </p>
                </div>
                <div className="mt-3.5 h-1.5 w-full overflow-hidden rounded-full bg-[#E6EEEA]">
                  <div className="h-full rounded-full bg-[#1F6852]" style={{ width: `${Math.min(100, p.pct)}%` }} />
                </div>
              </button>
            ))}
          </div>
        )}
      </section>

      {/* Compact Single-Row Language Quick-Launch */}
      <section>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-bold tracking-tight text-[#13221F]">按语言快速练习</h2>
          <button
            type="button"
            onMouseEnter={() => prefetchRoute('/catalog', effectiveOffline)}
            onClick={() => navigate('/catalog')}
            className="inline-flex items-center gap-1 text-xs font-semibold text-[#1F6852] hover:underline"
          >
            <span>全部题库</span>
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
        {data.languages.length === 0 ? (
          <div className="studio-card rounded-xl p-6 text-center text-xs text-[#536863]">暂无可用课程。</div>
        ) : (
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {data.languages.map((lang) => (
              <button
                key={lang.id}
                type="button"
                onMouseEnter={() => prefetchRoute(`/course/${lang.id}`, effectiveOffline)}
                onClick={() => navigate(`/course/${lang.id}`)}
                className="studio-card-hover rounded-xl px-4 py-3 text-left"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="flex min-w-0 flex-1 items-center gap-2">
                    <CourseBadge lang={lang.id} size="sm" />
                    <span className="truncate text-sm font-bold text-[#13221F]">{lang.name}</span>
                  </span>
                  <span className="shrink-0 text-xs font-semibold text-[#536863] tabular-nums">
                    {lang.solved}/{lang.total}
                  </span>
                </div>
                <div className="mt-2.5 h-1 w-full overflow-hidden rounded-full bg-[#E6EEEA]">
                  <div className="h-full rounded-full bg-[#1F6852]" style={{ width: `${Math.min(100, lang.pct)}%` }} />
                </div>
              </button>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
