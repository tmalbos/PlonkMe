import { DIMS, fitBox, isImageExtra } from "./dims.js";
import { ringArea } from "./pins.js";

// ── Area names ──
// A name is printed on its area only where it fits: NAME_PX is the text height on screen. It is tried at full size,
// then split in two lines (names with spaces), at the spot closest to the centre of the area's biggest piece, and the text
// box must lie inside that piece's own shape. Anywhere else the name is still there as the hover tooltip, and
// clicking the area shows it under the clue text.
export const NAME_PX = 12;
const CHAR_W = 0.58; // width of a bold character, in text heights
const MAX_PIECES = 4;

// Horizontal stretches [x0, x1] that lie inside a polygon (all its rings, even-odd) at height y.
function spansAt(rings, y) {
  const xs = [];
  for (const r of rings) {
    for (let i = 0; i < r.length; i++) {
      const [x1, y1] = r[i];
      const [x2, y2] = r[(i + 1) % r.length];
      if ((y1 <= y) !== (y2 <= y)) xs.push(x1 + ((y - y1) / (y2 - y1)) * (x2 - x1));
    }
  }
  xs.sort((a, b) => a - b);
  const out = [];
  for (let i = 0; i + 1 < xs.length; i += 2) out.push([xs[i], xs[i + 1]]);
  return out;
}

// Stretches of x that are inside the polygon at every one of the heights `ys`.
function commonSpans(rings, ys) {
  let acc = spansAt(rings, ys[0]);
  for (let k = 1; k < ys.length && acc.length; k++) {
    const next = spansAt(rings, ys[k]);
    const out = [];
    for (const [a, b] of acc) {
      for (const [c, d] of next) {
        const lo = Math.max(a, c);
        const hi = Math.min(b, d);
        if (hi > lo) out.push([lo, hi]);
      }
    }
    acc = out;
  }
  return acc;
}

// Two-line version of a name: split at the space closest to the middle (null when it has none).
function splitName(name) {
  let cut = -1;
  for (let i = 0; i < name.length; i++) {
    if (name[i] === " " && (cut < 0 || Math.abs(i - name.length / 2) < Math.abs(cut - name.length / 2))) cut = i;
  }
  return cut > 0 ? [name.slice(0, cut), name.slice(cut + 1)] : null;
}

// The biggest pieces of an area (lon/lat Polygon / MultiPolygon): projected rings and their extent.
function pieces(geom, project) {
  const polys = geom.type === "MultiPolygon" ? geom.coordinates : geom.type === "Polygon" ? [geom.coordinates] : [];
  return polys
    .map((p) => ({ p, a: ringArea(p[0], project) }))
    .sort((x, y) => y.a - x.a)
    .slice(0, MAX_PIECES)
    .map(({ p }) => {
      const rings = p.map((r) => r.map(project));
      let top = Infinity;
      let bottom = -Infinity;
      let left = Infinity;
      let right = -Infinity;
      for (const [x, y] of rings[0]) { top = Math.min(top, y); bottom = Math.max(bottom, y); left = Math.min(left, x); right = Math.max(right, x); }
      let a = 0;
      let cx = 0;
      let cy = 0;
      rings[0].forEach(([x1, y1], i) => {
        const [x2, y2] = rings[0][(i + 1) % rings[0].length];
        const f = x1 * y2 - x2 * y1;
        a += f;
        cx += (x1 + x2) * f;
        cy += (y1 + y2) * f;
      });
      const ok = Math.abs(a) > 1e-9;
      return { rings, top, bottom, width: right - left, cx: ok ? cx / (3 * a) : (left + right) / 2, cy: ok ? cy / (3 * a) : (top + bottom) / 2 };
    });
}

/** Closest spot to the centre of a piece where a w × 2hh text box lies inside its shape: { x, y, d } or null.
 *  Heights are tried outward from the centroid, so it stops as soon as nothing nearer can exist. */
function bestIn({ rings, top, bottom, width, cx, cy }, w, hh) {
  if (width < w || bottom - top < hh * 2) return null;
  const step = Math.max(hh / 3, (bottom - top) / 120);
  const reach = Math.max(cy - top, bottom - cy);
  let best = null;
  for (let k = 0; k * step <= reach; k++) {
    if (best && k * step >= best.d) break;
    for (const y of k ? [cy - k * step, cy + k * step] : [cy]) {
      if (y - hh < top || y + hh > bottom) continue;
      const rows = [-1, -2 / 3, -1 / 3, 0, 1 / 3, 2 / 3, 1].map((f) => y + f * hh);
      for (const [a, b] of commonSpans(rings, rows)) {
        if (b - a < w) continue;
        const x = Math.min(Math.max(cx, a + w / 2), b - w / 2);
        const d = Math.hypot(x - cx, y - cy);
        if (!best || d < best.d) best = { x, y, d };
      }
    }
  }
  return best;
}

