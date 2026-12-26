import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Search } from 'lucide-react';
import { api, problemUrl } from '../lib/api';
import { useCachedQuery } from '../lib/cache';
import { useApp } from '../context/AppContext';
import { CourseBadge } from '../components/BrandIcons';
import { CardsSkeleton } from '../components/Skeleton';

interface CatalogItem {
  lang: string;
  lang_name: string;
  problem_id: string;
  title: string;
  topic: string;
  topic_slug: string;
  status: string;
  saved_at: string | null;
  excerpt: string;
  is_open: boolean;
  available: boolean;
}

interface CatalogRes {
  total: number;
  page: number;
  pages: number;
  items: CatalogItem[];
}

export function CatalogPage() {
  const { bootstrap } = useApp();
  const navigate = useNavigate();

  const [query, setQuery] = useState('');
  const [debouncedQuery, setDebouncedQuery] = useState('');
  const [lang, setLang] = useState('');
  const [state, setState] = useState('all');
  const [localOnly, setLocalOnly] = useState(false);
  const [page, setPage] = useState(1);
  const [retiredDraft, setRetiredDraft] = useState<Record<string, string>>({});

  useEffect(() => {
    const t = setTimeout(() => setDebouncedQuery(query), 140);
    return () => clearTimeout(t);
  }, [query]);

  const qs = new URLSearchParams({
    query: debouncedQuery,
    lang,
    state,
    local_only: String(localOnly),
    page: String(page),
    page_size: '12',
  });
  const { data: res, loading } = useCachedQuery<CatalogRes>(`/api/catalog?${qs.toString()}`, { staleMs: 15000 });

  const previewRetired = async (item: CatalogItem) => {
    const key = `${item.lang}:${item.problem_id}`;
    if (retiredDraft[key]) {
      setRetiredDraft((prev) => {
        const next = { ...prev };
        delete next[key];
        return next;
      });
      return;
    }
    const d = await api.get<{ code: string }>(
      `/api/catalog/draft?lang=${encodeURIComponent(item.lang)}&problem_id=${encodeURIComponent(item.problem_id)}`,
    );
    setRetiredDraft((prev) => ({ ...prev, [key]: d.code }));
  };

  const stateOptions = [
    { key: 'all', label: '全部' },
    { key: 'unseen', label: '未尝试' },
    { key: 'wrong', label: '待改' },
    { key: 'solved', label: '已通过' },
    ...(!bootstrap?.public_deploy ? [{ key: 'draft', label: '本机草稿' }] : []),
  ];

  return (
    <div className="page-enter space-y-5">
      <header className="border-b border-[#122B24]/8 pb-4">
        <h1 className="text-2xl font-bold tracking-tight text-[#152522]">
          {bootstrap?.public_deploy ? '查找练习' : '找题与草稿'}
        </h1>
        <p className="mt-1 text-sm text-[#657975]">
          按题名、专题、标签、题号或题面检索，多个词用空格组合。
        </p>
      </header>

      {/* Search + 1-Click Pill Filters (No ugly native <select>!) */}
      <div className="studio-card space-y-3 rounded-2xl p-4">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex min-w-[220px] flex-1 items-center gap-2 rounded-xl border border-[#122B24]/12 bg-[#F9FBFA] px-3.5 py-2">
            <Search className="h-4 w-4 text-[#657975]" />
            <input
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setPage(1);
              }}
              placeholder="例如：递归、group by、量规、去重…"
              className="w-full bg-transparent text-sm text-[#152522] focus:outline-none"
            />
          </div>
          <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-medium text-[#435753]">
            <input
              type="checkbox"
              checked={localOnly}
              onChange={(e) => {
                setLocalOnly(e.target.checked);
                setPage(1);
              }}
              className="accent-[#1F6852]"
            />
            只看无需 AI 评分
          </label>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2.5 pt-0.5">
          {/* Course Pills */}
          <div className="flex flex-wrap items-center gap-1.5">
            {[{ id: '', name: '全部课程' }, ...(bootstrap?.languages || [])].map((l) => (
              <button
                key={l.id || 'all'}
                type="button"
                onClick={() => {
                  setLang(l.id);
                  setPage(1);
                }}
                className={`rounded-full px-3 py-1 text-xs font-semibold transition-colors ${
                  lang === l.id
                    ? 'bg-[#1F6852] text-white'
                    : 'bg-[#F2F5F3] text-[#657975] hover:bg-[#EAF4EE] hover:text-[#154A3A]'
                }`}
              >
                {l.name}
              </button>
            ))}
          </div>

          {/* State Pills */}
          <div className="inline-flex rounded-xl bg-[#EFF3F1] p-0.5">
            {stateOptions.map((opt) => (
              <button
                key={opt.key}
                type="button"
                onClick={() => {
                  setState(opt.key);
                  setPage(1);
                }}
                className={`rounded-lg px-2.5 py-1 text-xs font-semibold transition-colors ${
                  state === opt.key ? 'bg-white text-[#154A3A] shadow-2xs' : 'text-[#657975] hover:text-[#152522]'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {loading && !res ? (
        <CardsSkeleton />
      ) : res ? (
        <div className="space-y-3">
          <div className="text-xs text-[#657975] tabular-nums">
            共 {res.total} 项 · 第 {res.page} / {res.pages} 页
          </div>
          {res.items.length === 0 ? (
            <div className="studio-card rounded-2xl p-10 text-center text-sm text-[#657975]">
              没有匹配的练习，可减少关键词或清除筛选。
            </div>
          ) : (
            <div className="grid gap-3 md:grid-cols-2">
              {res.items.map((item) => {
                const rKey = `${item.lang}:${item.problem_id}`;
                return (
                  <div key={rKey} className="studio-card-hover flex flex-col justify-between rounded-2xl p-4 space-y-2.5">
                    <div className="space-y-1.5">
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-2">
                          <CourseBadge lang={item.lang} size="xs" />
                          <div className="truncate font-bold text-[#152522]">{item.title}</div>
                        </div>
                        <span
                          className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                            item.status === 'solved'
                              ? 'bg-[#EAF4EE] text-[#126B57]'
                              : item.status === 'wrong'
                                ? 'bg-[#FFF0F1] text-[#C83E4D]'
                                : 'bg-[#F2F5F3] text-[#657975]'
                          }`}
                        >
                          {item.status === 'solved'
                            ? '已通过'
                            : item.status === 'wrong'
                              ? '待改'
                              : item.available
                                ? '未尝试'
                                : '已下架'}
                        </span>
                      </div>
                      <div className="text-xs text-[#657975]">
                        {item.topic || '已下架课程'}
                        {item.is_open ? ' · AI 评分' : ''}
                      </div>
                      {item.excerpt && <p className="line-clamp-2 text-xs text-[#657975]">{item.excerpt}</p>}
                      {item.saved_at && (
                        <div className="text-[11px] font-medium text-[#154A3A]">本机草稿 · {item.saved_at}</div>
                      )}
                    </div>

                    <div>
                      {item.available ? (
                        <button
                          type="button"
                          onClick={() => navigate(problemUrl(item.lang, item.problem_id, { return_to: 'catalog' }))}
                          className="rounded-xl border border-[#1F6852]/35 bg-[#EAF4EE]/40 px-3 py-1.5 text-xs font-semibold text-[#154A3A] hover:bg-[#EAF4EE]"
                        >
                          {item.saved_at ? '打开原题与草稿 →' : '练习这道题 →'}
                        </button>
                      ) : (
                        <button
                          type="button"
                          onClick={() => previewRetired(item)}
                          className="rounded-xl border border-[#122B24]/12 px-3 py-1.5 text-xs font-semibold text-[#657975]"
                        >
                          {retiredDraft[rKey] ? '收起保留草稿' : '查看保留草稿'}
                        </button>
                      )}
                      {retiredDraft[rKey] && (
                        <pre className="custom-scroll mt-2 max-h-40 overflow-auto rounded-xl bg-[#101917] p-2.5 font-mono text-[11px] text-[#E4EFEA]">
                          {retiredDraft[rKey]}
                        </pre>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {res.pages > 1 && (
            <div className="flex items-center justify-between pt-2 text-xs tabular-nums">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="rounded-xl border border-[#122B24]/10 bg-white px-3 py-1.5 disabled:opacity-40"
              >
                上一页
              </button>
              <span className="text-[#657975]">
                第 {res.page} / {res.pages} 页
              </span>
              <button
                type="button"
                disabled={page >= res.pages}
                onClick={() => setPage((p) => p + 1)}
                className="rounded-xl border border-[#122B24]/10 bg-white px-3 py-1.5 disabled:opacity-40"
              >
                下一页
              </button>
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}
