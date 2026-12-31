import { lazy, Suspense } from "react";
import { ChatPage } from "./chat/ChatPage";

const Dashboard = lazy(() =>
  import("./dashboard/Dashboard").then((module) => ({ default: module.Dashboard })),
);

export function App() {
  if (window.location.pathname.startsWith("/dashboard")) {
    return (
      <Suspense fallback={<p className="empty">Loading…</p>}>
        <Dashboard />
      </Suspense>
    );
  }
  return <ChatPage />;
}