/** Where to print `name` on an area, in map units: { x, y, size, lines } (the text is centred on x, y), or null when it
 *  doesn't fit anywhere. `px` = text size in map units, never reduced. The spot is the one closest to the centre of the
 *  area's biggest piece where the text box lies fully inside it (one line, or two when that is much closer). */
export function nameSpot(geom, name, project, px) {
  const two = splitName(name);
  for (const part of pieces(geom, project)) {
    let best = null;
    for (const lines of two ? [[name], two] : [[name]]) {
      const w = Math.max(...lines.map((t) => t.length)) * px * CHAR_W + px * 0.3;
      const hh = px * (0.4 + 0.55 * (lines.length - 1));
      const hit = bestIn(part, w, hh);
      const score = hit && hit.d + (lines.length - 1) * px;
      if (hit && (!best || score < best.score)) best = { score, x: hit.x, y: hit.y, size: px, lines };
    }
    if (best) return { x: best.x, y: best.y, size: best.size, lines: best.lines };
  }
  return null;
}

// nameSpot is the slow part and the map re-renders often: remember its answer per shape and size.
// `sig` says which projection `project` is.
const SPOTS = new WeakMap();
export function areaNameSpot(geom, name, project, px, sig) {
  let seen = SPOTS.get(geom);
  if (!seen) { seen = new Map(); SPOTS.set(geom, seen); }
  const key = `${name}|${px.toFixed(2)}|${sig}`;
  if (!seen.has(key)) {
    if (seen.size > 60) seen.clear();
    seen.set(key, nameSpot(geom, name, project, px));
  }
  return seen.get(key);
}

// One label per name: the polygons that share a name are one area, so they are joined before a spot is looked for.
const GROUPS = new WeakMap();
// A layer of lines that arrives drawn as the polygons they stand for (see widened_geojson): its names are placed like a line's.
const TAGGED = new WeakMap();
// `raw` is the same file as real lines: names are placed from those (like in the draw tab), not from the band's outline.
export const thinOf = (g, kind, raw) => {
  if (!g || kind !== "lines") return g;
  const hit = TAGGED.get(g);
  if (!hit || hit.raw !== raw) TAGGED.set(g, { raw, out: { ...g, thin: "lines", labelLines: raw } });
  return TAGGED.get(g).out;
};

export const groupsOf = (g) => {
  if (!GROUPS.has(g)) {
    const by = new Map();
    const img = new Map();
    const thinPts = new Map();
    const thinLines = new Map();
    const src = g.thin === "lines" && g.labelLines ? g.labelLines : g;
    src.geometries.forEach((geom, i) => {
      const name = src.names?.[i];
      const extra = src.extras?.[i];
      const polys = geom.type === "Polygon" ? [geom.coordinates] : geom.type === "MultiPolygon" ? geom.coordinates : [];
      const dots = geom.type === "Point" ? [geom.coordinates] : geom.type === "MultiPoint" ? geom.coordinates : [];
      const lines = geom.type === "LineString" ? [geom.coordinates] : geom.type === "MultiLineString" ? geom.coordinates : [];
      if (name && polys.length && g.thin === "lines") thinLines.set(name, [...(thinLines.get(name) ?? []), ...polys.flat()]); // a line drawn as the band it stands for: named like a line
      else if (name && polys.length) by.set(name, [...(by.get(name) ?? []), ...polys]);
      if (name && dots.length) thinPts.set(name, [...(thinPts.get(name) ?? []), ...dots]);
      if (name && lines.length) thinLines.set(name, [...(thinLines.get(name) ?? []), ...lines]);
      if (name && !img.has(name) && isImageExtra(extra)) img.set(name, extra);
    });
    // Named points and lines are not polygons: the 4th item says which they are (lines never carry an image).
    GROUPS.set(g, [
      ...[...by].map(([name, coordinates]) => [name, { type: "MultiPolygon", coordinates }, img.get(name) ?? null]),
      ...[...thinPts].map(([name, coordinates]) => [name, { type: "MultiPoint", coordinates }, img.get(name) ?? null, "points"]),
      ...[...thinLines].map(([name, coordinates]) => [name, { type: "MultiLineString", coordinates }, null, "lines"]),
    ]);
  }
  return GROUPS.get(g);
};

