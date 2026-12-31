import { Fragment, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { conversationUsage, type Usage } from "../api";
import { AttachButton } from "../resume/AttachButton";
import type { ApiStatus } from "../useApiStatus";
import { MessageBubble } from "./MessageBubble";
import { UsageTable } from "./ReplyInfo";
import { useChat } from "./useChat";

const SUGGESTIONS = [
  "What programs do you offer?",
  "What does the Accelerator cost?",
  "Who is Vijender?",
  "How do I become an FDE?",
];

const STATUS_TEXT = {
  connecting: "connecting…",
  online: "online",
  offline: "can't reach the server",
};

const day = (iso: string) =>
  new Date(iso).toLocaleDateString([], { day: "numeric", month: "long", year: "numeric" });

interface Props {
  id: string;
  isNew: boolean;
  status: ApiStatus;
  onBack: () => void;
  onChange: () => void;
}

export function Conversation({ id, isNew, status, onBack, onChange }: Props) {
  const chat = useChat(id, isNew, onChange);
  const [text, setText] = useState("");
  const [usage, setUsage] = useState<Usage>();
  const bottom = useRef<HTMLDivElement>(null);
  const canSend = !chat.sending && !chat.loading && !chat.loadError;
  const answered = new Set(chat.messages.map((message) => message.reply_to));
  const replied = chat.messages.filter((message) => message.reply_to);

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [chat.messages.length, chat.sending]);

  function submit(event?: FormEvent) {
    event?.preventDefault();
    if (!canSend || !text.trim()) return;
    chat.send(text.trim());
    setText("");
    setUsage(undefined);
  }

  function onKeyDown(event: KeyboardEvent) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  async function toggleUsage() {
    setUsage(usage ? undefined : await conversationUsage(id).catch(() => undefined));
  }

  return (
    <main className="chat">
      <header className="bar">
        <button type="button" className="back" aria-label="Back to chats" onClick={onBack}>
          ←
        </button>
        <span className="avatar" aria-hidden="true">
          A
        </span>
        <div className="who">
          <h1>Alumnx AI Labs Assistant</h1>
          <p role="status">{chat.sending ? "typing…" : STATUS_TEXT[status]}</p>
        </div>
        {replied.length > 0 && (
          <button
            type="button"
            className="bar-button"
            aria-expanded={!!usage}
            onClick={() => void toggleUsage()}
          >
            Chat cost
          </button>
        )}
      </header>
      {usage && (
        <section className="chat-usage" aria-label="Tokens and cost for this chat">
          <UsageTable usage={usage} />
        </section>
      )}
      <section className="messages" aria-live="polite">
        {chat.loading && <p className="notice">Loading…</p>}
        {chat.loadError && (
          <p className="notice" role="alert">
            {chat.loadError}{" "}
            <button type="button" onClick={() => void chat.reload()}>
              Try again
            </button>
          </p>
        )}
        {!chat.loading && !chat.loadError && chat.messages.length === 0 && (
          <div className="welcome">
            <p className="notice">
              Hi! I'm an AI assistant. Ask me about Alumnx programs, fees, dates or AI careers.
              The Alumnx team may read chats to improve the answers.
            </p>
            {SUGGESTIONS.map((suggestion) => (
              <button key={suggestion} type="button" onClick={() => chat.send(suggestion)}>
                {suggestion}
              </button>
            ))}
          </div>
        )}
        {chat.messages.map((message, index) => {
          const previous = chat.messages[index - 1];
          const clientId = message.client_message_id ?? "";
          const done = message.role === "assistant" || answered.has(message.id);
          const state = done ? "sent" : chat.sending === clientId ? "sending" : "failed";
          return (
            <Fragment key={message.client_message_id ?? message.id}>
              {(!previous || day(previous.created_at) !== day(message.created_at)) && (
                <p className="day">{day(message.created_at)}</p>
              )}
              <MessageBubble
                message={message}
                sendState={state}
                error={chat.sendErrors[clientId]}
                onRetry={chat.sending ? undefined : () => chat.retry(message)}
              />
            </Fragment>
          );
        })}
        {chat.sending && (
          <div className="bubble assistant typing" aria-label="Assistant is typing">
            <i />
            <i />
            <i />
          </div>
        )}
        <div ref={bottom} />
      </section>
      <form className="composer" onSubmit={submit}>
        <AttachButton conversationId={id} onDone={() => void chat.reload().then(onChange)} />
        <textarea
          aria-label="Message"
          placeholder="Type a message"
          rows={1}
          maxLength={2000}
          value={text}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={onKeyDown}
        />
        <button type="submit" disabled={!canSend || !text.trim()}>
          Send
        </button>
      </form>
    </main>
  );
}
