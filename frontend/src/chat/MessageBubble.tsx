import { useId, useState } from "react";
import type { Message } from "../api";
import { FeedbackButtons } from "../feedback/FeedbackButtons";
import { JobCards } from "../jobs/JobCards";
import { ReplyInfo } from "./ReplyInfo";
import { RichText } from "./RichText";

export type SendState = "sending" | "failed" | "sent";

interface Props {
  message: Message;
  sendState: SendState;
  error?: string;
  onRetry?: () => void;
}

export function MessageBubble({ message, sendState, error, onRetry }: Props) {
  const [showInfo, setShowInfo] = useState(false);
  const infoId = useId();
  const isReply = message.role === "assistant";
  const time = new Date(message.created_at).toLocaleTimeString([], {
    hour: "numeric",
    minute: "2-digit",
  });

  return (
    <article className={`bubble ${message.role}`} aria-label={isReply ? "Assistant" : "You"}>
      {isReply ? <RichText text={message.text} /> : <p className="plain">{message.text}</p>}
      {message.cards.length > 0 && <JobCards messageId={message.id} cards={message.cards} />}
      <footer>
        {isReply && (
          <button
            type="button"
            className="info-button"
            aria-expanded={showInfo}
            aria-controls={infoId}
            onClick={() => setShowInfo(!showInfo)}
          >
            ⓘ Source and cost
          </button>
        )}
        <time dateTime={message.created_at}>{time}</time>
        {!isReply && sendState === "sent" && <span className="ticks" aria-label="Answered">✓✓</span>}
        {!isReply && sendState === "sending" && <span aria-label="Sent">✓</span>}
      </footer>
      {isReply && showInfo && (
        <div id={infoId}>
          <ReplyInfo message={message} />
        </div>
      )}
      {isReply && <FeedbackButtons messageId={message.id} saved={message.feedback} />}
      {sendState === "failed" && (
        <p className="send-error" role="alert">
          {error ?? "This message has no reply yet."}{" "}
          <button type="button" disabled={!onRetry} onClick={onRetry}>
            Try again
          </button>
        </p>
      )}
    </article>
  );
}
