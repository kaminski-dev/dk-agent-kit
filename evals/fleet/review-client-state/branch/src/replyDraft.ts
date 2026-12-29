import type { Api } from "./api.ts";
import { createStore } from "./createStore.ts";

export const SAVE_MS = 800;

export interface ReplyDraftState {
  ticketId: string | null;
  text: string;
  status: "loading" | "saved" | "unsaved" | "failed" | "unavailable";
}

/** The reply being written to the open ticket, saved on the server when the typing pauses. */
export function createReplyDraft(api: Api) {
  const store = createStore<ReplyDraftState>({ ticketId: null, text: "", status: "saved" });
  let timer: ReturnType<typeof setTimeout> | undefined;
  // What was typed and the server has not confirmed, by ticket. It outlives a failed save and a switch of tickets.
  const unsaved = new Map<string, string>();

  async function open(ticketId: string) {
    const now = store.get();
    if (now.ticketId === ticketId && now.status !== "unavailable") return;
    clearTimeout(timer);
    if (now.ticketId !== null) void save(now.ticketId);
    const typed = unsaved.get(ticketId);
    if (typed !== undefined) return type(typed, ticketId);
    store.set({ ticketId, text: "", status: "loading" });
    try {
      const text = await api.draft(ticketId);
      if (store.get().ticketId !== ticketId || unsaved.has(ticketId)) return;
      store.set({ text, status: "saved" });
    } catch {
      if (store.get().ticketId === ticketId && !unsaved.has(ticketId)) store.set({ status: "unavailable" });
    }
  }

  function type(text: string, ticketId = store.get().ticketId) {
    if (ticketId === null) return;
    unsaved.set(ticketId, text);
    store.set({ ticketId, text, status: "unsaved" });
    clearTimeout(timer);
    timer = setTimeout(() => void save(ticketId), SAVE_MS);
  }

  async function save(ticketId: string) {
    const text = unsaved.get(ticketId);
    if (text === undefined) return;
    try {
      await api.saveDraft(ticketId, text);
      if (unsaved.get(ticketId) !== text) return;
      unsaved.delete(ticketId);
      if (store.get().ticketId === ticketId) store.set({ status: "saved" });
    } catch {
      if (store.get().ticketId === ticketId && unsaved.get(ticketId) === text) store.set({ status: "failed" });
    }
  }

  return { store, open, type: (text: string) => type(text) };
}
