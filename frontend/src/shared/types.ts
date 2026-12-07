/** Shapes of the API responses the UI uses. Decimals arrive as strings. */

export type RoleCode = "admin" | "author" | "reviewer" | "candidate";
export type Locale = "en" | "or";
export type QuestionType = "single" | "multiple";
export type QuestionStatus = "draft" | "in_review" | "approved";
export type OptionKey = "A" | "B" | "C" | "D" | "E" | "F" | "G" | "H";
export const OPTION_KEYS: readonly OptionKey[] = ["A", "B", "C", "D", "E", "F", "G", "H"];

/** ProseMirror JSON, checked on the server (see content/richtext.py). */
export interface PMNode {
  type: string;
  attrs?: Record<string, unknown>;
  content?: PMNode[];
  text?: string;
  marks?: { type: string }[];
}

// --- identity ------------------------------------------------------------------------------

export interface User {
  id: string;
  email: string | null;
  roll_number: string | null;
  full_name: string;
  status: "active" | "disabled";
  roles: RoleCode[];
  created_at: string;
}

export interface Me extends User {
  tenant: { id: string; slug: string; name: string };
}

export interface UserList {
  items: User[];
  limit: number;
  offset: number;
}

export interface CandidateRow {
  roll_number: string;
  full_name: string;
  email?: string;
}

export interface ImportedCandidate {
  id: string;
  roll_number: string;
  full_name: string;
  password: string;
}

// --- content -------------------------------------------------------------------------------

export interface Subject {
  id: string;
  name: string;
}

export interface QuestionSummary {
  id: string;
  subject_id: string | null;
  type: QuestionType;
  locale: Locale;
  difficulty: number | null;
  tags: string[];
  status: QuestionStatus;
  preview: string;
  version: number;
  created_by: string;
  updated_at: string;
}

export interface Question extends QuestionSummary {
  body: PMNode;
  options: { key: OptionKey; body: PMNode }[];
  correct_keys: OptionKey[];
  review_note: string | null;
}

export interface QuestionInput {
  subject_id: string | null;
  type: QuestionType;
  locale: Locale;
  difficulty: number | null;
  tags: string[];
  body: PMNode;
  options: { key: OptionKey; body: PMNode }[];
  correct_keys: OptionKey[];
}

export interface Section {
  id: string;
  title: string;
  marks_correct: string;
  marks_wrong: string;
  shuffle_questions: boolean;
  shuffle_options: boolean;
  questions: QuestionSummary[];
}

export interface PaperSummary {
  id: string;
  title: string;
  status: "draft" | "published";
  question_count: number;
  total_marks: string;
  updated_at: string;
  published_at: string | null;
}

export interface Paper extends PaperSummary {
  sections: Section[];
  sets: { id: string; label: string; bundle_url: string; bundle_bytes: number }[];
}

export interface SectionInput {
  title: string;
  marks_correct: string;
  marks_wrong: string;
  shuffle_questions: boolean;
  shuffle_options: boolean;
  question_ids: string[];
}

// --- exams ---------------------------------------------------------------------------------

export interface ExamRules {
  offline_time_counts: boolean;
  integrity_log: boolean;
  device_switch_requires_approval: boolean;
  show_results: boolean;
}

export interface Exam {
  id: string;
  title: string;
  paper_id: string;
  window_start: string;
  window_end: string;
  duration_seconds: number;
  offline_grace_seconds: number;
  rules: ExamRules;
  total_marks: string;
  sets: { paper_set_id: string; label: string }[];
  counts: {
    enrolled: number;
    started: number;
    submitted: number;
    needs_review: number;
    pending_device_approvals: number;
  };
}

export interface Enrolment {
  user_id: string;
  paper_set_label: string;
  session_id: string | null;
  session_status: "active" | "submitted" | null;
  started_at: string | null;
  submitted_at: string | null;
  submit_reason: string | null;
  needs_review: boolean;
  review_reasons: string[];
  offline_ms: number;
  awaiting_device_approval: boolean;
}

export interface MyExam {
  exam_id: string;
  title: string;
  window_start: string;
  window_end: string;
  duration_seconds: number;
  total_marks: string;
  bundle_url: string;
  bundle_sha256: string;
  rules: ExamRules;
  session: { id: string; status: "active" | "submitted"; server_deadline: string } | null;
}

export interface Clock {
  status: "active" | "submitted";
  server_deadline: string;
  close_at: string;
  server_time: string;
}

export interface StartResponse extends Clock {
  session_id: string;
  exam_id: string;
  paper_set_id: string;
  bundle_url: string;
  bundle_sha256: string;
  key: string;
  rules: ExamRules;
}

export interface SessionState extends Clock {
  session_id: string;
  exam_id: string;
  answers: { question_id: string; selected: OptionKey[]; client_seq: number }[];
}

export interface AutosaveResponse {
  accepted: string[];
  rejected: string[];
  status: "active" | "submitted";
  server_deadline: string;
  server_time: string;
}

// --- results -------------------------------------------------------------------------------

export interface SectionScore {
  section_id: string;
  title: string;
  score: string;
  max_score: string;
  correct: number;
  wrong: number;
  unanswered: number;
}

export interface MyResult {
  exam_id: string;
  score: string;
  max_score: string;
  section_scores: SectionScore[];
  status: "final" | "review";
  scored_at: string;
}

export interface ResultRow extends MyResult {
  session_id: string;
  user_id: string;
  paper_set_id: string;
}

// --- the decrypted paper bundle ------------------------------------------------------------

export interface BundleQuestion {
  id: string;
  number: number;
  type: QuestionType;
  locale: Locale;
  body: PMNode;
  options: { key: OptionKey; body: PMNode }[];
}

export interface Bundle {
  format: number | string;
  paper_id: string;
  paper_set_id: string;
  label: string;
  title: string;
  sections: {
    id: string;
    title: string;
    marks_correct: string;
    marks_wrong: string;
    questions: BundleQuestion[];
  }[];
  /** mediaId → data: URI, so images work offline. */
  media: Record<string, string>;
}
