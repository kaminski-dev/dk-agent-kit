import type { Api, Ticket } from "./api.ts";
import { createStore } from "./createStore.ts";

export interface InboxState {
  tickets: Ticket[];
  loading: boolean;
  error: string | null;
}

export function createInbox(api: Api) {
  const store = createStore<InboxState>({ tickets: [], loading: false, error: null });

  async function load() {
    store.set({ loading: true, error: null });
    try {
      store.set({ tickets: await api.tickets(), loading: false });
    } catch (e) {
      store.set({ loading: false, error: (e as Error).message });
    }
  }

  function patch(id: string, change: Partial<Ticket>) {
    store.set({ tickets: store.get().tickets.map((t) => (t.id === id ? { ...t, ...change } : t)) });
  }

  async function markRead(id: string) {
    patch(id, { unread: false });
    await api.markRead(id).catch(() => patch(id, { unread: true }));
  }

  return { store, load, markRead };
}
