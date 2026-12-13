import { newGid } from "./drawItems.js";
import { resolveStreetView } from "../mediaKinds.js";

// A "point" is a circle around a spot, drawn from a coordinate or a Google Maps / Street View link.
// The size slider goes from 0 to SPOT_STEPS and the radius grows geometrically with it, so the small sizes get as much room as the big ones.
// The limits are not shown anywhere in the UI.
const MIN_KM = 0.1;
const MAX_KM = 5;
export const SPOT_STEPS = 100;
export const SPOT_MID = SPOT_STEPS / 2;
const SIDES = 64;

const spotKm = (v) => MIN_KM * (MAX_KM / MIN_KM) ** (Math.min(SPOT_STEPS, Math.max(0, v)) / SPOT_STEPS);

/** GeoJSON polygon of the circle of `km` around the spot. */
function circleOf(lat, lng, km) {
  const dLat = km / 110.574;
  const dLng = km / (111.32 * Math.max(Math.cos((lat * Math.PI) / 180), 1e-6));
  const ring = Array.from({ length: SIDES }, (_, i) => {
    const a = (2 * Math.PI * i) / SIDES;
    return [lng + dLng * Math.cos(a), lat + dLat * Math.sin(a)];
  });
  return { type: "Polygon", coordinates: [[...ring, ring[0]]] };
}

/** A draw item for the spot `{ id, lat, lng }` at slider position `v`, painted with shade `slot`. */
export const spotItem = (spot, v, slot) => ({
  op: "shape",
  slot,
  gid: newGid(), // a new size is a new geometry: the server keeps shapes by gid
  geometry: circleOf(spot.lat, spot.lng, spotKm(v)),
  spot: { id: spot.id, lat: spot.lat, lng: spot.lng, v },
});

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
