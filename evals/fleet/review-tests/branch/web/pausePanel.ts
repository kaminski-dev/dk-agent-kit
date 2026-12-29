import type { Api, Subscription } from "./api.ts";

export interface PausePanelState {
  subscription: Subscription | null;
  busy: boolean;
  error: string | null;
}

/** The account page's pause switch for one subscription. */
export function createPausePanel(api: Api, id: string, render: (state: PausePanelState) => void) {
  let state: PausePanelState = { subscription: null, busy: false, error: null };

  async function run(request: (id: string) => Promise<Subscription>) {
    if (state.busy) return;
    update({ busy: true, error: null });
    try {
      update({ subscription: await request(id), busy: false });
    } catch (e) {
      update({ busy: false, error: (e as Error).message });
    }
  }

  function update(change: Partial<PausePanelState>) {
    state = { ...state, ...change };
    render(state);
  }

  return {
    get: () => state,
    load: () => run(api.subscription),
    async toggle() {
      if (state.subscription) await run(state.subscription.pausedOn ? api.resume : api.pause);
    },
  };
}
