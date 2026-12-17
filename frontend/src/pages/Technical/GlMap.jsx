import { useEffect, useRef } from "react";
import { useI18n } from "../../lib/i18n.jsx";
import { TILE, createMapEngine } from "../../lib/googleMap.js";
import { attribution } from "../../lib/mapProviders.js";

// Lines drawn with WebGL: the vertices are uploaded to the GPU once, panning and zooming only change two uniforms.

const RESTART = 0xffffffff; // WebGL2 ends a LINE_STRIP at this index
const CLICK_PX = 6;

/** Fetches and unpacks what osm_fast.encode builds. */
export async function fetchGeometry(body, signal) {
  const r = await fetch("/api/technical/osm/geometry", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  const buf = await r.arrayBuffer();
  if (!buf.byteLength) return { stale: true };
  const len = new DataView(buf).getUint32(0, true);
  const head = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, len)));
  let at = 4 + len;
  const xy = new Float32Array(buf, at, head.vertices * 2);
  at += head.vertices * 8;
  const sizes = new Uint32Array(buf, at, head.parts);
  const feature = new Uint32Array(buf, at + head.parts * 4, head.parts);
  return { count: head.count, truncated: false, gl: { ...head, xy, sizes, feature } };
}

/** Index buffer (one strip per part) and the [first, count] range of each colour. */
function buildIndex({ vertices, parts, sizes, groups }) {
  const index = new Uint32Array(vertices + parts);
  const ranges = [];
  let v = 0, n = 0, p = 0;
  for (const [color, count] of groups) {
    const first = n;
    for (let end = p + count; p < end; p++) {
      for (let i = 0; i < sizes[p]; i++) index[n++] = v++;
      index[n++] = RESTART;
    }
    ranges.push({ first, count: n - first, rgb: [1, 3, 5].map((i) => parseInt(color.slice(i, i + 2), 16) / 255) });
  }
  return { index, ranges };
}

/** Label of the line closest to (x, y), relative mercator, within `reach`; null when none is. */
function nearest({ xy, sizes, feature, labels }, x, y, reach) {
  let best = reach * reach, found = null, v = 0;
  for (let p = 0; p < sizes.length; p++) {
    for (let i = 1; i < sizes[p]; i++) {
      const a = (v + i - 1) * 2, b = a + 2;
      const ax = xy[a], ay = xy[a + 1], dx = xy[b] - ax, dy = xy[b + 1] - ay;
      const l = dx * dx + dy * dy;
      const k = l ? Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / l)) : 0;
      const ex = x - ax - k * dx, ey = y - ay - k * dy;
      const d = ex * ex + ey * ey;
      if (d < best) { best = d; found = labels[feature[p]]; }
    }
    v += sizes[p];
  }
  return found;
}

function setup(canvas) {
  const gl = canvas.getContext("webgl2", { antialias: true });
  if (!gl) return null;
  const program = gl.createProgram();
  for (const [type, src] of [
    [gl.VERTEX_SHADER, "#version 300 es\nin vec2 p; uniform vec2 scale, offset; void main() { gl_Position = vec4(p * scale + offset, 0.0, 1.0); }"],
    [gl.FRAGMENT_SHADER, "#version 300 es\nprecision mediump float; uniform vec3 color; out vec4 o; void main() { o = vec4(color, 1.0); }"],
  ]) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, src);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
  }
  gl.linkProgram(program);
  gl.useProgram(program);
  const vao = gl.createVertexArray();
  gl.bindVertexArray(vao);
  const points = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, points);
  const p = gl.getAttribLocation(program, "p");
  gl.enableVertexAttribArray(p);
  gl.vertexAttribPointer(p, 2, gl.FLOAT, false, 0, 0);
  const indices = gl.createBuffer();
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, indices);
  const uniform = (name) => gl.getUniformLocation(program, name);
  return { gl, scale: uniform("scale"), offset: uniform("offset"), color: uniform("color") };
}

/** data: from fetchGeometry. fitKey: refit the view when it changes. A click on a line shows its name / ref. */
export default function GlMap({ data, fitKey }) {
  const { t } = useI18n();
  const box = useRef(null);
  const tiles = useRef(null);
  const canvas = useRef(null);
  const tip = useRef(null);
  const api = useRef(null);

  useEffect(() => {
    const cv = canvas.current;
    const g = setup(cv);
    const st = { data: null, ranges: [], xf: null };

    const draw = (v, size) => {
      tip.current.hidden = true;
      if (!g) return;
      const { gl } = g;
      const dpr = window.devicePixelRatio || 1;
      if (cv.width !== Math.round(size.w * dpr) || cv.height !== Math.round(size.h * dpr)) {
        cv.width = Math.round(size.w * dpr);
        cv.height = Math.round(size.h * dpr);
      }
      gl.viewport(0, 0, cv.width, cv.height);
      gl.clear(gl.COLOR_BUFFER_BIT);
      if (!st.data) return;
      const S = TILE * 2 ** v.z;
      const [ox, oy] = st.data.origin;
      st.xf = { S, cx: v.cx - ox, cy: v.cy - oy, w: size.w, h: size.h };
      gl.uniform2f(g.scale, (2 * S) / size.w, (-2 * S) / size.h);
      gl.uniform2f(g.offset, ((ox - v.cx) * 2 * S) / size.w, ((v.cy - oy) * 2 * S) / size.h);
      for (const r of st.ranges) {
        gl.uniform3fv(g.color, r.rgb);
        gl.drawElements(gl.LINE_STRIP, r.count, gl.UNSIGNED_INT, r.first * 4);
      }
    };

    const engine = createMapEngine({ box: box.current, tiles: tiles.current, layer: draw, tileClass: "tp-tile", layerClass: "tp-tl" });

    const el = box.current;
    let down = null;
    const onDown = (e) => { down = e.target.closest?.("button") ? null : { x: e.clientX, y: e.clientY }; };
    const onUp = (e) => {
      const d = down;
      down = null;
      if (!d || !st.data || !st.xf || Math.hypot(e.clientX - d.x, e.clientY - d.y) > 4) return;
      const r = el.getBoundingClientRect();
      const x = e.clientX - r.left, y = e.clientY - r.top;
      const { S, cx, cy, w, h } = st.xf;
      const label = nearest(st.data, cx + (x - w / 2) / S, cy + (y - h / 2) / S, CLICK_PX / S);
      tip.current.hidden = !label;
      tip.current.textContent = label ?? "";
      tip.current.style.left = `${x + 12}px`;
      tip.current.style.top = `${y + 12}px`;
    };
    el.addEventListener("pointerdown", onDown);
    el.addEventListener("pointerup", onUp);

    api.current = { engine, st, g };
    return () => {
      el.removeEventListener("pointerdown", onDown);
      el.removeEventListener("pointerup", onUp);
      engine.destroy();
      api.current = null;
    };
  }, []);

  useEffect(() => {
    if (!api.current?.g) return;
    const { st, g: { gl }, engine } = api.current;
    const { index, ranges } = buildIndex(data);
    gl.bufferData(gl.ARRAY_BUFFER, data.xy, gl.STATIC_DRAW);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, index, gl.STATIC_DRAW);
    st.data = data;
    st.ranges = ranges;
    engine.render(true);
  }, [data]);

  const latest = useRef(data);
  latest.current = data;
  useEffect(() => {
    const b = latest.current.bounds;
    if (b) api.current?.engine.fit({ w: b[0], s: b[1], e: b[2], n: b[3] }, 30, 10, true);
  }, [fitKey]);

  return <div ref={box} className="tp-map" role="img" aria-label={t("technical.map.aria")}>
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
