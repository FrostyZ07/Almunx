import { api, type Feeling, type Message, type Usage } from "../api";

export type FeelingCounts = Record<Feeling, number>;

export interface Overview {
  questions: number;
  chats: number;
  usage: Usage;
  daily: { day: string; questions: number }[];
  question_types: { name: string; count: number }[];
  sentiment: { human: FeelingCounts; ai: FeelingCounts };
  agreement: { rated_by_both: number; same: number };
}

export interface Gap {
  question_type: string;
  count: number;
  questions: string[];
}

export interface ReviewItem {
  message_id: string;
  conversation_id: string;
  question: string;
  reply: string;
  outcome: string;
  human: Feeling | null;
  ai: Feeling | null;
  question_type: string | null;
  similar_gaps: number;
  created_at: string;
}

export interface ChatSummary {
  id: string;
  title: string;
  updated_at: string;
  questions: number;
  unhappy: number;
  cost_usd: number;
}

export type StaffMessage = Message & { ai_feeling: Feeling | null };

export interface EvalRun {
  id: number;
  variant: string;
  smoke: boolean;
  started_at: string;
  summary: {
    sets: Record<string, { passed: number; failed: string[]; total: number }>;
    gates: { name: string; value: string; target: string; passed: boolean | null }[];
    complete: boolean;
    unapproved: number;
    cost_per_question: number | null;
  };
}

export interface Health {
  calls: { stage: string; calls: number; errors: number }[];
  median_ms: number | null;
  p95_ms: number | null;
  replies: { outcome: string | null; verification: string | null; count: number }[];
  tasks: Partial<Record<"queued" | "running" | "done" | "failed", number>>;
  evals: EvalRun[];
}

export const get = <T>(path: string) => api<T>(`/dashboard/${path}`);

export const post = (path: string, body: unknown) =>
  api(`/dashboard/${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const TYPES: Record<string, string> = {
  fees_and_plans: "Fees and plans",
  program_content: "Program content",
  dates_and_schedule: "Dates and schedule",
  talent_hunt: "Talent Hunt",
  career_advice: "Career advice",
  jobs: "Jobs",
  about_alumnx: "About Alumnx",
  other: "Other",
  not_labelled: "Not labelled",
};

export const FEELINGS: Record<Feeling, string> = {
  happy: "🙂 Happy",
  neutral: "😐 Neutral",
  unhappy: "🙁 Not happy",
};

/** Cost at Gemini's paid prices, even while the free tier is used. */
export const usd = (value: number) => `$${value.toFixed(value < 0.1 ? 5 : 2)}`;

export const when = (iso: string) =>
  new Date(iso).toLocaleString([], { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
