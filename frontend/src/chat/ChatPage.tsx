import { useCallback, useEffect, useState } from "react";
import { listConversations, type Conversation as Summary } from "../api";
import { useApiStatus } from "../useApiStatus";
import { Conversation } from "./Conversation";

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

function shortDate(iso: string) {
  const date = new Date(iso);
  return date.toDateString() === new Date().toDateString()
    ? date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
    : date.toLocaleDateString([], { day: "numeric", month: "short" });
}

export function ChatPage() {
  const status = useApiStatus();
  const [chats, setChats] = useState<Summary[]>();
  // The open chat's id is in the address, so a reload or bookmark returns to it.
  const [open, setOpen] = useState(() => {
    const id = window.location.hash.slice(1);
    return UUID.test(id) ? { id, isNew: false } : { id: crypto.randomUUID(), isNew: true };
  });
  const [listOnPhone, setListOnPhone] = useState(false);

  const refresh = useCallback(() => {
    listConversations()
      .then(setChats)
      .catch(() => undefined); // the header already shows that the server can't be reached
  }, []);

  useEffect(() => {
    if (status === "online") refresh();
  }, [status, refresh]);

  function show(id: string, isNew: boolean) {
    setOpen({ id, isNew });
    setListOnPhone(false);
    window.history.replaceState(null, "", isNew ? window.location.pathname : `#${id}`);
  }

  function onChange() {
    window.history.replaceState(null, "", `#${open.id}`);
    refresh();
  }

  return (
    <div className={`app ${listOnPhone ? "show-list" : ""}`}>
      <aside className="sidebar">
        <header className="bar">
          <h2>Chats</h2>
          <button
            type="button"
            className="bar-button"
            onClick={() => show(crypto.randomUUID(), true)}
          >
            New chat
          </button>
        </header>
        {chats?.length === 0 && <p className="empty">Your chats will appear here.</p>}
        <nav aria-label="Chats">
          {chats?.map((chat) => (
            <button
              key={chat.id}
              type="button"
              className="chat-row"
              aria-current={chat.id === open.id}
              onClick={() => chat.id !== open.id ? show(chat.id, false) : setListOnPhone(false)}
            >
              <span className="chat-title">{chat.title}</span>
              <time dateTime={chat.updated_at}>{shortDate(chat.updated_at)}</time>
              <span className="chat-last">{chat.last_message?.replaceAll("**", "")}</span>
            </button>
          ))}
        </nav>
      </aside>
      <Conversation
        key={open.id}
        id={open.id}
        isNew={open.isNew}
        status={status}
        onBack={() => setListOnPhone(true)}
        onChange={onChange}
      />
    </div>
  );
}
