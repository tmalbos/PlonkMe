import { Fragment, useEffect, useRef, useState } from "react";
import { api } from "../../lib/api.js";
import { useI18n } from "../../lib/i18n.jsx";
import { TILE, createMapEngine } from "../../lib/googleMap.js";
import { attribution } from "../../lib/mapProviders.js";

// Lines drawn with WebGL: each segment is one instance of a quad the vertex shader widens to a fixed pixel width.
// The segments are uploaded once, panning and zooming only change uniforms.

const WIDTH = 3; // px
const CASING = 5; // dark outline under every line
const PICK_PX = 7;
const CELLS = 512; // side of the grid used to find the line under the cursor
const DARK = [0.04, 0.05, 0.07];
const WHITE = [1, 1, 1];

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

/** [ax, ay, bx, by] per segment (grouped by colour), the feature of each one and the range of each colour. */
function buildSegments({ xy, sizes, feature, groups }) {
  let total = 0;
  for (let p = 0; p < sizes.length; p++) total += Math.max(sizes[p] - 1, 0);
  const seg = new Float32Array(total * 4);
  const owner = new Uint32Array(total);
  const ranges = [];
  let v = 0, n = 0, p = 0;
  for (const [color, count] of groups) {
    const first = n;
    for (let end = p + count; p < end; p++) {
      for (let i = 1; i < sizes[p]; i++) {
        const a = (v + i - 1) * 2;
        seg[n * 4] = xy[a]; seg[n * 4 + 1] = xy[a + 1]; seg[n * 4 + 2] = xy[a + 2]; seg[n * 4 + 3] = xy[a + 3];
        owner[n++] = feature[p];
      }
      v += sizes[p];
    }
    ranges.push({ first, count: n - first, rgb: [1, 3, 5].map((i) => parseInt(color.slice(i, i + 2), 16) / 255) });
  }
  return { seg, owner, ranges };
}

/** Uniform grid over the segments, so finding the one under the cursor doesn't walk all of them. */
function buildGrid(seg) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (let i = 0; i < seg.length; i += 2) {
    x0 = Math.min(x0, seg[i]); x1 = Math.max(x1, seg[i]);
    y0 = Math.min(y0, seg[i + 1]); y1 = Math.max(y1, seg[i + 1]);
  }
  const size = Math.max(x1 - x0, y1 - y0, 1e-9) / CELLS;
  const cell = (v, min) => Math.max(0, Math.min(CELLS - 1, Math.floor((v - min) / size)));
  const each = (fn) => {
    for (let s = 0; s < seg.length / 4; s++) {
      const i = s * 4;
      const cx0 = cell(Math.min(seg[i], seg[i + 2]), x0), cx1 = cell(Math.max(seg[i], seg[i + 2]), x0);
      const cy0 = cell(Math.min(seg[i + 1], seg[i + 3]), y0), cy1 = cell(Math.max(seg[i + 1], seg[i + 3]), y0);
      for (let y = cy0; y <= cy1; y++) for (let x = cx0; x <= cx1; x++) fn(y * CELLS + x, s);
    }
  };
  const start = new Uint32Array(CELLS * CELLS + 1);
  each((c) => { start[c + 1]++; });
  for (let c = 1; c < start.length; c++) start[c] += start[c - 1];
  const items = new Uint32Array(start[CELLS * CELLS]);
  const next = start.slice();
  each((c, s) => { items[next[c]++] = s; });
  return { x0, y0, cell, start, items };
}

/** Feature of the segment closest to (x, y), relative mercator, within `reach`; null when there is none. */
function pick({ seg, owner, grid }, x, y, reach) {
  const { x0, y0, cell, start, items } = grid;
  let best = reach * reach, found = null;
  for (let gy = cell(y - reach, y0); gy <= cell(y + reach, y0); gy++) {
    for (let gx = cell(x - reach, x0); gx <= cell(x + reach, x0); gx++) {
      for (let k = start[gy * CELLS + gx]; k < start[gy * CELLS + gx + 1]; k++) {
        const i = items[k] * 4;
        const ax = seg[i], ay = seg[i + 1], dx = seg[i + 2] - ax, dy = seg[i + 3] - ay;
        const l = dx * dx + dy * dy;
        const u = l ? Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / l)) : 0;
        const ex = x - ax - u * dx, ey = y - ay - u * dy;
        const d = ex * ex + ey * ey;
        if (d < best) { best = d; found = owner[items[k]]; }
      }
    }
  }
  return found;
}

