import type { createReplyDraft } from "./replyDraft.ts";
import { useStore } from "./store.ts";

const STATUS = { loading: "Loading…", saved: "Saved", unsaved: "Saving…", failed: "Not saved", unavailable: "Could not load the draft; open the ticket again" };

export function ReplyBox({ draft }: { draft: ReturnType<typeof createReplyDraft> }) {
  const { ticketId, text, status } = useStore(draft.store);
  if (ticketId === null) return null;
  return (
    <section>
      <textarea
        aria-label="Reply"
        value={text}
        disabled={status === "loading" || status === "unavailable"}
        onChange={(e) => draft.type(e.target.value)}
      />
      <small role="status">{STATUS[status]}</small>
    </section>
  );
}
