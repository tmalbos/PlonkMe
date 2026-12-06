import { GENERAL_TAGS, LOCATION_TAGS } from "../../../lib/meta.js";
import { CATEGORY_ICONS } from "./tags.js";

export const catOf = (c) => c.tags.find((t) => GENERAL_TAGS.includes(t));
export const locOf = (c) => c.tags.find((t) => LOCATION_TAGS.includes(t));
// Urban / Rural also show the "Anywhere" clues (they apply there too); Anywhere shows only itself.
export const locMatches = (c, loc) => !loc || locOf(c) === loc || (loc !== "Anywhere" && locOf(c) === "Anywhere");
const MIN_GROUP = 6; // a regional category gets its own group only with more clues than this
export const byScore = (a, b) => (b.score ?? -1) - (a.score ?? -1);

/** The groups the page shows (and the jump buttons list): { key, icon, label, items }. Works on stubs too. */
export function sectionsOf(list) {
  const out = [];
  if (!list.length) return out;
  const nat = list.filter((c) => c.scope !== "reg").sort(byScore);
  const reg = list.filter((c) => c.scope === "reg").sort(byScore);
  const big = GENERAL_TAGS.filter((t) => reg.filter((c) => catOf(c) === t).length >= MIN_GROUP);
  if (nat.length) out.push({ key: "nat", icon: "🌍", labelKey: "country.sections.national", label: "National", items: nat });
  const rest = reg.filter((c) => !big.includes(catOf(c)));
  if (rest.length) out.push({ key: "reg", icon: "📍", labelKey: "country.sections.regional", label: "Regional", items: rest });
  for (const t of big) out.push({ key: t, icon: CATEGORY_ICONS[t], label: t, items: reg.filter((c) => catOf(c) === t) });
  return out;
}

/** Splits a list of clues into blocks: clues joined by a "group" relation end up in the same block.
 *  Blocks keep the order of their first clue. */
export function groupBlocks(list) {
  const idx = new Map(list.map((c, i) => [c.id, i]));
  const parent = list.map((_, i) => i);
  const find = (i) => (parent[i] === i ? i : (parent[i] = find(parent[i])));
  list.forEach((c, i) => (c.relations ?? []).forEach((r) => {
    if (r.type === "group" && idx.has(r.id)) parent[find(i)] = find(idx.get(r.id));
  }));
  const out = new Map();
  list.forEach((c, i) => {
    const k = find(i);
    if (!out.has(k)) out.set(k, []);
    out.get(k).push(c);
  });
  return [...out.values()];
}