// ── Labels of named areas ──
// An area with an image shows it as a miniature (its real proportions, as big as fits) instead
// of its name. A label that doesn't fit on its area goes in empty space INSIDE the country's bounding box (outside the
// country or on land nobody painted, never over a painted area): a dot on the area is joined by a line to the label. Lines never touch each other or another label. Where there
// is no such space, nothing is shown. Works on whatever part of the map is in view (zoomed or not).
const THUMB_SIDES = [640, 480, 360, 280, 220, 170, 130, 100, 80, 64, 50, 42, 36]; // px: longest side of a miniature, biggest first
const CALL_MAX_SIDE = 100; // a miniature in free space stays this small, so it doesn't take the room other labels need
const CELL_PX = 6; // resolution of the free-space search
const MAX_TESTS = 300; // spots tried (nearest first) before giving up on a label
const SHORT_LINE_PX = 70; // a label whose line is this short or shorter is taken as soon as it is found (biggest first)

function areaThumbSpot(geom, project, bw, bh, sig) {
  let seen = SPOTS.get(geom);
  if (!seen) { seen = new Map(); SPOTS.set(geom, seen); }
  const key = `img|${bw.toFixed(1)}x${bh.toFixed(1)}|${sig}`;
  if (!seen.has(key)) {
    if (seen.size > 60) seen.clear();
    let spot = null;
    for (const part of pieces(geom, project)) {
      const hit = bestIn(part, bw, bh / 2);
      if (hit) { spot = { x: hit.x, y: hit.y, w: bw, h: bh }; break; }
    }
    seen.set(key, spot);
  }
  return seen.get(key);
}

const hitsRect = ([x1, y1, x2, y2], r) => { // does the segment cross (or sit inside) the rectangle?
  if (Math.max(x1, x2) < r.x0 || Math.min(x1, x2) > r.x1 || Math.max(y1, y2) < r.y0 || Math.min(y1, y2) > r.y1) return false;
  let t0 = 0;
  let t1 = 1;
  const dx = x2 - x1;
  const dy = y2 - y1;
  for (const [p, q] of [[-dx, x1 - r.x0], [dx, r.x1 - x1], [-dy, y1 - r.y0], [dy, r.y1 - y1]]) {
    if (p === 0) { if (q < 0) return false; continue; }
    const t = q / p;
    if (p < 0) { if (t > t1) return false; t0 = Math.max(t0, t); } else { if (t < t0) return false; t1 = Math.min(t1, t); }
  }
  return true;
};

