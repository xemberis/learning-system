import { Suspense, lazy, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { Panel, PanelGroup, PanelResizeHandle } from 'react-resizable-panels';
import { diffLines } from 'diff';
import {
  ArrowLeft,
  ArrowRight,
  Play,
  TerminalSquare,
  RotateCcw,
  Save,
  Sparkles,
  SkipForward,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  ThumbsUp,
  ThumbsDown,
  Send,
  Loader2,
  Trash2,
  Undo2,
  ChevronRight,
  ChevronLeft,
  ListTree,
  X,
  Search,
  FileText,
  BookOpen,
  Lightbulb,
  Terminal,
  MessageSquare,
  History,
  Sun,
  Moon,
  Copy,
  Check,
  Maximize2,
  Minimize2,
  Database,
} from 'lucide-react';
import { api, ApiError, problemUrl } from '../lib/api';
import { invalidateLearningCaches, useCachedQuery } from '../lib/cache';
import { useDialogA11y } from '../lib/useDialogA11y';
import { useApp } from '../context/AppContext';
import { CourseBadge } from '../components/BrandIcons';
import { MarkdownView } from '../components/MarkdownView';
import { PracticeSkeleton } from '../components/Skeleton';
import { SqlTableView } from '../components/SqlTableView';
import { SelfCheckWorkspace } from './SelfCheckWorkspace';
import type { JudgeResponse, RunResponse } from '../types';

const LazyCodeEditor = lazy(() => import('../components/CodeEditor'));

interface TopicNavItem {
  slug: string;
  title: string;
  problems: Array<{
    id: string;
    title: string;
    judge_mode: string;
    status: string;
    has_draft?: boolean;
  }>;
}

interface SqlTableSchema {
  name: string;
  columns: string[];
}

interface ProblemDetailData {
  lang: string;
  lang_meta: { name: string; icon: string; tagline: string };
  topic: {
    slug: string;
    title: string;
    lesson_md: string;
    problems: Array<{ id: string; title: string; judge_mode: string; status: string }>;
  };
  problem: {
    id: string;
    title: string;
    topic: string;
    difficulty: number;
    tags: string[];
    statement: string;
    starter_code: string;
    setup_sql: string | null;
    sql_tables?: SqlTableSchema[];
    sample_stdin?: string | null;
    multi_row_sql: boolean;
    sql_requires_order: boolean;
    hints: string[];
    judge_mode: 'run' | 'ai_open' | 'self_check';
    rubric: string | null;
    is_pilot: boolean;
    has_reference_answer: boolean;
    reference_answer: string | null;
  };
  status: string;
  consecutive_failures: number;
  diagnostic: { state: string; evidence: string[]; action_hint: string };
  draft: { code: string; saved_at: string } | null;
  attempt_count: number;
  self_check: {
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
  } | null;
}

interface HistoryRow {
  id: number;
  ts: string;
  passed: boolean;
}

interface ChatItem {
  id: string;
  role: 'user' | 'ai';
  text: string;
  error?: boolean;
}

const CONFIDENCE_PILLS = [
  { key: 'unknown', label: '不评估' },
  { key: 'low', label: '低' },
  { key: 'medium', label: '中' },
  { key: 'high', label: '高' },
] as const;

function autosaveKey(lang: string, pid: string) {
  return `ls_autosave::${lang}::${pid}`;
}

export function PracticePage() {
  const { lang = 'python', '*': rawPid = '' } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const {
    bootstrap,
    effectiveOffline,
    rememberPending,
    refreshBootstrap,
    zenMode,
    setZenMode,
    editorTheme,
    setEditorTheme,
    toast,
  } = useApp();

  const problemId = rawPid;
  const returnTo = searchParams.get('return_to');
  const milestoneId = searchParams.get('milestone');
  const pathId = searchParams.get('path');
  const reviewQueue = searchParams.get('queue') as 'due' | 'wrong' | 'mixed' | null;
  const reviewScope = searchParams.get('scope');
  const reviewLane = searchParams.get('lane');
  const reviewTopic = searchParams.get('topic');
  const reviewQuery = searchParams.get('q') || '';

  const encodedPid = useMemo(() => problemId.split('/').map(encodeURIComponent).join('/'), [problemId]);
  const topicsUrl = `/api/courses/${encodeURIComponent(lang)}/topics`;
  const probUrl = `/api/problems/${encodeURIComponent(lang)}/${encodedPid}`;

  const { data: courseRes } = useCachedQuery<{ topics: TopicNavItem[] }>(topicsUrl, { staleMs: 60000 });
  const {
    data: detail,
    loading,
    error: loadError,
    refresh: refreshDetail,
  } = useCachedQuery<ProblemDetailData>(probUrl, { staleMs: 10000 });

  const topics = courseRes?.topics || [];
  const [actionError, setActionError] = useState('');

  // Slide-over Problem Drawer
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerQuery, setDrawerQuery] = useState('');
  const drawerRef = useRef<HTMLDivElement | null>(null);
  useDialogA11y(drawerOpen, drawerRef, setDrawerOpen);

  // Font size persisted in localStorage
  const [fontSize, setFontSize] = useState<number>(() => {
    try {
      const n = Number(localStorage.getItem('ls_editor_font'));
      return n >= 12 && n <= 18 ? n : 14;
    } catch {
      return 14;
    }
  });

  useEffect(() => {
    try {
      localStorage.setItem('ls_editor_font', String(fontSize));
    } catch {
      /* ignore */
    }
  }, [fontSize]);

  // Variant state
  const [variant, setVariant] = useState<Record<string, unknown> | null>(null);
  const [variantBusy, setVariantBusy] = useState(false);

  // Editor & Tabs state
  const [code, setCode] = useState('');
  const [autoRecovered, setAutoRecovered] = useState(false);
  const [leftTab, setLeftTab] = useState<'statement' | 'lesson' | 'hints'>('statement');
  const [rightTab, setRightTab] = useState<'result' | 'chat' | 'history'>('result');
  const [unlockedHints, setUnlockedHints] = useState(0);
  const [lessonOpened, setLessonOpened] = useState(false);
  const [confidence, setConfidence] = useState<string>('unknown');
  const openedAtRef = useRef<number>(Date.now());
  const lastBoundPidRef = useRef<string>('');

  // Sandbox Run vs Official Judge state
  const [running, setRunning] = useState(false);
  const [runRes, setRunRes] = useState<RunResponse | null>(null);
  const [customStdin, setCustomStdin] = useState('');
  const [showStdinBox, setShowStdinBox] = useState(false);

  const [judging, setJudging] = useState(false);
  const [result, setResult] = useState<JudgeResponse | null>(null);
  const [activeOutputMode, setActiveOutputMode] = useState<'run' | 'judge' | null>(null);
  const [submittedCode, setSubmittedCode] = useState<string | null>(null);
  const [activeErrorLine, setActiveErrorLine] = useState<number | null>(null);
  const [fbVerified, setFbVerified] = useState<boolean | null>(null);
  const [showRef, setShowRef] = useState(false);
  const [showStderr, setShowStderr] = useState(false);
  const [copiedOut, setCopiedOut] = useState(false);

  // Draft & History state
  const [draftInfo, setDraftInfo] = useState<{ code: string; saved_at: string } | null>(null);
  const [undoBackup, setUndoBackup] = useState<string | null>(null);
  const [historyRows, setHistoryRows] = useState<HistoryRow[]>([]);
  const [historyFilter, setHistoryFilter] = useState<'all' | 'pass' | 'fail'>('all');
  const [selectedHistId, setSelectedHistId] = useState<number | null>(null);
  const [histDetail, setHistDetail] = useState<{ code: string; feedback: string } | null>(null);
  const [showDiff, setShowDiff] = useState(true);

  // Chat state
  const [chatHistory, setChatHistory] = useState<ChatItem[]>([]);
  const [chatInput, setChatInput] = useState('');
  const [chatBusy, setChatBusy] = useState(false);
  const [chatSlowWait, setChatSlowWait] = useState(false);
  const [chatUnread, setChatUnread] = useState(false);
  const chatReqSeqRef = useRef(0);
  const chatIdRef = useRef(1);
  const chatScrollRef = useRef<HTMLDivElement | null>(null);
  const rightTabRef = useRef(rightTab);

  useEffect(() => {
    rightTabRef.current = rightTab;
    if (rightTab === 'chat') {
      setChatUnread(false);
    }
  }, [rightTab]);

  useEffect(() => {
    if (!chatBusy) {
      setChatSlowWait(false);
      return;
    }
    const timer = setTimeout(() => setChatSlowWait(true), 5000);
    return () => {
      clearTimeout(timer);
      setChatSlowWait(false);
    };
  }, [chatBusy]);

  useEffect(() => {
    if (rightTab !== 'chat') return;
    const el = chatScrollRef.current;
    if (!el) return;
    const prefersReduced =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    const raf = requestAnimationFrame(() => {
      el.scrollTo({
        top: el.scrollHeight,
        behavior: prefersReduced ? 'auto' : 'smooth',
      });
    });
    return () => cancelAnimationFrame(raf);
  }, [rightTab, chatHistory.length, chatBusy, chatSlowWait]);

  // Review skip popover
  const [skipOpen, setSkipOpen] = useState(false);
  const skipRef = useRef<HTMLDivElement | null>(null);
  const [nextReview, setNextReview] = useState<{
    lang: string;
    topic_slug: string;
    problem_id: string;
    title: string;
    lane: string;
  } | null>(null);

  // Responsive check
  const [isMobile, setIsMobile] = useState(() => (typeof window !== 'undefined' ? window.innerWidth < 900 : false));
  useEffect(() => {
    const onResize = () => setIsMobile(window.innerWidth < 900);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  // Page shortcuts only run when no modal drawer is handling the keyboard.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (skipOpen) {
          setSkipOpen(false);
          return;
        }
        if (zenMode) {
          setZenMode(false);
          return;
        }
      }
      const el = e.target as HTMLElement | null;
      const typing =
        el &&
        (el.tagName === 'INPUT' ||
          el.tagName === 'TEXTAREA' ||
          el.isContentEditable ||
          Boolean(el.closest?.('.cm-editor')));
      if (!typing && !e.ctrlKey && !e.metaKey && !e.altKey && e.key.toLowerCase() === 'z') {
        e.preventDefault();
        setZenMode(!zenMode);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [skipOpen, zenMode, setZenMode]);

  useEffect(() => {
    if (!skipOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      if (skipRef.current && !skipRef.current.contains(e.target as Node)) {
        setSkipOpen(false);
      }
    };
    window.addEventListener('mousedown', onPointerDown);
    return () => window.removeEventListener('mousedown', onPointerDown);
  }, [skipOpen]);

  // Bind problem + recover local autosave draft if present
  useEffect(() => {
    if (!detail || detail.problem.id !== problemId) return;
    if (lastBoundPidRef.current === detail.problem.id) return;
    lastBoundPidRef.current = detail.problem.id;

    const starter = detail.problem.starter_code || '';
    let initialCode = starter;
    let recovered = false;
    try {
      const saved = localStorage.getItem(autosaveKey(lang, problemId));
      if (saved && saved.trim() && saved !== starter) {
        initialCode = saved;
        recovered = true;
      }
    } catch {
      /* ignore */
    }

    setDraftInfo(detail.draft);
    setCode(initialCode);
    setAutoRecovered(recovered);
    setCustomStdin(detail.problem.sample_stdin ?? '');
    setShowStdinBox(false);
    setVariant(null);
    setRunRes(null);
    setResult(null);
    setActiveOutputMode(null);
    setActiveErrorLine(null);
    setSubmittedCode(null);
    setFbVerified(null);
    setShowRef(false);
    setShowStderr(false);
    setUnlockedHints(0);
    setConfidence('unknown');
    setUndoBackup(null);
    setActionError('');
    chatReqSeqRef.current += 1;
    setChatHistory([]);
    setChatInput('');
    setChatBusy(false);
    setChatSlowWait(false);
    setChatUnread(false);
    setNextReview(null);
    setLeftTab(searchParams.get('open_lesson') === '1' ? 'lesson' : 'statement');
    setLessonOpened(searchParams.get('open_lesson') === '1');
    setRightTab('result');
    openedAtRef.current = Date.now();
  }, [detail, lang, problemId, searchParams]);

  // Only edits create pending writes. Binding a different problem or refreshing
  // its metadata must never enqueue the previous editor contents.
  const draftVisit = useRef(0);
  const draftRevision = useRef(0);
  const pendingDraft = useRef<{ key: string; value: string | null; timer: number } | null>(null);
  const flushDraft = useCallback(() => {
    const pending = pendingDraft.current;
    if (!pending) return;
    window.clearTimeout(pending.timer);
    pendingDraft.current = null;
    try {
      if (pending.value === null) localStorage.removeItem(pending.key);
      else localStorage.setItem(pending.key, pending.value);
    } catch {
      /* Storage may be unavailable. */
    }
  }, []);

  useLayoutEffect(() => {
    setJudging(false);
    const onVisibility = () => {
      if (document.visibilityState === 'hidden') flushDraft();
    };
    window.addEventListener('pagehide', flushDraft);
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      draftVisit.current++;
      window.removeEventListener('pagehide', flushDraft);
      document.removeEventListener('visibilitychange', onVisibility);
      flushDraft();
    };
  }, [lang, problemId, flushDraft]);

  const editCode = (value: string) => {
    if (value === code) return;
    setCode(value);
    if (!detail || variant || detail.problem.id !== problemId) return;
    draftRevision.current++;
    if (pendingDraft.current) window.clearTimeout(pendingDraft.current.timer);
    pendingDraft.current = {
      key: autosaveKey(lang, problemId),
      value: value && value !== (detail.problem.starter_code || '') ? value : null,
      timer: window.setTimeout(flushDraft, 400),
    };
  };

  const clearAutosave = useCallback(() => {
    if (pendingDraft.current) window.clearTimeout(pendingDraft.current.timer);
    pendingDraft.current = null;
    try {
      localStorage.removeItem(autosaveKey(lang, problemId));
    } catch {
      /* Storage may be unavailable. */
    }
  }, [lang, problemId]);

  const loadHistory = useCallback(async () => {
    if (!detail || bootstrap?.public_deploy) return;
    const passedParam = historyFilter === 'all' ? '' : `&passed=${historyFilter === 'pass' ? 'true' : 'false'}`;
    try {
      const res = await api.get<{ items: HistoryRow[] }>(
        `/api/practice/history?lang=${encodeURIComponent(lang)}&problem_id=${encodeURIComponent(problemId)}${passedParam}`,
      );
      setHistoryRows(res.items || []);
      if (res.items?.[0]) {
        setSelectedHistId(res.items[0].id);
      } else {
        setSelectedHistId(null);
        setHistDetail(null);
      }
    } catch {
      /* ignore */
    }
  }, [detail, bootstrap?.public_deploy, historyFilter, lang, problemId]);

  useEffect(() => {
    if (rightTab === 'history') {
      loadHistory();
    }
  }, [rightTab, loadHistory]);

  useEffect(() => {
    if (!selectedHistId || bootstrap?.public_deploy) return;
    api
      .get<{ code: string; feedback: string }>(
        `/api/practice/history/${selectedHistId}?lang=${encodeURIComponent(lang)}&problem_id=${encodeURIComponent(problemId)}`,
      )
      .then(setHistDetail)
      .catch(() => setHistDetail(null));
  }, [selectedHistId, lang, problemId, bootstrap?.public_deploy]);

  const isPilot = Boolean(detail?.problem.is_pilot);
  const pauseAi = isPilot || effectiveOffline;
  const activeProblem = variant
    ? {
        id: String(variant.id || `AI_VARIANT::${problemId}`),
        title: String(variant.title || ''),
        statement: String(variant.statement || ''),
        starter_code: String(variant.starter_code || ''),
        hints: (variant.hints as string[]) || [],
        judge_mode: detail?.problem.judge_mode || 'run',
        setup_sql: detail?.problem.setup_sql || null,
        sql_tables: detail?.problem.sql_tables || [],
        sql_requires_order: variant.sql_requires_order === true,
      }
    : detail?.problem;

  const isOpen = activeProblem?.judge_mode === 'ai_open';

  // Sandbox Test Run (Zero DB writes, zero attempt/mistake pollution!)
  const handleRun = useCallback(async () => {
    if (!detail || !activeProblem || isOpen || running || bootstrap?.public_deploy) return;
    setRunning(true);
    setRightTab('result');
    setActiveOutputMode('run');
    setActionError('');
    setActiveErrorLine(null);
    try {
      const res = await api.post<RunResponse>('/api/practice/run', {
        lang,
        problem_id: problemId,
        code,
        stdin: showStdinBox ? customStdin : null,
        is_variant: Boolean(variant),
        variant_problem: variant,
      });
      setRunRes(res);
      if (!res.ok && res.error_line) {
        setActiveErrorLine(res.error_line);
      }
    } catch (e) {
      setActionError(e instanceof Error ? e.message : '试运行失败');
    } finally {
      setRunning(false);
    }
  }, [detail, activeProblem, isOpen, running, bootstrap?.public_deploy, lang, problemId, code, showStdinBox, customStdin, variant]);

  const fetchNextReview = useCallback(async () => {
    if (!reviewQueue) return null;
    const qs = new URLSearchParams({
      queue: reviewQueue,
      current_lang: lang,
      current_pid: problemId,
      pause_ai: String(pauseAi),
    });
    if (reviewScope) qs.set('scope', reviewScope);
    if (reviewLane) qs.set('lane', reviewLane);
    if (reviewTopic) qs.set('topic_slug', reviewTopic);
    if (reviewQuery) qs.set('query', reviewQuery);
    const { next } = await api.get<{ next: typeof nextReview }>(`/api/mistakes/next?${qs.toString()}`);
    return next;
  }, [lang, problemId, pauseAi, reviewQueue, reviewScope, reviewLane, reviewTopic, reviewQuery]);

  const reviewUrl = useCallback((item: NonNullable<typeof nextReview>) => problemUrl(item.lang, item.problem_id, {
    queue: reviewQueue || undefined,
    scope: reviewScope,
    lane: item.lane,
    topic: reviewTopic,
    q: reviewQuery || undefined,
  }), [reviewQueue, reviewScope, reviewTopic, reviewQuery]);

  const getReviewContinuation = useCallback(async () => {
    const item = await fetchNextReview();
    return item ? { title: item.title, href: reviewUrl(item) } : null;
  }, [fetchNextReview, reviewUrl]);

  // Official Submit & Judge
  const handleJudge = useCallback(async () => {
    if (!detail || detail.problem.id !== problemId || !activeProblem || judging) return;
    if (pauseAi && isOpen) return;
    const visit = draftVisit.current;
    const revision = draftRevision.current;
    setJudging(true);
    setRightTab('result');
    setActiveOutputMode('judge');
    setFbVerified(null);
    setActionError('');
    setActiveErrorLine(null);
    try {
      const durationSec = Math.max(0, Math.round((Date.now() - openedAtRef.current) / 1000));
      const res = await api.post<JudgeResponse>('/api/practice/judge', {
        lang,
        problem_id: problemId,
        code,
        pause_ai: pauseAi,
        is_variant: Boolean(variant),
        variant_problem: variant,
        confidence,
        duration_sec: durationSec,
        hints_viewed: unlockedHints,
        lesson_opened: lessonOpened,
        is_review_queue: Boolean(reviewQueue),
      });
      // Persist and refresh the submitted attempt even if its page is gone.
      if (res.pending_save) {
        rememberPending({ ...res.pending_save, title: activeProblem.title });
      }
      invalidateLearningCaches();
      refreshBootstrap();
      if (visit !== draftVisit.current) return;

      setResult(res);
      if (!res.passed && res.error_line) {
        setActiveErrorLine(res.error_line);
      }
      if (!res.retryable) {
        setSubmittedCode(code);
      }
      if (res.pending_save) {
        toast('判定已完成，进度待补存', 'info');
      } else if (res.history_only) {
        toast('判定已记入作答历史，当前进度未变', 'info');
      } else if (res.passed && !variant) {
        if (revision === draftRevision.current) {
          clearAutosave();
          setAutoRecovered(false);
        }
        toast('通过！进度已保存', 'success');
      }
      if (res.passed && reviewQueue && !variant && !res.pending_save && !res.history_only) {
        fetchNextReview()
          .then((next) => {
            if (visit === draftVisit.current) setNextReview(next);
          })
          .catch(() => {});
      }
    } catch (e) {
      if (visit === draftVisit.current) setActionError(e instanceof Error ? e.message : '判题请求失败');
    } finally {
      if (visit === draftVisit.current) setJudging(false);
    }
  }, [
    detail,
    activeProblem,
    judging,
    pauseAi,
    isOpen,
    lang,
    problemId,
    code,
    variant,
    confidence,
    unlockedHints,
    lessonOpened,
    reviewQueue,
    fetchNextReview,
    clearAutosave,
    rememberPending,
    refreshBootstrap,
    toast,
  ]);

  const handleSaveDraft = useCallback(async () => {
    if (!detail || detail.problem.id !== problemId || variant || bootstrap?.public_deploy || !code.trim()) return;
    const visit = draftVisit.current;
    try {
      const res = await api.post<{ saved_at: string }>('/api/practice/draft', {
        lang,
        problem_id: problemId,
        code,
        expected_code: draftInfo ? draftInfo.code : null,
      });
      invalidateLearningCaches();
      if (visit !== draftVisit.current) return;
      setDraftInfo({ code, saved_at: res.saved_at });
      toast('持久草稿已保存到本机', 'success');
    } catch (e) {
      if (visit === draftVisit.current) toast(e instanceof ApiError ? e.detail : '保存草稿失败', 'error');
    }
  }, [detail, variant, bootstrap?.public_deploy, code, lang, problemId, draftInfo, toast]);

  const handleDeleteDraft = async () => {
    if (!draftInfo || detail?.problem.id !== problemId) return;
    const visit = draftVisit.current;
    try {
      await api.del('/api/practice/draft', {
        lang,
        problem_id: problemId,
        expected_code: draftInfo.code,
      });
      invalidateLearningCaches();
      if (visit !== draftVisit.current) return;
      setDraftInfo(null);
      toast('已删除本机草稿（编辑区内容保留）', 'info');
    } catch (e) {
      if (visit === draftVisit.current) toast(e instanceof ApiError ? e.detail : '删除草稿失败', 'error');
    }
  };

  const handleResetCode = () => {
    setCode(activeProblem?.starter_code || '');
    setResult(null);
    setRunRes(null);
    setActiveOutputMode(null);
    setActiveErrorLine(null);
    setAutoRecovered(false);
    if (!variant) {
      draftRevision.current++;
      clearAutosave();
    }
    toast('已重置为初始模板', 'info');
  };

  const handleVerifyFeedback = async (verified: boolean) => {
    if (!result) return;
    setFbVerified(verified);
    try {
      await api.post('/api/practice/telemetry/feedback-verify', {
        lang,
        problem_id: problemId,
        attempt_id: result.attempt_id,
        source: result.feedback_source,
        verified,
      });
    } catch {
      /* best effort */
    }
  };

  const handleSkip = async (reasonKey: string) => {
    setSkipOpen(false);
    try {
      const res = await api.post<{ next: typeof nextReview }>('/api/practice/telemetry/skip', {
        lang,
        problem_id: problemId,
        queue: reviewQueue || 'wrong',
        reason: reasonKey,
        scope: reviewScope,
        lane: reviewLane,
        topic_slug: reviewTopic,
        query: reviewQuery,
        pause_ai: pauseAi,
      });
      if (res.next) {
        navigate(
          problemUrl(res.next.lang, res.next.problem_id, {
            queue: reviewQueue || 'wrong',
            scope: reviewScope,
            lane: res.next.lane,
            topic: reviewTopic,
            q: reviewQuery || undefined,
          }),
        );
      } else {
        navigate('/mistakes');
      }
    } catch {
      navigate('/mistakes');
    }
  };

  const handleChatSend = async () => {
    if (!detail || !chatInput.trim() || chatBusy || pauseAi) return;
    const q = chatInput.trim();
    const priorHistory = chatHistory
      .filter((m) => !m.error)
      .map(({ role, text }) => ({ role, text }));
    const userMsg: ChatItem = { id: `u-${chatIdRef.current++}`, role: 'user', text: q };
    setChatHistory((prev) => [...prev, userMsg]);
    setChatInput('');
    setChatBusy(true);
    const reqSeq = ++chatReqSeqRef.current;
    try {
      const mode = result ? 'post_submit' : leftTab === 'lesson' ? 'lesson' : 'pre_submit';
      const res = await api.post<{ reply: string }>('/api/practice/chat', {
        mode,
        lang,
        topic_slug: detail.topic.slug,
        problem_id: problemId,
        code,
        passed: Boolean(result?.passed),
        initial_review: result?.ai_feedback || '',
        stdout: result?.stdout || runRes?.stdout || '',
        stderr: result?.stderr || runRes?.stderr || '',
        history: priorHistory,
        question: q,
      });
      if (chatReqSeqRef.current !== reqSeq) return;
      setChatHistory((prev) => [...prev, { id: `a-${chatIdRef.current++}`, role: 'ai', text: res.reply }]);
      if (rightTabRef.current !== 'chat') {
        setChatUnread(true);
      }
    } catch (e) {
      if (chatReqSeqRef.current !== reqSeq) return;
      setChatHistory((prev) => [
        ...prev,
        {
          id: `e-${chatIdRef.current++}`,
          role: 'ai',
          text: e instanceof Error ? e.message : 'AI 暂时不可用，请稍后再问。',
          error: true,
        },
      ]);
      if (rightTabRef.current !== 'chat') {
        setChatUnread(true);
      }
    } finally {
      if (chatReqSeqRef.current === reqSeq) {
        setChatBusy(false);
      }
    }
  };

  const handleGenerateVariant = async () => {
    if (pauseAi || variantBusy) return;
    setVariantBusy(true);
    try {
      const res = await api.post<{ variant: Record<string, unknown> }>('/api/practice/variant', {
        lang,
        problem_id: problemId,
      });
      setVariant(res.variant);
      setCode(String(res.variant.starter_code || ''));
      setResult(null);
      setRunRes(null);
      setSubmittedCode(null);
      setLeftTab('statement');
    } catch (e) {
      toast(e instanceof Error ? e.message : 'AI 出题失败', 'error');
    } finally {
      setVariantBusy(false);
    }
  };

  const handleBack = () => {
    if (returnTo === 'path_detail' && pathId) {
      navigate(`/paths/${pathId}${milestoneId ? `?focus=${milestoneId}` : ''}`);
    } else if (returnTo === 'catalog') {
      navigate('/catalog');
    } else if (returnTo === 'diagnostic') {
      navigate('/diagnostic');
    } else if (reviewQueue) {
      navigate('/mistakes');
    } else {
      navigate('/');
    }
  };

  const copyOutput = (text: string) => {
    navigator.clipboard?.writeText(text).then(() => {
      setCopiedOut(true);
      toast('已复制输出内容', 'info');
      setTimeout(() => setCopiedOut(false), 1500);
    });
  };

  const filteredTopics = useMemo(() => {
    const q = drawerQuery.trim().toLowerCase();
    if (!q) return topics;
    return topics
      .map((t) => ({
        ...t,
        problems: t.problems.filter(
          (p) => p.title.toLowerCase().includes(q) || t.title.toLowerCase().includes(q) || p.id.toLowerCase().includes(q),
        ),
      }))
      .filter((t) => t.problems.length > 0);
  }, [topics, drawerQuery]);

  const currentTopicIdx = detail ? topics.findIndex((t) => t.slug === detail.topic.slug) : -1;
  const currentProbIdx = detail ? detail.topic.problems.findIndex((p) => p.id === detail.problem.id) : -1;
  const nextTopicProblem = detail
    ? detail.topic.problems.find((p, idx) => idx > currentProbIdx && p.status !== 'solved') ||
      detail.topic.problems.find((p, idx) => idx < currentProbIdx && p.status !== 'solved')
    : undefined;

  const goNextProblem = useCallback(() => {
    if (nextReview) {
      navigate(reviewUrl(nextReview));
    } else if (nextTopicProblem) {
      const pathReturn =
        returnTo === 'path_detail' && pathId
          ? { return_to: returnTo, path: pathId, milestone: milestoneId }
          : undefined;
      navigate(problemUrl(lang, nextTopicProblem.id, pathReturn));
    }
  }, [nextReview, nextTopicProblem, navigate, lang, reviewUrl, returnTo, pathId, milestoneId]);

  // Alt+Right shortcut to advance to next problem after passing
  useEffect(() => {
    if (!result?.passed || variant || (!nextReview && !nextTopicProblem)) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.altKey && e.key === 'ArrowRight') {
        e.preventDefault();
        goNextProblem();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [result?.passed, variant, nextReview, nextTopicProblem, goNextProblem]);

  if (loading && !detail) return <PracticeSkeleton />;
  if ((loadError || actionError) && !detail) {
    return (
      <div className="rounded-xl border border-[#F2C7CC] bg-[#FFF5F5] p-5 text-sm text-[#9D2E3C]">
        {loadError || actionError}
      </div>
    );
  }
  if (!detail || !activeProblem) return null;

  const consecFails = result ? result.consecutive_failures : detail.consecutive_failures;
  const alreadyJudged = Boolean(result && !result.retryable && !result.history_only && code === submittedCode);
  const sqlTables = activeProblem.sql_tables || [];

  const leftPaneContent = (
    <div className="studio-card flex h-full flex-col overflow-hidden rounded-xl">
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-[#102821]/8 px-2.5 pt-1.5">
        <div className="flex min-w-0 flex-1 gap-1 overflow-x-auto" role="tablist">
          {[
            { id: 'statement', label: '题面', icon: FileText },
            { id: 'lesson', label: '知识点讲解', icon: BookOpen },
            {
              id: 'hints',
              label: `提示与数据${activeProblem.hints.length ? ` (${unlockedHints}/${activeProblem.hints.length})` : ''}`,
              icon: Lightbulb,
            },
          ].map((t) => {
            const Icon = t.icon;
            return (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={leftTab === t.id}
                onClick={() => {
                  setLeftTab(t.id as typeof leftTab);
                  if (t.id === 'lesson') setLessonOpened(true);
                }}
                className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap border-b-2 px-3 py-2 text-xs font-semibold transition-colors ${
                  leftTab === t.id
                    ? 'border-[#1F6852] text-[#144435]'
                    : 'border-transparent text-[#536863] hover:text-[#13221F]'
                }`}
              >
                <Icon className="h-3.5 w-3.5 shrink-0" />
                {t.label}
              </button>
            );
          })}
        </div>
        {variant && (
          <button
            type="button"
            onClick={() => {
              setVariant(null);
              setCode(detail.problem.starter_code || '');
              setResult(null);
              setRunRes(null);
            }}
            className="mr-1 shrink-0 rounded-lg bg-[#FFF8E8] px-2.5 py-1 text-[11px] font-semibold text-[#7A4D0B] transition-colors hover:bg-[#FCEEC9]"
          >
            回到原题
          </button>
        )}
      </div>

      <div className="custom-scroll flex-1 overflow-y-auto p-5">
        {leftTab === 'statement' && (
          <div className="space-y-4">
            {variant && (
              <div className="rounded-lg border border-[#EAD29B] bg-[#FFF8E8] px-3.5 py-2 text-xs text-[#7A4D0B]">
                <strong>AI 变式题</strong> · 基于原题改编，用于检验迁移，不计入原题进度。
              </div>
            )}
            <div className="flex flex-wrap items-start justify-between gap-2">
              <h1 className="min-w-0 flex-1 break-words text-lg font-bold tracking-tight text-[#13221F]">
                {activeProblem.title}
              </h1>
              <span className="shrink-0 rounded-full bg-[#F0F4F2] px-2.5 py-0.5 text-[11px] font-semibold text-[#3B504B] tabular-nums">
                难度 {detail.problem.difficulty}/5
              </span>
            </div>

            {consecFails >= 2 && (
              <div className="rounded-xl border border-[#F0D7A2] bg-[#FFFDF6] p-3.5 text-xs">
                <div className="font-bold text-[#7A4D0B]">
                  停下来做 10 秒定位（本题连续未通过 {consecFails} 次）
                </div>
                <p className="mt-1 text-[#536863]">
                  先分辨卡点类型，再自主决定下一步（不限制继续尝试）：
                </p>
                <div className="mt-2 flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setLeftTab('lesson');
                      setLessonOpened(true);
                    }}
                    className="btn-tactile inline-flex items-center gap-1 rounded-lg border border-[#102821]/15 bg-white px-2.5 py-1 font-semibold text-[#144435] hover:bg-[#EAF4EE]"
                  >
                    <span>概念还不稳 · 看讲义</span>
                    <ArrowRight className="h-3 w-3 shrink-0" />
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setLeftTab('hints');
                      if (unlockedHints === 0 && activeProblem.hints.length > 0) setUnlockedHints(1);
                    }}
                    className="btn-tactile inline-flex items-center gap-1 rounded-lg border border-[#102821]/15 bg-white px-2.5 py-1 font-semibold text-[#144435] hover:bg-[#EAF4EE]"
                  >
                    <span>边界/格式不明确 · 看分步提示</span>
                    <ArrowRight className="h-3 w-3 shrink-0" />
                  </button>
                </div>
              </div>
            )}

            <MarkdownView content={activeProblem.statement} />

            {/* DataLemur/LeetCode-style SQL Schema Quick-Reference Pills */}
            {sqlTables.length > 0 && (
              <div className="rounded-xl border border-[#102821]/10 bg-[#F8FAF9] p-3.5 space-y-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="inline-flex items-center gap-1.5 font-bold text-[#144435]">
                    <Database className="h-3.5 w-3.5 text-[#1F6852]" />
                    数据表与字段速查
                  </span>
                  <button
                    type="button"
                    onClick={() => setLeftTab('hints')}
                    className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#1F6852] hover:underline"
                  >
                    <span>查看完整建表数据</span>
                    <ArrowRight className="h-3 w-3 shrink-0" />
                  </button>
                </div>
                <div className="space-y-2">
                  {sqlTables.map((tb) => (
                    <div key={tb.name} className="flex flex-wrap items-center gap-1.5 text-xs">
                      <span className="rounded-md bg-[#1F6852] px-2 py-0.5 font-mono text-[11px] font-bold text-white">
                        {tb.name}
                      </span>
                      {tb.columns.map((c) => (
                        <span
                          key={c}
                          className="rounded-md border border-[#102821]/10 bg-white px-1.5 py-0.5 font-mono text-[11px] text-[#435753]"
                        >
                          {c}
                        </span>
                      ))}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {activeProblem.sql_requires_order && (
              <div className="rounded-xl border border-[#102821]/10 bg-[#F8FAF9] px-3.5 py-2 text-xs text-[#536863]">
                请在最外层查询使用 <code>ORDER BY</code> 指定题目要求的顺序。
              </div>
            )}
          </div>
        )}

        {leftTab === 'lesson' && (
          <div className="space-y-4">
            <MarkdownView content={detail.topic.lesson_md || '（本节暂无讲解）'} />
            {!pauseAi && (
              <div className="border-t border-[#102821]/8 pt-3">
                <button
                  type="button"
                  onClick={() => setRightTab('chat')}
                  className="btn-tactile inline-flex items-center gap-1.5 rounded-lg border border-[#1F6852]/30 bg-[#EAF4EE]/60 px-3.5 py-2 text-xs font-semibold text-[#144435] hover:bg-[#EAF4EE]"
                >
                  <MessageSquare className="h-3.5 w-3.5" />
                  <span>对这节讲义有疑问？在右侧「AI 答疑」提问</span>
                  <ArrowRight className="h-3.5 w-3.5 shrink-0" />
                </button>
              </div>
            )}
          </div>
        )}

        {leftTab === 'hints' && (
          <div className="space-y-5">
            {activeProblem.setup_sql && (
              <div>
                <div className="mb-2 text-xs font-bold text-[#144435]">SQL 建表与示例数据</div>
                <pre className="custom-scroll max-h-64 overflow-auto rounded-xl bg-[#101917] p-3 text-xs text-[#E4EFEA]">
                  <code>{activeProblem.setup_sql}</code>
                </pre>
              </div>
            )}

            <div className="space-y-2.5">
              <div className="text-xs font-bold text-[#144435]">渐进式提示（逐条解锁，避免一次剧透）</div>
              {activeProblem.hints.length === 0 ? (
                <p className="text-xs text-[#536863]">本题暂无提示。</p>
              ) : (
                <>
                  {activeProblem.hints.slice(0, unlockedHints).map((h, i) => (
                    <div key={i} className="rounded-xl border border-[#102821]/10 bg-[#F8FAF9] p-3 text-sm">
                      <strong className="text-[#144435]">提示 {i + 1}：</strong>
                      {h}
                    </div>
                  ))}
                  {unlockedHints < activeProblem.hints.length && (
                    <button
                      type="button"
                      onClick={() => setUnlockedHints((n) => n + 1)}
                      className="rounded-xl border border-[#1F6852]/40 bg-white px-3.5 py-2 text-xs font-semibold text-[#144435] hover:bg-[#EAF4EE]"
                    >
                      解锁第 {unlockedHints + 1} 条提示（共 {activeProblem.hints.length} 条）
                    </button>
                  )}
                </>
              )}
            </div>

            {!pauseAi && (
              <div className="border-t border-[#102821]/8 pt-4">
                <div className="mb-2 text-xs font-bold text-[#144435]">同构迁移练习</div>
                <button
                  type="button"
                  disabled={variantBusy}
                  onClick={handleGenerateVariant}
                  className="btn-tactile inline-flex items-center gap-1.5 rounded-lg border border-[#102821]/12 bg-white px-3.5 py-2 text-xs font-semibold text-[#13221F] hover:bg-[#EAF4EE] disabled:opacity-50"
                >
                  {variantBusy ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-[#1F6852]" aria-hidden="true" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5 text-[#1F6852]" aria-hidden="true" />
                  )}
                  <span>{variantBusy ? 'AI 正在出变式题…' : '生成一道 AI 变式题'}</span>
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );

  const rightTopEditor = (
    <div className="studio-card flex h-full flex-col overflow-hidden rounded-xl">
      {/* Editor Toolbar */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[#102821]/8 px-3.5 py-2">
        <div className="flex items-center gap-2">
          <CourseBadge lang={lang} size="xs" />
          <span className="text-xs font-bold text-[#13221F]">
            {isOpen ? '你的开放题回答' : `${detail.lang_meta.name} 编辑器`}
          </span>
          {pauseAi && (
            <span className="rounded-full bg-[#FFF8E8] px-2 py-0.5 text-[10.5px] font-semibold text-[#7A4D0B]">
              {isOpen ? '离线态 · 可存草稿' : '本机判题'}
            </span>
          )}
          {autoRecovered && (
            <span className="rounded-full bg-[#EAF4EE] px-2 py-0.5 text-[10.5px] font-semibold text-[#144435]">
              已恢复本地暂存
            </span>
          )}
        </div>

        {!isOpen && (
          <div className="flex items-center gap-1.5">
            {lang !== 'sql' && (
              <button
                type="button"
                onClick={() => setShowStdinBox((v) => !v)}
                className={`rounded-lg border px-2 py-0.5 text-[11px] font-semibold transition-colors ${
                  showStdinBox
                    ? 'border-[#1F6852] bg-[#EAF4EE] text-[#144435]'
                    : 'border-[#102821]/10 bg-[#F8FAF9] text-[#536863] hover:text-[#13221F]'
                }`}
              >
                自定义输入
              </button>
            )}
            <div className="inline-flex items-center rounded-lg border border-[#102821]/10 bg-[#F8FAF9] p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => setFontSize((s) => Math.max(12, s - 1))}
                className="rounded px-1.5 py-0.5 font-mono text-[#435753] hover:bg-white"
                title="缩小字号"
                aria-label="缩小字号"
              >
                A-
              </button>
              <span className="px-1 font-mono text-[10px] text-[#536863] tabular-nums">{fontSize}</span>
              <button
                type="button"
                onClick={() => setFontSize((s) => Math.min(18, s + 1))}
                className="rounded px-1.5 py-0.5 font-mono text-[#435753] hover:bg-white"
                title="放大字号"
                aria-label="放大字号"
              >
                A+
              </button>
            </div>
            <button
              type="button"
              onClick={() => setEditorTheme(editorTheme === 'dark' ? 'light' : 'dark')}
              title={editorTheme === 'dark' ? '切换浅色编辑器' : '切换深色编辑器'}
              aria-label="切换编辑器明暗主题"
              className="rounded-lg border border-[#102821]/10 bg-[#F8FAF9] p-1 text-[#435753] hover:bg-white hover:text-[#144435]"
            >
              {editorTheme === 'dark' ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
            </button>
          </div>
        )}
      </div>

      {/* Optional Custom Stdin Bar for Sandbox Run */}
      {showStdinBox && !isOpen && lang !== 'sql' && (
        <div className="flex items-start gap-2 border-b border-[#102821]/8 bg-[#F8FAF9] px-3.5 py-2">
          <span className="pt-1 text-[11px] font-semibold text-[#536863] shrink-0">Stdin:</span>
          <textarea
            value={customStdin}
            onChange={(e) => setCustomStdin(e.target.value)}
            rows={2}
            placeholder="输入测试数据（仅用于「试运行」）…"
            className="flex-1 resize-none rounded-lg border border-[#102821]/12 bg-white px-2.5 py-1 font-mono text-xs transition-[border-color,box-shadow] duration-150 focus:border-[#1F6852] focus:outline-none focus:ring-2 focus:ring-[#1F6852]/18"
          />
        </div>
      )}

      {/* Editor Canvas */}
      <div className="min-h-[180px] flex-1 p-2">
        {isOpen ? (
          <textarea
            value={code}
            onChange={(e) => editCode(e.target.value)}
            placeholder="用你自己的话作答，尽量给出具体依据、边界与验收步骤…"
            className="h-full w-full resize-none rounded-lg border border-[#102821]/12 bg-[#FAFDFB] p-3.5 text-sm leading-6 transition-[border-color,box-shadow] duration-150 focus:border-[#1F6852] focus:outline-none focus:ring-2 focus:ring-[#1F6852]/18"
          />
        ) : (
          <Suspense
            fallback={
              <div
                className={`flex h-full items-center justify-center rounded-lg text-xs ${
                  editorTheme === 'light' ? 'bg-[#FAFDFB] text-[#536863]' : 'bg-[#101917] text-[#7DA095]'
                }`}
              >
                正在加载编辑器…
              </div>
            }
          >
            <LazyCodeEditor
              value={code}
              lang={lang}
              onChange={(val) => {
                editCode(val);
                if (activeErrorLine !== null) setActiveErrorLine(null);
              }}
              onRunShortcut={handleRun}
              onSubmitShortcut={handleJudge}
              onSaveDraftShortcut={handleSaveDraft}
              themeMode={editorTheme}
              fontSize={fontSize}
              errorLine={activeErrorLine}
            />
          </Suspense>
        )}
      </div>

      {/* Fixed Primary Action Bar: Run (Ctrl+') + Submit (Ctrl+Enter) */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-[#102821]/8 bg-[#F8FAF9] px-3.5 py-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] font-semibold text-[#536863]">把握度</span>
          {CONFIDENCE_PILLS.map((p) => (
            <button
              key={p.key}
              type="button"
              onClick={() => setConfidence(p.key)}
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold transition-colors ${
                confidence === p.key
                  ? 'bg-[#1F6852] text-white'
                  : 'border border-[#102821]/10 bg-white text-[#536863] hover:bg-[#EAF4EE]'
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {!bootstrap?.public_deploy && !variant && (
            <button
              type="button"
              disabled={!code.trim() || draftInfo?.code === code}
              onClick={handleSaveDraft}
              title="保存持久草稿 (Ctrl+S)"
              className="btn-tactile inline-flex items-center gap-1 rounded-lg border border-[#102821]/12 bg-white px-2.5 py-1.5 text-xs font-semibold text-[#13221F] hover:bg-[#EAF4EE] disabled:opacity-45"
            >
              <Save className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">存草稿</span>
            </button>
          )}
          <button
            type="button"
            onClick={handleResetCode}
            title="重置为初始模板"
            className="btn-tactile inline-flex items-center gap-1 rounded-lg border border-[#102821]/12 bg-white px-2.5 py-1.5 text-xs font-semibold text-[#13221F] hover:bg-[#F0F4F2]"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">重置</span>
          </button>
          {!isOpen && !bootstrap?.public_deploy && (
            <button
              type="button"
              disabled={running || judging}
              aria-busy={running}
              onClick={handleRun}
              title="沙箱试运行，不记错题 (Ctrl+')"
              className="btn-tactile inline-flex items-center gap-1.5 rounded-lg border border-[#1F6852]/40 bg-white px-3 py-1.5 text-xs font-semibold text-[#144435] hover:bg-[#EAF4EE] disabled:opacity-55"
            >
              {running ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin text-[#1F6852]" aria-hidden="true" />
              ) : (
                <TerminalSquare className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              <span>{running ? '运行中…' : '试运行'}</span>
              {!running && (
                <kbd className="hidden rounded bg-[#EAF4EE] px-1 py-0.5 font-mono text-[10px] text-[#144435] xl:inline">
                  Ctrl&apos;
                </kbd>
              )}
            </button>
          )}
          <button
            type="button"
            disabled={judging || alreadyJudged || (pauseAi && isOpen)}
            aria-busy={judging}
            onClick={handleJudge}
            className="btn-tactile inline-flex items-center gap-1.5 rounded-lg bg-[#1F6852] px-4 py-1.5 text-xs font-semibold text-white shadow-xs hover:bg-[#144435] disabled:opacity-55"
          >
            {judging ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <Play className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span>{judging ? '判题中…' : isOpen ? '提交评判' : '提交判题'}</span>
            {!isOpen && !judging && (
              <kbd className="hidden rounded bg-white/15 px-1 py-0.5 font-mono text-[10px] font-medium text-white/90 sm:inline">
                Ctrl↵
              </kbd>
            )}
          </button>
        </div>
      </div>
    </div>
  );

  const rightBottomPanel = (
    <div className="studio-card flex h-full flex-col overflow-hidden rounded-xl">
      {/* Bottom 3 Tabs */}
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-[#102821]/8 px-2.5 pt-1.5">
        <div className="flex min-w-0 flex-1 gap-1 overflow-x-auto" role="tablist">
          {[
            { id: 'result', label: activeOutputMode === 'run' ? '试运行控制台' : '运行结果与反馈', icon: Terminal, hidden: false },
            { id: 'chat', label: 'AI 老师答疑', icon: MessageSquare, hidden: pauseAi },
            {
              id: 'history',
              label: `草稿与历史${draftInfo ? ' · 草稿' : ''}${detail.attempt_count ? ` (${detail.attempt_count})` : ''}`,
              icon: History,
              hidden: Boolean(bootstrap?.public_deploy || variant),
            },
          ]
            .filter((t) => !t.hidden)
            .map((t) => {
              const Icon = t.icon;
              return (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  aria-selected={rightTab === t.id}
                  onClick={() => setRightTab(t.id as typeof rightTab)}
                  className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap border-b-2 px-3 py-2 text-xs font-semibold transition-colors ${
                    rightTab === t.id
                      ? 'border-[#1F6852] text-[#144435]'
                      : 'border-transparent text-[#536863] hover:text-[#13221F]'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5 shrink-0" />
                  {t.label}
                  {t.id === 'chat' && chatBusy && (
                    <span
                      className="chat-live-dot h-1.5 w-1.5 shrink-0 rounded-full bg-[#1F6852]"
                      aria-label="AI 正在思考"
                    />
                  )}
                  {t.id === 'chat' && !chatBusy && chatUnread && (
                    <span
                      className="h-1.5 w-1.5 shrink-0 rounded-full bg-[#138A6E]"
                      aria-label="有新回复"
                    />
                  )}
                </button>
              );
            })}
        </div>

        {/* Quick toggle between Sandbox Run & Judge Result when both exist */}
        {rightTab === 'result' && runRes && result && (
          <div className="mr-1 inline-flex shrink-0 rounded-lg bg-[#EFF3F1] p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setActiveOutputMode('run')}
              className={`whitespace-nowrap rounded-md px-2 py-0.5 font-semibold transition-colors ${
                activeOutputMode === 'run' ? 'bg-white text-[#144435] shadow-2xs' : 'text-[#536863]'
              }`}
            >
              试运行
            </button>
            <button
              type="button"
              onClick={() => setActiveOutputMode('judge')}
              className={`whitespace-nowrap rounded-md px-2 py-0.5 font-semibold transition-colors ${
                activeOutputMode === 'judge' ? 'bg-white text-[#144435] shadow-2xs' : 'text-[#536863]'
              }`}
            >
              判题结果
            </button>
          </div>
        )}
      </div>

      {/* Bottom Body */}
      <div
        className={`min-h-0 flex-1 p-4 ${
          rightTab === 'chat' ? 'flex flex-col overflow-hidden' : 'custom-scroll overflow-y-auto'
        }`}
      >
        {rightTab === 'result' && (
          <div className="space-y-3">
            {(running || judging) && (
              <div
                role="status"
                aria-live="polite"
                className="flex items-center gap-2 rounded-lg border border-[#B8DCCB] bg-[#F4FAF6] px-3.5 py-2 text-xs font-semibold text-[#144435]"
              >
                <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-[#1F6852]" aria-hidden="true" />
                <span>{running ? '正在沙箱试运行…' : '正在提交判题…'}</span>
              </div>
            )}

            {actionError && (
              <div className="rounded-lg border border-[#F2C7CC] bg-[#FFF5F5] px-3.5 py-2 text-xs text-[#9D2E3C]">
                {actionError}
              </div>
            )}

            {/* Empty State */}
            {!activeOutputMode && !running && !judging && (
              <div className="py-8 text-center text-xs text-[#536863]">
                按 <code>Ctrl+&apos;</code> 随时<strong>试运行</strong>调试（不记错题），确认无误后按{' '}
                <code>Ctrl+Enter</code> <strong>提交判题</strong>。
              </div>
            )}

            {/* MODE A: Sandbox Run Output */}
            {activeOutputMode === 'run' && runRes && (
              <div className="space-y-3">
                <div
                  className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3.5 py-2 text-xs ${
                    runRes.ok
                      ? 'border-[#B8DCCB] bg-[#F4FAF6] text-[#144435]'
                      : 'border-[#F2C7CC] bg-[#FFF5F5] text-[#9D2E3C]'
                  }`}
                >
                  <div className="flex items-center gap-2 font-bold">
                    {runRes.ok ? <CheckCircle2 className="h-4 w-4" /> : <XCircle className="h-4 w-4" />}
                    <span>
                      {runRes.ok ? '试运行完成（未计入提交与错题）' : runRes.error_headline || '试运行出错'}
                    </span>
                    {runRes.error_line && (
                      <button
                        type="button"
                        onClick={() => setActiveErrorLine(runRes.error_line)}
                        className="rounded-md bg-[#C83E4D] px-2 py-0.5 text-[11px] font-semibold text-white"
                      >
                        第 {runRes.error_line} 行
                      </button>
                    )}
                  </div>
                  <span className="tabular-nums text-[#536863]">{runRes.elapsed_ms} ms</span>
                </div>

                {runRes.ok && runRes.rows !== null ? (
                  <SqlTableView
                    title="SQL 试运行结果"
                    headers={runRes.headers}
                    rows={runRes.rows}
                    rowCount={runRes.row_count}
                    lowerBound={runRes.row_count_is_lower_bound}
                  />
                ) : runRes.ok ? (
                  <div>
                    <div className="mb-1 flex items-center justify-between text-xs font-semibold text-[#536863]">
                      <span>标准输出 (stdout)</span>
                      {runRes.stdout && (
                        <button
                          type="button"
                          onClick={() => copyOutput(runRes.stdout)}
                          className="inline-flex items-center gap-1 text-[11px] font-medium text-[#1F6852] hover:underline"
                        >
                          {copiedOut ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                          {copiedOut ? '已复制' : '复制'}
                        </button>
                      )}
                    </div>
                    <pre className="custom-scroll max-h-48 overflow-auto rounded-xl bg-[#101917] p-3 font-mono text-xs text-[#E4EFEA]">
                      {runRes.stdout || '(无输出)'}
                    </pre>
                  </div>
                ) : (
                  <div className="space-y-2">
                    {runRes.friendly_hint && (
                      <div className="rounded-xl border border-[#F0D7A2] bg-[#FFFDF6] px-3.5 py-2 text-xs text-[#7A4D0B]">
                        {runRes.friendly_hint}
                      </div>
                    )}
                    <pre className="custom-scroll max-h-44 overflow-auto whitespace-pre-wrap rounded-lg border border-[#C83E4D]/35 bg-[#1C1214] p-3 font-mono text-[11px] text-[#FDE8E8]">
                      {runRes.stderr}
                    </pre>
                  </div>
                )}
              </div>
            )}

            {/* MODE B: Official Judge Result */}
            {activeOutputMode === 'judge' && result && (
              <>
                {result.retryable ? (
                  <div className="flex items-center gap-2 rounded-xl border border-[#F0D7A2] bg-[#FFF8E8] px-4 py-3 text-sm text-[#7A4D0B]">
                    <AlertTriangle className="h-4 w-4 shrink-0" />
                    <span>{result.retry_notice || result.ai_feedback}</span>
                  </div>
                ) : (
                  <div
                    className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border px-4 py-2.5 text-sm ${
                      result.passed
                        ? 'border-[#BEE4D9] bg-[#F0F9F6] text-[#126B57]'
                        : 'border-[#F2C7CC] bg-[#FFF5F5] text-[#9D2E3C]'
                    }`}
                  >
                    <div className="flex flex-wrap items-center gap-2 font-bold">
                      {result.passed ? <CheckCircle2 className="h-4 w-4" /> : <XCircle className="h-4 w-4" />}
                      <span>
                        {result.passed ? '通过！' : result.error_headline || '未通过'}
                        {result.tip ? ` ${result.tip}` : ''}
                      </span>
                      {!result.passed && result.error_line && (
                        <button
                          type="button"
                          onClick={() => setActiveErrorLine(result.error_line ?? null)}
                          className="rounded-md bg-[#C83E4D] px-2 py-0.5 text-[11px] font-semibold text-white"
                        >
                          定位第 {result.error_line} 行
                        </button>
                      )}
                    </div>
                    <div className="flex items-center gap-3 text-xs font-medium tabular-nums">
                      {result.elapsed_ms > 0 && <span>{result.elapsed_ms} ms</span>}
                      {result.test_count > 1 && (
                        <span>
                          测试 {result.passed_count}/{result.test_count} 组
                        </span>
                      )}
                      {result.replayed && <span>（重复提交，沿用上次结果）</span>}
                    </div>
                  </div>
                )}

                {!result.retryable && result.calibration === 'overconfident' && (
                  <div className="rounded-xl border border-[#F0D7A2] bg-[#FFFDF6] px-3.5 py-2 text-xs text-[#7A4D0B]">
                    <strong>校准提示：</strong>提交前把握较高但本次未通过，建议重点核对下方输出差异或漏掉的边界条件。
                  </div>
                )}

                {/* SQL Structured Table Comparison OR Text Output Comparison */}
                {!isOpen && !result.retryable && !result.replayed && (
                  lang === 'sql' && result.actual_rows ? (
                    <div className="grid gap-3 xl:grid-cols-2">
                      {result.passed && result.expected_rows ? (
                        <SqlTableView
                          title="参考结果"
                          headers={result.sql_headers}
                          rows={result.expected_rows}
                          rowCount={result.expected_row_count ?? undefined}
                        />
                      ) : (
                        <div className="rounded-xl border border-[#102821]/10 bg-[#F8FAF9] p-3 text-xs text-[#536863]">
                          {result.expected_display}
                        </div>
                      )}
                      <SqlTableView
                        title="你的查询结果"
                        headers={result.sql_headers}
                        rows={result.actual_rows}
                        rowCount={result.actual_row_count}
                        lowerBound={result.row_count_is_lower_bound}
                      />
                    </div>
                  ) : (
                    <div className="grid gap-3 sm:grid-cols-2">
                      <div>
                        <div className="mb-1 text-xs font-semibold text-[#536863]">
                          {result.passed ? '参考输出' : '期望输出'}
                        </div>
                        <pre className="custom-scroll max-h-40 overflow-auto rounded-xl border border-[#102821]/10 bg-[#F8FAF9] p-3 font-mono text-xs text-[#13221F]">
                          {result.expected_display || '(空)'}
                        </pre>
                      </div>
                      <div>
                        <div className="mb-1 flex items-center justify-between text-xs font-semibold text-[#536863]">
                          <span>你的输出</span>
                          {result.actual_display && (
                            <button
                              type="button"
                              onClick={() => copyOutput(result.actual_display)}
                              className="inline-flex items-center gap-1 text-[11px] font-medium text-[#1F6852] hover:underline"
                            >
                              {copiedOut ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                              {copiedOut ? '已复制' : '复制'}
                            </button>
                          )}
                        </div>
                        <pre className="custom-scroll max-h-40 overflow-auto rounded-xl bg-[#101917] p-3 font-mono text-xs text-[#E4EFEA]">
                          {result.actual_display || '(空)'}
                        </pre>
                      </div>
                    </div>
                  )
                )}

                {result.diff_hint && !result.tip && (
                  <div className="text-xs text-[#536863]">提示：{result.diff_hint}</div>
                )}

                {result.stderr && (
                  <div className="rounded-lg border border-[#C83E4D]/35 bg-[#1C1214] p-3 text-xs text-[#FDE8E8]">
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate font-mono">{result.stderr.split('\n')[0]}</span>
                      <button
                        type="button"
                        onClick={() => setShowStderr((v) => !v)}
                        className="shrink-0 text-[#F8B4BD] underline hover:text-white"
                      >
                        {showStderr ? '收起错误' : '展开完整错误'}
                      </button>
                    </div>
                    {showStderr && (
                      <pre className="custom-scroll mt-2 max-h-48 overflow-auto whitespace-pre-wrap font-mono text-[11px] opacity-90">
                        {result.stderr}
                      </pre>
                    )}
                  </div>
                )}

                {result.open_grade && result.open_grade.dimensions.length > 0 && (
                  <div className="custom-scroll overflow-x-auto rounded-lg border border-[#102821]/10">
                    <table className="w-full min-w-[460px] text-left text-xs">
                      <thead className="bg-[#EAF4EE] text-[#144435]">
                        <tr>
                          <th className="px-3 py-2">维度</th>
                          <th className="px-3 py-2">状态</th>
                          <th className="px-3 py-2">引用原句证据</th>
                          <th className="px-3 py-2">点评</th>
                        </tr>
                      </thead>
                      <tbody>
                        {result.open_grade.dimensions.map((d, idx) => (
                          <tr key={idx} className="border-t border-[#102821]/8">
                            <td className="px-3 py-2 font-semibold">{d.name}</td>
                            <td className="px-3 py-2">
                              <span
                                className={`whitespace-nowrap rounded-full px-2 py-0.5 font-semibold ${
                                  d.status === 'hit'
                                    ? 'bg-[#EAF4EE] text-[#126B57]'
                                    : d.status === 'uncertain'
                                      ? 'bg-[#FFF8E8] text-[#7A4D0B]'
                                      : 'bg-[#FFF0F1] text-[#9D2E3C]'
                                }`}
                              >
                                {d.status === 'hit' ? '命中' : d.status === 'uncertain' ? '待复核' : '待补'} ({d.score})
                              </span>
                            </td>
                            <td className="px-3 py-2 text-[#536863]">{d.evidence || '（未摘录到直接原句）'}</td>
                            <td className="px-3 py-2">{d.comment}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {result.ai_feedback && !result.retryable && (
                  <div className="overflow-hidden rounded-xl border border-[#EAD29B] bg-[#FFFDF7] text-sm">
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#EAD29B]/55 bg-[#FFF9EB] px-3.5 py-2 text-xs">
                      <span className="font-bold text-[#7A4D0B]">
                        {result.feedback_source === 'local_rule'
                          ? '本机规则核对'
                          : result.feedback_source === 'degraded'
                            ? '离线兜底提示'
                            : 'AI 辅助点评 · 请对照代码或原文核验'}
                      </span>
                      {!bootstrap?.public_deploy && result.feedback_source !== 'degraded' && (
                        <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-[#536863]">
                          <span>反馈有具体依据吗？</span>
                          <button
                            type="button"
                            onClick={() => handleVerifyFeedback(true)}
                            className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 transition-colors ${
                              fbVerified === true
                                ? 'border-[#138A6E] bg-[#EAF4EE] text-[#126B57]'
                                : 'border-[#102821]/12 bg-white hover:bg-[#F4F6F5]'
                            }`}
                          >
                            <ThumbsUp className="h-3 w-3" /> 有依据
                          </button>
                          <button
                            type="button"
                            onClick={() => handleVerifyFeedback(false)}
                            className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 transition-colors ${
                              fbVerified === false
                                ? 'border-[#C83E4D] bg-[#FFF0F1] text-[#9D2E3C]'
                                : 'border-[#102821]/12 bg-white hover:bg-[#F4F6F5]'
                            }`}
                          >
                            <ThumbsDown className="h-3 w-3" /> 偏模糊
                          </button>
                        </div>
                      )}
                    </div>
                    <div className="p-3.5">
                      <MarkdownView content={result.ai_feedback} />
                    </div>
                  </div>
                )}

                <div className="flex flex-wrap items-center gap-2 pt-1">
                  {result.passed && !variant && (nextReview || nextTopicProblem) && (
                    <button
                      type="button"
                      onClick={goNextProblem}
                      className="btn-tactile inline-flex items-center gap-1.5 rounded-lg bg-[#1F6852] px-4 py-2 text-xs font-semibold text-white hover:bg-[#144435]"
                    >
                      <span>{nextReview ? `继续复习：${nextReview.title}` : `下一题：${nextTopicProblem?.title}`}</span>
                      <ArrowRight className="h-3.5 w-3.5 shrink-0" />
                      <kbd className="hidden rounded bg-white/15 px-1 py-0.5 font-mono text-[10px] sm:inline">Alt→</kbd>
                    </button>
                  )}
                  {result.reference_answer && (
                    <button
                      type="button"
                      onClick={() => setShowRef((v) => !v)}
                      className="btn-tactile rounded-lg border border-[#102821]/12 bg-white px-3.5 py-2 text-xs font-semibold text-[#144435] hover:bg-[#EAF4EE]"
                    >
                      {showRef ? '收起参考实现' : '通过后对照参考实现'}
                    </button>
                  )}
                </div>
                {showRef && result.reference_answer && (
                  <pre className="custom-scroll max-h-56 overflow-auto rounded-xl bg-[#101917] p-3 font-mono text-xs text-[#E4EFEA]">
                    <code>{result.reference_answer}</code>
                  </pre>
                )}
              </>
            )}
          </div>
        )}

        {rightTab === 'chat' && !pauseAi && (
          <div className="flex h-full min-h-0 flex-col gap-3">
            <div
              ref={chatScrollRef}
              className="custom-scroll min-h-0 flex-1 space-y-2.5 overflow-y-auto pr-1"
              aria-live="polite"
            >
              {chatHistory.length === 0 && !chatBusy ? (
                <div className="py-6 text-center text-xs text-[#536863]">
                  针对本题、刚看到的报错或本节讲义随时提问（AI 辅助回答，建议回到代码与运行输出核验）。
                </div>
              ) : (
                <>
                  {chatHistory.map((m, idx) => (
                    <div
                      key={m.id}
                      className={`chat-msg-in rounded-xl px-3.5 py-2.5 text-sm ${
                        m.role === 'user'
                          ? 'border border-[#1F6852]/15 bg-[#EAF4EE] text-[#144435]'
                          : m.error
                            ? 'border border-[#F2C7CC] bg-[#FFF5F5] text-[#9D2E3C]'
                            : 'border border-[#102821]/10 bg-[#F8FAF9] text-[#13221F]'
                      }`}
                    >
                      <div className="mb-1 flex items-center justify-between gap-2 text-[11px] font-bold">
                        <span>
                          {m.role === 'user'
                            ? '你'
                            : m.error
                              ? 'AI 答疑请求未成功'
                              : 'AI 辅助答疑（请结合运行结果核验）'}
                        </span>
                        {m.role === 'user' && chatBusy && idx === chatHistory.length - 1 && (
                          <span className="text-[10.5px] font-medium text-[#1F6852]">已发送</span>
                        )}
                      </div>
                      <MarkdownView content={m.text} />
                    </div>
                  ))}
                  {chatBusy && (
                    <div
                      role="status"
                      aria-live="polite"
                      className="chat-msg-in rounded-xl border border-[#B8DCCB] bg-[#F4FAF6] px-3.5 py-2.5 text-sm text-[#144435]"
                    >
                      <div className="mb-1 flex items-center gap-1.5 text-[11px] font-bold text-[#144435]">
                        <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-[#1F6852]" aria-hidden="true" />
                        <span>AI 老师正在思考</span>
                        <span className="inline-flex items-center gap-1 pl-0.5" aria-hidden="true">
                          <span className="chat-thinking-dot" />
                          <span className="chat-thinking-dot" />
                          <span className="chat-thinking-dot" />
                        </span>
                      </div>
                      <p className="text-xs text-[#536863]">
                        {chatSlowWait
                          ? '仍在整理回答，你可以先继续看题或调试代码…'
                          : '已收到你的问题，正在结合本题与代码组织回答…'}
                      </p>
                    </div>
                  )}
                </>
              )}
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <input
                value={chatInput}
                disabled={chatBusy}
                onChange={(e) => setChatInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    handleChatSend();
                  }
                }}
                placeholder={chatBusy ? 'AI 老师正在思考，请稍候…' : '输入你的疑问，按 Enter 发送…'}
                className="flex-1 rounded-xl border border-[#102821]/15 bg-white px-3 py-2 text-sm transition-[border-color,background-color,box-shadow] duration-150 focus:border-[#1F6852] focus:outline-none focus:ring-2 focus:ring-[#1F6852]/18 disabled:cursor-not-allowed disabled:bg-[#F4F7F5] disabled:text-[#536863]"
              />
              <button
                type="button"
                disabled={chatBusy || !chatInput.trim()}
                aria-busy={chatBusy}
                onClick={handleChatSend}
                className={`btn-tactile inline-flex min-w-[88px] shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-xl bg-[#1F6852] px-4 py-2 text-xs font-semibold text-white hover:bg-[#144435] ${
                  chatBusy ? 'cursor-wait disabled:opacity-85' : 'disabled:opacity-45'
                }`}
              >
                {chatBusy ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                    <span>思考中…</span>
                  </>
                ) : (
                  <>
                    <Send className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>发送</span>
                  </>
                )}
              </button>
            </div>
          </div>
        )}

        {rightTab === 'history' && !bootstrap?.public_deploy && !variant && (
          <div className="space-y-4">
            <div className="rounded-xl border border-[#102821]/10 bg-[#F8FAF9] p-3.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="font-bold text-[#13221F]">
                  本机草稿 {draftInfo ? `· 保存于 ${draftInfo.saved_at}` : '· 暂无'}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {undoBackup !== null && (
                    <button
                      type="button"
                      onClick={() => {
                        editCode(undoBackup);
                        setUndoBackup(null);
                      }}
                      className="inline-flex items-center gap-1 rounded-lg border border-[#102821]/15 bg-white px-2.5 py-1 font-semibold text-[#144435]"
                    >
                      <Undo2 className="h-3 w-3" /> 撤销替换
                    </button>
                  )}
                  {draftInfo && (
                    <>
                      <button
                        type="button"
                        onClick={() => {
                          setUndoBackup(code);
                          editCode(draftInfo.code);
                          toast('已恢复本机草稿到编辑区', 'info');
                        }}
                        className="rounded-lg bg-[#1F6852] px-2.5 py-1 font-semibold text-white hover:bg-[#144435]"
                      >
                        恢复到编辑区
                      </button>
                      <button
                        type="button"
                        onClick={handleDeleteDraft}
                        className="inline-flex items-center gap-1 rounded-lg border border-[#F2C7CC] bg-white px-2.5 py-1 font-semibold text-[#C83E4D]"
                      >
                        <Trash2 className="h-3 w-3" /> 删除
                      </button>
                    </>
                  )}
                </div>
              </div>
              {draftInfo && (
                <pre className="custom-scroll mt-2 max-h-28 overflow-auto rounded-lg bg-[#101917] p-2.5 font-mono text-[11px] text-[#E4EFEA]">
                  {draftInfo.code}
                </pre>
              )}
            </div>

            <div className="space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-xs font-bold text-[#13221F]">提交历史</div>
                <div className="inline-flex rounded-lg bg-[#F0F4F2] p-0.5">
                  {([
                    ['all', '全部'],
                    ['fail', '未通过'],
                    ['pass', '通过'],
                  ] as const).map(([k, lbl]) => (
                    <button
                      key={k}
                      type="button"
                      onClick={() => setHistoryFilter(k)}
                      className={`rounded-md px-2.5 py-0.5 text-[11px] font-semibold ${
                        historyFilter === k ? 'bg-white text-[#144435] shadow-2xs' : 'text-[#536863]'
                      }`}
                    >
                      {lbl}
                    </button>
                  ))}
                </div>
              </div>

              {historyRows.length === 0 ? (
                <div className="text-xs text-[#536863]">当前筛选范围暂无提交记录。</div>
              ) : (
                <div className="grid gap-3 md:grid-cols-12">
                  <div className="space-y-1 md:col-span-4">
                    {historyRows.map((row) => (
                      <button
                        key={row.id}
                        type="button"
                        onClick={() => setSelectedHistId(row.id)}
                        className={`flex w-full items-center justify-between rounded-lg border px-2.5 py-1.5 text-left text-xs tabular-nums ${
                          selectedHistId === row.id
                            ? 'border-[#1F6852] bg-[#EAF4EE] font-semibold text-[#144435]'
                            : 'border-[#102821]/10 hover:bg-[#F8FAF9]'
                        }`}
                      >
                        <span>
                          #{row.id} · {row.ts.slice(5)}
                        </span>
                        <span className={row.passed ? 'text-[#126B57]' : 'text-[#C83E4D]'}>
                          {row.passed ? '通过' : '未通过'}
                        </span>
                      </button>
                    ))}
                  </div>
                  <div className="space-y-2 md:col-span-8">
                    {histDetail && (
                      <>
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <label className="inline-flex items-center gap-1.5 text-xs text-[#536863]">
                            <input
                              type="checkbox"
                              checked={showDiff}
                              onChange={(e) => setShowDiff(e.target.checked)}
                              className="accent-[#1F6852]"
                            />
                            与当前编辑区逐行对比
                          </label>
                          <button
                            type="button"
                            onClick={() => {
                              setUndoBackup(code);
                              editCode(histDetail.code);
                              toast('已替换编辑区代码', 'info');
                            }}
                            className="rounded-lg border border-[#1F6852]/40 px-2.5 py-1 text-xs font-semibold text-[#144435] hover:bg-[#EAF4EE]"
                          >
                            用此版本替换编辑区
                          </button>
                        </div>
                        {showDiff ? (
                          <pre className="custom-scroll max-h-48 overflow-auto rounded-lg bg-[#101917] p-3 font-mono text-[11px] leading-5">
                            {diffLines(code, histDetail.code).map((part, i) => {
                              const prefix = part.added ? '+ ' : part.removed ? '- ' : '  ';
                              const lines = part.value.replace(/\n$/, '').split('\n');
                              return (
                                <span
                                  key={i}
                                  className={
                                    part.added
                                      ? 'block bg-[#138A6E]/28 text-[#A7F3D0]'
                                      : part.removed
                                        ? 'block bg-[#C83E4D]/28 text-[#FECACA]'
                                        : 'block text-[#E4EFEA]'
                                  }
                                >
                                  {lines.map((line) => `${prefix}${line}`).join('\n') + '\n'}
                                </span>
                              );
                            })}
                          </pre>
                        ) : (
                          <pre className="custom-scroll max-h-48 overflow-auto rounded-xl bg-[#101917] p-3 font-mono text-[11px] text-[#E4EFEA]">
                            {histDetail.code}
                          </pre>
                        )}
                      </>
                    )}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );

  return (
    <div className="page-enter space-y-2.5">
      {/* Sleek IDE Breadcrumb Header + Zen Mode Toggle */}
      <div className="studio-card flex flex-wrap items-center justify-between gap-2 rounded-xl px-3 py-2">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={handleBack}
            className="btn-tactile inline-flex shrink-0 items-center gap-1 rounded-lg border border-[#102821]/10 bg-[#F8FAF9] px-2.5 py-1.5 text-xs font-semibold text-[#13221F] hover:bg-[#EAF4EE]"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            返回
          </button>

          <button
            type="button"
            onClick={() => setDrawerOpen(true)}
            className="inline-flex min-w-0 max-w-full items-center gap-2 rounded-lg border border-[#102821]/10 bg-white px-2.5 py-1.5 text-xs font-semibold text-[#13221F] transition-colors hover:border-[#1F6852]/40 hover:bg-[#F8FAF9]"
          >
            <ListTree className="h-3.5 w-3.5 shrink-0 text-[#1F6852]" />
            <CourseBadge lang={lang} size="xs" />
            <span className="hidden max-w-[160px] truncate text-[#536863] sm:inline">{detail.topic.title}</span>
            <span className="hidden text-[#B9C6C0] sm:inline">/</span>
            <span className="max-w-[160px] truncate text-[#13221F] sm:max-w-[260px] lg:max-w-[360px]">
              {detail.problem.title}
            </span>
            <span
              className={`h-2 w-2 shrink-0 rounded-full ${
                detail.status === 'solved'
                  ? 'bg-[#138A6E]'
                  : detail.status === 'wrong'
                    ? 'bg-[#C83E4D]'
                    : 'bg-[#C5D1CB]'
              }`}
            />
          </button>
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          {reviewQueue && (
            <div ref={skipRef} className="relative">
              <button
                type="button"
                aria-haspopup="menu"
                aria-expanded={skipOpen}
                onClick={() => setSkipOpen((v) => !v)}
                className="btn-tactile inline-flex items-center gap-1 rounded-lg border border-[#102821]/10 px-2.5 py-1.5 text-xs font-semibold text-[#536863] hover:bg-[#F4F6F5]"
              >
                <SkipForward className="h-3.5 w-3.5" />
                暂跳过
              </button>
              {skipOpen && (
                <div
                  role="menu"
                  className="popover-in origin-top-right absolute right-0 top-10 z-30 w-56 rounded-xl border border-[#102821]/12 bg-white p-2 shadow-xl"
                >
                  <div className="px-2 py-1 text-[11px] font-bold text-[#13221F]">跳过本题（默认保留原因未知）</div>
                  <div className="space-y-0.5">
                    {[
                      { k: 'unknown', label: '直接跳过（保留原因未知）' },
                      { k: 'concept_gap', label: '概念还不稳' },
                      { k: 'expression_stuck', label: '写法或表达卡住' },
                      { k: 'no_time', label: '暂时没时间' },
                    ].map((opt) => (
                      <button
                        key={opt.k}
                        type="button"
                        role="menuitem"
                        onClick={() => handleSkip(opt.k)}
                        className="block w-full rounded-lg px-2.5 py-1.5 text-left text-xs text-[#13221F] transition-colors hover:bg-[#EAF4EE]"
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Zen Focus Mode Toggle */}
          <button
            type="button"
            onClick={() => {
              const next = !zenMode;
              setZenMode(next);
              toast(next ? '已进入专注模式（按 Esc 或 Z 退出）' : '已退出专注模式', 'info');
            }}
            title={zenMode ? '退出专注模式 (Esc / Z)' : '全屏专注模式 (Z)'}
            aria-label={zenMode ? '退出专注模式' : '进入专注模式'}
            className={`hidden items-center gap-1 rounded-lg border px-2 py-1.5 text-xs font-semibold transition-colors lg:inline-flex ${
              zenMode
                ? 'border-[#1F6852] bg-[#EAF4EE] text-[#144435]'
                : 'border-[#102821]/10 text-[#536863] hover:bg-[#EAF4EE] hover:text-[#144435]'
            }`}
          >
            {zenMode ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
            <span>{zenMode ? '退出专注' : '专注'}</span>
          </button>

          {/* Topic Prev/Next */}
          <div className="inline-flex items-center gap-1">
            <button
              type="button"
              disabled={currentTopicIdx <= 0}
              onClick={() => {
                const prev = topics[currentTopicIdx - 1];
                if (prev?.problems[0]) navigate(problemUrl(lang, prev.problems[0].id));
              }}
              className="rounded-lg border border-[#102821]/10 p-1.5 text-[#536863] hover:bg-[#EAF4EE] disabled:opacity-35"
              aria-label="上一个专题"
              title="上一个专题"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              disabled={currentTopicIdx < 0 || currentTopicIdx >= topics.length - 1}
              onClick={() => {
                const nxt = topics[currentTopicIdx + 1];
                if (nxt?.problems[0]) navigate(problemUrl(lang, nxt.problems[0].id));
              }}
              className="rounded-lg border border-[#102821]/10 p-1.5 text-[#536863] hover:bg-[#EAF4EE] disabled:opacity-35"
              aria-label="下一个专题"
              title="下一个专题"
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>

      {/* Slide-Over Problem Outline Drawer */}
      {drawerOpen && (
        <div
          className="scrim-in fixed inset-0 z-50 flex bg-black/30"
          onClick={() => setDrawerOpen(false)}
          role="dialog"
          aria-modal="true"
          aria-label="课程题单目录"
        >
          <div
            ref={drawerRef}
            tabIndex={-1}
            className="drawer-in-left flex h-full w-[340px] max-w-[88vw] flex-col bg-white shadow-2xl focus:outline-none"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-[#102821]/8 px-4 py-3">
              <div className="flex items-center gap-2">
                <CourseBadge lang={lang} size="sm" />
                <div>
                  <div className="text-sm font-bold text-[#13221F]">{detail.lang_meta.name} 题单</div>
                  <div className="text-[11px] text-[#536863] tabular-nums">{topics.length} 个专题</div>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setDrawerOpen(false)}
                className="rounded-lg p-1.5 text-[#536863] transition-colors hover:bg-[#EAF4EE]"
                aria-label="关闭题单"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="border-b border-[#102821]/8 p-3">
              <div className="flex items-center gap-2 rounded-lg border border-[#102821]/12 bg-[#F8FAF9] px-3 py-1.5 transition-[border-color,background-color,box-shadow] duration-150 focus-within:border-[#1F6852] focus-within:bg-white focus-within:ring-2 focus-within:ring-[#1F6852]/15">
                <Search className="h-3.5 w-3.5 text-[#536863]" />
                <input
                  data-autofocus
                  value={drawerQuery}
                  onChange={(e) => setDrawerQuery(e.target.value)}
                  placeholder="搜索本课程专题或题目…"
                  className="w-full bg-transparent text-xs text-[#13221F] placeholder-[#5C706B] focus:outline-none"
                />
              </div>
            </div>
            <div className="custom-scroll flex-1 overflow-y-auto p-3 space-y-4">
              {filteredTopics.map((t) => {
                const solvedCount = t.problems.filter((p) => p.status === 'solved').length;
                return (
                  <div key={t.slug} className="space-y-1">
                    <div className="flex items-center justify-between px-2 text-[11px] font-bold text-[#536863]">
                      <span className="truncate">{t.title}</span>
                      <span className="shrink-0 tabular-nums">
                        {solvedCount}/{t.problems.length}
                      </span>
                    </div>
                    {t.problems.map((p) => {
                      const active = p.id === detail.problem.id;
                      return (
                        <button
                          key={p.id}
                          type="button"
                          onClick={() => {
                            setDrawerOpen(false);
                            navigate(problemUrl(lang, p.id));
                          }}
                          className={`flex w-full items-center justify-between gap-2 rounded-xl px-2.5 py-2 text-left text-xs transition-colors ${
                            active
                              ? 'bg-[#EAF4EE] font-semibold text-[#144435]'
                              : 'text-[#13221F] hover:bg-[#F5F7F6]'
                          }`}
                        >
                          <span className="flex min-w-0 items-center gap-2">
                            <span
                              className={`h-2 w-2 shrink-0 rounded-full ${
                                p.status === 'solved'
                                  ? 'bg-[#138A6E]'
                                  : p.status === 'wrong'
                                    ? 'bg-[#C83E4D]'
                                    : 'bg-[#CFD9D4]'
                              }`}
                            />
                            <span className="truncate">{p.title}</span>
                          </span>
                          {p.has_draft && (
                            <span className="shrink-0 rounded bg-[#FFF8E8] px-1.5 py-0.5 text-[10px] font-semibold text-[#7A4D0B]">
                              草稿
                            </span>
                          )}
                        </button>
                      );
                    })}
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      )}

      {/* Self-Check Studio OR Resizable Coding Workbench */}
      {detail.problem.judge_mode === 'self_check' && detail.self_check ? (
        <SelfCheckWorkspace
          key={detail.problem.id}
          problemId={detail.problem.id}
          title={detail.problem.title}
          hints={detail.problem.hints}
          lessonMd={detail.topic.lesson_md}
          selfCheck={detail.self_check}
          getReviewContinuation={reviewQueue ? getReviewContinuation : undefined}
          onRefresh={() => {
            lastBoundPidRef.current = '';
            refreshDetail(true);
          }}
        />
      ) : isMobile ? (
        <div className="space-y-3">
          <div className="min-h-[300px]">{leftPaneContent}</div>
          <div className="h-[340px]">{rightTopEditor}</div>
          <div className="min-h-[240px]">{rightBottomPanel}</div>
        </div>
      ) : (
        <div className={zenMode ? 'h-[calc(100vh-76px)] min-h-[600px]' : 'h-[calc(100vh-88px)] min-h-[580px]'}>
          <PanelGroup direction="horizontal" autoSaveId="ls-practice-hsplit">
            <Panel defaultSize={42} minSize={26}>
              {leftPaneContent}
            </Panel>
            <PanelResizeHandle className="mx-1 w-2 rounded-full">
              <div className="h-8 w-1 rounded-full bg-[#102821]/15" />
            </PanelResizeHandle>
            <Panel defaultSize={58} minSize={34}>
              <PanelGroup direction="vertical" autoSaveId="ls-practice-vsplit">
                <Panel defaultSize={58} minSize={30}>
                  {rightTopEditor}
                </Panel>
                <PanelResizeHandle className="my-1 h-2 rounded-full">
                  <div className="h-1 w-8 rounded-full bg-[#102821]/15" />
                </PanelResizeHandle>
                <Panel defaultSize={42} minSize={22}>
                  {rightBottomPanel}
                </Panel>
              </PanelGroup>
            </Panel>
          </PanelGroup>
        </div>
      )}
    </div>
  );
}
