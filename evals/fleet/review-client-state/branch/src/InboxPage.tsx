import { useEffect } from "react";
import type { createInbox } from "./inbox.ts";
import type { createLabelMenu } from "./labelMenu.ts";
import { LabelMenu } from "./LabelMenu.tsx";
import type { createReplyDraft } from "./replyDraft.ts";
import { ReplyBox } from "./ReplyBox.tsx";
import { useStore } from "./store.ts";

interface Props {
  inbox: ReturnType<typeof createInbox>;
  menu: ReturnType<typeof createLabelMenu>;
  draft: ReturnType<typeof createReplyDraft>;
}

export function InboxPage({ inbox, menu, draft }: Props) {
  const { tickets, selected, archiving, removed, loading, error } = useStore(inbox.store);
  useEffect(() => {
    void inbox.load();
    window.addEventListener("focus", inbox.refresh);
    return () => window.removeEventListener("focus", inbox.refresh);
  }, [inbox]);

  function openTicket(id: string) {
    void inbox.markRead(id);
    void draft.open(id);
  }

  if (loading && tickets.length === 0) return <p>Loading…</p>;
  return (
    <>
      {error && <p role="alert">Something went wrong: {error}</p>}
      <button disabled={selected.size === 0 || archiving} onClick={inbox.archiveSelected}>
        Archive {selected.size} selected
      </button>
      <ul>
        {tickets.map((t) => (
          <li key={t.id}>
            <input
              type="checkbox"
              aria-label={`Select ${t.subject}`}
              checked={selected.has(t.id)}
              onChange={() => inbox.toggleSelected(t.id)}
            />
            <button onClick={() => openTicket(t.id)}>
              {t.unread ? <strong>{t.subject}</strong> : t.subject} <small>{t.customer}</small>
            </button>
            <LabelMenu menu={menu} ticket={t} onToggle={(labelId) => inbox.toggleLabel(t.id, labelId)} />
            <button onClick={() => inbox.remove(t.id)}>Delete</button>
          </li>
        ))}
      </ul>
      {removed && (
        <p role="status">
          Deleted “{removed.subject}”. <button onClick={inbox.undoRemove}>Undo</button>
        </p>
      )}
      <ReplyBox draft={draft} />
    </>
  );
}
