import { useEffect, useRef, useState } from "react";
import ErrorBox from "../../components/ErrorBox.jsx";
import { api, errorText } from "../../lib/api.js";
import { TILE, createMapEngine } from "../../lib/googleMap.js";
import { useI18n } from "../../lib/i18n.jsx";
import { attribution } from "../../lib/mapProviders.js";
import "./technical.css";
import "./coast-tagger.css";

// Tag by hand which parts of a country's outline are coast. The server keeps the outline and the tags (see
// src/api/routers/coast_tagger.py) and only sends the vertices in view, thinned to about one per screen pixel.
// Everything here is drawn on one canvas, in a frame relative to the centre of the last fetch (small numbers, so
// the canvas keeps its precision at any zoom).

const API = "/technical/coast";
const CLICK_PX = 4; // a press that moves less than this is a click, not a pan
const PICK_PX = 14; // how close to a node a click has to be
const DOTS_MAX = 8000; // nodes are built as dots only when there are this few in view
const DOTS_GAP_PX = 9; // ... and drawn only when the shown nodes are at least this far apart on screen
const lngOf = (x) => x * 360 - 180;
const latOf = (y) => (Math.atan(Math.sinh(Math.PI * (1 - 2 * y))) * 180) / Math.PI;
const memo = { code: "" };

function parseView(buf, cx, cy) {
  const n = new Int32Array(buf, 0, 2)[0];
  const X = new Float64Array(buf, 8, n);
  const Y = new Float64Array(buf, 8 + 8 * n, n);
  const ids = new Int32Array(buf, 8 + 16 * n, n);
  const tag = new Uint8Array(buf, 8 + 20 * n, n);
  const first = new Uint8Array(buf, 8 + 21 * n, n);
  const pu = new Path2D(), pt = new Path2D(), pn = n <= DOTS_MAX ? new Path2D() : null;
  let last = -1, len = 0, segs = 0;
  for (let k = 0; k < n; k++) {
    const x = X[k] - cx, y = Y[k] - cy;
    if (pn) { pn.moveTo(x, y); pn.lineTo(x, y); }
    if (first[k]) { last = -1; continue; }
    len += Math.hypot(X[k] - X[k - 1], Y[k] - Y[k - 1]);
    segs++;
    const q = tag[k - 1];
    const P = q ? pt : pu;
    if (q !== last) P.moveTo(X[k - 1] - cx, Y[k - 1] - cy);
    P.lineTo(x, y);
    last = q;
  }
  return { n, X, Y, ids, first, pu, pt, pn, gap: segs ? len / segs : 0 }; // gap: mean distance between shown nodes
}

const ringOf = (rs, v) => { // last ring that starts at or before vertex v
  let lo = 0, hi = rs.length - 2;
  while (lo < hi) { const m = (lo + hi + 1) >> 1; if (rs[m] <= v) lo = m; else hi = m - 1; }
  return lo;
};

/** Same rule as Outline.arc on the server: the shorter way round between nodes a and b of one ring (or the other way). */
function arcOf(rs, a, b, other) {
  const r = ringOf(rs, a);
  if (!(rs[r] <= b && b < rs[r + 1])) return null;
  const gs = rs[r], E = rs[r + 1] - gs - 1;
  const la = (a - gs) % E, lb = (b - gs) % E;
  const f = (((lb - la) % E) + E) % E;
  if (!f) return null;
  const fwd = (f <= E - f) !== other;
  return { gs, E, start: fwd ? la : lb, len: fwd ? f : E - f };
}

/** Which of the shown nodes (positions in the fetched arrays) belong to one piece of the selection. */
function members(d, rs, it) {
  const on = new Uint8Array(d.n);
  if (it.op === "box") {
    for (let k = 0; k < d.n; k++) {
      const lng = lngOf(d.X[k]), lat = latOf(d.Y[k]);
      on[k] = lng >= it.w && lng <= it.e && lat >= it.s && lat <= it.n ? 1 : 0;
    }
  } else if (it.op === "ring") {
    const r = ringOf(rs, it.a), lo = rs[r], hi = rs[r + 1] - 1;
    for (let k = 0; k < d.n; k++) on[k] = d.ids[k] >= lo && d.ids[k] <= hi ? 1 : 0;
  } else {
    const arc = arcOf(rs, it.a, it.b, it.other);
    if (arc) {
      const { gs, E, start, len } = arc;
      for (let k = 0; k < d.n; k++) {
        const id = d.ids[k];
        on[k] = id >= gs && id <= gs + E && (((id - gs) % E) - start + E) % E <= len ? 1 : 0;
      }
    }
  }
  return on;
}