const VERTEX = `#version 300 es
in vec2 corner, a, b;
uniform vec2 scale, offset, viewport;
uniform float width;
void main() {
  vec2 pa = (a * scale + offset) * viewport * 0.5, pb = (b * scale + offset) * viewport * 0.5;
  vec2 d = pb - pa;
  vec2 dir = length(d) > 0.0 ? normalize(d) : vec2(1.0, 0.0);
  vec2 p = mix(pa, pb, corner.x) + (dir * (corner.x * 2.0 - 1.0) + vec2(-dir.y, dir.x) * corner.y) * width * 0.5;
  gl_Position = vec4(p / viewport * 2.0, 0.0, 1.0);
}`;
const FRAGMENT = "#version 300 es\nprecision mediump float; uniform vec3 color; out vec4 o; void main() { o = vec4(color, 1.0); }";

function setup(canvas) {
  const gl = canvas.getContext("webgl2", { antialias: true });
  if (!gl) return null;
  const program = gl.createProgram();
  for (const [type, src] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]]) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, src);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
  }
  gl.linkProgram(program);
  gl.useProgram(program);
  gl.bindVertexArray(gl.createVertexArray());
  const attr = (name) => {
    const at = gl.getAttribLocation(program, name);
    gl.enableVertexAttribArray(at);
    return at;
  };
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, -1, 1, -1, 0, 1, 1, 1]), gl.STATIC_DRAW);
  gl.vertexAttribPointer(attr("corner"), 2, gl.FLOAT, false, 0, 0);
  const a = attr("a"), b = attr("b");
  gl.vertexAttribDivisor(a, 1);
  gl.vertexAttribDivisor(b, 1);
  const uniform = (name) => gl.getUniformLocation(program, name);
  const lines = gl.createBuffer(); // every segment
  const marked = gl.createBuffer(); // the hovered / selected feature
  /** Draws `count` segments of `buffer`, starting at segment `first`. */
  const draw = (buffer, first, count, rgb, width) => {
    if (!count) return;
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.vertexAttribPointer(a, 2, gl.FLOAT, false, 16, first * 16);
    gl.vertexAttribPointer(b, 2, gl.FLOAT, false, 16, first * 16 + 8);
    gl.uniform3fv(uniforms.color, rgb);
    gl.uniform1f(uniforms.width, width * (window.devicePixelRatio || 1));
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, count);
  };
  const uniforms = { scale: uniform("scale"), offset: uniform("offset"), viewport: uniform("viewport"), width: uniform("width"), color: uniform("color") };
  return { gl, uniforms, lines, marked, draw };
}

/**
 * data: from fetchGeometry. fitKey: refit the view when it changes. view: { token, layer, fields, onDelete, onMerge }.
 * Hovering a line shows the properties ticked for export; a click keeps it selected, Delete removes it.
 * When view.onMerge is given, Shift+click selects several and the merge shortcut unions them.
 */
