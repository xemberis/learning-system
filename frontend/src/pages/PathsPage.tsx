import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, Bell, FlaskConical } from 'lucide-react';
import { useCachedQuery } from '../lib/cache';
import { prefetchRoute } from '../lib/routePreload';
import { useApp } from '../context/AppContext';
import { CardsSkeleton } from '../components/Skeleton';

interface PathSummary {
  id: string;
  title: string;
  subtitle: string;
  icon: string;
  estimated_hours: number;
  milestone_count: number;
  solved: number;
  total: number;
  pct: number;
  has_missing: boolean;
  ready_transfers: number;
}

interface PathsRes {
  paths: PathSummary[];
  diagnostic: { recommendation: { message: string; path: string; milestone: string } } | null;
}

const CORE_IDS = new Set(['agent_mastery', 'people_analytics', 'ai_product']);

export function PathsPage() {
  const navigate = useNavigate();
  const { effectiveOffline } = useApp();
  const { data, loading } = useCachedQuery<PathsRes>('/api/paths', { staleMs: 20000 });
  const [filter, setFilter] = useState<'all' | 'core' | 'focused'>('all');

  if (loading && !data) return <CardsSkeleton />;
  const paths = data?.paths || [];
  const diag = data?.diagnostic || null;

  const corePaths = paths.filter((p) => CORE_IDS.has(p.id));
  const focusedPaths = paths.filter((p) => !CORE_IDS.has(p.id));

  const renderCard = (p: PathSummary) => (
    <button
      key={p.id}
      type="button"
      onMouseEnter={() => prefetchRoute(`/paths/${p.id}`, effectiveOffline)}
      onClick={() => navigate(`/paths/${p.id}`)}
      className="studio-card-hover flex flex-col justify-between rounded-xl p-5 text-left"
    >
      <div className="min-w-0">
        <div className="flex items-start justify-between gap-2">
          <h3 className="min-w-0 flex-1 break-words text-[15px] font-bold tracking-tight text-[#13221F]">{p.title}</h3>
          <span className="shrink-0 rounded-full bg-[#EAF4EE] px-2.5 py-0.5 text-xs font-bold text-[#144435] tabular-nums">
            {p.solved}/{p.total}
          </span>
        </div>
        <p className="mt-1.5 line-clamp-2 break-words text-xs leading-5 text-[#536863]">{p.subtitle}</p>
        <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-[#5C706B] tabular-nums">
          <span>约 {p.estimated_hours}h</span>
          <span>·</span>
          <span>{p.milestone_count} 个里程碑</span>
          {p.ready_transfers > 0 && (
            <span className="inline-flex items-center gap-1 rounded-full bg-[#EAF4EE] px-2 py-0.5 font-semibold text-[#1F6852]">
              <Bell className="h-3 w-3" /> {p.ready_transfers} 复测开放
            </span>
          )}
        </div>
      </div>

      <div className="mt-4 space-y-2.5">
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#E5EEE9]">
          <div className="h-full rounded-full bg-[#1F6852]" style={{ width: `${Math.min(100, p.pct)}%` }} />
        </div>
        <div className="flex items-center justify-between text-xs font-semibold text-[#1F6852]">
          <span>
            {p.total > 0 && p.solved === p.total && !p.has_missing
              ? '回看路径'
              : p.solved > 0 ? '继续学习' : '进入路径'}
          </span>
          <ArrowRight className="h-3.5 w-3.5" />
        </div>
      </div>
    </button>
  );

  const visibleCount =
    filter === 'all' ? paths.length : filter === 'core' ? corePaths.length : focusedPaths.length;

  return (
    <div className="page-enter space-y-6">
      {/* Compact Header + Segmented Filter + Lightweight Diagnostic Entry */}
      <header className="flex flex-wrap items-end justify-between gap-3 border-b border-[#102821]/8 pb-4">
        <div className="min-w-0">
          <h1 className="text-xl font-bold tracking-tight text-[#13221F]">学习路径</h1>
          <p className="mt-1 text-xs text-[#536863]">
            按阶段推进，每次聚焦一个里程碑；核心主线系统进阶，专项线按需补强。
          </p>
        </div>
        <div className="flex max-w-full flex-wrap items-center gap-2">
          <div className="max-w-full overflow-x-auto">
            <div className="inline-flex rounded-lg bg-[#E9EFEC] p-0.5 text-xs">
              {[
                { key: 'all', label: `全部 (${paths.length})` },
                { key: 'core', label: `核心主线 (${corePaths.length})` },
                { key: 'focused', label: `专项进阶 (${focusedPaths.length})` },
              ].map((t) => (
                <button
                  key={t.key}
                  type="button"
                  onClick={() => setFilter(t.key as typeof filter)}
                  className={`shrink-0 whitespace-nowrap rounded-md px-2.5 py-1 font-semibold transition-colors tabular-nums ${
                    filter === t.key ? 'bg-white text-[#144435] shadow-2xs' : 'text-[#536863] hover:text-[#13221F]'
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>
          </div>

          <button
            type="button"
            onMouseEnter={() => prefetchRoute('/diagnostic', effectiveOffline)}
            onClick={() => navigate('/diagnostic')}
            className="btn-tactile inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-[#102821]/12 bg-white px-3 py-1.5 text-xs font-semibold text-[#144435] hover:bg-[#EAF4EE]"
          >
            <FlaskConical className="h-3.5 w-3.5 text-[#1F6852]" />
            <span>{diag ? '诊断建议' : '起步诊断'}</span>
          </button>
        </div>
      </header>

      {diag && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#B8DCCB] bg-[#EAF4EE]/75 px-4 py-2.5 text-xs text-[#144435]">
          <span className="min-w-0 flex-1 break-words font-medium leading-5">
            上次诊断的起点建议：{diag.recommendation.message}
          </span>
          <button
            type="button"
            onClick={() => navigate(`/paths/${diag.recommendation.path}?focus=${diag.recommendation.milestone}`)}
            className="btn-tactile inline-flex shrink-0 items-center gap-1 rounded-lg bg-[#1F6852] px-3 py-1.5 font-semibold text-white hover:bg-[#144435]"
          >
            <span>查看诊断起点</span>
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {visibleCount === 0 && (
        <div className="studio-card rounded-xl p-10 text-center text-sm text-[#536863] space-y-3">
          <div>当前分类下暂无学习路径。</div>
          {filter !== 'all' && (
            <button
              type="button"
              onClick={() => setFilter('all')}
              className="rounded-lg border border-[#102821]/12 bg-white px-3 py-1.5 text-xs font-semibold text-[#144435] hover:bg-[#EAF4EE]"
            >
              查看全部路径
            </button>
          )}
        </div>
      )}

      {/* Core Tracks */}
      {(filter === 'all' || filter === 'core') && corePaths.length > 0 && (
        <section className="space-y-3">
          <h2 className="text-xs font-bold tracking-wider text-[#536863] uppercase">核心主线</h2>
          <div className="grid gap-3 md:grid-cols-3">{corePaths.map(renderCard)}</div>
        </section>
      )}

      {/* Focused Tracks */}
      {(filter === 'all' || filter === 'focused') && focusedPaths.length > 0 && (
        <section className="space-y-3">
          <h2 className="text-xs font-bold tracking-wider text-[#536863] uppercase">专项进阶</h2>
          <div className="grid gap-3 md:grid-cols-2">{focusedPaths.map(renderCard)}</div>
        </section>
      )}
    </div>
  );
}
