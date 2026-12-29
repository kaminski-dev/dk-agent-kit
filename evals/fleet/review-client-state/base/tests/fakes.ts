import type { Api, Ticket } from "../src/api.ts";

export function ticket(id: string, over: Partial<Ticket> = {}): Ticket {
  return { id, subject: `Subject ${id}`, customer: "Ada", unread: true, ...over };
}

export function fakeApi(tickets: Ticket[], over: Partial<Api> = {}): Api {
  return {
    tickets: async () => tickets,
    markRead: async () => {},
    ...over,
  };
}
