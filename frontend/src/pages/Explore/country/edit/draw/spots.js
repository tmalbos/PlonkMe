import { resolveStreetView } from "../mediaKinds.js";

// A "point" is a circle around a spot, drawn from a coordinate or a Google Maps / Street View link.
// It is a brush click with a size on the ground: a one-point stroke, so the server clips it to the country like any other stroke.
// The size slider goes from 0 to SPOT_STEPS and the radius grows geometrically with it, so the small sizes get as much room as the big ones.
// The limits are not shown anywhere in the UI.
const MIN_KM = 0.1;
const MAX_KM = 5;
export const SPOT_STEPS = 100;
export const SPOT_MID = SPOT_STEPS / 2;

const spotKm = (v) => MIN_KM * (MAX_KM / MIN_KM) ** (Math.min(SPOT_STEPS, Math.max(0, v)) / SPOT_STEPS);

/** Degrees of latitude across a circle (or a line) of slider position `v`: the brush's width unit. */
export const spotWidth = (v) => (2 * spotKm(v)) / 110.574;

/** A draw item for the spot `{ id, lat, lng }` at slider position `v`, painted with shade `slot`.
 *  `width` is in degrees of latitude, as the brush's is; `w` only tells the preview that it is a line. */
export const spotItem = (spot, v, slot) => ({
  op: "stroke",
  slot,
  width: spotWidth(v),
  points: [[spot.lng, spot.lat]],
  w: 0,
  spot: { id: spot.id, lat: spot.lat, lng: spot.lng, v },
});

/** A draw item for a walked / driven route `{ id, points }` ([[lng, lat], ...]) at slider position `v`: a stroke as wide as a point of that size. */
export const routeItem = (route, v, slot) => ({
  op: "stroke",
  slot,
  width: spotWidth(v),
  points: route.points,
  w: 0,
  route: { id: route.id, v },
});

const THIN = new Set(["Point", "MultiPoint", "LineString", "MultiLineString"]);
const coordsOf = (g) => (g.type === "Point" ? [g.coordinates] : g.type === "MultiPoint" || g.type === "LineString" ? g.coordinates : g.coordinates.flat());

/** The lines and points of a GeoJSON file's geometries as one `{ geometry, at, box }` (`at` = its first coordinate, `box` = the four
 *  corners around all of it); null when it has none. */
export function thinOf(geometries) {
  const thin = geometries.filter((g) => THIN.has(g.type));
  if (!thin.length) return null;
  const all = thin.flatMap(coordsOf);
  const xs = all.map((c) => c[0]);
  const ys = all.map((c) => c[1]);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  return { geometry: { type: "GeometryCollection", geometries: thin }, at: all[0], box: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] };
}

/** A draw item for an imported file of lines / points `{ id, gid, geometry, at, box }`: all of it is ONE path, at slider position `v`.
 *  The geometry travels once (see wire in drawItems.js); the server widens every line and point by `width`. */
export const fileItem = (file, v, slot) => ({
  op: "stroke",
  slot,
  width: spotWidth(v),
  gid: file.gid,
  geometry: file.geometry,
  at: file.at,
  box: file.box,
  w: 0,
  route: { id: file.id, v },
});

const inRing = (ring, x, y) => {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
};
const inPolygon = (rings, x, y) => rings.reduce((n, r) => n + (inRing(r, x, y) ? 1 : 0), 0) % 2 === 1; // holes count

const hits = (geo, lng, lat) => {
  switch (geo?.type) {
    case "Polygon": return inPolygon(geo.coordinates, lng, lat);
    case "MultiPolygon": return geo.coordinates.some((p) => inPolygon(p, lng, lat));
    case "GeometryCollection": return geo.geometries.some((g) => hits(g, lng, lat));
    default: return false;
  }
};

/** Is the spot inside this GeoJSON outline (the country's)? */
export const isInside = (geo, lng, lat) => hits(geo, lng, lat);

const reach = new WeakMap();
const lngRange = (geo) => {
  if (!reach.has(geo)) {
    const lngs = [];
    const walk = (c) => (typeof c[0] === "number" ? lngs.push(c[0]) : c.forEach(walk));
    const visit = (g) => (g.type === "GeometryCollection" ? g.geometries.forEach(visit) : walk(g.coordinates));
    visit(geo);
    reach.set(geo, [Math.min(...lngs), Math.max(...lngs)]);
  }
  return reach.get(geo);
};

/** `lng` (a real-world longitude) in the frame of this outline. A country that crosses the antimeridian is stored with longitudes
 *  past 180 (Russia reaches ~190), so a spot from outside is moved by whole turns (360) next to it. Any other country: unchanged. */
export function lngIn(geo, lng) {
  if (!geo) return lng;
  const [lo, hi] = lngRange(geo);
  return lo >= -180 && hi <= 180 ? lng : lng + 360 * Math.round(((lo + hi) / 2 - lng) / 360);
}

const COORDS = /^\(?\s*(-?\d+(?:\.\d+)?)\s*[,;\s]\s*(-?\d+(?:\.\d+)?)\s*\)?$/;
const inRange = (lat, lng) => Math.abs(lat) <= 90 && Math.abs(lng) <= 180;

/** { lat, lng } from a pasted "lat, lng" or Google Maps / Street View link (short links included); null when it is neither.
 *  Throws when a link can't be opened. */
export async function readPoint(text) {
  const raw = String(text ?? "").trim().replace(/^"|"$/g, "");
  const c = raw.match(COORDS);
  if (c) return inRange(Number(c[1]), Number(c[2])) ? { lat: Number(c[1]), lng: Number(c[2]) } : null;
  const link = await resolveStreetView(raw);
  return link ? { lat: link.lat, lng: link.lng } : null;
}

/** The distinct spots of these links, in order. A link that can't be read is left out. */
export async function pointsOfLinks(links) {
  const got = await Promise.allSettled(links.map((l) => resolveStreetView(l)));
  const out = [];
  for (const g of got) {
    const p = g.status === "fulfilled" ? g.value : null;
    if (!p || p.short) continue;
    if (out.some((o) => Math.abs(o.lat - p.lat) < 1e-5 && Math.abs(o.lng - p.lng) < 1e-5)) continue;
    out.push({ lat: p.lat, lng: p.lng });
  }
  return out;
}
