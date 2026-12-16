// Loads the pre-built map files from /geo (see scripts/build_world_map.py). Each file is fetched once.
import { translateError } from "../../lib/api.js";

const cache = new Map();

function get(url, t) {
  if (!cache.has(url)) {
    cache.set(url, fetch(url)
      .then((r) => {
        if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
        return r.json();
      })
      .catch((e) => {
        cache.delete(url); // let the next visit retry
        const message = `Could not load ${url}. Run "python scripts/build_world_map.py" if the file is missing. (${e.message})`;
        throw new Error(t?.("explore.geo.loadFailed", { url, message: e.message }) ||
          translateError("explore.geo.loadFailed", message, { url, message: e.message }));
      }));
  }
  return cache.get(url);
}

export const loadWorld = (t) =>
  get("/geo/world.json", t).then((w) => {
    w.byId ??= Object.fromEntries(w.countries.map((c) => [c.id, c]));
    return w;
  });

export const loadCountryMap = (id, t) => get(`/geo/admin1/${id}.json`, t);

// The national outline: all of the country's land as one shape, without its first-level subdivisions.
export const loadCountryOutline = (id, t) =>
  loadCountryMap(id, t).then((d) => ({
    name: d.name,
    w: d.w,
    h: d.h,
    d: d.regions.map((r) => r.d).join(""),
    dots: d.regions.flatMap((r) => r.dots ?? []),
  }));
