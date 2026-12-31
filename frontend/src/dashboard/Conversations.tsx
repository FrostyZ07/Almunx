import { useState } from "react";
import { ReplyInfo } from "../chat/ReplyInfo";
import { RichText } from "../chat/RichText";
import { Loaded } from "./Dashboard";
import { FEELINGS, usd, when, type ChatSummary, type StaffMessage } from "./dashboardApi";

export function Conversations({ days, onSignedOut }: { days: number; onSignedOut: () => void }) {
  const [open, setOpen] = useState<ChatSummary>();
  if (open) {
    return (
      <>
        <button type="button" className="link" onClick={() => setOpen(undefined)}>
          ← All conversations
        </button>
        <h2>{open.title}</h2>
        <Loaded<StaffMessage[]> path={`conversations/${open.id}`} onSignedOut={onSignedOut}>
          {(messages) => messages.map((message) => <Entry key={message.id} message={message} />)}
        </Loaded>
      </>
    );
  }
  return (
    <Loaded<ChatSummary[]> path={`conversations?days=${days}`} onSignedOut={onSignedOut}>
      {(chats) =>
        chats.length === 0 ? (
          <p>No conversations in this period.</p>
        ) : (
          <div className="card table-scroll">
            <table className="plain-table">
              <thead>
                <tr>
                  <th>Conversation</th>
                  <th>Last message</th>
                  <th className="number">Questions</th>
                  <th className="number">Rated not happy</th>
                  <th className="number">Cost</th>
                </tr>
              </thead>
              <tbody>
                {chats.map((chat) => (
                  <tr key={chat.id}>
                    <th scope="row">
                      <button type="button" className="link" onClick={() => setOpen(chat)}>
                        {chat.title}
                      </button>
                    </th>
                    <td>{when(chat.updated_at)}</td>
                    <td className="number">{chat.questions}</td>
                    <td className="number">{chat.unhappy}</td>
                    <td className="number">{usd(chat.cost_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      }
    </Loaded>
  );
}

function Entry({ message }: { message: StaffMessage }) {
  if (message.role === "user") {
    return (
      <p className="asked">
        {message.text} <time dateTime={message.created_at}>{when(message.created_at)}</time>
      </p>
    );
  }
  return (
    <article className="card">
      <RichText text={message.text} />
      <p className="tags">
        <span>Human Provided: {message.feedback ? FEELINGS[message.feedback] : "no rating"}</span>
        <span>AI Evaluated: {message.ai_feeling ? FEELINGS[message.ai_feeling] : "not labelled"}</span>
      </p>
      <ReplyInfo message={message} />
    </article>
  );
}
