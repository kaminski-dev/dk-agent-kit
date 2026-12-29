export interface Ticket {
  id: string;
  subject: string;
  customer: string;
  unread: boolean;
}

export interface Api {
  tickets(): Promise<Ticket[]>;
  markRead(id: string): Promise<void>;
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
};
