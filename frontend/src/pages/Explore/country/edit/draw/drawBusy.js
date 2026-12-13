import { useSyncExternalStore } from "react";

// True while a drawing is still being built on the server (see DrawMap / ShadeDraw). The clue editor won't save until it is done.
let busy = false;
const subs = new Set();
const subscribe = (cb) => { subs.add(cb); return () => subs.delete(cb); };

export const setDrawBusy = (v) => {
  if (busy === v) return;
  busy = v;
  subs.forEach((cb) => cb());
};

export const useDrawBusy = () => useSyncExternalStore(subscribe, () => busy);

// True while the drawing has changes the server has not built yet. The build happens once, when the clue is saved.
let pending = false;
const pendingSubs = new Set();
const subscribePending = (cb) => { pendingSubs.add(cb); return () => pendingSubs.delete(cb); };

export const setDrawPending = (v) => {
  if (pending === v) return;
  pending = v;
  pendingSubs.forEach((cb) => cb());
};

export const useDrawPending = () => useSyncExternalStore(subscribePending, () => pending);
