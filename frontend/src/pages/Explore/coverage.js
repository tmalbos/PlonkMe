import { api } from "../../lib/api.js";

// Every coverage state the map can show, in display order.
export const COVERAGE_STATES = ["none", "official", "trekker", "unofficial", "speculated"];

/** Translated labels for every state. `t` comes from useI18n (this is not a component). */
export const coverageLabels = (t) =>
  Object.fromEntries(COVERAGE_STATES.map((state) => [state, t(`explore.coverage.${state}`)]));

// Explicit states from src/explore/coverage.txt ({ CC: state }). Fetched once per page load and kept in memory.
let cached = null;
let pending = null;

export const coverageCached = () => cached;

export function loadCoverage() {
  if (cached) return Promise.resolve(cached);
  pending ??= api("/coverage")
    .then((r) => (cached = r.coverage))
    .finally(() => { pending = null; });
  return pending;
}
