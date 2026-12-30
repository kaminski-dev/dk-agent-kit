export interface Ticket {
  id: string;
  subject: string;
  customer: string;
  unread: boolean;
  labels: string[];
}

export interface Label {
  id: string;
  name: string;
  suggested: boolean;
}

export interface Api {
  tickets(): Promise<Ticket[]>;
  markRead(id: string): Promise<void>;
  labelsFor(ticketId: string): Promise<Label[]>;
  createLabel(name: string): Promise<Label>;
  addLabel(ticketId: string, labelId: string): Promise<void>;
  dropLabel(ticketId: string, labelId: string): Promise<void>;
  archive(ids: string[]): Promise<void>;
  remove(id: string): Promise<void>;
  draft(ticketId: string): Promise<string>;
  saveDraft(ticketId: string, text: string): Promise<void>;
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method,
    headers: { "content-type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${method} ${path}: ${res.status}`);
  return res.status === 204 ? (undefined as T) : res.json();
}

export const api: Api = {
  tickets: () => call("GET", "/tickets"),
  markRead: (id) => call("POST", `/tickets/${id}/read`),
  labelsFor: (ticketId) => call("GET", `/tickets/${ticketId}/label-options`),
  createLabel: (name) => call("POST", "/labels", { name }),
  addLabel: (ticketId, labelId) => call("PUT", `/tickets/${ticketId}/labels/${labelId}`),
  dropLabel: (ticketId, labelId) => call("DELETE", `/tickets/${ticketId}/labels/${labelId}`),
  archive: (ids) => call("POST", "/tickets/archive", { ids }),
  remove: (id) => call("DELETE", `/tickets/${id}`),
  draft: (ticketId) => call<{ text: string }>("GET", `/tickets/${ticketId}/draft`).then((d) => d.text),
  saveDraft: (ticketId, text) => call("PUT", `/tickets/${ticketId}/draft`, { text }),
};