// Where the name of a named line goes: horizontal, right next to the line (above, below or beside it, whichever side is free), never on top of it or of
// any other named line / point / label. No line sticks out. Null when nothing around the line is free.
function lineLabelSpot(name, geom, project, px, u, view, segs, pins, rects) {
  const pieces = geom.coordinates.map((line) => {
    const pts = line.map(project);
    const cum = [0];
    for (let i = 1; i < pts.length; i++) cum.push(cum[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
    return { pts, cum, len: cum[cum.length - 1] };
  }).sort((a, b) => b.len - a.len).slice(0, 3);
  const gap = 6 * u;
  const pad = 3 * u;
  const inside = (b) => b.x0 >= view.x && b.x1 <= view.x + view.w && b.y0 >= view.y && b.y1 <= view.y + view.h;
  for (const piece of pieces) {
    const ring = piece.pts.length > 3 && piece.pts[0][0] === piece.pts[piece.pts.length - 1][0] && piece.pts[0][1] === piece.pts[piece.pts.length - 1][1];
    // a band's outline goes along one side and back along the other: its sides are at 1/4 and 3/4, its ends at 0 and 1/2
    for (const f of ring ? [0.25, 0.75, 0.15, 0.35, 0.65, 0.85, 0.05, 0.95, 0.5] : [0.5, 0.25, 0.75, 0.15, 0.85]) {
      const d = piece.len * f;
      let i = 1;
      while (i < piece.cum.length - 1 && piece.cum[i] < d) i++;
      if (i >= piece.pts.length) continue;
      const k = (d - piece.cum[i - 1]) / (piece.cum[i] - piece.cum[i - 1] || 1);
      const ax = piece.pts[i - 1][0] + (piece.pts[i][0] - piece.pts[i - 1][0]) * k;
      const ay = piece.pts[i - 1][1] + (piece.pts[i][1] - piece.pts[i - 1][1]) * k;
      if (ax < view.x || ax > view.x + view.w || ay < view.y || ay > view.y + view.h) continue;
      const sdx = piece.pts[i][0] - piece.pts[i - 1][0];
      const sdy = piece.pts[i][1] - piece.pts[i - 1][1];
      const sl = Math.hypot(sdx, sdy) || 1;
      // the two sides of the line, the upper one first
      const normals = [[sdy / sl, -sdx / sl], [-sdy / sl, sdx / sl]].sort((a, b) => a[1] - b[1]);
      for (const o of nameOptions(name, px)) {
        for (const [nx, ny] of normals) {
          const reach = gap + Math.abs(nx) * (o.w / 2) + Math.abs(ny) * (o.h / 2); // the box touches the line's side, not its middle
          const cx = ax + nx * reach;
          const cy = ay + ny * reach;
          const box = { x0: cx - o.w / 2, y0: cy - o.h / 2, x1: cx + o.w / 2, y1: cy + o.h / 2 };
          if (!inside(box)) continue;
          const wide = { x0: box.x0 - pad, y0: box.y0 - pad, x1: box.x1 + pad, y1: box.y1 + pad };
          if (segs.some((sg) => hitsRect(sg, wide))) continue;
          if (pins.some(([x, y]) => x >= wide.x0 - 4 * u && x <= wide.x1 + 4 * u && y >= wide.y0 - 4 * u && y <= wide.y1 + 4 * u)) continue;
          if (rects.some((q) => box.x0 < q.x1 + pad && box.x1 > q.x0 - pad && box.y0 < q.y1 + pad && box.y1 > q.y0 - pad)) continue;
          return { x: (box.x0 + box.x1) / 2, y: (box.y0 + box.y1) / 2, size: o.size, lines: o.lines };
        }
      }
    }
  }
  return null;
}

// A point inside the area's biggest piece: its centre, or the middle of the widest stretch at that height.
function anchorOf(geom, project) {
  const part = pieces(geom, project)[0];
  if (!part) return null;
  const spans = spansAt(part.rings, part.cy);
  if (!spans.length || spans.some(([a, b]) => part.cx >= a && part.cx <= b)) return [part.cx, part.cy];
  const [a, b] = spans.reduce((m, s) => (s[1] - s[0] > m[1] - m[0] ? s : m));
  return [(a + b) / 2, part.cy];
}

const labelBox = (s) => {
  const w = s.lines ? Math.max(...s.lines.map((t) => t.length)) * s.size * CHAR_W + s.size * 0.3 : s.w;
  const h = s.lines ? s.lines.length * s.size * 1.1 : s.h;
  return { x0: s.x - w / 2, y0: s.y - h / 2, x1: s.x + w / 2, y1: s.y + h / 2 };
};

// The country outline as horizontal-scan data, so "which stretches of this row are land" is cheap. Built once per projection.
const OUTLINES = new WeakMap();
const BUCKET = 4;
function outlineIndex(outline, project, sig) {
  let by = OUTLINES.get(outline);
  if (!by) { by = new Map(); OUTLINES.set(outline, by); }
  if (by.has(sig)) return by.get(sig);
  if (by.size > 8) by.clear();
  const polys = outline.type === "MultiPolygon" ? outline.coordinates : outline.type === "Polygon" ? [outline.coordinates] : [];
  const edges = [];
  let x0 = Infinity;
  let x1 = -Infinity;
  let y0 = Infinity;
  let y1 = -Infinity;
  for (const p of polys) {
    for (const ring of p) {
      const q = ring.map(project);
      for (let i = 0; i < q.length; i++) {
        const a = q[i];
        const b = q[(i + 1) % q.length];
        x0 = Math.min(x0, a[0]); x1 = Math.max(x1, a[0]); y0 = Math.min(y0, a[1]); y1 = Math.max(y1, a[1]);
        if (a[1] !== b[1]) edges.push([a[0], a[1], b[0], b[1]]);
      }
    }
  }
  const lo = Math.floor(y0 / BUCKET);
  const buckets = Array.from({ length: Number.isFinite(y1) ? Math.floor(y1 / BUCKET) - lo + 1 : 0 }, () => []);
  edges.forEach((e, k) => {
    for (let i = Math.floor(Math.min(e[1], e[3]) / BUCKET) - lo; i <= Math.floor(Math.max(e[1], e[3]) / BUCKET) - lo; i++) buckets[i].push(k);
  });
  const index = { edges, buckets, lo, box: Number.isFinite(x0) ? { x0, y0, x1, y1 } : null };
  by.set(sig, index);
  return index;
}

// Stretches [a, b] of the row at height y that are inside the country (even-odd, so holes count).
function landSpans(ix, y) {
  const b = Math.floor(y / BUCKET) - ix.lo;
  if (b < 0 || b >= ix.buckets.length) return [];
  const xs = [];
  for (const k of ix.buckets[b]) {
    const [x1, y1, x2, y2] = ix.edges[k];
    if ((y1 <= y) !== (y2 <= y)) xs.push(x1 + ((y - y1) / (y2 - y1)) * (x2 - x1));
  }
  xs.sort((p, q) => p - q);
  const out = [];
  for (let i = 0; i + 1 < xs.length; i += 2) out.push([xs[i], xs[i + 1]]);
  return out;
}

// Grid over `region` (the view inside the country's bounding box): 1 = a painted area (grown by one cell) or already used.
// Land nobody painted is free, like the space outside the country.
function freeGrid(painted, region, cell, dots = []) {
  const cols = Math.max(1, Math.ceil(region.w / cell));
  const rows = Math.max(1, Math.ceil(region.h / cell));
  const land = new Uint8Array(cols * rows);
  const mark = (x, y) => {
    const c = Math.floor((x - region.x) / cell);
    const r = Math.floor((y - region.y) / cell);
    if (c >= 0 && c < cols && r >= 0 && r < rows) land[r * cols + c] = 1;
  };
  for (const ix of painted) {
    for (let r = 0; r < rows; r++) {
      for (const [a, b] of landSpans(ix, region.y + (r + 0.5) * cell)) {
        const c1 = Math.min(cols - 1, Math.floor((b - region.x) / cell));
        for (let c = Math.max(0, Math.floor((a - region.x) / cell)); c <= c1; c++) land[r * cols + c] = 1;
      }
    }
    for (const [x1, y1, x2, y2] of ix.edges) { mark(x1, y1); mark(x2, y2); } // thin or tiny areas the rows can miss
  }
  for (const [x, y] of dots) mark(x, y); // named points and lines: a label must not cover them
  const grid = { cols, rows, occ: new Uint8Array(cols * rows), sat: null };
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      if (!land[r * cols + c]) continue;
      for (let j = Math.max(0, r - 1); j <= Math.min(rows - 1, r + 1); j++) for (let i = Math.max(0, c - 1); i <= Math.min(cols - 1, c + 1); i++) grid.occ[j * cols + i] = 1;
    }
  }
  rebuild(grid);
  return grid;
}

