import assert from "node:assert/strict";
import { test } from "node:test";
import type { Label } from "../src/api.ts";
import { createLabelMenu } from "../src/labelMenu.ts";
import { deferred, fakeApi } from "./fakes.ts";

const billing: Label = { id: "billing", name: "Billing", suggested: true };

test("opening the menu lists the ticket's label options", async () => {
  const menu = createLabelMenu(fakeApi([], { labelsFor: async () => [billing] }), { toggleLabel: async () => {} });
  await menu.open("a");
  assert.deepEqual(menu.store.get(), { ticketId: "a", options: [billing], loading: false, error: null });
});

test("an answer that arrives late does not reopen a closed menu", async () => {
  const answer = deferred<Label[]>();
  const menu = createLabelMenu(fakeApi([], { labelsFor: () => answer.promise }), { toggleLabel: async () => {} });
  const opened = menu.open("a");
  menu.close();
  answer.resolve([billing]);
  await opened;
  assert.deepEqual(menu.store.get(), { ticketId: null, options: [], loading: false, error: null });
});

test("a late answer does not fill the menu of another ticket", async () => {
  const slow = deferred<Label[]>();
  const menu = createLabelMenu(
    fakeApi([], { labelsFor: (id) => (id === "a" ? slow.promise : Promise.resolve([billing])) }),
    { toggleLabel: async () => {} },
  );
  const first = menu.open("a");
  await menu.open("b");
  slow.resolve([]);
  await first;
  assert.deepEqual(menu.store.get().options, [billing]);
});

test("a new label joins the options and goes on the ticket", async () => {
  const toggled: string[][] = [];
  const menu = createLabelMenu(fakeApi([]), { toggleLabel: async (...args) => void toggled.push(args) });
  await menu.open("a");
  await menu.create("Refund");
  assert.deepEqual(menu.store.get().options.map((o) => o.name), ["Refund"]);
  assert.deepEqual(toggled, [["a", "refund"]]);
});
