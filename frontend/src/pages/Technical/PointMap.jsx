import { useEffect, useRef } from "react";
import { useI18n } from "../../lib/i18n.jsx";
import { TILE, createMapEngine, fx, fy } from "../../lib/googleMap.js";
import { attribution } from "../../lib/mapProviders.js";

// Many points on one canvas. points: { n, lon, lat, ids }, lon sorted ascending (the server sorts them), so the points
// in view are one slice found by binary search. A few points are drawn as dots; past DOT_MAX they are written straight
// into a pixel buffer (one write each), so thousands or millions of points cost about the same.
const DOT_MAX = 20000;
const HOVER_PX = 8;
const COLOR = "#f28e2b";
const PIXEL = 0xff2b8ef2; // COLOR as little-endian ABGR

const lowerBound = (xs, v) => {
  let lo = 0, hi = xs.length;
  while (lo < hi) { const m = (lo + hi) >>> 1; if (xs[m] < v) lo = m + 1; else hi = m; }
  return lo;
};

/** describe(id) -> Promise<string>: the tooltip text of a point. fitKey: refit the view when it changes.
 *  bounds: { w, s, e, n } to fit instead of the points. */
export default function PointMap({ points, fitKey, bounds, describe, ariaLabel }) {
  const { t } = useI18n();
  const box = useRef(null);
  const tiles = useRef(null);
  const canvas = useRef(null);
  const tip = useRef(null);
  const api = useRef(null);
  const describeRef = useRef(describe);
  describeRef.current = describe;

  useEffect(() => {
    const st = { n: 0, x: new Float64Array(0), y: new Float64Array(0), ids: new Int32Array(0), xf: { S: 1, ox: 0, oy: 0 }, size: { w: 0, h: 0 }, bounds: null };
    const cv = canvas.current;
    const off = document.createElement("canvas"); // the pixel buffer, scaled onto the map canvas
    let img = null, px32 = null;

    const draw = (v, size) => {
      const dpr = window.devicePixelRatio || 1;
      if (cv.width !== Math.round(size.w * dpr) || cv.height !== Math.round(size.h * dpr)) {
        cv.width = Math.round(size.w * dpr);
        cv.height = Math.round(size.h * dpr);
      }
      const ctx = cv.getContext("2d");
      const S = TILE * 2 ** v.z;
      const ox = size.w / 2 - v.cx * S;
      const oy = size.h / 2 - v.cy * S;
      st.xf = { S, ox, oy };
      st.size = { w: size.w, h: size.h };
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, size.w, size.h);
      if (!st.n) return;
      const a = lowerBound(st.x, (-8 - ox) / S);
      const b = lowerBound(st.x, (size.w + 8 - ox) / S);
      const { x, y } = st;
      if (b - a <= DOT_MAX) {
        ctx.lineCap = "round";
        const dots = new Path2D();
        for (let i = a; i < b; i++) {
          const sy = y[i] * S + oy;
          if (sy < -8 || sy > size.h + 8) continue;
          const sx = x[i] * S + ox;
          dots.moveTo(sx, sy);
          dots.lineTo(sx + 0.01, sy + 0.01); // a path with no size at all (a single point in view) is not stroked
        }
        ctx.globalAlpha = 0.7;
        ctx.strokeStyle = "#1a1a1a";
        ctx.lineWidth = 9.4;
        ctx.stroke(dots);
        ctx.globalAlpha = 0.95;
        ctx.strokeStyle = COLOR;
        ctx.lineWidth = 7;
        ctx.stroke(dots);
        ctx.globalAlpha = 1;
        return;
      }
      const W = Math.ceil(size.w), H = Math.ceil(size.h);
      if (off.width !== W || off.height !== H) {
        off.width = W; off.height = H;
        img = new ImageData(W, H);
        px32 = new Uint32Array(img.data.buffer);
      }
      px32.fill(0);
      for (let i = a; i < b; i++) {
        const sx = (x[i] * S + ox) | 0, sy = (y[i] * S + oy) | 0;
        if (sx < 0 || sx >= W - 1 || sy < 0 || sy >= H - 1) continue;
        const p = sy * W + sx;
        px32[p] = px32[p + 1] = px32[p + W] = px32[p + W + 1] = PIXEL; // 2 x 2 px
      }
      off.getContext("2d").putImageData(img, 0, 0);
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(off, 0, 0, W, H);
    };

    const engine = createMapEngine({ box: box.current, tiles: tiles.current, layer: draw, tileClass: "tp-tile", layerClass: "tp-tl" });

    // The point under the cursor: only the slice of points within a few pixels in x is looked at.
    const nearest = (mx, my) => {
      const { S, ox, oy } = st.xf;
      const r = HOVER_PX / S;
      const a = lowerBound(st.x, (mx - ox) / S - r);
      let best = -1, bd = HOVER_PX * HOVER_PX;
      for (let i = a; i < st.n && st.x[i] <= (mx - ox) / S + r; i++) {
        const dx = st.x[i] * S + ox - mx, dy = st.y[i] * S + oy - my, d = dx * dx + dy * dy;
        if (d <= bd) { bd = d; best = i; }
      }
      return best;
    };

    const el = box.current;
    let shown = -1;
    const hide = () => { shown = -1; tip.current.hidden = true; };
    const onHover = (e) => {
      if (el.classList.contains("moving")) return hide();
      const r = el.getBoundingClientRect();
      const mx = e.clientX - r.left, my = e.clientY - r.top;
      const i = nearest(mx, my);
      if (i < 0) return hide();
      const id = st.ids[i];
      tip.current.style.left = `${mx + 12}px`;
      tip.current.style.top = `${my + 12}px`;
      if (id === shown) return;
      shown = id;
      tip.current.hidden = true;
      Promise.resolve(describeRef.current?.(id)).then((text) => {
        if (shown !== id || !text) return;
        tip.current.textContent = text;
        tip.current.hidden = false;
      }).catch(() => {});
    };
    el.addEventListener("pointermove", onHover);
    el.addEventListener("pointerleave", hide);

    api.current = { engine, st };
    return () => {
      el.removeEventListener("pointermove", onHover);
      el.removeEventListener("pointerleave", hide);
      engine.destroy();
      api.current = null;
    };
  }, []);

  useEffect(() => {
    if (!api.current) return;
    const st = api.current.st;
    const n = points?.n ?? 0;
    st.n = n;
    st.ids = points?.ids ?? new Int32Array(0);
    st.x = new Float64Array(n);
    st.y = new Float64Array(n);
    let s = Infinity, nn = -Infinity;
    for (let i = 0; i < n; i++) {
      st.x[i] = fx(points.lon[i]);
      st.y[i] = fy(points.lat[i]);
      if (points.lat[i] < s) s = points.lat[i];
      if (points.lat[i] > nn) nn = points.lat[i];
    }
    st.bounds = n ? { w: points.lon[0], s, e: points.lon[n - 1], n: nn } : null;
    api.current.engine.render(true);
  }, [points]);

  useEffect(() => {
    const b = api.current && (bounds ?? api.current.st.bounds);
    if (b) api.current.engine.fit(b, 30, 10, true);
  }, [fitKey]);

  return <div ref={box} className="tp-map" role="img" aria-label={ariaLabel ?? t("technical.toponyms.mapAria")}>
    <div ref={tiles} className="tp-tiles" />
    <canvas ref={canvas} className="tp-canvas" />
    <div className="tp-zoom">
      <button type="button" className="btn" aria-label={t("technical.map.zoomIn")} onClick={() => api.current?.engine.zoomBy(1)}>+</button>
      <button type="button" className="btn" aria-label={t("technical.map.zoomOut")} onClick={() => api.current?.engine.zoomBy(-1)}>−</button>
    </div>
    <div className="tp-attr">{attribution()}</div>
    <div ref={tip} className="tp-tip" hidden />
  </div>;
}
