import { NEAR_UNITS } from "../../../../lib/meta.js";

// A layer may carry `shades` (one number per geometry, 0 = the main tone, higher = rarer = lighter).
// Returns [[shade, geometry collection]], lightest first so the stronger tones sit on top.
export const tiers = (g) => {
  const sh = g.shades;
  if (!Array.isArray(sh) || !sh.some((v) => v > 0)) return null;
  return [...new Set(sh)].sort((a, b) => b - a)
    .map((v) => [v, { type: "GeometryCollection", geometries: g.geometries.filter((_, i) => sh[i] === v) }]);
};

// ── Pins ──
// A polygon smaller than 0.05% of the country is too small to see, so it is DRAWN as a pin whose tip sits at the
// polygon's centre. Only the drawing changes: the stored geometry is untouched. If more than MAX_PINS polygons would qualify, it is a
// scattered region (many small stains), not a handful of pinpoints, so they are all drawn as shapes.
const MAX_PIN_SHARE = 0.001;
export const MAX_PINS = 12;
export const FOCUS_K = 4;

export const ringArea = (ring, project) => {
  const p = ring.map(project);
  let a = 0;
  for (let i = 0; i < p.length; i++) {
    const [x1, y1] = p[i];
    const [x2, y2] = p[(i + 1) % p.length];
    a += x1 * y2 - x2 * y1;
  }
  return Math.abs(a / 2);
};
export const polyArea = (g, project) => {
  if (!g) return 0;
  if (g.type === "Polygon") return g.coordinates.reduce((s, r, i) => s + (i ? -1 : 1) * ringArea(r, project), 0);
  if (g.type === "MultiPolygon") return g.coordinates.reduce((s, c) => s + polyArea({ type: "Polygon", coordinates: c }, project), 0);
  if (g.type === "GeometryCollection") return g.geometries.reduce((s, x) => s + polyArea(x, project), 0);
  return 0;
};
// One stain area: a polygon, or the islets one was cut into (`grouped`, see partsOf in stain.js).
const isArea = (g) => g?.type === "Polygon" || !!g?.grouped;
const outerPoints = (g) => (g.type === "MultiPolygon" ? g.coordinates.flatMap((c) => c[0]) : g.coordinates[0]);
export const centre = (g, project) => {
  const p = outerPoints(g).map(project);
  const xs = p.map((c) => c[0]);
  const ys = p.map((c) => c[1]);
  return [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2];
};
const SIZES = new WeakMap();
const sizeOf = (g, project) => {
  let by = SIZES.get(project);
  if (!by) { by = new WeakMap(); SIZES.set(project, by); }
  if (!by.has(g)) by.set(g, polyArea(g, project));
  return by.get(g);
};
export const isSmall = (g, total, project) => isArea(g) && total > 0 && sizeOf(g, project) / total <= MAX_PIN_SHARE;

// A small polygon within NEAR_UNITS of a bigger one is drawn as a normal shape, not a pin.
// Distance = gap between bounding boxes. `small` = indices of the small polygons in `geoms`; returns the ones that stay pins.
export const boxOf = (g, project) => {
  const p = outerPoints(g).map(project);
  const xs = p.map((c) => c[0]);
  const ys = p.map((c) => c[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
};
export function aloneSmall(geoms, small, project) {
  const gone = new Set(small);
  const bigger = geoms.map((g, i) => (gone.has(i) || !isArea(g) ? null : boxOf(g, project))).filter(Boolean);
  if (!bigger.length) return small;
  return small.filter((i) => {
    const a = boxOf(geoms[i], project);
    return bigger.every((b) => Math.hypot(Math.max(b[0] - a[2], a[0] - b[2], 0), Math.max(b[1] - a[3], a[1] - b[3], 0)) > NEAR_UNITS);
  });
}

/** A layer -> { rest: the layer without its small polygons, pins: [{ at: [x, y], shade }] }. */
export function splitPins(g, total, project) {
  if (g.type !== "GeometryCollection" || !total) return { rest: g, pins: [] };
  const tiny = g.geometries.map((x, i) => (isSmall(x, total, project) ? i : -1)).filter((i) => i >= 0);
  const small = aloneSmall(g.geometries, tiny, project);
  if (!small.length || small.length > MAX_PINS) return { rest: g, pins: [] };
  const gone = new Set(small);
  const keep = (_, i) => !gone.has(i);
  const rest = { ...g, geometries: g.geometries.filter(keep) };
  if (Array.isArray(g.shades)) rest.shades = g.shades.filter(keep);
  return { rest, pins: small.map((i) => ({ at: centre(g.geometries[i], project), shade: g.shades?.[i] ?? 0 })) };
}

// Pins that would overlap on screen become one pin in the middle of them (keep equal to _merge_pins in src/explore/country_clues/regional_map_overlay.py).
const PIN_W = 30;
const PIN_TALL = 45;
export function mergePins(pins, size) {
  const out = pins.map((p) => ({ ...p, n: 1 }));
  for (let merged = true; merged;) {
    merged = false;
    for (let i = 0; i < out.length && !merged; i++) {
      for (let j = i + 1; j < out.length && !merged; j++) {
        const a = out[i];
        const b = out[j];
        if (Math.abs(a.at[0] - b.at[0]) < PIN_W * size && Math.abs(a.at[1] - b.at[1]) < PIN_TALL * size) {
          const n = a.n + b.n;
          out[i] = { at: [(a.at[0] * a.n + b.at[0] * b.n) / n, (a.at[1] * a.n + b.at[1] * b.n) / n], shade: Math.min(a.shade, b.shade), n };
          out.splice(j, 1);
          merged = true;
        }
      }
    }
  }
  return out;
}
