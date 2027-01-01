import type { SubjectCode } from "./config.js";

export interface QuestionFigure {
  id: string;
  path: string;
  kind: "card" | "diagram" | string;
  alt?: string;
}

export interface QuestionOption {
  key: string;
  text_md: string;
}

export interface NatRange {
  min: number;
  max: number;
}

export interface AnswerKey {
  marks_to_all: boolean;
  choices: string[] | null;
  alt_choices?: string[][] | null;
  nat_ranges: NatRange[] | null;
  unit: string | null;
  official_key_verified: boolean;
}

export interface QuestionTaxonomy {
  subject_code: SubjectCode;
  primary_tag: string;
  secondary_tags: string[];
  gate_2027_status: "in_syllabus" | "out_of_syllabus" | "partial" | string;
  oos_reason: string | null;
}

export interface Question {
  paper_id: string;
  year: number;
  set: number;
  id: string;
  q_num: number;
  section: string;
  type: "MCQ" | "MSQ" | "NAT" | string;
  marks: number;
  negative_marks: number;
  negative_fraction: string;
  shared_context_id: string | null;
  stem_md: string;
  figures: QuestionFigure[];
  options: QuestionOption[] | null;
  answer_key: AnswerKey;
  taxonomy: QuestionTaxonomy;
  provenance?: {
    pdf_page?: number;
    pdf_pages?: number[];
    raw_q_num?: number;
    key_revision?: string;
    extraction_mode?: string;
  };
}

export interface BankIndex {
  schema_version?: string;
  built_at?: string;
  total_papers?: number;
  total_questions: number;
  questions: Question[];
}

export interface SubjectIndex {
  schema_version?: string;
  built_at?: string;
  subject_code: SubjectCode;
  total_questions: number;
  questions: Question[];
}

export interface DailyPaperSnapshot {
  dateKey: string;
  createdAt: string;
  questionIds: string[];
  reshuffledSubjects: SubjectCode[];
}

export interface BatchSnapshot {
  id: string;
  label: string;
  subjectCode?: SubjectCode;
  questionIds: string[];
  createdAt: string;
}

export interface TelegramUser {
  id: number;
  is_bot?: boolean;
  first_name?: string;
  last_name?: string;
  username?: string;
}

export interface TelegramChat {
  id: number;
  type: "private" | "group" | "supergroup" | "channel" | string;
  title?: string;
  username?: string;
  first_name?: string;
}

export interface TelegramMessage {
  message_id: number;
  from?: TelegramUser;
  chat: TelegramChat;
  date: number;
  text?: string;
}

export interface TelegramCallbackQuery {
  id: string;
  from: TelegramUser;
  message?: TelegramMessage;
  data?: string;
}

export interface TelegramUpdate {
  update_id: number;
  message?: TelegramMessage;
  callback_query?: TelegramCallbackQuery;
}

export interface InlineKeyboardButton {
  text: string;
  callback_data?: string;
  url?: string;
}

export interface InlineKeyboardMarkup {
  inline_keyboard: InlineKeyboardButton[][];
}
