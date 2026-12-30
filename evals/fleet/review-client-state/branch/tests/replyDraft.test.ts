import assert from "node:assert/strict";
import { test } from "node:test";
import { createReplyDraft, SAVE_MS } from "../src/replyDraft.ts";
import { deferred, fakeApi } from "./fakes.ts";

test("a pause in typing saves the draft once", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const saved: [string, string][] = [];
  const draft = createReplyDraft(fakeApi([], { saveDraft: async (id, text) => void saved.push([id, text]) }));
  await draft.open("a");
  draft.type("Hel");
  t.mock.timers.tick(SAVE_MS - 1);
  draft.type("Hello");
  t.mock.timers.tick(SAVE_MS);
  await new Promise(setImmediate);
  assert.deepEqual(saved, [["a", "Hello"]]);
});

test("a draft that loads late does not replace the one of the ticket opened after it", async () => {
  const slow = deferred<string>();
  const draft = createReplyDraft(fakeApi([], { draft: (id) => (id === "a" ? slow.promise : Promise.resolve("for b")) }));
  const first = draft.open("a");
  await draft.open("b");
  slow.resolve("for a");
  await first;
  assert.equal(draft.store.get().text, "for b");
});

test("opening another ticket saves what was just typed", async () => {
  const saved: [string, string][] = [];
  const draft = createReplyDraft(fakeApi([], { saveDraft: async (id, text) => void saved.push([id, text]) }));
  await draft.open("a");
  draft.type("Hello");
  await draft.open("b");
  assert.deepEqual(saved, [["a", "Hello"]]);
  assert.equal(draft.store.get().text, "");
});

test("text whose save failed is there again when the ticket is reopened", async () => {
  const draft = createReplyDraft(fakeApi([], { saveDraft: async () => { throw new Error("503"); } }));
  await draft.open("a");
  draft.type("Hello");
  await draft.open("b");
  await draft.open("a");
  assert.equal(draft.store.get().text, "Hello");
  await draft.open("b");
});
