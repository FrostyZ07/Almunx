import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { ApiError } from "../api";
import { Conversations } from "./Conversations";
import { get, post, type Gap, type Health, type Overview, type ReviewItem } from "./dashboardApi";
import { GapsPanel, HealthPanel, OverviewPanel } from "./panels";
import { ReviewQueue } from "./ReviewQueue";
import "./dashboard.css";

const TABS = ["Overview", "Knowledge gaps", "Review queue", "Conversations", "Quality and health"];
const PERIODS = [
  { days: 1, name: "Last 24 hours" },
  { days: 7, name: "Last 7 days" },
  { days: 30, name: "Last 30 days" },
  { days: 365, name: "Last year" },
];

/** Shown at /dashboard. */
export function Dashboard() {
  const [signedOut, setSignedOut] = useState(false);
  const [visit, setVisit] = useState(0);
  const [tab, setTab] = useState(TABS[0]);
  const [days, setDays] = useState(7);
  const onSignedOut = useCallback(() => setSignedOut(true), []);

  if (signedOut) {
    return (
      <SignIn
        onDone={() => {
          setSignedOut(false);
          setVisit(visit + 1);
        }}
      />
    );
  }
  const load = { onSignedOut };
  const view = `${tab} ${days} ${visit}`; // a new view starts fresh instead of showing old numbers
  return (
    <div className="dash">
      <header className="bar">
        <h1>Alumnx assistant dashboard</h1>
        <a href="/">Open chat</a>
      </header>
      <div className="dash-controls">
        <nav aria-label="Dashboard pages">
          {TABS.map((name) => (
            <button
              key={name}
              type="button"
              aria-current={name === tab ? "page" : undefined}
              onClick={() => setTab(name)}
            >
              {name}
            </button>
          ))}
        </nav>
        {tab !== "Review queue" && (
          <label>
            Period{" "}
            <select value={days} onChange={(event) => setDays(Number(event.target.value))}>
              {PERIODS.map((period) => (
                <option key={period.days} value={period.days}>
                  {period.name}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      <main>
        {tab === "Overview" && (
          <Loaded<Overview> key={view} {...load} path={`overview?days=${days}`}>
            {(data) => <OverviewPanel data={data} />}
          </Loaded>
        )}
        {tab === "Knowledge gaps" && (
          <Loaded<Gap[]> key={view} {...load} path={`gaps?days=${days}`}>
            {(data) => <GapsPanel gaps={data} />}
          </Loaded>
        )}
        {tab === "Review queue" && (
          <Loaded<ReviewItem[]> key={view} {...load} path="review">
            {(data, reload) => <ReviewQueue items={data} onClosed={reload} />}
          </Loaded>
        )}
        {tab === "Conversations" && <Conversations key={view} {...load} days={days} />}
        {tab === "Quality and health" && (
          <Loaded<Health> key={view} {...load} path={`health?days=${days}`}>
            {(data) => <HealthPanel data={data} />}
          </Loaded>
        )}
      </main>
    </div>
  );
}

interface LoadedProps<T> {
  path: string;
  onSignedOut: () => void;
  children: (data: T, reload: () => void) => ReactNode;
}

/** Fetches one part of the dashboard, and shows loading, errors and sign-in when needed. */
export function Loaded<T>({ path, onSignedOut, children }: LoadedProps<T>) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<string>();
  const [tries, setTries] = useState(0);
  const reload = () => setTries((n) => n + 1);

  useEffect(() => {
    let current = true;
    setError(undefined);
    get<T>(path)
      .then((result) => current && setData(result))
      .catch((problem: unknown) => {
        if (!current) return;
        if (problem instanceof ApiError && problem.status === 401) onSignedOut();
        else setError(problem instanceof ApiError ? problem.message : "Something went wrong.");
      });
    return () => {
      current = false;
    };
  }, [path, tries, onSignedOut]);

  if (error) {
    return (
      <p role="alert">
        {error}{" "}
        <button type="button" onClick={reload}>
          Try again
        </button>
      </p>
    );
  }
  return data === undefined ? <p role="status">Loading…</p> : children(data, reload);
}

function SignIn({ onDone }: { onDone: () => void }) {
  const [passcode, setPasscode] = useState("");
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      await post("session", { passcode });
      onDone();
    } catch (problem) {
      setError(problem instanceof ApiError ? problem.message : "Something went wrong.");
      setBusy(false);
    }
  }

  return (
    <form className="sign-in" onSubmit={submit}>
      <h1>Alumnx assistant dashboard</h1>
      <label htmlFor="passcode">Passcode</label>
      <input
        id="passcode"
        type="password"
        autoComplete="current-password"
        value={passcode}
        onChange={(event) => setPasscode(event.target.value)}
      />
      {error && <p role="alert">{error}</p>}
      <button type="submit" className="primary" disabled={busy || !passcode}>
        Open dashboard
      </button>
    </form>
  );
}
