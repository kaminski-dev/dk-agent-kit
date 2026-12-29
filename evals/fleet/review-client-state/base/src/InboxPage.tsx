import { useEffect } from "react";
import type { createInbox } from "./inbox.ts";
import { useStore } from "./store.ts";

export function InboxPage({ inbox }: { inbox: ReturnType<typeof createInbox> }) {
  const { tickets, loading, error } = useStore(inbox.store);
  useEffect(() => void inbox.load(), [inbox]);

  if (error) return <p role="alert">Could not load the inbox: {error}</p>;
  if (loading && tickets.length === 0) return <p>Loading…</p>;
  return (
    <ul>
      {tickets.map((t) => (
        <li key={t.id} onClick={() => inbox.markRead(t.id)}>
          {t.unread ? <strong>{t.subject}</strong> : t.subject} <small>{t.customer}</small>
        </li>
      ))}
    </ul>
  );
}
