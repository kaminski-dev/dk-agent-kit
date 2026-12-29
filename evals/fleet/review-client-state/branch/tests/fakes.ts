import type { Api, Ticket } from "../src/api.ts";

export function ticket(id: string, over: Partial<Ticket> = {}): Ticket {
  return { id, subject: `Subject ${id}`, customer: "Ada", unread: true, labels: [], ...over };
}

export function fakeApi(tickets: Ticket[], over: Partial<Api> = {}): Api {
  return {
    tickets: async () => tickets,
    markRead: async () => {},
    labelsFor: async () => [],
    createLabel: async (name) => ({ id: name.toLowerCase(), name, suggested: false }),
    addLabel: async () => {},
    dropLabel: async () => {},
    archive: async () => {},
    remove: async () => {},
    draft: async () => "",
    saveDraft: async () => {},
    ...over,
  };
}

/** A promise the test settles itself, to decide when an answer arrives. */
export function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<T>((res, rej) => ([resolve, reject] = [res, rej]));
  return { promise, resolve, reject };
}