export default function GlMap({ data, fitKey, view, mergeShortcut, isMergeKey }) {
  const { t } = useI18n();
  const box = useRef(null);
  const tiles = useRef(null);
  const canvas = useRef(null);
  const map = useRef(null);
  const cache = useRef({ rev: null, info: new Map() });
  const [hover, setHover] = useState(null); // feature numbers
  const [selected, setSelected] = useState([]); // feature numbers, the first picked first
  const multi = useRef(false);
  multi.current = !!view?.onMerge;
  const [info, setInfo] = useState(null);

  useEffect(() => {
    const cv = canvas.current;
    const g = setup(cv);
    const st = { data: null, xf: null, hover: null, selected: [], marks: [] };

    const draw = (v, size) => {
      if (!g) return;
      const { gl, uniforms, lines, marked } = g;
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
      gl.uniform2f(uniforms.viewport, cv.width, cv.height);
      gl.uniform2f(uniforms.scale, (2 * S) / size.w, (-2 * S) / size.h);
      gl.uniform2f(uniforms.offset, ((ox - v.cx) * 2 * S) / size.w, ((v.cy - oy) * 2 * S) / size.h);
      for (const r of st.data.ranges) g.draw(lines, r.first, r.count, DARK, CASING);
      for (const r of st.data.ranges) g.draw(lines, r.first, r.count, r.rgb, WIDTH);
      for (const m of st.marks) {
        g.draw(marked, m.first, m.count, DARK, m.width + 4);
        g.draw(marked, m.first, m.count, WHITE, m.width);
      }
    };

    const engine = createMapEngine({ box: box.current, tiles: tiles.current, layer: draw, tileClass: "tp-tile", layerClass: "tp-tl" });

    /** Uploads the segments of the selected and hovered features, then redraws. */
    const mark = () => {
      if (!g || !st.data) return;
      const { seg, owner } = st.data;
      const parts = [];
      st.marks = [];
      let n = 0;
      const chosen = new Set(st.selected);
      const hovered = st.hover === null || chosen.has(st.hover) ? [] : [st.hover];
      for (const [features, width] of [[chosen, 6], [new Set(hovered), 4]]) {
        if (!features.size) continue;
        const first = n;
        for (let s = 0; s < owner.length; s++) if (features.has(owner[s])) { parts.push(seg.subarray(s * 4, s * 4 + 4)); n++; }
        st.marks.push({ first, count: n - first, width });
      }
      const out = new Float32Array(n * 4);
      parts.forEach((p, i) => out.set(p, i * 4));
      g.gl.bindBuffer(g.gl.ARRAY_BUFFER, g.marked);
      g.gl.bufferData(g.gl.ARRAY_BUFFER, out, g.gl.DYNAMIC_DRAW);
      engine.render(true);
    };

    const at = (e) => {
      if (!st.data || !st.xf) return null;
      const r = box.current.getBoundingClientRect();
      const { S, cx, cy, w, h } = st.xf;
      return pick(st.data, cx + (e.clientX - r.left - w / 2) / S, cy + (e.clientY - r.top - h / 2) / S, PICK_PX / S);
    };
    const onMap = (e) => !e.target.closest?.("button, .tp-popup");
    let down = null, frame = 0, last = null;
    const onDown = (e) => { down = onMap(e) ? { x: e.clientX, y: e.clientY } : null; };
    const onUp = (e) => {
      const d = down;
      down = null;
      if (!d || Math.hypot(e.clientX - d.x, e.clientY - d.y) > 4) return;
      const f = at(e);
      if (e.shiftKey && multi.current) {
        if (f !== null) setSelected((l) => (l.includes(f) ? l.filter((x) => x !== f) : [...l, f]));
      } else setSelected(f === null ? [] : [f]);
    };
    const onMove = (e) => {
      if (down || !onMap(e)) return;
      last = e;
      frame ||= requestAnimationFrame(() => { frame = 0; setHover(at(last)); });
    };
    const onLeave = () => setHover(null);
    const el = box.current;
    el.addEventListener("pointerdown", onDown);
    el.addEventListener("pointerup", onUp);
    el.addEventListener("pointermove", onMove);
    el.addEventListener("pointerleave", onLeave);

    map.current = { engine, st, g, mark };
    return () => {
      cancelAnimationFrame(frame);
      el.removeEventListener("pointerdown", onDown);
      el.removeEventListener("pointerup", onUp);
      el.removeEventListener("pointermove", onMove);
      el.removeEventListener("pointerleave", onLeave);
      engine.destroy();
      map.current = null;
    };
  }, []);

  useEffect(() => {
    if (!map.current?.g) return;
    const { st, g: { gl, lines }, mark } = map.current;
    const built = buildSegments(data);
    gl.bindBuffer(gl.ARRAY_BUFFER, lines);
    gl.bufferData(gl.ARRAY_BUFFER, built.seg, gl.STATIC_DRAW);
    st.data = { ...built, grid: buildGrid(built.seg), origin: data.origin };
    st.hover = null; st.selected = []; // feature numbers belong to the previous data
    setHover(null); setSelected([]);
    mark();
  }, [data]);

  useEffect(() => {
    if (!map.current) return;
    Object.assign(map.current.st, { hover, selected });
    map.current.mark();
  }, [hover, selected]);

  const shown = selected.at(-1) ?? hover;
  const fieldsKey = JSON.stringify(view?.fields);
  /** Ids and ticked properties of one feature, cached; null when the data is out of date. */
  const lookUp = async (index) => {
    const key = `${data.rev}|${fieldsKey}`;
    if (cache.current.rev !== key) cache.current = { rev: key, info: new Map() };
    const { info: known } = cache.current;
    if (known.has(index)) return known.get(index);
    const r = await api("/technical/osm/feature", { method: "POST", body: { token: view.token, layer: view.layer, rev: data.rev, index, fields: view.fields } });
    if (r.stale) return null;
    known.set(index, r);
    return r;
  };

  useEffect(() => {
    setInfo(null);
    if (shown === null || !view) return;
    let stale = false;
    lookUp(shown).then((r) => { if (!stale) setInfo(r); }).catch(() => {});
    return () => { stale = true; };
  }, [shown, data, fieldsKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const latest = useRef(data);
  latest.current = data;
  /** Calls `act` with the info of every selected feature, then clears the selection. */
  const withSelected = async (act) => {
    const found = await Promise.all(selected.map(lookUp)).catch(() => []);
    if (latest.current !== data || !found.length || found.some((r) => !r)) return;
    act(found);
    setSelected([]); setHover(null);
  };
  const remove = () => withSelected((found) => found.forEach((r) => view.onDelete(r.ids)));
  const merge = () => withSelected((found) => view.onMerge(found.flatMap((r) => r.ids)));
  const keys = useRef(null);
  keys.current = (e) => {
    if (e.target.closest?.("input, select, textarea")) return;
    if (e.key === "Escape") setSelected([]);
    if ((e.key === "Delete" || e.key === "Backspace") && selected.length) { e.preventDefault(); remove(); }
    if (view?.onMerge && selected.length > 1 && isMergeKey?.(e)) { e.preventDefault(); merge(); }
  };
  useEffect(() => {
    const onKey = (e) => keys.current(e);
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    const b = latest.current.bounds;
    if (b) map.current?.engine.fit({ w: b[0], s: b[1], e: b[2], n: b[3] }, 30, 10, true);
  }, [fitKey]);

  const props = Object.entries(info?.props ?? {});
  return <div ref={box} className="tp-map" role="img" aria-label={t("technical.map.aria")}>
    <div ref={tiles} className="tp-tiles" />
    <canvas ref={canvas} className="tp-canvas" />
    <div className="tp-zoom">
      <button type="button" className="btn" aria-label={t("technical.map.zoomIn")} onClick={() => map.current?.engine.zoomBy(1)}>+</button>
      <button type="button" className="btn" aria-label={t("technical.map.zoomOut")} onClick={() => map.current?.engine.zoomBy(-1)}>−</button>
    </div>
    <div className="tp-attr">{attribution()}</div>
    {info && shown !== null && <div className="tp-popup">
      {props.length ? <dl>{props.map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{v}</dd></Fragment>)}</dl> : <span className="muted">{t("technical.extract.noTicked")}</span>}
      {selected.length > 1 && <button type="button" className="btn ghost" onClick={merge}>{t("technical.extract.union", { n: selected.length })} ({mergeShortcut})</button>}
      {selected.length > 0 && <button type="button" className="btn ghost" onClick={remove}>{t("technical.extract.delete")}</button>}
    </div>}
  </div>;
}
