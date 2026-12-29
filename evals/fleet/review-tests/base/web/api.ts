export interface Subscription {
  id: string;
  plan: string;
  renewsOn: string;
}

export interface Api {
  subscription(id: string): Promise<Subscription>;
}

async function call<T>(method: string, path: string): Promise<T> {
  const res = await fetch(`/api${path}`, { method });
  if (!res.ok) throw new Error(`${method} ${path}: ${res.status}`);
  return res.json();
}

export const api: Api = {
  subscription: (id) => call("GET", `/subscriptions/${id}`),
};
