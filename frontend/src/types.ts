export interface LangMeta {
  id: string;
  name: string;
  icon: string;
  tagline: string;
  ace: string;
  total?: number;
}

export interface BootstrapData {
  version: string;
  public_deploy: boolean;
  ai_disabled: boolean;
  security_notice_seen: boolean;
  languages: LangMeta[];
  counts: {
    due: number;
    wrong: number;
    ready_transfers: number;
  };
}

export interface TransferItem {
  lang: string;
  topic_slug: string;
  topic_title: string;
  problem_id: string;
  title: string;
  status: 'locked_prereqs' | 'waiting_48h' | 'ready' | 'completed';
  due_at: string | null;
  hours_remaining: number | null;
  prereqs_done: number;
  prereqs_total: number;
  preview_count: number;
  transfer_attempts: number;
  transfer_passed: number;
  latest_choice_correct: boolean | null;
  latest_key_rubric_hit: boolean | null;
}

export interface PendingSavePayload {
  lang: string;
  pid: string;
  title: string;
  code: string;
  difficulty: number;
  passed: boolean;
  ai_feedback: string;
  grade?: Record<string, unknown> | null;
  submitted_at?: string | null;
  recovery_id?: string | null;
}

export interface DiagnosticBadge {
  code: string;
  label: string;
  tone: 'danger' | 'warn' | 'info';
}

export interface OpenDimension {
  name: string;
  dimension_id: string;
  score: number;
  status: 'hit' | 'miss' | 'uncertain';
  evidence: string;
  comment: string;
}

export interface RunResponse {
  ok: boolean;
  stdout: string;
  stderr: string;
  timed_out: boolean;
  elapsed_ms: number;
  headers: string[] | null;
  rows: unknown[][] | null;
  row_count: number;
  row_count_is_lower_bound?: boolean;
  truncated: boolean;
  error_line: number | null;
  error_kind: string;
  error_headline: string;
  friendly_hint: string;
  stdin_used: string;
}

export interface JudgeResponse {
  passed: boolean;
  attempt_id: number | null;
  ai_feedback: string;
  feedback_source: 'local_rule' | 'ai_review' | 'degraded';
  degraded: boolean;
  tip: string;
  expected_display: string;
  actual_display: string;
  diff_hint: string;
  retryable: boolean;
  retry_notice: string;
  replayed: boolean;
  history_only: boolean;
  test_count: number;
  passed_count: number;
  elapsed_ms: number;
  stdout: string;
  stderr: string;
  error_line?: number | null;
  error_headline?: string;
  sql_headers?: string[] | null;
  actual_rows?: unknown[][] | null;
  actual_row_count?: number;
  row_count_is_lower_bound?: boolean;
  expected_row_count?: number | null;
  expected_rows?: unknown[][] | null;
  pending_save: Omit<PendingSavePayload, 'title'> | null;
  calibration: string;
  confidence: string;
  consecutive_failures: number;
  reference_answer: string | null;
  open_grade: {
    score: number | null;
    dimensions: OpenDimension[];
    needs_review: boolean;
    must_pass_failed: boolean;
    uncertain_dimensions: number;
    prompt_version?: string;
    model?: string;
  } | null;
}
