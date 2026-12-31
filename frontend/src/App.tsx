import { useApiStatus } from "./useApiStatus";

const STATUS_TEXT = {
  connecting: "connecting…",
  online: "online",
  offline: "can't reach the server",
};

export function App() {
  const status = useApiStatus();

  return (
    <div className="app">
      <aside className="sidebar">
        <header className="bar">Chats</header>
        <p className="empty">Your chats will appear here.</p>
      </aside>
      <main className="chat">
        <header className="bar">
          <span className="avatar" aria-hidden="true">A</span>
          <div>
            <h1>Alumnx AI Labs Assistant</h1>
            <p role="status">{STATUS_TEXT[status]}</p>
          </div>
        </header>
        <section className="messages">
          <p className="notice">This assistant is being built. Chat opens in the next release.</p>
        </section>
        <form className="composer" onSubmit={(event) => event.preventDefault()}>
          <input aria-label="Message" placeholder="Type a message" disabled />
          <button disabled>Send</button>
        </form>
      </main>
    </div>
  );
}
