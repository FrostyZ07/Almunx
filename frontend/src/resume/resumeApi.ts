import { api } from "../api";

export interface Profile {
  headline: string;
  years_experience: number;
  skills: string[];
  roles: { title: string; years: number; summary: string }[];
  education: { degree: string; field: string }[];
}

export interface Preferences {
  role: string | null;
  location: string | null;
  remote: "yes" | "no" | "any" | null;
}

export interface ResumeState {
  profile: Profile | null;
  preferences: Preferences | null;
  free_tier: boolean;
}

const JSON_HEADERS = { "Content-Type": "application/json" };

export const getResume = () => api<ResumeState>("/resume");

export const deleteResume = () => api<ResumeState>("/resume", { method: "DELETE" });

export const savePreferences = (preferences: Preferences) =>
  api<ResumeState>("/resume/preferences", {
    method: "PUT",
    headers: JSON_HEADERS,
    body: JSON.stringify(preferences),
  });

/** Sends the file as the raw body: the server never writes it to disk. No file means the sample. */
export function processResume(conversationId: string, uploadId: string, file?: File) {
  const ids = { conversation_id: conversationId, client_message_id: uploadId };
  return file
    ? api<ResumeState>(`/resume?${new URLSearchParams(ids)}`, {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream" },
        body: file,
      })
    : api<ResumeState>("/resume/sample", {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify(ids),
      });
}
