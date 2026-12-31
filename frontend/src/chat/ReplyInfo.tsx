import type { Message, Usage } from "../api";

const VERIFICATION = {
  verified: "Checked against the Knowledge Base",
  unverified: "Not checked",
  skipped: "No facts to check",
  failed: "Didn't pass the check, so a safe reply was sent",
};

export const STAGES: Record<string, string> = {
  retrieve: "Search",
  agent: "Answer",
  verify: "Check",
  turn_analysis: "Labels",
  resume_extract: "Resume",
  job_search: "Job search",
  job_rank: "Job ranking",
  kb_index: "Preparing the Knowledge Base",
};

const usd = (value: number) => `$${value.toFixed(value < 0.01 ? 5 : 4)}`;

export function UsageTable({ usage }: { usage: Usage }) {
  const rows = [...usage.stages, { ...usage, stage: "Total" }];
  return (
    <div className="usage-scroll">
      <table className="usage">
        <thead>
          <tr>
            <th>Step</th>
            <th>In</th>
            <th>Cached</th>
            <th>Out</th>
            <th>Thinking</th>
            <th>Cost</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.stage}>
              <th scope="row">{STAGES[row.stage] ?? row.stage}</th>
              <td>{row.input_tokens.toLocaleString()}</td>
              <td>{row.cached_tokens.toLocaleString()}</td>
              <td>{row.output_tokens.toLocaleString()}</td>
              <td>{row.thinking_tokens.toLocaleString()}</td>
              <td>{usd(row.cost_usd)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ReplyInfo({ message }: { message: Message }) {
  return (
    <div className="reply-info">
      <p>
        <strong>Source: </strong>
        {message.sections.length
          ? message.sections.map((s) => `${s.id} ${s.title}`).join(", ")
          : message.outcome === "not_in_kb"
            ? "Not in the Knowledge Base"
            : "None cited"}
      </p>
      {message.verification && (
        <p>
          <strong>Check: </strong>
          {VERIFICATION[message.verification]}
        </p>
      )}
      {message.usage && (
        <>
          <p>
            <strong>Time: </strong>
            {(message.usage.latency_ms / 1000).toFixed(1)} s
          </p>
          <UsageTable usage={message.usage} />
        </>
      )}
    </div>
  );
}
