import { useEffect, useState } from "react";

export type ApiStatus = "connecting" | "online" | "offline";

const RETRY_MS = 5_000;
// Render's free tier can take about a minute to wake, so don't call it offline before then.
const GIVE_UP_MS = 90_000;

export function useApiStatus(): ApiStatus {
  const [status, setStatus] = useState<ApiStatus>("connecting");

  useEffect(() => {
    const started = Date.now();
    let timer: number | undefined;
    let stopped = false;

    async function check() {
      const ok = await fetch("/api/healthz")
        .then(async (response) => response.ok && (await response.json()).status === "ok")
        .catch(() => false);
      if (stopped) return;
      if (ok) {
        setStatus("online");
        return;
      }
      if (Date.now() - started > GIVE_UP_MS) setStatus("offline");
      timer = window.setTimeout(check, RETRY_MS);
    }

    void check();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, []);

  return status;
}
