import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  CheckCircle2,
  XCircle,
  RotateCcw,
  ArrowRight,
  ArrowLeft,
  Check,
  LayoutList,
  Focus,
  Loader2,
} from 'lucide-react';
import { api, problemUrl } from '../lib/api';
import { invalidateCache, useCachedQuery } from '../lib/cache';
import { MarkdownView } from '../components/MarkdownView';
import { DiagnosticSkeleton } from '../components/Skeleton';

interface DiagQuestion {
  id: string;
  question: string;
  options: string[];
  skill: string;
  topic_name: string;
}

interface ReviewRow {
  number: number;
  id: string;
  question: string;
  explanation: string;
  selected: string;
  expected: string;
  correct: boolean;
  lang: string;
  topic_slug: string;
  topic_name: string;
  first_problem_id: string | null;
}

interface DiagResult {
  total_correct: number;
  total_questions: number;
  recommendation: { path: string; milestone: string; message: string };
}

interface DiagPayload {
  questions: DiagQuestion[];
  result: DiagResult | null;
  review: ReviewRow[];
}

const OPTION_KEYS = ['A', 'B', 'C', 'D', 'E'];

function ScoreRing({ correct, total }: { correct: number; total: number }) {
  const pct = total ? Math.round((correct / total) * 100) : 0;
  const size = 96;
  const stroke = 8;
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const dash = c - (pct / 100) * c;
  return (
    <div className="relative grid h-24 w-24 shrink-0 place-items-center">
      <svg width={size} height={size} className="-rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="#E5EEE9" strokeWidth={stroke} />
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
      </svg>
      <div className="absolute text-center tabular-nums">
        <div className="text-xl font-bold text-[#144435]">
          {correct}/{total}
        </div>
        <div className="text-[10px] font-semibold text-[#536863]">{pct}%</div>
      </div>
    </div>
  );
}