function rebuild(g) {
  const w = g.cols + 1;
  g.sat = new Int32Array(w * (g.rows + 1));
  for (let r = 0; r < g.rows; r++) {
    for (let c = 0; c < g.cols; c++) g.sat[(r + 1) * w + c + 1] = g.occ[r * g.cols + c] + g.sat[r * w + c + 1] + g.sat[(r + 1) * w + c] - g.sat[r * w + c];
  }
}

// Used cells in the block of columns [c0, c1) and rows [r0, r1).
const used = (g, c0, r0, c1, r1) => { const w = g.cols + 1; return g.sat[r1 * w + c1] - g.sat[r0 * w + c1] - g.sat[r1 * w + c0] + g.sat[r0 * w + c0]; };

// Where the segment a -> c first enters the box (null when it never does).
function entryPoint(a, c, box) {
  const dx = c[0] - a[0];
  const dy = c[1] - a[1];
  let t0 = 0;
  let t1 = 1;
  for (const [p, q] of [[-dx, a[0] - box.x0], [dx, box.x1 - a[0]], [-dy, a[1] - box.y0], [dy, box.y1 - a[1]]]) {
    if (p === 0) { if (q < 0) return null; continue; }
    const t = q / p;
    if (p < 0) { if (t > t1) return null; t0 = Math.max(t0, t); } else { if (t < t0) return null; t1 = Math.min(t1, t); }
  }
  return t0 > t1 ? null : [a[0] + dx * t0, a[1] + dy * t0];
}

