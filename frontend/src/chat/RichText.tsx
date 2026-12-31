import type { ReactNode } from "react";

// **bold**, web links, email addresses, and the alumnx.com links the Knowledge Base writes bare.
const INLINE =
  /\*\*(.+?)\*\*|(https?:\/\/[^\s<>()]+[^\s<>().,!?:;])|([\w.+-]+@[\w-]+(?:\.[\w-]+)+)|(\balumnx\.com(?:\/[\w/-]*)?)/g;

function inline(text: string): ReactNode[] {
  const parts: ReactNode[] = [];
  let end = 0;
  for (const match of text.matchAll(INLINE)) {
    const [whole, bold, url, email, site] = match;
    parts.push(text.slice(end, match.index));
    end = match.index + whole.length;
    if (bold) {
      parts.push(<strong key={match.index}>{inline(bold)}</strong>);
    } else {
      const href = url ?? (email ? `mailto:${email}` : `https://${site}`);
      parts.push(
        <a key={match.index} href={href} target="_blank" rel="noopener noreferrer">
          {whole}
        </a>,
      );
    }
  }
  parts.push(text.slice(end));
  return parts;
}

/** The few formats the assistant may use. Builds React elements, so a reply can't inject HTML. */
export function RichText({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  let bullets: ReactNode[] = [];
  const closeList = () => {
    if (bullets.length) blocks.push(<ul key={blocks.length}>{bullets}</ul>);
    bullets = [];
  };
  text.split("\n").forEach((line, index) => {
    const bullet = /^\s*[-*•]\s+(.*)$/.exec(line);
    if (bullet) {
      bullets.push(<li key={index}>{inline(bullet[1]!)}</li>);
      return;
    }
    closeList();
    if (line.trim()) blocks.push(<p key={blocks.length}>{inline(line)}</p>);
  });
  closeList();
  return <div className="rich-text">{blocks}</div>;
}