export function DiagnosticPage() {
  const navigate = useNavigate();
  const { data, loading, setData } = useCachedQuery<DiagPayload>('/api/diagnostic', { staleMs: 30000 });

  const [answers, setAnswers] = useState<Record<string, number>>({});
  const [retaking, setRetaking] = useState(false);
  const [viewMode, setViewMode] = useState<'focus' | 'all'>('focus');
  const [activeIdx, setActiveIdx] = useState(0);
  const [reviewFilter, setReviewFilter] = useState<'all' | 'wrong'>('all');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');

  const questions = data?.questions || [];
  const result = data?.result || null;
  const review = data?.review || [];
  const isQuizMode = !result || retaking;
  const answeredCount = questions.filter((q) => answers[q.id] !== undefined).length;

  // Keyboard shortcuts in focus mode: 1-4 select option, Left/Right navigate
  useEffect(() => {
    if (!isQuizMode || viewMode !== 'focus' || questions.length === 0) return;
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA') return;
      const cur = questions[activeIdx];
      if (!cur) return;
      if (e.key >= '1' && e.key <= '4') {
        const idx = Number(e.key) - 1;
        if (idx < cur.options.length) {
          setAnswers((prev) => ({ ...prev, [cur.id]: idx }));
        }
      } else if (e.key === 'ArrowRight' && activeIdx < questions.length - 1) {
        setActiveIdx((i) => i + 1);
      } else if (e.key === 'ArrowLeft' && activeIdx > 0) {
        setActiveIdx((i) => i - 1);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [isQuizMode, viewMode, questions, activeIdx]);

  const submit = async () => {
    setError('');
    setSubmitting(true);
    try {
      const res = await api.post<{ result: DiagResult; review: ReviewRow[] }>('/api/diagnostic/submit', { answers });
      setData((prev) => (prev ? { ...prev, result: res.result, review: res.review } : prev));
      setRetaking(false);
      invalidateCache(['/api/diagnostic', '/api/home', '/api/paths']);
    } catch (e) {
      setError(e instanceof Error ? e.message : '提交失败');
    } finally {
      setSubmitting(false);
    }
  };

  if (loading && !data) return <DiagnosticSkeleton />;

  const renderQuestionCard = (q: DiagQuestion, idx: number) => (
    <div key={q.id} className="studio-card rounded-xl p-5 sm:p-6 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex min-w-0 items-center gap-2 text-xs font-semibold text-[#144435]">
          <span className="shrink-0 rounded-md bg-[#EAF4EE] px-2 py-0.5 tabular-nums">
            第 {idx + 1} / {questions.length} 题
          </span>
          <span className="truncate text-[#536863]">{q.topic_name}</span>
        </span>
        {answers[q.id] !== undefined && (
          <span className="inline-flex shrink-0 items-center gap-1 text-[11px] font-semibold text-[#138A6E]">
            <Check className="h-3.5 w-3.5" /> 已作答
          </span>
        )}
      </div>

      <MarkdownView content={q.question} />

      <div className="grid gap-2.5 pt-1">
        {q.options.map((opt, optIdx) => {
          const selected = answers[q.id] === optIdx;
          return (
            <button
              key={opt}
              type="button"
              onClick={() => setAnswers((prev) => ({ ...prev, [q.id]: optIdx }))}
              className={`group flex w-full items-start justify-between gap-3 rounded-lg border px-4 py-3 text-left text-sm transition-colors ${
                selected
                  ? 'border-[#1F6852] bg-[#EAF4EE]/80 font-semibold text-[#144435] shadow-2xs'
                  : 'border-[#102821]/10 bg-white text-[#13221F] hover:border-[#1F6852]/40 hover:bg-[#F8FAF9]'
              }`}
            >
              <span className="flex min-w-0 flex-1 items-start gap-3">
                <span
                  className={`mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-md font-mono text-xs font-bold transition-colors ${
                    selected
                      ? 'bg-[#1F6852] text-white'
                      : 'border border-[#102821]/12 bg-[#F4F6F5] text-[#536863] group-hover:border-[#1F6852]/40'
                  }`}
                >
                  {OPTION_KEYS[optIdx] || optIdx + 1}
                </span>
                <span className="min-w-0 flex-1 break-words leading-6">{opt}</span>
              </span>
              {selected && <CheckCircle2 className="mt-1 h-4 w-4 shrink-0 text-[#1F6852]" />}
            </button>
          );
        })}
      </div>
    </div>
  );

  const visibleReview = reviewFilter === 'wrong' ? review.filter((r) => !r.correct) : review;

  return (
    <div className="page-enter mx-auto max-w-4xl space-y-5">
      {/* Editorial Header */}
      <header className="flex flex-wrap items-end justify-between gap-3 border-b border-[#102821]/8 pb-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-[#13221F]">学习诊断</h1>
          <p className="mt-1 text-sm text-[#536863]">
            2 分钟 6 道离线快速题，帮你定位最合适的起点，不限制后续自由选课。
          </p>
        </div>
        {isQuizMode && questions.length > 0 && (
          <div className="inline-flex rounded-xl bg-[#EAEFEC] p-1">
            <button
              type="button"
              onClick={() => setViewMode('focus')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${
                viewMode === 'focus' ? 'bg-white text-[#144435] shadow-2xs' : 'text-[#536863] hover:text-[#13221F]'
              }`}
            >
              <Focus className="h-3.5 w-3.5" />
              逐题聚焦
            </button>
            <button
              type="button"
              onClick={() => setViewMode('all')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${
                viewMode === 'all' ? 'bg-white text-[#144435] shadow-2xs' : 'text-[#536863] hover:text-[#13221F]'
              }`}
            >
              <LayoutList className="h-3.5 w-3.5" />
              全部展开
            </button>
          </div>
        )}
      </header>

      {!isQuizMode && result ? (
        <div className="space-y-5">
          {/* Visual Result Summary Card */}
          <div className="studio-card flex flex-col gap-5 rounded-xl p-6 sm:flex-row sm:items-center">
            <ScoreRing correct={result.total_correct} total={result.total_questions} />
            <div className="min-w-0 flex-1 space-y-2.5">
              <div className="inline-flex items-center gap-1.5 rounded-md bg-[#EAF4EE] px-2.5 py-0.5 text-xs font-semibold text-[#144435]">
                <CheckCircle2 className="h-3.5 w-3.5" />
                <span>诊断完成 · 起点建议已生成</span>
              </div>
              <p className="break-words text-sm leading-6 text-[#13221F]">{result.recommendation.message}</p>

              {/* Topic mastery pills */}
              {review.length > 0 && (
                <div className="flex flex-wrap gap-1.5 pt-0.5">
                  {review.map((row) => (
                    <span
                      key={row.id}
                      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                        row.correct ? 'bg-[#EAF4EE] text-[#144435]' : 'bg-[#FFF0F1] text-[#B92E3D]'
                      }`}
                    >
                      {row.correct ? <CheckCircle2 className="h-3 w-3" /> : <XCircle className="h-3 w-3" />}
                      {row.topic_name}
                    </span>
                  ))}
                </div>
              )}

              <div className="flex flex-wrap gap-2.5 pt-2">
                <button
                  type="button"
                  onClick={() =>
                    navigate(`/paths/${result.recommendation.path}?focus=${result.recommendation.milestone}`)
                  }
                  className="btn-tactile inline-flex items-center gap-1.5 rounded-lg bg-[#1F6852] px-4 py-2 text-xs font-semibold text-white shadow-xs hover:bg-[#144435]"
                >
                  <span>按推荐开始学习</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => navigate('/paths')}
                  className="btn-tactile rounded-lg border border-[#102821]/12 bg-white px-4 py-2 text-xs font-semibold text-[#13221F] hover:bg-[#F4F6F5]"
                >
                  我自己选路径
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setAnswers({});
                    setActiveIdx(0);
                    setRetaking(true);
                  }}
                  className="btn-tactile inline-flex items-center gap-1 rounded-lg border border-[#102821]/10 bg-white px-3.5 py-2 text-xs font-semibold text-[#536863] hover:text-[#13221F]"
                >
                  <RotateCcw className="h-3.5 w-3.5" /> 重新测试
                </button>
              </div>
            </div>
          </div>

          {/* Filterable Review Cards */}
          {review.length > 0 && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-bold text-[#13221F]">逐题解析（错题优先）</h2>
                <div className="inline-flex rounded-xl bg-[#EAEFEC] p-0.5 text-xs">
                  <button
                    type="button"
                    onClick={() => setReviewFilter('all')}
                    className={`rounded-lg px-2.5 py-1 font-semibold ${
                      reviewFilter === 'all' ? 'bg-white text-[#144435] shadow-2xs' : 'text-[#536863]'
                    }`}
                  >
                    全部 ({review.length})
                  </button>
                  <button
                    type="button"
                    onClick={() => setReviewFilter('wrong')}
                    className={`rounded-lg px-2.5 py-1 font-semibold ${
                      reviewFilter === 'wrong' ? 'bg-white text-[#B92E3D] shadow-2xs' : 'text-[#536863]'
                    }`}
                  >
                    仅看错题 ({review.filter((r) => !r.correct).length})
                  </button>
                </div>
              </div>

              {visibleReview.length === 0 ? (
                <div className="studio-card rounded-xl p-6 text-center text-sm text-[#144435]">
                  全部答对，没有错题！
                </div>
              ) : (
                visibleReview.map((row) => (
                  <div key={row.id} className="studio-card rounded-xl p-5 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2 text-sm font-bold text-[#13221F]">
                        {row.correct ? (
                          <CheckCircle2 className="h-4 w-4 shrink-0 text-[#138A6E]" />
                        ) : (
                          <XCircle className="h-4 w-4 shrink-0 text-[#C83E4D]" />
                        )}
                        <span className="break-words">
                          第 {row.number} 题 · {row.topic_name}
                        </span>
                      </div>
                      {row.first_problem_id && (
                        <button
                          type="button"
                          onClick={() =>
                            navigate(
                              problemUrl(row.lang, row.first_problem_id!, {
                                open_lesson: '1',
                                return_to: 'diagnostic',
                              }),
                            )
                          }
                          className="inline-flex max-w-full items-center gap-1 rounded-lg border border-[#1F6852]/30 bg-[#EAF4EE]/60 px-3 py-1 text-xs font-semibold text-[#144435] transition-colors hover:bg-[#EAF4EE]"
                        >
                          <span className="truncate">去学「{row.topic_name}」</span>
                          <ArrowRight className="h-3.5 w-3.5 shrink-0" />
                        </button>
                      )}
                    </div>
                    <MarkdownView content={row.question} />
                    <div className="flex flex-wrap gap-2 text-xs">
                      <span
                        className={`max-w-full break-words rounded-lg px-2.5 py-1 font-medium ${
                          row.correct ? 'bg-[#EAF4EE] text-[#144435]' : 'bg-[#FFF0F1] text-[#9D2E3C]'
                        }`}
                      >
                        你的选择：{row.selected}
                      </span>
                      {!row.correct && (
                        <span className="max-w-full break-words rounded-lg bg-[#EAF4EE] px-2.5 py-1 font-semibold text-[#144435]">
                          正确选项：{row.expected}
                        </span>
                      )}
                    </div>
                    <div className="break-words rounded-lg bg-[#F7F9F8] px-3.5 py-2.5 text-xs leading-5 text-[#3B504B]">
                      {row.explanation}
                    </div>
                  </div>
                ))
              )}
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-4">
          {/* Interactive Progress Rail */}
          {questions.length > 0 && (
            <div className="studio-card rounded-xl p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-semibold text-[#13221F] tabular-nums">
                  已完成 {answeredCount} / {questions.length} 题
                </span>
                {viewMode === 'focus' && (
                  <span className="hidden text-[#536863] sm:inline">
                    快捷键：数字键 1–4 选答案 · ← / → 切题
                  </span>
                )}
              </div>
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#E5EEE9]">
                <div
                  className="h-full rounded-full bg-[#1F6852] transition-[width] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)]"
                  style={{ width: `${Math.round((answeredCount / questions.length) * 100)}%` }}
                />
              </div>
              <div className="flex flex-wrap gap-1.5">
                {questions.map((q, idx) => {
                  const done = answers[q.id] !== undefined;
                  const active = viewMode === 'focus' && activeIdx === idx;
                  return (
                    <button
                      key={q.id}
                      type="button"
                      onClick={() => {
                        setViewMode('focus');
                        setActiveIdx(idx);
                      }}
                      className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors tabular-nums ${
                        active
                          ? 'border-[#1F6852] bg-[#1F6852] text-white'
                          : done
                            ? 'border-[#B8DCCB] bg-[#EAF4EE] text-[#144435]'
                            : 'border-[#102821]/10 bg-white text-[#536863] hover:bg-[#F5F7F6]'
                      }`}
                    >
                      <span>{idx + 1}</span>
                      <span className="hidden sm:inline">{q.topic_name}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {error && (
            <div className="rounded-xl border border-[#F0D7A2] bg-[#FFF8E8] px-4 py-2.5 text-xs font-medium text-[#7A4D0B]">
              {error}
            </div>
          )}

          {/* Question Body */}
          {viewMode === 'focus' && questions[activeIdx] ? (
            <>
              {renderQuestionCard(questions[activeIdx], activeIdx)}
              <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                <button
                  type="button"
                  disabled={activeIdx === 0}
                  onClick={() => setActiveIdx((i) => Math.max(0, i - 1))}
                  className="btn-tactile inline-flex items-center gap-1.5 rounded-lg border border-[#102821]/12 bg-white px-4 py-2 text-xs font-semibold text-[#13221F] hover:bg-[#F4F6F5] disabled:opacity-40"
                >
                  <ArrowLeft className="h-3.5 w-3.5" />
                  上一题
                </button>
                <div className="flex items-center gap-2.5">
                  <button
                    type="button"
                    onClick={() => navigate('/paths')}
                    className="rounded-lg px-3 py-2 text-xs font-medium text-[#536863] transition-colors hover:text-[#13221F]"
                  >
                    跳过诊断
                  </button>
                  {activeIdx < questions.length - 1 ? (
                    <button
                      type="button"
                      onClick={() => setActiveIdx((i) => Math.min(questions.length - 1, i + 1))}
                      className="btn-tactile inline-flex items-center gap-1.5 rounded-lg bg-[#1F6852] px-5 py-2 text-xs font-semibold text-white hover:bg-[#144435]"
                    >
                      <span>下一题</span>
                      <ArrowRight className="h-3.5 w-3.5" />
                    </button>
                  ) : (
                    <button
                      type="button"
                      disabled={submitting}
                      aria-busy={submitting}
                      onClick={submit}
                      className="btn-tactile inline-flex items-center gap-1.5 rounded-lg bg-[#1F6852] px-6 py-2 text-xs font-semibold text-white shadow-xs hover:bg-[#144435] disabled:opacity-65"
                    >
                      {submitting && <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />}
                      <span>{submitting ? '正在评估…' : '提交诊断'}</span>
                    </button>
                  )}
                </div>
              </div>
            </>
          ) : (
            <>
              <div className="space-y-4">{questions.map((q, idx) => renderQuestionCard(q, idx))}</div>
              <div className="flex items-center gap-3 pt-1">
                <button
                  type="button"
                  disabled={submitting}
                  aria-busy={submitting}
                  onClick={submit}
                  className="btn-tactile inline-flex items-center gap-1.5 rounded-lg bg-[#1F6852] px-6 py-2.5 text-sm font-semibold text-white shadow-xs hover:bg-[#144435] disabled:opacity-65"
                >
                  {submitting && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
                  <span>{submitting ? '正在评估…' : '提交诊断'}</span>
                </button>
                <button
                  type="button"
                  onClick={() => navigate('/paths')}
                  className="btn-tactile rounded-lg border border-[#102821]/12 bg-white px-5 py-2.5 text-sm font-semibold text-[#13221F] hover:bg-[#F4F6F5]"
                >
                  跳过诊断
                </button>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
