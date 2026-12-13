// The view maths both draw maps use (DrawMap / ShadeDraw).

export const W = 1000;
export const MAX_ZOOM = 2000;

// The view may leave the country: it can be panned up to 3 whole maps past each edge.
export const clampView = (v, H) => ({ w: v.w, x: Math.min(Math.max(v.x, -3 * W), 4 * W - v.w), y: Math.min(Math.max(v.y, -3 * H), 4 * H - (v.w * H) / W) });
export const unitClamp = (v) => Math.min(1, Math.max(0, v)); // a locked view is stored as fractions of the map (0..1)
export const zoomView = (v, px, py, f, H) => {
  const w = Math.min(W, Math.max(W / MAX_ZOOM, v.w * f));
  const k = w / v.w;
  return clampView({ w, x: px - (px - v.x) * k, y: py - (py - v.y) * k }, H);
};
export const pathOf = (pts) => `M${(pts.length === 1 ? [pts[0], pts[0]] : pts).map((p) => `${p[0].toFixed(3)} ${p[1].toFixed(3)}`).join("L")}`;
