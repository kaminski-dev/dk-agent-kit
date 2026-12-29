import type { Api, Ticket } from "./api.ts";
import { createStore } from "./createStore.ts";

export const UNDO_MS = 5000;

interface Removal {
  ticket: Ticket;
  index: number;
  timer: ReturnType<typeof setTimeout>;
}

export interface InboxState {
  tickets: Ticket[];
  selected: ReadonlySet<string>;
  archiving: boolean;
  removed: Ticket | null;
  loading: boolean;
  error: string | null;
}

export function createInbox(api: Api) {
  const store = createStore<InboxState>({
    tickets: [],
    selected: new Set(),
    archiving: false,
    removed: null,
    loading: false,
    error: null,
  });
  let removal: Removal | null = null;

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

  /** Brings the list up to date without the loading state, for a page that comes back into view. */
  async function refresh() {
    try {
      const served = await api.tickets();
      // The server still has the ticket whose undo toast is up.
      const tickets = served.filter((t) => t.id !== removal?.ticket.id);
      const ids = new Set(tickets.map((t) => t.id));
      store.set({ tickets, error: null, selected: new Set([...store.get().selected].filter((id) => ids.has(id))) });
    } catch {
      // The list on screen is still good; the next refresh tries again.
    }
  }

  function showLabel(id: string, labelId: string, on: boolean) {
    const others = store.get().tickets.find((t) => t.id === id)?.labels.filter((l) => l !== labelId) ?? [];
    patch(id, { labels: on ? [...others, labelId] : others });
  }

  async function toggleLabel(id: string, labelId: string) {
    const on = !store.get().tickets.find((t) => t.id === id)?.labels.includes(labelId);
    showLabel(id, labelId, on);
    store.set({ error: null });
    try {
      await (on ? api.addLabel(id, labelId) : api.dropLabel(id, labelId));
    } catch (e) {
      showLabel(id, labelId, !on);
      store.set({ error: (e as Error).message });
    }
  }

  function toggleSelected(id: string) {
    const selected = new Set(store.get().selected);
    if (!selected.delete(id)) selected.add(id);
    store.set({ selected });
  }

  async function archiveSelected() {
    if (store.get().selected.size === 0 || store.get().archiving) return;
    store.set({ archiving: true, error: null });
    try {
      await api.archive([...store.get().selected]);
      const { tickets, selected } = store.get();
      store.set({ tickets: tickets.filter((t) => !selected.has(t.id)), selected: new Set() });
    } catch (e) {
      store.set({ error: (e as Error).message });
    } finally {
      store.set({ archiving: false });
    }
  }

  // The server has no undelete, so the request waits until the undo toast is gone.
  function remove(id: string) {
    const { tickets } = store.get();
    const index = tickets.findIndex((t) => t.id === id);
    if (index < 0) return;
    if (removal) {
      clearTimeout(removal.timer);
      void commitRemoval();
    }
    removal = { ticket: tickets[index], index, timer: setTimeout(commitRemoval, UNDO_MS) };
    const selected = new Set(store.get().selected);
    selected.delete(id);
    store.set({ tickets: tickets.filter((t) => t.id !== id), selected, removed: tickets[index], error: null });
  }

  function restore({ ticket, index }: Removal) {
    const tickets = [...store.get().tickets];
    tickets.splice(index, 0, ticket);
    store.set({ tickets });
  }

  async function commitRemoval() {
    if (!removal) return;
    const done = removal;
    removal = null;
    store.set({ removed: null });
    try {
      await api.remove(done.ticket.id);
    } catch (e) {
      restore(done);
      store.set({ error: (e as Error).message });
    }
  }

  function undoRemove() {
    if (!removal) return;
    clearTimeout(removal.timer);
    restore(removal);
    removal = null;
    store.set({ removed: null });
  }

  return { store, load, refresh, markRead, toggleLabel, toggleSelected, archiveSelected, remove, undoRemove };
}
