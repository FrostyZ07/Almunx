import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, listMessages, sendMessage, type Message, type NewMessage } from "../api";

function draftMessage(message: NewMessage): Message {
  return {
    id: message.client_message_id,
    role: "user",
    text: message.text,
    client_message_id: message.client_message_id,
    reply_to: null,
    outcome: null,
    verification: null,
    sections: [],
    cards: [],
    release_id: null,
    created_at: new Date().toISOString(),
    usage: null,
    feedback: null,
  };
}

const errorText = (error: unknown) =>
  error instanceof ApiError ? error.message : "Something went wrong. Please try again.";

/** Messages of one chat. Mount one per conversation id, so chats never mix. */
export function useChat(conversationId: string, isNew: boolean, onChange: () => void) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [loading, setLoading] = useState(!isNew);
  const [loadError, setLoadError] = useState<string>();
  const [sending, setSending] = useState<string>(); // client_message_id
  const [sendErrors, setSendErrors] = useState<Record<string, string>>({});
  const startedNew = useRef(isNew);

  const load = useCallback(async () => {
    setLoadError(undefined);
    try {
      setMessages(await listMessages(conversationId));
    } catch (error) {
      setLoadError(errorText(error));
    } finally {
      setLoading(false);
    }
  }, [conversationId]);

  useEffect(() => {
    if (!startedNew.current) void load();
  }, [load]);

  async function deliver(message: NewMessage) {
    setSending(message.client_message_id);
    setSendErrors(({ [message.client_message_id]: _, ...rest }) => rest);
    try {
      const reply = await sendMessage(message);
      setMessages((current) => [
        // A draft takes its saved id, which links it to this reply.
        ...current.map((m) =>
          m.client_message_id === message.client_message_id ? { ...m, id: reply.reply_to! } : m,
        ),
        reply,
      ]);
    } catch (error) {
      setSendErrors((current) => ({ ...current, [message.client_message_id]: errorText(error) }));
    } finally {
      setSending(undefined);
      onChange();
    }
  }

  function send(text: string) {
    const message = {
      conversation_id: conversationId,
      client_message_id: crypto.randomUUID(),
      text,
    };
    setMessages((current) => [...current, draftMessage(message)]);
    void deliver(message);
  }

  function retry(message: Message) {
    void deliver({
      conversation_id: conversationId,
      client_message_id: message.client_message_id!,
      text: message.text,
    });
  }

  return { messages, loading, loadError, reload: load, sending, sendErrors, send, retry };
}
