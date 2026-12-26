import { useEffect, useRef, useState } from 'react';
import {
  Lock,
  CheckCircle2,
  HelpCircle,
  AlertCircle,
  RotateCcw,
  Eye,
  EyeOff,
  FileText,
  BookOpen,
  Lightbulb,
} from 'lucide-react';
import { api } from '../lib/api';
import { invalidateLearningCaches } from '../lib/cache';
import { useApp } from '../context/AppContext';
import { MarkdownView } from '../components/MarkdownView';

interface SelfCheckData {
  phase: 'practice' | 'preview' | 'transfer';
  due_at: string | null;
  statement: string;
  options: string[];
  rubric: string[];
  rubric_version: string;
  first_answer: {
    choice: number;
    reason: string;
    ts: string;
    confidence?: string;
    evidence_quote?: string;
  } | null;
  first_result: { passed: boolean; feedback: string } | null;
}

interface SelfCheckProps {
  problemId: string;
  title: string;
  hints: string[];
  lessonMd: string;
  selfCheck: SelfCheckData;
  onPassed: () => void;
  onRefresh: () => void;
}

const OPTION_KEYS = ['A', 'B', 'C', 'D', 'E'];

const CONFIDENCE_OPTIONS = [
  { key: 'unknown', label: '暂不评估' },
  { key: 'low', label: '低（≤40%）' },
  { key: 'medium', label: '中（~65%）' },
  { key: 'high', label: '高（≥85%）' },
] as const;

const RUBRIC_STATES = [
  { key: 'miss', label: '未写到' },
  { key: 'uncertain', label: '不确定' },
  { key: 'hit', label: '已写到' },
] as const;

