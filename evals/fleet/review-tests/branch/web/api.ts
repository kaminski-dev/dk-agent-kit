export interface Subscription {
  id: string;
  plan: string;
  renewsOn: string;
  /** The day it was paused, null for a running one. */
  pausedOn: string | null;
}

export interface Api {
  subscription(id: string): Promise<Subscription>;
  pause(id: string): Promise<Subscription>;
  resume(id: string): Promise<Subscription>;
}

async function call<T>(method: string, path: string): Promise<T> {
  const res = await fetch(`/api${path}`, { method });
  if (!res.ok) throw new Error(`${method} ${path}: ${res.status}`);
  return res.json();
}

export const api: Api = {
  subscription: (id) => call("GET", `/subscriptions/${id}`),
  pause: (id) => call("POST", `/subscriptions/${id}/pause`),
  resume: (id) => call("POST", `/subscriptions/${id}/resume`),
};
