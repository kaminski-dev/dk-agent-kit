import { expect, test } from "vitest";
import type { Api, Subscription } from "./api.ts";
import { createPausePanel } from "./pausePanel.ts";

const running = { id: "s1", plan: "Studio", renewsOn: "2026-11-14" } as Subscription;

function fakeApi(over: Partial<Api> = {}): Api {
  let current = running;
  return {
    subscription: async () => current,
    pause: async () => (current = { ...current, pausedOn: "2026-11-02" }),
    resume: async () => (current = running),
    ...over,
  };
}

test("the switch pauses a running subscription", async () => {
  const panel = createPausePanel(fakeApi(), "s1", () => {});
  await panel.load();
  await panel.toggle();
  expect(panel.get().subscription?.pausedOn).not.toBeNull();
  expect(panel.get().busy).toBe(false);
});

test("the switch resumes a paused subscription", async () => {
  const paused = { ...running, pausedOn: "2026-11-02" };
  const panel = createPausePanel(fakeApi({ subscription: async () => paused }), "s1", () => {});
  await panel.load();
  await panel.toggle();
  expect(panel.get().subscription).toEqual(running);
});

test("a refused pause leaves the subscription as it was and says why", async () => {
  const panel = createPausePanel(fakeApi({ pause: async () => { throw new Error("409"); } }), "s1", () => {});
  await panel.load();
  await panel.toggle();
  expect(panel.get()).toEqual({ subscription: running, busy: false, error: "409" });
});

test("a double click pauses once", async () => {
  let pauses = 0;
  const pause = async () => {
    pauses += 1;
    return { ...running, pausedOn: "2026-11-02" };
  };
  const panel = createPausePanel(fakeApi({ pause }), "s1", () => {});
  await panel.load();
  await Promise.all([panel.toggle(), panel.toggle()]);
  expect(pauses).toBe(1);
});

test("the switch is busy until the answer is there", async () => {
  let answer!: (s: Subscription) => void;
  const pause = () => new Promise<Subscription>((resolve) => (answer = resolve));
  const seen: boolean[] = [];
  const panel = createPausePanel(fakeApi({ pause }), "s1", (state) => seen.push(state.busy));
  await panel.load();
  const paused = panel.toggle();
  expect(seen).toEqual([true, false, true]);
  answer({ ...running, pausedOn: "2026-11-02" });
  await paused;
  expect(seen).toEqual([true, false, true, false]);
});
