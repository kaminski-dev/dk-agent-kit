import type { Api, Label } from "./api.ts";
import { createStore } from "./createStore.ts";
import type { createInbox } from "./inbox.ts";

export interface LabelMenuState {
  ticketId: string | null;
  options: Label[];
  loading: boolean;
  error: string | null;
}

const CLOSED: LabelMenuState = { ticketId: null, options: [], loading: false, error: null };

/** One menu for the whole list. Suggestions depend on the ticket's text, so every open asks the server again. */
export function createLabelMenu(api: Api, inbox: Pick<ReturnType<typeof createInbox>, "toggleLabel">) {
  const store = createStore<LabelMenuState>(CLOSED);

  async function open(ticketId: string) {
    store.set({ ...CLOSED, ticketId, loading: true });
    try {
      const options = await api.labelsFor(ticketId);
      // The menu may be closed by now, or open on another ticket.
      if (store.get().ticketId !== ticketId) return;
      store.set({ options, loading: false });
    } catch (e) {
      if (store.get().ticketId !== ticketId) return;
      store.set({ loading: false, error: (e as Error).message });
    }
  }

  /** Adds a label that does not exist yet and puts it on the ticket. */
  async function create(name: string) {
    try {
      const label = await api.createLabel(name);
      const { ticketId, options } = store.get();
      if (ticketId === null) return;
      store.set({ options: [...options, label], error: null });
      await inbox.toggleLabel(ticketId, label.id);
    } catch (e) {
      store.set({ error: (e as Error).message });
    }
  }

  return { store, open, create, close: () => store.set(CLOSED) };
}