export function SelfCheckWorkspace({
  problemId,
  title,
  hints,
  lessonMd,
  selfCheck,
  onPassed,
  onRefresh,
}: SelfCheckProps) {
  const { bootstrap, refreshBootstrap } = useApp();
  const [leftTab, setLeftTab] = useState<'statement' | 'lesson' | 'hints'>('statement');
  const [unlockedHints, setUnlockedHints] = useState(0);

  const [choice, setChoice] = useState<number | null>(null);
  const [reason, setReason] = useState('');
  const [evidenceQuote, setEvidenceQuote] = useState('');
  const [confidence, setConfidence] = useState<string>('unknown');
  const openedAtRef = useRef<number>(Date.now());

  const [locked, setLocked] = useState<{
    answer: Record<string, unknown>;
    choice_correct: boolean;
    reference_answer: string;
    rubric: string[];
  } | null>(null);
  const [marks, setMarks] = useState<Array<'miss' | 'uncertain' | 'hit'>>(['miss', 'miss', 'miss']);

  const [result, setResult] = useState<{
    passed: boolean;
    score: number;
    feedback: string;
    calibration: string;
    uncertain_count: number;
    choice_correct: boolean;
    replayed: boolean;
  } | null>(null);

  const [showFirst, setShowFirst] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    setLeftTab('statement');
    setUnlockedHints(0);
    setChoice(null);
    setReason('');
    setEvidenceQuote('');
    setConfidence('unknown');
    setLocked(null);
    setMarks(['miss', 'miss', 'miss']);
    setResult(null);
    setShowFirst(false);
    setError('');
    openedAtRef.current = Date.now();
  }, [problemId, selfCheck.phase]);

  const isPreview = selfCheck.phase === 'preview';
  const isTransfer = selfCheck.phase === 'transfer';
  const examLocked = isTransfer && !result;
  const currentStep = result ? 3 : locked ? 2 : 1;

  const handleLock = async () => {
    if (choice === null || !reason.trim()) {
      setError('请先选择一项，并写下你的判断依据。');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const durationSec = Math.max(0, Math.round((Date.now() - openedAtRef.current) / 1000));
      const res = await api.post<{
        answer: Record<string, unknown>;
        choice_correct: boolean;
        reference_answer: string;
        rubric: string[];
      }>('/api/self-check/lock', {
        problem_id: problemId,
        phase: selfCheck.phase,
        choice,
        reason,
        confidence,
        evidence_quote: evidenceQuote,
        duration_sec: durationSec,
        rubric_version: selfCheck.rubric_version,
      });
      setLocked(res);
      setMarks(['miss', 'miss', 'miss']);
    } catch (e) {
      setError(e instanceof Error ? e.message : '锁定失败，请重试');
    } finally {
      setBusy(false);
    }
  };

  const handleSubmit = async () => {
    if (!locked) return;
    setBusy(true);
    setError('');
    try {
      const res = await api.post<NonNullable<typeof result>>('/api/self-check/submit', {
        problem_id: problemId,
        phase: selfCheck.phase,
        answer: locked.answer,
        marks,
      });
      setResult(res);
      invalidateLearningCaches();
      refreshBootstrap();
      onRefresh();
      if (res.passed && !isPreview) {
        onPassed();
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : '保存失败，请稍后重试');
    } finally {
      setBusy(false);
    }
  };

  const liveScore = locked
    ? 4 * (locked.choice_correct ? 1 : 0) + 2 * marks.filter((m) => m === 'hit').length
    : 0;
  const liveUncertain = marks.filter((m) => m === 'uncertain').length;
  const livePassed = Boolean(locked && locked.choice_correct && marks[0] === 'hit' && liveScore >= 8);

  const calibrationMessage = (cal: string, unc: number) => {
    if (cal === 'overconfident') {
      return '锁定前把握较高，但本次仍有未达标或证据不足项——建议先对照下方具体证据，再自主决定立即重练或继续下一题。';
    }
    if (cal === 'underconfident') {
      return '锁定前把握偏低，但实际作答达到本题要求——你的判断依据比自己预估的更扎实。';
    }
    if (cal === 'calibrated') {
      return '自我把握与本次实测结果一致，校准良好。';
    }
    if (unc > 0) {
      return `本次有 ${unc} 项标为「不确定（证据不足）」，系统已单独记录为待复核，未按通过计分。`;
    }
    return '';
  };

  return (
    <div className="space-y-3.5">
      {/* Phase Banner */}
      {isPreview && (
        <div className="rounded-xl border border-[#B8DCCB] bg-[#EAF4EE] px-4 py-2.5 text-xs text-[#154A3A]">
          <strong>当日预演模式</strong>（不计入通过数）：独立复测将于{' '}
          {selfCheck.due_at ? new Date(selfCheck.due_at).toLocaleString('zh-CN') : '本节前置题全部通过满 48 小时后'}
          开放，届时更换新材料。
        </div>
      )}
      {isTransfer && (
        <div className="rounded-xl border border-[#1F6852]/40 bg-[#EAF4EE] px-4 py-2.5 text-xs text-[#154A3A]">
          <strong>48 小时异日正式复测</strong>：请独立完成，首答保留在本机。提交前讲义与提示保持锁定。
        </div>
      )}

      {/* Connected 3-Step Visual Stepper */}
      <div className="studio-card grid grid-cols-3 gap-2 rounded-2xl p-2 text-xs">
        {[
          { idx: 1, label: '独立判断与把握度' },
          { idx: 2, label: '对照量规三态核对' },
          { idx: 3, label: '校准反馈与复盘' },
        ].map((s) => (
          <div
            key={s.idx}
            className={`flex items-center justify-center gap-2 rounded-xl px-3 py-2 font-semibold transition-colors ${
              currentStep === s.idx
                ? 'bg-[#1F6852] text-white shadow-2xs'
                : currentStep > s.idx
                  ? 'bg-[#EAF4EE] text-[#154A3A]'
                  : 'text-[#657975]'
            }`}
          >
            <span
              className={`grid h-5 w-5 shrink-0 place-items-center rounded-full text-[11px] font-bold ${
                currentStep === s.idx
                  ? 'bg-white/20 text-white'
                  : currentStep > s.idx
                    ? 'bg-[#1F6852] text-white'
                    : 'bg-[#ECEFED] text-[#657975]'
              }`}
            >
              {currentStep > s.idx ? '✓' : s.idx}
            </span>
            <span className="truncate">{s.label}</span>
          </div>
        ))}
      </div>

      {/* Main Two-Column Grid */}
      <div className="grid gap-4 lg:grid-cols-12">
        {/* Left Pane */}
        <div className="studio-card flex flex-col overflow-hidden rounded-2xl lg:col-span-5">
          <div className="flex gap-1 border-b border-[#122B24]/8 px-2.5 pt-1.5" role="tablist">
            {[
              { id: 'statement', label: '题面', icon: FileText, disabled: false },
              { id: 'lesson', label: examLocked ? '讲义（锁定）' : '讲义', icon: examLocked ? Lock : BookOpen, disabled: examLocked },
              {
                id: 'hints',
                label: examLocked ? '提示（锁定）' : `提示 (${unlockedHints}/${hints.length})`,
                icon: examLocked ? Lock : Lightbulb,
                disabled: examLocked,
              },
            ].map((t) => {
              const Icon = t.icon;
              return (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  disabled={t.disabled}
                  aria-selected={leftTab === t.id}
                  onClick={() => setLeftTab(t.id as typeof leftTab)}
                  className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-45 ${
                    leftTab === t.id
                      ? 'border-[#1F6852] text-[#154A3A]'
                      : 'border-transparent text-[#657975] hover:text-[#152522]'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {t.label}
                </button>
              );
            })}
          </div>

          <div className="p-5">
            {leftTab === 'statement' && (
              <div>
                <h2 className="mb-3 text-lg font-bold tracking-tight text-[#152522]">{title}</h2>
                <MarkdownView content={selfCheck.statement} />
              </div>
            )}
            {leftTab === 'lesson' && !examLocked && <MarkdownView content={lessonMd || '（本节暂无讲解）'} />}
            {leftTab === 'hints' && !examLocked && (
              <div className="space-y-3">
                {hints.length === 0 ? (
                  <p className="text-sm text-[#657975]">本题暂无提示。</p>
                ) : (
                  <>
                    {hints.slice(0, unlockedHints).map((h, i) => (
                      <div key={i} className="rounded-xl border border-[#122B24]/10 bg-[#F9FBFA] p-3 text-sm">
                        <strong className="text-[#154A3A]">提示 {i + 1}：</strong>
                        {h}
                      </div>
                    ))}
                    {unlockedHints < hints.length && (
                      <button
                        type="button"
                        onClick={() => setUnlockedHints((n) => n + 1)}
                        className="rounded-xl border border-[#1F6852]/40 px-3.5 py-2 text-xs font-semibold text-[#154A3A] hover:bg-[#EAF4EE]"
                      >
                        解锁第 {unlockedHints + 1} 条提示（共 {hints.length} 条）
                      </button>
                    )}
                  </>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Right Pane */}
        <div className="studio-card rounded-2xl p-5 lg:col-span-7">
          {bootstrap?.public_deploy ? (
            <p className="text-sm text-[#657975]">公开模式仅展示本机试学题面。</p>
          ) : (
            <div className="space-y-4">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <h3 className="text-base font-bold text-[#152522]">你的判断与自核</h3>
                  <p className="text-xs text-[#657975]">选项由本机核对，解释由你对照证据逐项三态核对；全程离线不发模型。</p>
                </div>
                {selfCheck.first_answer && (
                  <button
                    type="button"
                    onClick={() => setShowFirst((v) => !v)}
                    className="inline-flex items-center gap-1 rounded-lg border border-[#122B24]/12 px-2.5 py-1 text-xs font-medium text-[#657975] hover:bg-[#F5F7F6]"
                  >
                    {showFirst ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                    {showFirst ? '隐藏首答' : '查看本机首答'}
                  </button>
                )}
              </div>

              {showFirst && selfCheck.first_answer && (
                <div className="rounded-xl border border-[#122B24]/10 bg-[#F9FBFA] p-3.5 text-xs space-y-1">
                  <div className="font-semibold text-[#154A3A]">
                    本机首答 · {selfCheck.options[selfCheck.first_answer.choice] || ''}
                  </div>
                  <div className="whitespace-pre-wrap text-[#152522]">{selfCheck.first_answer.reason}</div>
                  {selfCheck.first_answer.evidence_quote && (
                    <div className="text-[#657975]">摘录证据：{selfCheck.first_answer.evidence_quote}</div>
                  )}
                  {selfCheck.first_result && (
                    <div className="pt-1 font-medium text-[#154A3A]">{selfCheck.first_result.feedback}</div>
                  )}
                </div>
              )}

              {error && (
                <div className="rounded-xl border border-[#F2C7CC] bg-[#FFF5F5] px-3.5 py-2.5 text-xs text-[#9D2E3C]">
                  {error}
                </div>
              )}

              {/* STEP 1 */}
              {!locked && (
                <div className="space-y-4">
                  <div className="space-y-2">
                    <div className="text-xs font-bold text-[#152522]">1. 选择一项</div>
                    <div className="grid gap-2">
                      {selfCheck.options.map((opt, idx) => {
                        const selected = choice === idx;
                        return (
                          <button
                            key={opt}
                            type="button"
                            onClick={() => setChoice(idx)}
                            className={`flex w-full items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 text-left text-sm transition-all ${
                              selected
                                ? 'border-[#1F6852] bg-[#EAF4EE]/80 font-semibold text-[#154A3A]'
                                : 'border-[#122B24]/10 bg-white text-[#152522] hover:border-[#1F6852]/35 hover:bg-[#F9FBFA]'
                            }`}
                          >
                            <span className="flex items-center gap-2.5">
                              <span
                                className={`grid h-6 w-6 shrink-0 place-items-center rounded-lg font-mono text-xs font-bold ${
                                  selected ? 'bg-[#1F6852] text-white' : 'bg-[#F2F5F3] text-[#657975]'
                                }`}
                              >
                                {OPTION_KEYS[idx] || idx + 1}
                              </span>
                              <span>{opt}</span>
                            </span>
                            {selected && <CheckCircle2 className="h-4 w-4 shrink-0 text-[#1F6852]" />}
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    <label className="block text-xs font-bold text-[#152522]">2. 写下判断依据或验收步骤</label>
                    <textarea
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                      rows={4}
                      placeholder="你依据哪条记录或原文？换一种输入时，你预期发生什么？"
                      className="w-full rounded-xl border border-[#122B24]/15 bg-[#FAFDFB] p-3 text-sm leading-6 focus:border-[#1F6852] focus:outline-none"
                    />
                  </div>

                  <div className="space-y-1.5">
                    <label className="block text-xs font-semibold text-[#657975]">
                      3. 关键原文 / 记录摘录（选填，用于 GPV 证据锚定）
                    </label>
                    <input
                      type="text"
                      value={evidenceQuote}
                      onChange={(e) => setEvidenceQuote(e.target.value)}
                      placeholder="例如：摘录答卷原句或关键字段值…"
                      className="w-full rounded-xl border border-[#122B24]/12 px-3 py-2 text-sm focus:border-[#1F6852] focus:outline-none"
                    />
                  </div>

                  <div className="space-y-1.5">
                    <div className="text-xs font-semibold text-[#657975]">
                      4. 看参考答案前，我有几成把握？（Meta-R1 校准，选填）
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {CONFIDENCE_OPTIONS.map((c) => (
                        <button
                          key={c.key}
                          type="button"
                          onClick={() => setConfidence(c.key)}
                          className={`rounded-full border px-3 py-1.5 text-xs font-semibold transition-colors ${
                            confidence === c.key
                              ? 'border-[#1F6852] bg-[#1F6852] text-white'
                              : 'border-[#122B24]/12 bg-white text-[#657975] hover:bg-[#EAF4EE]'
                          }`}
                        >
                          {c.label}
                        </button>
                      ))}
                    </div>
                  </div>

                  <button
                    type="button"
                    disabled={busy}
                    onClick={handleLock}
                    className="inline-flex items-center gap-2 rounded-xl bg-[#1F6852] px-5 py-2.5 text-sm font-semibold text-white shadow-xs hover:bg-[#154A3A] disabled:opacity-60"
                  >
                    <Lock className="h-4 w-4" />
                    锁定回答并对照量规核对
                  </button>
                </div>
              )}

              {/* STEP 2 & STEP 3 */}
              {locked && (
                <div className="space-y-4">
                  <div className="rounded-xl border border-[#122B24]/10 bg-[#F9FBFA] p-4 space-y-2 text-sm">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-bold text-[#152522]">已锁定的回答</span>
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                          locked.choice_correct
                            ? 'bg-[#EAF4EE] text-[#126B57]'
                            : 'bg-[#FFF0F1] text-[#C83E4D]'
                        }`}
                      >
                        {locked.choice_correct ? '选项正确 · 4 分' : '选项有误 · 0 分'}
                      </span>
                    </div>
                    <div className="font-medium text-[#154A3A]">
                      {selfCheck.options[Number(locked.answer.choice)]}
                    </div>
                    <div className="whitespace-pre-wrap text-[#152522]">{String(locked.answer.reason || '')}</div>
                    {Boolean(locked.answer.evidence_quote) && (
                      <div className="text-xs text-[#657975]">
                        证据摘录：{String(locked.answer.evidence_quote)}
                      </div>
                    )}
                  </div>

                  <div className="rounded-xl border border-[#B8DCCB] bg-[#F4FAF6] p-4">
                    <div className="mb-1 text-xs font-bold text-[#154A3A]">参考解答与评分依据</div>
                    <MarkdownView content={locked.reference_answer} />
                  </div>

                  <div className="space-y-2.5">
                    <div className="text-xs text-[#657975]">
                      对照你刚才写出的原文逐项三态核对（每项「已写到」计 2 分；证据不足请选「不确定」，不按通过计分）。
                    </div>
                    {locked.rubric.map((label, idx) => (
                      <div
                        key={idx}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#122B24]/10 px-3.5 py-2.5"
                      >
                        <div className="text-sm text-[#152522]">
                          {idx === 0 && (
                            <span className="mr-1.5 rounded-md bg-[#EAF4EE] px-1.5 py-0.5 text-[11px] font-bold text-[#154A3A]">
                              关键项
                            </span>
                          )}
                          {label}
                        </div>
                        <div className="inline-flex rounded-xl bg-[#F2F5F3] p-0.5">
                          {RUBRIC_STATES.map((st) => (
                            <button
                              key={st.key}
                              type="button"
                              disabled={Boolean(result)}
                              onClick={() =>
                                setMarks((prev) => prev.map((v, i) => (i === idx ? st.key : v)))
                              }
                              className={`rounded-lg px-2.5 py-1 text-xs font-semibold transition-colors ${
                                marks[idx] === st.key
                                  ? st.key === 'hit'
                                    ? 'bg-[#1F6852] text-white shadow-2xs'
                                    : st.key === 'uncertain'
                                      ? 'bg-[#FFF5DC] text-[#7A4D0B] shadow-2xs'
                                      : 'bg-[#FFE8EA] text-[#9D2E3C] shadow-2xs'
                                  : 'text-[#657975] hover:text-[#152522]'
                              }`}
                            >
                              {st.label}
                            </button>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>

                  {!result ? (
                    <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                      <div className="text-xs text-[#657975] tabular-nums">
                        实时自评：<strong className="text-[#154A3A]">{liveScore}/10</strong> ·{' '}
                        {livePassed ? '符合本题通过标准' : '仍需补充或复核'}
                        {liveUncertain > 0 ? ` · 不确定 ${liveUncertain} 项` : ''}
                      </div>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={handleSubmit}
                        className="rounded-xl bg-[#1F6852] px-5 py-2.5 text-sm font-semibold text-white shadow-xs hover:bg-[#154A3A] disabled:opacity-60"
                      >
                        {isPreview ? '查看预演结果' : '保存自评结果'}
                      </button>
                    </div>
                  ) : (
                    <div className="space-y-3">
                      <div
                        className={`rounded-xl border p-4 text-sm ${
                          result.passed
                            ? 'border-[#BEE4D9] bg-[#F0F9F6] text-[#126B57]'
                            : 'border-[#F0D7A2] bg-[#FFF8E8] text-[#7A4D0B]'
                        }`}
                      >
                        <div className="flex items-center gap-2 font-bold">
                          {result.passed ? (
                            <CheckCircle2 className="h-4 w-4" />
                          ) : result.uncertain_count > 0 ? (
                            <HelpCircle className="h-4 w-4" />
                          ) : (
                            <AlertCircle className="h-4 w-4" />
                          )}
                          <span>{result.feedback}</span>
                        </div>
                        {calibrationMessage(result.calibration, result.uncertain_count) && (
                          <p className="mt-2 text-xs leading-5">
                            <strong>校准提示：</strong>
                            {calibrationMessage(result.calibration, result.uncertain_count)}
                          </p>
                        )}
                      </div>

                      <button
                        type="button"
                        onClick={() => {
                          setLocked(null);
                          setResult(null);
                          setMarks(['miss', 'miss', 'miss']);
                          openedAtRef.current = Date.now();
                        }}
                        className="inline-flex items-center gap-1.5 rounded-xl border border-[#122B24]/15 px-3.5 py-2 text-xs font-semibold text-[#152522] hover:bg-[#EAF4EE]"
                      >
                        <RotateCcw className="h-3.5 w-3.5" />
                        重新作答
                      </button>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
