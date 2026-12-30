import assert from "node:assert/strict";
import { test } from "node:test";
import { createInbox } from "../src/inbox.ts";
import { fakeApi, ticket } from "./fakes.ts";

test("a failed load keeps the tickets and says why", async () => {
  let fail = false;
  const inbox = createInbox(fakeApi([], {
    tickets: async () => {
      if (fail) throw new Error("503");
      return [ticket("a")];
    },
  }));
  await inbox.load();
  fail = true;
  await inbox.load();
  assert.equal(inbox.store.get().error, "503");
  assert.deepEqual(inbox.store.get().tickets.map((t) => t.id), ["a"]);
});

test("a ticket that could not be marked read is unread again", async () => {
  const inbox = createInbox(fakeApi([ticket("a")], { markRead: async () => { throw new Error("500"); } }));
  await inbox.load();
  await inbox.markRead("a");
  assert.equal(inbox.store.get().tickets[0].unread, true);
});