/** A line through the shown nodes that are on (neighbours of one run are joined). */
function pathOf(d, on) {
  const path = new Path2D();
  let prev = 0;
  for (let k = 0; k < d.n; k++) {
    if (on[k]) {
      if (prev && !d.first[k]) path.lineTo(d.X[k] - d.x0, d.Y[k] - d.y0);
      else path.moveTo(d.X[k] - d.x0, d.Y[k] - d.y0);
    }
    prev = on[k];
  }
  return path;
}

export default function CoastTagger() {
  const { t, lang } = useI18n();
  const [list, setList] = useState([]);
  const [code, setCode] = useState(memo.code);
  const [info, setInfo] = useState(null);
  const [st, setSt] = useState({ tagged: 0, undo: 0, redo: 0 });
  const [sel, setSel] = useState([]); // the pieces selected, waiting for an action
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState(null);
  const [done, setDone] = useState("");
  const box = useRef(null);
  const tiles = useRef(null);
  const canvas = useRef(null);
  const band = useRef(null);
  const R = useRef({ data: null, tok: 0, timer: 0, pending: null, preview: null, rs: null, code: "", open: false, sel: [], selPath: null });

  const fail = (e) => setErr({ message: errorText(e), detail: e?.detail });

  useEffect(() => {
    api(`${API}/countries`).then(setList).catch(fail);
  }, []);

  // ── fetching what is in view ──────────────────────────────────────────────
  const fetchView = async () => {
    const r = R.current;
    if (!r.engine || !r.open) return;
    const v = r.engine.view;
    const el = box.current;
    const S = TILE * 2 ** v.z;
    const hw = el.clientWidth / S, hh = el.clientHeight / S; // the view plus half a view on each side
    const rect = { x0: v.cx - hw, x1: v.cx + hw, y0: Math.max(0, v.cy - hh), y1: Math.min(1, v.cy + hh) };
    const q = new URLSearchParams({
      code: r.code, w: lngOf(rect.x0), e: lngOf(rect.x1), n: latOf(rect.y0), s: latOf(rect.y1), z: v.z,
    });
    const tok = ++r.tok;
    try {
      const res = await fetch(`/api${API}/view?${q}`);
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || "view failed");
      const buf = await res.arrayBuffer();
      if (tok !== r.tok) return; // a newer request is already on its way
      r.data = { ...parseView(buf, v.cx, v.cy), x0: v.cx, y0: v.cy, rect, z: v.z };
      r.preview = null;
      rebuildSel();
      r.engine.render(true);
    } catch (e) {
      if (tok === r.tok) fail(e);
    }
  };
  const refetch = (now = false) => {
    const r = R.current;
    clearTimeout(r.timer);
    r.timer = setTimeout(fetchView, now ? 0 : 150);
  };

  // ── drawing ───────────────────────────────────────────────────────────────
  useEffect(() => {
    const r = R.current;
    const draw = (v, size) => {
      const cv = canvas.current;
      const dpr = window.devicePixelRatio || 1;
      if (cv.width !== Math.round(size.w * dpr) || cv.height !== Math.round(size.h * dpr)) {
        cv.width = Math.round(size.w * dpr);
        cv.height = Math.round(size.h * dpr);
      }
      const ctx = cv.getContext("2d");
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, cv.width, cv.height);
      r.size = { w: size.w, h: size.h };
      const d = r.data;
      if (!r.open) return;
      const S = TILE * 2 ** v.z;
      if (d) {
        ctx.setTransform(dpr * S, 0, 0, dpr * S, dpr * (size.w / 2 - (v.cx - d.x0) * S), dpr * (size.h / 2 - (v.cy - d.y0) * S));
        const px = 1 / S;
        ctx.lineJoin = "round";
        ctx.lineCap = "round";
        ctx.globalAlpha = 0.95;
        ctx.lineWidth = 3 * px;
        ctx.strokeStyle = "#7fd4ff";
        ctx.stroke(d.pt);
        ctx.lineWidth = 4 * px; // land on top and a bit thicker, so even a one-pixel gap in the coast shows
        ctx.strokeStyle = "#ffb454";
        ctx.stroke(d.pu);
        if (d.pn && d.gap * S >= DOTS_GAP_PX) { // nodes as dots only when they are apart enough to tell them from the line
          ctx.globalAlpha = 0.9;
          ctx.lineWidth = 5 * px;
          ctx.strokeStyle = "#1a1a1a";
          ctx.stroke(d.pn);
          ctx.lineWidth = 3.5 * px;
          ctx.strokeStyle = "#ffffff";
          ctx.stroke(d.pn);
        }
        if (r.selPath) {
          ctx.globalAlpha = 0.9;
          ctx.lineWidth = 7 * px;
          ctx.strokeStyle = "#ffe14d";
          ctx.stroke(r.selPath);
        }
        if (r.preview) {
          ctx.globalAlpha = 0.55;
          ctx.lineWidth = 7 * px;
          ctx.strokeStyle = "#ffe14d";
          ctx.stroke(r.preview);
        }
        if (r.pending) {
          const m = new Path2D();
          m.moveTo(r.pending.x - d.x0, r.pending.y - d.y0);
          m.lineTo(r.pending.x - d.x0, r.pending.y - d.y0);
          ctx.globalAlpha = 1;
          ctx.lineWidth = 16 * px;
          ctx.strokeStyle = "#1a1a1a";
          ctx.stroke(m);
          ctx.lineWidth = 11 * px;
          ctx.strokeStyle = "#ffe14d";
          ctx.stroke(m);
        }
      }
      const rr = d?.rect;
      const hw = size.w / 2 / S, hh = size.h / 2 / S;
      const inside = rr && v.cx - hw >= rr.x0 && v.cx + hw <= rr.x1 && Math.max(0, v.cy - hh) >= rr.y0 && Math.min(1, v.cy + hh) <= rr.y1;
      if (!d || !inside || Math.abs(v.z - d.z) >= 0.75) refetch();
    };
    r.engine = createMapEngine({ box: box.current, tiles: tiles.current, layer: draw, tileClass: "tp-tile", layerClass: "tp-tl" });
    return () => { clearTimeout(r.timer); r.engine.destroy(); r.engine = null; };
  }, []);

  // ── picking ───────────────────────────────────────────────────────────────
  const nearest = (e) => {
    const r = R.current, d = r.data;
    if (!d) return null;
    const rect = box.current.getBoundingClientRect();
    const v = r.engine.view, S = TILE * 2 ** v.z;
    const mx = e.clientX - rect.left - r.size.w / 2, my = e.clientY - rect.top - r.size.h / 2;
    let best = -1, bd = PICK_PX * PICK_PX;
    for (let k = 0; k < d.n; k++) {
      const dx = (d.X[k] - v.cx) * S - mx, dy = (d.Y[k] - v.cy) * S - my;
      const q = dx * dx + dy * dy;
      if (q < bd) { bd = q; best = k; }
    }
    return best < 0 ? null : { id: d.ids[best], x: d.X[best], y: d.Y[best], k: best };
  };

  const buildPreview = (e) => {
    const r = R.current, d = r.data;
    r.preview = null;
    if (r.pending && d && r.rs) {
      const p = nearest(e);
      const arc = p && arcOf(r.rs, r.pending.id, p.id, e.altKey);
      if (arc) r.preview = pathOf(d, members(d, r.rs, { op: "range", a: r.pending.id, b: p.id, other: e.altKey }));
    }
    r.engine.render(true);
  };

  // ── selection: what the next action (Del / L) works on ────────────────────
  const rebuildSel = () => {
    const r = R.current, d = r.data;
    if (!d || !r.rs || !r.sel.length) { r.selPath = null; return; }
    const path = new Path2D();
    for (const it of r.sel) path.addPath(pathOf(d, members(d, r.rs, it)));
    r.selPath = path;
  };
  const showSel = (list) => {
    const r = R.current;
    r.sel = list;
    setSel(list);
    rebuildSel();
    r.engine?.render(true);
  };
  const select = (item, add) => showSel(add ? [...R.current.sel, item] : [item]);

  // ── actions ───────────────────────────────────────────────────────────────
  const send = async (path, body) => {
    try {
      const res = await api(`${API}/${path}`, { method: "POST", body: { code: R.current.code, ...body } });
      setSt(res);
      setErr(null);
      setDone("");
      refetch(true);
      return res;
    } catch (e) {
      fail(e);
      return null;
    }
  };
  const act = async (value) => { // value: true = the selection becomes coast, false = it becomes land
    const items = R.current.sel;
    if (!items.length) return;
    showSel([]);
    const res = await send("edit", { value, items });
    if (res) setDone(res.changed ? t(value ? "technical.coast.madeCoast" : "technical.coast.madeLand", { n: res.changed.toLocaleString(lang) }) : t("technical.coast.nothing"));
  };
  R.current.act = act;
  const undo = () => send("undo", {});
  const redo = () => send("redo", {});

  useEffect(() => {
    const el = box.current;
    const r = R.current;
    let down = null; // a press that may become a click
    let drag = null; // shift + drag: a box
    const local = (e) => { const b = el.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; };

    const onCapture = (e) => { // before the map engine sees it: shift + drag is a box, not a pan
      if (!r.open || !e.shiftKey || e.button !== 0 || e.target.closest?.("button")) return;
      e.stopImmediatePropagation();
      const [x, y] = local(e);
      drag = { id: e.pointerId, x, y };
      el.setPointerCapture?.(e.pointerId);
    };
    const onDown = (e) => { down = e.target.closest?.("button") || e.button !== 0 ? null : { x: e.clientX, y: e.clientY }; };
    const onMove = (e) => {
      if (drag && e.pointerId === drag.id) {
        const [x, y] = local(e);
        Object.assign(band.current.style, {
          display: "block", left: `${Math.min(x, drag.x)}px`, top: `${Math.min(y, drag.y)}px`,
          width: `${Math.abs(x - drag.x)}px`, height: `${Math.abs(y - drag.y)}px`,
        });
        return;
      }
      if (r.pending && !el.classList.contains("moving")) requestAnimationFrame(() => buildPreview(e));
    };
    const onUp = (e) => {
      if (drag && e.pointerId === drag.id) {
        const [x, y] = local(e);
        const d = drag;
        drag = null;
        band.current.style.display = "none";
        if (Math.abs(x - d.x) < CLICK_PX && Math.abs(y - d.y) < CLICK_PX) return;
        const v = r.engine.view, S = TILE * 2 ** v.z;
        const nx = (px) => v.cx + (px - r.size.w / 2) / S, ny = (py) => v.cy + (py - r.size.h / 2) / S;
        select({ op: "box", w: lngOf(nx(Math.min(x, d.x))), e: lngOf(nx(Math.max(x, d.x))), n: latOf(ny(Math.min(y, d.y))), s: latOf(ny(Math.max(y, d.y))) }, e.ctrlKey || e.metaKey);
        return;
      }
      const dn = down;
      down = null;
      if (!dn || Math.hypot(e.clientX - dn.x, e.clientY - dn.y) > CLICK_PX) return;
      const p = nearest(e);
      if (!p) { r.pending = null; r.preview = null; r.engine.render(true); return; }
      const add = e.ctrlKey || e.metaKey;
      if (!r.pending) { r.pending = { ...p, t: Date.now() }; r.engine.render(true); return; }
      const a = r.pending.id, quick = Date.now() - r.pending.t < 450;
      r.pending = null;
      r.preview = null;
      if (a === p.id) { // the same node twice: a double-click selects its whole ring
        if (quick) select({ op: "ring", a }, add);
        else r.engine.render(true);
        return;
      }
      select({ op: "range", a, b: p.id, other: e.altKey }, add);
    };
    el.addEventListener("pointerdown", onCapture, true);
    el.addEventListener("pointerdown", onDown);
    el.addEventListener("pointermove", onMove);
    el.addEventListener("pointerup", onUp);
    return () => {
      el.removeEventListener("pointerdown", onCapture, true);
      el.removeEventListener("pointerdown", onDown);
      el.removeEventListener("pointermove", onMove);
      el.removeEventListener("pointerup", onUp);
    };
  }, []);

  useEffect(() => {
    const onKey = (e) => {
      if (/^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName) || !R.current.open) return;
      const k = e.key.toLowerCase();
      if ((e.ctrlKey || e.metaKey) && k === "z") { e.preventDefault(); if (e.shiftKey) redo(); else undo(); }
      else if ((e.ctrlKey || e.metaKey) && k === "y") { e.preventDefault(); redo(); }
      else if (e.ctrlKey || e.metaKey || e.altKey) return;
      else if (k === "delete" || k === "backspace") { e.preventDefault(); R.current.act(true); }
      else if (k === "l") R.current.act(false);
      else if (k === "f") fitAll();
      else if (k === "escape") { R.current.pending = null; R.current.preview = null; showSel([]); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // ── open / save ───────────────────────────────────────────────────────────
  const fitAll = () => { const b = R.current.bounds; if (b) R.current.engine.fit(b, 30, 14, true); };

  const open = async () => {
    if (!code) return;
    memo.code = code;
    setBusy("open");
    setErr(null);
    setDone("");
    const r = R.current;
    r.data = null;
    r.pending = null;
    r.preview = null;
    r.open = false;
    showSel([]);
    try {
      const res = await api(`${API}/open`, { method: "POST", body: { code } });
      const rings = await (await fetch(`/api${API}/rings?code=${code}`)).arrayBuffer();
      r.rs = new Int32Array(rings);
      r.bounds = res.bounds;
      r.code = code;
      r.open = true;
      setInfo(res);
      setSt(res);
      fitAll();
    } catch (e) {
      r.open = false;
      setInfo(null);
      fail(e);
    } finally {
      setBusy("");
    }
  };

  const save = async () => {
    setBusy("save");
    setErr(null);
    setDone("");
    try {
      const res = await api(`${API}/save`, { method: "POST", body: { code } });
      setSt((s) => ({ ...s, stored: res.lines > 0 }));
      setDone(t("technical.coast.saved", { n: res.lines }));
    } catch (e) {
      fail(e);
    } finally {
      setBusy("");
    }
  };

  const keys = ["select", "act", "keys"];
  return <div className="tp ctag">
    <div className="tp-side">
      <div className="tp-row">
        <select aria-label={t("technical.coast.country")} value={code} disabled={!!busy} onChange={(e) => setCode(e.target.value)}>
          <option value="">{t("technical.coast.pick")}</option>
          {list.map((c) => <option key={c.code} value={c.code}>{c.code}{c.coast ? "" : ` · ${t("technical.coast.noCoast")}`}</option>)}
        </select>
        <button type="button" className="btn" disabled={!code || !!busy} onClick={open}>
          {busy === "open" ? t("technical.coast.opening") : t("technical.coast.open")}
        </button>
      </div>
      {err && <ErrorBox message={err.message} detail={err.detail} />}
      {info && <>
        <p className="tp-stats">{sel.length ? t("technical.coast.selected", { n: sel.length }) : t("technical.coast.selectHint")}</p>
        <div className="tp-row">
          <button type="button" className="btn" disabled={!sel.length} onClick={() => act(true)}>{t("technical.coast.makeCoast")}</button>
          <button type="button" className="btn" disabled={!sel.length} onClick={() => act(false)}>{t("technical.coast.makeLand")}</button>
          <button type="button" className="btn ghost" disabled={!sel.length} onClick={() => showSel([])}>{t("technical.coast.clear")}</button>
        </div>
        <div className="tp-row">
          <button type="button" className="btn ghost" disabled={!st.undo} onClick={undo}>{t("technical.coast.undo")}</button>
          <button type="button" className="btn ghost" disabled={!st.redo} onClick={redo}>{t("technical.coast.redo")}</button>
        </div>
        <p className="tp-stats">{t("technical.coast.stats", { tagged: st.tagged.toLocaleString(lang), vertices: info.vertices.toLocaleString(lang), rings: info.rings.toLocaleString(lang) })}</p>
        {info.unmatched > 0 && <p className="tp-stats">{t("technical.coast.unmatched", { n: info.unmatched.toLocaleString(lang) })}</p>}
        <p className="ctag-legend"><i className="ctag-sw on" /> {t("technical.coast.legendOn")} <i className="ctag-sw off" /> {t("technical.coast.legendOff")}</p>
        <div className="tp-row">
          <button type="button" className="btn" disabled={!!busy || (!st.tagged && !(st.stored && st.undo))} onClick={save}>{busy === "save" ? t("technical.coast.saving") : t("technical.coast.save")}</button>
          <button type="button" className="btn ghost" onClick={fitAll}>{t("technical.coast.fit")}</button>
        </div>
        {done && <p className="tp-stats">{done}</p>}
        <ul className="ctag-keys">{keys.map((k) => <li key={k}>{t(`technical.coast.help.${k}`)}</li>)}</ul>
      </>}
    </div>
    <div className="tp-main">
      <div ref={box} className={`tp-map${busy === "open" ? " busy" : ""}`} role="img" aria-label={t("technical.map.aria")}>
        <div ref={tiles} className="tp-tiles" />
        <canvas ref={canvas} className="tp-canvas" />
        <div ref={band} className="ctag-band" />
        <div className="tp-zoom">
          <button type="button" className="btn" aria-label={t("technical.map.zoomIn")} onClick={() => R.current.engine?.zoomBy(1)}>+</button>
          <button type="button" className="btn" aria-label={t("technical.map.zoomOut")} onClick={() => R.current.engine?.zoomBy(-1)}>−</button>
        </div>
        <div className="tp-attr">{attribution()}</div>
      </div>
    </div>
  </div>;
}
