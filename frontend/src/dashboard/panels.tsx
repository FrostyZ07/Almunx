import type { ReactNode } from "react";
import { STAGES, UsageTable } from "../chat/ReplyInfo";
import {
  FEELINGS,
  TYPES,
  usd,
  when,
  type EvalRun,
  type FeelingCounts,
  type Gap,
  type Health,
  type Overview,
} from "./dashboardApi";

const plural = (count: number, word: string) =>
  `${count.toLocaleString()} ${word}${count === 1 ? "" : "s"}`;

function Tile({ name, value, detail }: { name: string; value: string; detail?: string }) {
  return (
    <div className="tile">
      <dt>{name}</dt>
      <dd>{value}</dd>
      {detail && <dd className="tile-detail">{detail}</dd>}
    </div>
  );
}

function Card({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section className="card">
      <h2>{title}</h2>
      {note && <p className="note">{note}</p>}
      {children}
    </section>
  );
}

/** Horizontal bars. Every value is written beside its bar, so nothing depends on hovering. */
function Bars({ rows }: { rows: { name: string; count: number }[] }) {
  const most = Math.max(1, ...rows.map((row) => row.count));
  if (rows.length === 0) return <p className="note">Nothing in this period.</p>;
  return (
    <table className="bars">
      <tbody>
        {rows.map((row) => (
          <tr key={row.name}>
            <th scope="row">{row.name}</th>
            <td>
              <span className="bar-track">
                <i style={{ width: `${(row.count / most) * 100}%` }} />
              </span>
            </td>
            <td className="number">{row.count.toLocaleString()}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const feelingRows = (counts: FeelingCounts) =>
  (Object.keys(FEELINGS) as (keyof FeelingCounts)[]).map((label) => ({
    name: FEELINGS[label],
    count: counts[label],
  }));

export function OverviewPanel({ data }: { data: Overview }) {
  const { usage, agreement } = data;
  const tokens = usage.input_tokens + usage.output_tokens + usage.thinking_tokens;
  return (
    <>
      <dl className="tiles">
        <Tile name="Questions" value={data.questions.toLocaleString()} detail={`in ${plural(data.chats, "chat")}`} />
        <Tile name="Tokens" value={tokens.toLocaleString()} detail={plural(usage.calls, "call")} />
        <Tile name="Cost" value={usd(usage.cost_usd)} detail="at Gemini's paid prices" />
        <Tile
          name="Cost per question"
          value={data.questions ? usd(usage.cost_usd / data.questions) : "–"}
          detail="all steps included"
        />
      </dl>
      <div className="cards">
        <Card title="Human Provided feedback" note="Buttons that people pressed under a reply.">
          <Bars rows={feelingRows(data.sentiment.human)} />
        </Card>
        <Card title="AI Evaluated sentiment" note="The AI's guess from what people wrote. Never mixed with ratings.">
          <Bars rows={feelingRows(data.sentiment.ai)} />
          <p className="note">
            {agreement.rated_by_both
              ? `Matches the person's own rating on ${agreement.same} of ${agreement.rated_by_both} replies that have both.`
              : "No reply has both kinds yet, so the guesses can't be compared."}
          </p>
        </Card>
        <Card title="What people ask about">
          <Bars rows={data.question_types.map((t) => ({ name: TYPES[t.name] ?? t.name, count: t.count }))} />
        </Card>
        <Card title="Questions per day" note="Days in India time. Days without questions are left out.">
          <Bars
            rows={data.daily.map((d) => ({
              name: new Date(`${d.day}T00:00`).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }),
              count: d.questions,
            }))}
          />
        </Card>
      </div>
      <Card title="Tokens and cost by step">
        <UsageTable usage={usage} />
      </Card>
    </>
  );
}

export function GapsPanel({ gaps }: { gaps: Gap[] }) {
  if (gaps.length === 0) {
    return <p>No unanswered questions in this period.</p>;
  }
  return (
    <>
      <p className="note">Questions the Knowledge Base couldn't answer. The biggest group is the best place to add facts.</p>
      {gaps.map((gap) => (
        <Card key={gap.question_type} title={`${TYPES[gap.question_type] ?? gap.question_type}: ${gap.count}`}>
          <ul className="questions">
            {gap.questions.map((question, index) => (
              <li key={index}>{question}</li>
            ))}
          </ul>
          {gap.count > gap.questions.length && <p className="note">Showing the newest {gap.questions.length}.</p>}
        </Card>
      ))}
    </>
  );
}

const OUTCOMES: Record<string, string> = {
  answered: "Answered",
  not_in_kb: "Not in the Knowledge Base",
  safe_reply: "Blocked, safe reply sent",
};
const CHECKS: Record<string, string> = {
  verified: "checked",
  unverified: "not checked",
  skipped: "no facts to check",
  failed: "failed the check",
};

const seconds = (ms: number | null) => (ms === null ? "–" : `${(ms / 1000).toFixed(1)} s`);

export function HealthPanel({ data }: { data: Health }) {
  const calls = data.calls.reduce((sum, row) => sum + row.calls, 0);
  const errors = data.calls.reduce((sum, row) => sum + row.errors, 0);
  const waiting = (data.tasks.queued ?? 0) + (data.tasks.running ?? 0);
  return (
    <>
      <dl className="tiles">
        <Tile name="Typical reply time" value={seconds(data.median_ms)} detail="half are faster" />
        <Tile name="Slow reply time" value={seconds(data.p95_ms)} detail="95% are faster" />
        <Tile
          name="Failed calls"
          value={calls ? `${((errors / calls) * 100).toFixed(1)}%` : "–"}
          detail={`${errors} of ${plural(calls, "call")}`}
        />
        <Tile name="Labels waiting" value={String(waiting)} detail={`${data.tasks.failed ?? 0} failed for good`} />
      </dl>
      <div className="cards">
        <Card title="How replies ended">
          <Bars
            rows={data.replies.map((row) => ({
              name: row.outcome
                ? `${OUTCOMES[row.outcome] ?? row.outcome}, ${CHECKS[row.verification ?? ""] ?? "not checked"}`
                : "Other",
              count: row.count,
            }))}
          />
        </Card>
        <Card title="Failed calls by step">
          <table className="plain-table">
            <thead>
              <tr>
                <th>Step</th>
                <th className="number">Calls</th>
                <th className="number">Failed</th>
              </tr>
            </thead>
            <tbody>
              {data.calls.map((row) => (
                <tr key={row.stage}>
                  <th scope="row">{STAGES[row.stage] ?? row.stage}</th>
                  <td className="number">{row.calls.toLocaleString()}</td>
                  <td className="number">{row.errors.toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      </div>
      {data.evals.length === 0 && <p className="note">No test runs yet.</p>}
      {data.evals.map((run) => (
        <TestRun key={run.id} run={run} />
      ))}
    </>
  );
}

const VARIANTS: Record<string, string> = {
  no_verifier: "reply check off",
  swapped_fee: "fee changed on purpose, must pass",
  no_fees: "fees removed on purpose, must fail",
  no_refusal_rule: "“I don't know” rule removed on purpose",
};

function TestRun({ run }: { run: EvalRun }) {
  const { summary } = run;
  const notes = [
    run.smoke && "Short run with the riskiest cases only.",
    !summary.complete && "Not finished, so some targets aren't decided yet.",
    summary.unapproved > 0 && `Draft: ${plural(summary.unapproved, "expected answer")} not checked by a person yet.`,
    summary.cost_per_question !== null && `Cost per question: ${usd(summary.cost_per_question)}.`,
  ].filter(Boolean);
  const failed = Object.values(summary.sets).flatMap((set) => set.failed);
  return (
    <Card
      title={`Test run ${run.id}, ${when(run.started_at)}${run.variant === "normal" ? "" : `: ${VARIANTS[run.variant] ?? run.variant}`}`}
      note={notes.join(" ")}
    >
      <div className="table-scroll">
        <table className="plain-table">
          <thead>
            <tr>
              <th>Measure</th>
              <th>Result</th>
              <th>Target</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {summary.gates.map((gate) => (
              <tr key={gate.name}>
                <th scope="row">{gate.name}</th>
                <td>{gate.value}</td>
                <td>{gate.target}</td>
                <td>{gate.passed === null ? "Not finished" : gate.passed ? "✓ Met" : "✗ Not met"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {failed.length > 0 && <p className="note">Failed: {failed.join(", ")}</p>}
    </Card>
  );
}
