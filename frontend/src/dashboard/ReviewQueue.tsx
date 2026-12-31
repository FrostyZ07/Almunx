import { useState } from "react";
import { ApiError } from "../api";
import { RichText } from "../chat/RichText";
import { FEELINGS, post, TYPES, when, type ReviewItem } from "./dashboardApi";

const CAUSES = {
  missing_fact: "Missing or old fact",
  wrong_answer: "Wrong answer",
  bad_job_match: "Bad job match",
  outage_or_slow: "Outage or slow",
  not_a_problem: "Not a problem",
};

export function ReviewQueue({ items, onClosed }: { items: ReviewItem[]; onClosed: () => void }) {
  if (items.length === 0) return <p>Nothing to review.</p>;
  return (
    <>
      <p className="note">
        Replies that people disliked, that seem to have disappointed them, or that had no answer. Find the
        cause, fix it, then close the item. A new rating opens it again.
      </p>
      {items.map((item) => (
        <Item key={item.message_id} item={item} onClosed={onClosed} />
      ))}
    </>
  );
}

function Item({ item, onClosed }: { item: ReviewItem; onClosed: () => void }) {
  const [cause, setCause] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  async function close() {
    setBusy(true);
    setError(undefined);
    try {
      await post(`review/${item.message_id}`, { cause, note });
      onClosed();
    } catch (problem) {
      setError(problem instanceof ApiError ? problem.message : "Something went wrong.");
      setBusy(false);
    }
  }

  return (
    <article className="card">
      <p className="tags">
        {item.human && <span>Human Provided: {FEELINGS[item.human]}</span>}
        {item.ai && <span>AI Evaluated: {FEELINGS[item.ai]}</span>}
        {item.outcome === "not_in_kb" && <span>Not in the Knowledge Base</span>}
        {item.outcome === "safe_reply" && <span>Safe reply sent</span>}
        {item.question_type && <span>{TYPES[item.question_type] ?? item.question_type}</span>}
        <time dateTime={item.created_at}>{when(item.created_at)}</time>
      </p>
      <p className="asked">{item.question}</p>
      <RichText text={item.reply} />
      <div className="close-item">
        <select aria-label="Cause" value={cause} onChange={(event) => setCause(event.target.value)}>
          <option value="">Choose the cause</option>
          {Object.entries(CAUSES).map(([value, text]) => (
            <option key={value} value={value}>
              {text}
            </option>
          ))}
        </select>
        <input
          aria-label="Note"
          placeholder="Note (optional)"
          maxLength={500}
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
        <button type="button" className="primary" disabled={!cause || busy} onClick={() => void close()}>
          Close
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
    </article>
  );
}