const pointGap = (p, a, b) => {
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const t = dx || dy ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy))) : 0;
  return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
};
// Distance between two segments (0 when they cross).
function segGap(a, b, c, d) {
  const o = (p, q, r) => (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
  const d1 = o(a, b, c);
  const d2 = o(a, b, d);
  const d3 = o(c, d, a);
  const d4 = o(c, d, b);
  if (((d1 > 0 && d2 < 0) || (d1 < 0 && d2 > 0)) && ((d3 > 0 && d4 < 0) || (d3 < 0 && d4 > 0))) return 0;
  return Math.min(pointGap(a, c, d), pointGap(b, c, d), pointGap(c, a, b), pointGap(d, a, b));
}

// Nearest free spot for a w × h label whose line from `at` crosses no other line or label, or null.
function placeIn(grid, region, cell, o, at, lines, rects, gap, maxLen) {
  const cw = Math.ceil(o.w / cell) + 1;
  const ch = Math.ceil(o.h / cell) + 1;
  if (cw > grid.cols || ch > grid.rows) return null;
  const cand = [];
  for (let r = 0; r + ch <= grid.rows; r++) {
    for (let c = 0; c + cw <= grid.cols; c++) {
      if (used(grid, c, r, c + cw, r + ch)) continue;
      const cx = region.x + (c + cw / 2) * cell;
      const cy = region.y + (r + ch / 2) * cell;
      cand.push([Math.hypot(cx - at[0], cy - at[1]), cx, cy, c, r, cw, ch]);
    }
  }
  cand.sort((p, q) => p[0] - q[0]);
  for (let k = 0; k < Math.min(cand.length, MAX_TESTS); k++) {
    if (cand[k][0] > maxLen + Math.hypot(o.w, o.h) / 2) break; // sorted by distance: everything after is farther
    const [, cx, cy, c, r] = cand[k];
    const box = { x0: cx - o.w / 2, y0: cy - o.h / 2, x1: cx + o.w / 2, y1: cy + o.h / 2 };
    const end = entryPoint(at, [cx, cy], box);
    if (!end || Math.hypot(end[0] - at[0], end[1] - at[1]) > maxLen || lines.some(([a, b]) => segGap(at, end, a, b) < gap)) continue;
    if (rects.some((q) => entryPoint(at, end, { x0: q.x0 - gap, y0: q.y0 - gap, x1: q.x1 + gap, y1: q.y1 + gap }))) continue;
    return { cx, cy, end, box, c, r, cw, ch };
  }
  return null;
}

const nameOptions = (name, f) => {
  const two = splitName(name);
  return [[name], ...(two ? [two] : [])].map((lines) => ({
    lines, size: f, w: Math.max(...lines.map((t) => t.length)) * f * CHAR_W + f * 0.3, h: lines.length * f * 1.1,
  }));
};

/** groups = [[name, lon/lat geometry, image | null]]; view = { x, y, w, h } (the part of the map in view, map units);
 *  outline = the country (lon/lat geometry); scale = screen px per map unit.
 *  -> { on: labels sitting on their area, calls: labels placed in free space (with the dot `at` and the end of the line) }.
 *  An image that is still loading is left out until it is known. */
export function layoutLabels({ groups, project, outline, view, scale, sig }) {
  const u = 1 / scale;
  const on = [];
  const rects = [];
  const wanted = [];
  const lineGroups = [];
  for (const [name, geom, image, thin] of groups) {
    if (!name) continue;
    if (thin === "lines") { lineGroups.push([name, geom]); continue; } // a line's name sits beside it: no line sticking out, no image
    let dim = null;
    if (image) {
      dim = DIMS.get(image);
      if (dim === undefined) continue;
      if (dim && !(dim[0] > 0 && dim[1] > 0)) dim = null;
    }
    let spot = null;
    if (thin) {
      spot = null; // a point has no inside: its label always goes in free space, joined to it by a line
    } else if (dim) {
      for (const side of THUMB_SIDES) {
        const [bw, bh] = fitBox(dim, side * u);
        spot = areaThumbSpot(geom, project, bw, bh, sig);
        if (spot) break;
      }
    } else if (!thin) {
      spot = areaNameSpot(geom, name, project, NAME_PX * u, sig);
    }
    const shown = dim ? image : null;
    if (spot) { on.push({ name, image: shown, spot }); rects.push(labelBox(spot)); continue; }
    const inView = ([x, y]) => x >= view.x && x <= view.x + view.w && y >= view.y && y <= view.y + view.h;
    const at = thin ? geom.coordinates.map(project).find(inView) : anchorOf(geom, project);
    if (at && at[0] >= view.x && at[0] <= view.x + view.w && at[1] >= view.y && at[1] <= view.y + view.h) wanted.push({ name, image: shown, dim, at });
  }
  if (lineGroups.length) {
    const segs = [];
    const pins = [];
    for (const [, geom, , thin] of groups) {
      if (thin === "points") pins.push(...geom.coordinates.map(project));
      else if (thin === "lines") {
        for (const line of geom.coordinates) {
          const pts = line.map(project);
          for (let i = 1; i < pts.length; i++) segs.push([pts[i - 1][0], pts[i - 1][1], pts[i][0], pts[i][1]]);
        }
      }
    }
    for (const [name, geom] of lineGroups) {
      const spot = lineLabelSpot(name, geom, project, NAME_PX * u, u, view, segs, pins, rects);
      if (spot) { on.push({ name, image: null, spot }); rects.push(labelBox(spot)); }
    }
  }
  const calls = [];
  if (wanted.length && outline) {
    const x0 = view.x;
    const y0 = view.y;
    const x1 = view.x + view.w;
    const y1 = view.y + view.h;
    if (x1 > x0 && y1 > y0) {
      const cell = CELL_PX * u;
      const region = { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
      const dots = groups.flatMap(([, geom, , thin]) => {
        if (thin === "points") return geom.coordinates.map(project);
        if (thin !== "lines") return [];
        return geom.coordinates.flatMap((line) => {
          const pts = line.map(project);
          return pts.flatMap((p, i) => {
            if (!i) return [p];
            const n = Math.max(1, Math.ceil(Math.hypot(p[0] - pts[i - 1][0], p[1] - pts[i - 1][1]) / cell));
            return Array.from({ length: n }, (_, k) => [pts[i - 1][0] + ((p[0] - pts[i - 1][0]) * (k + 1)) / n, pts[i - 1][1] + ((p[1] - pts[i - 1][1]) * (k + 1)) / n]);
          });
        });
      });
      const grid = freeGrid(groups.filter(([, , , thin]) => !thin).map(([, geom]) => outlineIndex(geom, project, sig)), region, cell, dots);
      const lines = [];
      const maxLen = Math.max(120 * u, 0.3 * Math.min(view.w, view.h)); // longer lines make a mess: the label is left out
      for (const w of wanted) {
        const options = w.dim ? THUMB_SIDES.filter((s) => s <= CALL_MAX_SIDE).map((s) => { const [bw, bh] = fitBox(w.dim, s * u); return { w: bw, h: bh }; }) : nameOptions(w.name, NAME_PX * u);
        // The biggest option whose line is short wins; otherwise the one with the shortest line. Very long lines are never drawn.
        let best = null;
        for (const o of options) {
          const hit = placeIn(grid, region, cell, o, w.at, lines, rects, 4 * u, maxLen);
          if (!hit) continue;
          const len = Math.hypot(hit.end[0] - w.at[0], hit.end[1] - w.at[1]);
          if (!best || len < best.len) best = { o, hit, len };
          if (len <= SHORT_LINE_PX * u) break;
        }
        if (best) {
          const { o, hit } = best;
          for (let r = Math.max(0, hit.r - 1); r < Math.min(grid.rows, hit.r + hit.ch + 1); r++) {
            for (let c = Math.max(0, hit.c - 1); c < Math.min(grid.cols, hit.c + hit.cw + 1); c++) grid.occ[r * grid.cols + c] = 1;
          }
          rebuild(grid);
          lines.push([w.at, hit.end]);
          rects.push(hit.box);
          calls.push({
            name: w.name, image: w.image, at: w.at, end: hit.end,
            spot: w.dim ? { x: hit.cx, y: hit.cy, w: o.w, h: o.h } : { x: hit.cx, y: hit.cy, size: o.size, lines: o.lines },
          });
        }
      }
    }
  }
  return { on, calls };
}

export function visibleView(v, [bw, bh], scale, right) {
  if (!(scale > 0) || !bw || !bh) return v;
  const w = Math.max(v.w, bw / scale);
  const h = Math.max(v.h, bh / scale);
  return { x: v.x - (right ? w - v.w : (w - v.w) / 2), y: v.y - (h - v.h) / 2, w, h };
}
