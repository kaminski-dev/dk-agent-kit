import assert from "node:assert/strict";
import { test } from "node:test";
import { createInbox, UNDO_MS } from "../src/inbox.ts";
import { deferred, fakeApi, ticket } from "./fakes.ts";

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

test("a label shows at once and goes again when the server refuses it", async () => {
  const answer = deferred<void>();
  const inbox = createInbox(fakeApi([ticket("a")], { addLabel: () => answer.promise }));
  await inbox.load();
  const done = inbox.toggleLabel("a", "billing");
  assert.deepEqual(inbox.store.get().tickets[0].labels, ["billing"]);
  answer.reject(new Error("409"));
  await done;
  assert.deepEqual(inbox.store.get().tickets[0].labels, []);
  assert.equal(inbox.store.get().error, "409");
});

test("archiving takes the selected tickets off the list", async () => {
  const sent: string[][] = [];
  const inbox = createInbox(fakeApi([ticket("a"), ticket("b"), ticket("c")], {
    archive: async (ids) => void sent.push(ids),
  }));
  await inbox.load();
  inbox.toggleSelected("a");
  inbox.toggleSelected("c");
  await inbox.archiveSelected();
  assert.deepEqual(sent, [["a", "c"]]);
  assert.deepEqual(inbox.store.get().tickets.map((t) => t.id), ["b"]);
  assert.equal(inbox.store.get().selected.size, 0);
});

test("a removed ticket is deleted once the undo time is over", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const sent: string[] = [];
  const inbox = createInbox(fakeApi([ticket("a"), ticket("b")], { remove: async (id) => void sent.push(id) }));
  await inbox.load();
  inbox.remove("a");
  t.mock.timers.tick(UNDO_MS - 1);
  assert.deepEqual(sent, []);
  t.mock.timers.tick(1);
  assert.deepEqual(sent, ["a"]);
});

test("undo puts the ticket back where it was and deletes nothing", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const sent: string[] = [];
  const inbox = createInbox(fakeApi([ticket("a"), ticket("b"), ticket("c")], { remove: async (id) => void sent.push(id) }));
  await inbox.load();
  inbox.remove("b");
  inbox.undoRemove();
  t.mock.timers.tick(UNDO_MS);
  assert.deepEqual(inbox.store.get().tickets.map((t) => t.id), ["a", "b", "c"]);
  assert.deepEqual(sent, []);
});

test("deleting a second ticket deletes the first at once", async () => {
  const sent: string[] = [];
  const inbox = createInbox(fakeApi([ticket("a"), ticket("b")], { remove: async (id) => void sent.push(id) }));
  await inbox.load();
  inbox.remove("a");
  inbox.remove("b");
  assert.deepEqual(sent, ["a"]);
  assert.equal(inbox.store.get().removed?.id, "b");
  inbox.undoRemove();
});

test("a refresh follows the server and leaves out a ticket that can still be undone", async () => {
  let served = [ticket("a"), ticket("b")];
  const inbox = createInbox(fakeApi([], { tickets: async () => served }));
  await inbox.load();
  inbox.toggleSelected("a");
  inbox.remove("b");
  served = [ticket("b"), ticket("c")];
  await inbox.refresh();
  assert.deepEqual(inbox.store.get().tickets.map((t) => t.id), ["c"]);
  assert.equal(inbox.store.get().selected.size, 0);
  inbox.undoRemove();
  assert.deepEqual(inbox.store.get().tickets.map((t) => t.id), ["c", "b"]);
});
