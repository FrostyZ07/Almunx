export interface StageUsage {
  stage: string;
  input_tokens: number;
  cached_tokens: number;
  output_tokens: number;
  thinking_tokens: number;
  cost_usd: number;
  latency_ms: number;
  calls: number;
}

export interface Usage extends Omit<StageUsage, "stage"> {
  stages: StageUsage[];
}

export type Feeling = "happy" | "neutral" | "unhappy";

export interface Message {
  id: string;
  role: "user" | "assistant";
  text: string;
  client_message_id: string | null;
  reply_to: string | null;
  outcome: "answered" | "not_in_kb" | "safe_reply" | null;
  verification: "verified" | "unverified" | "skipped" | "failed" | null;
  sections: { id: string; title: string }[];
  cards: Record<string, unknown>[];
  release_id: number | null;
  created_at: string;
  usage: Usage | null;
  feedback: Feeling | null;
}

export interface Conversation {
  id: string;
  title: string;
  updated_at: string;
  last_message: string | null;
}

export interface NewMessage {
  conversation_id: string;
  client_message_id: string;
  text: string;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, init);
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your connection and try again.");
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = typeof body?.detail === "string" ? body.detail : null;
    throw new ApiError(response.status, detail ?? "Something went wrong. Please try again.");
  }
  return body as T;
}

export const listConversations = () => api<Conversation[]>("/conversations");
export const listMessages = (id: string) => api<Message[]>(`/conversations/${id}/messages`);
export const conversationUsage = (id: string) => api<Usage>(`/conversations/${id}/usage`);

const BUSY_RETRY_MS = 2_000;
const BUSY_TRIES = 45;

/** Send a message and wait for its reply. Repeating the same ids never creates a second reply. */
export async function sendMessage(message: NewMessage): Promise<Message> {
  for (let attempt = 1; ; attempt++) {
    try {
      return await api<Message>("/messages", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(message),
      });
    } catch (error) {
      // 409: the server is still answering, for example after a page reload.
      const busy = error instanceof ApiError && error.status === 409;
      if (!busy || attempt === BUSY_TRIES) throw error;
      await new Promise((resolve) => setTimeout(resolve, BUSY_RETRY_MS));
    }
  }
}
