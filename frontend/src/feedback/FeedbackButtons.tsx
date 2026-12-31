import { useState } from "react";
import { api, type Feeling } from "../api";
import "./feedback.css";

const CHOICES: { label: Feeling; text: string }[] = [
  { label: "happy", text: "🙂 Happy" },
  { label: "neutral", text: "😐 Neutral" },
  { label: "unhappy", text: "🙁 Not happy" },
];

/** Shown under each reply. Choosing the same answer again takes it back. */
export function FeedbackButtons({ messageId, saved }: { messageId: string; saved: Feeling | null }) {
  const [chosen, setChosen] = useState(saved);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(false);

  async function choose(label: Feeling) {
    const next = label === chosen ? null : label;
    setSaving(true);
    setError(false);
    try {
      await api(`/feedback/${messageId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ label: next }),
      });
      setChosen(next);
    } catch {
      setError(true);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="feedback" role="group" aria-label="How was this reply?">
      {CHOICES.map(({ label, text }) => (
        <button
          key={label}
          type="button"
          aria-pressed={chosen === label}
          disabled={saving}
          onClick={() => void choose(label)}
        >
          {text}
        </button>
      ))}
      {error && <p role="alert">That wasn't saved. Please try again.</p>}
    </div>
  );
}
