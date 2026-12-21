import { useEffect, useMemo, useRef, useState } from "react";
import { api, errorText } from "../../../../../lib/api.js";
import { useI18n } from "../../../../../lib/i18n.jsx";
import { DEFAULT_DRAW_LEVEL_SHORTCUTS, sameShortcut } from "../../../../../lib/shortcut.js";
import { bboxOf, shadeFactor, shapes } from "../../map/geoDraw.js";
import { MAX_SHADE } from "../../../../../lib/meta.js";
import { discardStaged } from "../imageTools.js";
import { markKnown, newGid, sendItems, swallowContextMenu, wire } from "./drawItems.js";
import { SPOT_MID, SPOT_STEPS, fileItem, isInside, lngIn, readPoint, routeItem, spotItem, spotWidth, thinOf } from "./spots.js";
import PaintedLayer, { Units } from "./PaintedLayer.jsx";
import { setDrawBusy } from "./drawBusy.js";
import { TileBackdrop, TilesIcon, WarpedBackdrop } from "./drawTiles.jsx";
import { makeProjection } from "../../map/projections.js";
import { clampView, pathOf, W, zoomView } from "./view.js";
import LockBox, { lockView } from "./LockBox.jsx";
import "./draw.css";

const DRAG_PX = 4;
const DEFAULT_COLOR = "#c8283a";

const ico = { width: 19, height: 19, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true };
const TOOLS = [
  ["fill", <svg key="f" {...ico}><path d="M5 11l7-7 8 8-7 7z" /><path d="M5 11l8 8" /><path d="M20 17c0 1.5-1 2.5-1 2.5s-1-1-1-2.5a1 1 0 0 1 2 0z" /></svg>],
  ["paint", <svg key="p" {...ico}><path d="M18 3l3 3-9 9-3-3z" /><path d="M9 12c-3 0-4 2-4 4s-1 3-2 4c3 1 8 0 8-5" /></svg>],
  ["erase", <svg key="e" {...ico}><path d="M4 16l9-9 6 6-6 6H8z" /><path d="M8 20h12" /></svg>],
  ["route", <svg key="r" {...ico}><circle cx="6" cy="18" r="2" /><circle cx="18" cy="6" r="2" /><path d="M8 18h6a3 3 0 0 0 0-6h-4a3 3 0 0 1 0-6h6" /></svg>],
  ["point", <svg key="pt" {...ico}><path d="M12 21s-7-6.2-7-11a7 7 0 0 1 14 0c0 4.8-7 11-7 11z" /><circle cx="12" cy="10" r="2.5" /></svg>],
];

const alpha = (shade) => 0.85 * shadeFactor(shade);

/** Draw a regional clue's area on top of its country, in fixed shades of the stain colour (Settings).
 *  Shade 1 is the main tone, the next ones are lighter (= rarer). Fill = click a subdivision, paint = freeform strokes,
 *  Shift + wheel changes the shade. Nothing is named and nothing is clickable on the card, so there is no renaming or images.
 *  The drawing is built by the same endpoint as DrawMap, staged by the server with a `shade` per feature
 *  and handed to `onResult` (null when nothing is drawn). `staged` = a region was already staged when it opened.
 *  Point tool: a coordinate or a Google Maps / Street View link becomes a circle (a "point"). `spots` = [{ lat, lng }] opens with one
 *  point each (spotlight import). Every point is listed under the map, where it can be selected and resized on its own. */
export default function ShadeDraw({ cc, staged, onResult, stored, startWith, storedView, onView, projection, spots }) {
  const { t } = useI18n();
  const [base, setBase] = useState(null);
  const [err, setErr] = useState("");
  const [level, setLevel] = useState(0);
  const [nLevels, setNLevels] = useState(0);
  const [levelKeys, setLevelKeys] = useState(DEFAULT_DRAW_LEVEL_SHORTCUTS);
  const [units, setUnits] = useState(null);
  const [tool, setTool] = useState("fill");
  const [size, setSize] = useState(40);
  const [items, setItems] = useState([]);
  const [live, setLive] = useState(null);
  const [sel, setSel] = useState(0);
  const [color, setColor] = useState(DEFAULT_COLOR);
  const [view, setView] = useState({ x: 0, y: 0, w: W });
  const [busy, setBusy] = useState(false);
  const [tiles, setTiles] = useState(false); // show the real map behind the drawing
  const [mode, setMode] = useState("walking"); // route tool: how the route is travelled
  const [ends, setEnds] = useState([]); // route tool: the point(s) clicked so far, in map units
  const [pointText, setPointText] = useState(""); // point tool: what was typed in the box
  const [spotSel, setSpotSel] = useState(null); // id of the point selected in the list
  const [spotOpen, setSpotOpen] = useState(false); // the list of points and paths is open
  const spotRef = useRef(null);
  const routing = useRef(false);
  const [locked, setLocked] = useState(storedView ?? null);
  const viewApplied = useRef(false);
  const known = useRef(new Set()); // gids of the shapes the server already holds: their geometry is not sent again
  const svg = useRef(null);
  const drag = useRef(null);
  const panned = useRef(false); // the last press-and-drag moved the map: the click that ends it is not a fill
  const had = useRef(false);
  const shiftAt = useRef(0);
  const pristine = useRef(null);
  const hadUpload = useRef(staged);
  const queue = useRef(Promise.resolve());
  const resultRef = useRef(onResult);
  resultRef.current = onResult;
  const SHADES = MAX_SHADE + 1;

  useEffect(() => {
    let off = false;
    api("/settings").then((s) => {
      if (off) return;
      setColor(s.stain_color || DEFAULT_COLOR);
      if (Array.isArray(s.draw_level_shortcuts)) setLevelKeys(s.draw_level_shortcuts);
    }).catch(() => {});
    api(`/clues/${cc}/base`).then((b) => {
      if (off) return;
      if (b.outline) setBase(b.outline); else setErr(t("country.edit.draw.noMapData"));
    }).catch((e) => !off && setErr(errorText(e)));
    return () => { off = true; };
  }, [cc]);

  useEffect(() => {
    let off = false;
    setUnits(null);
    api(`/clues/${cc}/draw/units?level=${level}`).then((d) => {
      if (off) return;
      setNLevels(d.levels);
      if (d.levels && level === 0) setLevel(1);
      setUnits(d.units);
    }).catch((e) => !off && setErr(errorText(e)));
    return () => { off = true; };
  }, [cc, level]);

  // Editing a saved region (made with this tool or not): its polygons come back as shapes, one per shade,
  // so they can be repainted or erased.
  useEffect(() => {
    if (!stored) return undefined;
    let off = false;
    fetch(`/api/clues/${cc}/geo/${stored}`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.statusText))))
      .then((g) => {
        if (off) return;
        const byShade = new Map();
        g.geometries.forEach((geom, i) => {
          const polys = geom.type === "Polygon" ? [geom.coordinates] : geom.type === "MultiPolygon" ? geom.coordinates : [];
          if (!polys.length) return;
          const s = Math.min(SHADES - 1, g.shades?.[i] ?? 0);
          byShade.set(s, [...(byShade.get(s) ?? []), ...polys]);
        });
        const loaded = [...byShade].sort((a, b) => a[0] - b[0])
          .map(([slot, coordinates]) => ({ op: "shape", slot, gid: newGid(), geometry: { type: "MultiPolygon", coordinates } }));
        const thin = thinOf(g.geometries); // lines / points: all of them are ONE path of the middle size
        if (thin) loaded.push(fileItem({ id: newGid(), gid: newGid(), ...thin }, SPOT_MID, 0));
        if (!hadUpload.current) pristine.current = loaded;
        setItems(loaded);
      })
      .catch((e) => !off && setErr(errorText(e)));
    return () => { off = true; };
  }, [cc, stored]);

  // A region that is not saved yet (just imported) opens the same way: as shapes, one per shade.
  useEffect(() => {
    if (stored || !startWith?.geometries?.length) return;
    const byShade = new Map();
    startWith.geometries.forEach((geom, i) => {
      const polys = geom.type === "Polygon" ? [geom.coordinates] : geom.type === "MultiPolygon" ? geom.coordinates : [];
      if (!polys.length) return;
      const s = Math.min(SHADES - 1, startWith.shades?.[i] ?? 0);
      byShade.set(s, [...(byShade.get(s) ?? []), ...polys]);
    });
    const loaded = [...byShade].sort((a, b) => a[0] - b[0])
      .map(([slot, coordinates]) => ({ op: "shape", slot, gid: newGid(), geometry: { type: "MultiPolygon", coordinates } }));
    const thin = thinOf(startWith.geometries); // lines / points: all of them are ONE path of the middle size
    if (thin) loaded.push(fileItem({ id: newGid(), gid: newGid(), ...thin }, SPOT_MID, 0));
    pristine.current = loaded; // it is already the staged region: nothing to send until it is edited
    setItems(loaded);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Spotlight import: every spot inside the country opens as a point of the middle size (the others are dropped).
  const seeded = useRef(false);
  useEffect(() => {
    if (seeded.current || !base) return;
    seeded.current = true;
    if (stored || startWith?.geometries?.length || !spots?.length) return;
    const inside = spots.map((p) => ({ lat: p.lat, lng: lngIn(base, p.lng) })).filter((p) => isInside(base, p.lng, p.lat));
    if (inside.length) setItems(inside.map((p) => spotItem({ id: newGid(), lat: p.lat, lng: p.lng }, SPOT_MID, 0)));
  }, [base]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!items.length) {
      setBusy(false);
      if (had.current) { had.current = false; resultRef.current(null); }
      return undefined;
    }
    had.current = true;
    if (pristine.current === items) { setBusy(false); return undefined; }
    pristine.current = null;
    let stale = false;
    setBusy(true); setErr("");
    const t = setTimeout(() => {
      queue.current = queue.current.then(async () => {
        if (stale) return;
        try {
          const sent = () => items.map((it) => ({ ...wire(it, known.current), name: it.op === "erase" ? "" : `s${it.slot}` }));
          const { upload } = await sendItems(known.current, `/clues/${cc}/draw/build`, () => ({ items: sent(), colored: false, shaded: true }));
          markKnown(items, known.current);
          if (stale) { discardStaged(upload?.token); return; }
          resultRef.current(upload);
        } catch (e) { if (!stale) setErr(errorText(e)); } finally { if (!stale) setBusy(false); }
      });
    }, 600);
    return () => { stale = true; clearTimeout(t); };
  }, [items, cc]);
  useEffect(() => { setDrawBusy(busy); }, [busy]);
  useEffect(() => () => setDrawBusy(false), []);

  const proj = useMemo(() => { const bb = base && bboxOf(base); return bb ? makeProjection(projection, bb, false, [base]) : null; }, [base, projection]);
  // A new projection moves everything on the map: start again from the whole country and drop the locked framing.
  const lastProjection = useRef(projection);
  useEffect(() => {
    if (lastProjection.current !== projection) {
      lastProjection.current = projection;
      setView({ x: 0, y: 0, w: W });
      setLocked(null);
      onView?.(null);
    }
  }, [projection]); // eslint-disable-line react-hooks/exhaustive-deps
  const landD = useMemo(() => (proj ? shapes(base, proj.fwd, 3).polys : ""), [proj, base]);
  const unitPaths = useMemo(() => (proj && units ? units.map((u) => ({ id: u.id, name: u.name, d: shapes(u.geometry, proj.fwd, 3).polys })) : []), [proj, units]);
  // Shades are drawn opaque (the colour mixed into the land colour), so overlapping strokes look the same as the server result.
  const fillOf = useMemo(() => (s) => `color-mix(in srgb, ${color} ${Math.round(alpha(s) * 100)}%, #f6f4e4)`, [color]);
  const pickRef = useRef(null);
  // Bucket fill: the server works out the connected empty area (or the clicked colour's area) inside the division under the click.
  pickRef.current = async (u, e) => {
    if (panned.current) return; // the click that ends a pan is not a fill
    const p = toSvg(e);
    if (!p) return;
    const whole = e.shiftKey; // Shift: fill every piece of the division, reachable or not
    const slot = sel;
    try {
      const sent = () => items.map((it) => ({ ...wire(it, known.current), name: it.op === "erase" ? "" : `s${it.slot}` }));
      const r = await sendItems(known.current, `/clues/${cc}/draw/fill`, () => ({ items: sent(), level, id: u.id, point: proj.inv(p), whole }));
      markKnown(items, known.current);
      known.current.add(r.gid);
      setItems((it) => [...it, { op: "shape", slot, gid: r.gid, geometry: r.geometry }]);
    } catch (ex) { setErr(errorText(ex)); }
  };
  const onPick = useMemo(() => (u, e) => pickRef.current(u, e), []);

  // Wheel zooms around the cursor; Shift + wheel cycles the shade.
  useEffect(() => {
    const el = svg.current;
    if (!el || !proj) return undefined;
    const onWheel = (e) => {
      e.preventDefault();
      if (e.shiftKey) {
        const d = e.deltaY || e.deltaX;
        const now = performance.now();
        if (d && now - shiftAt.current > 120) {
          shiftAt.current = now;
          setSel((s) => (s + (d > 0 ? -1 : 1) + SHADES) % SHADES);
        }
        return;
      }
      const m = el.getScreenCTM();
      if (!m) return;
      const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse());
      const dy = e.deltaY * (e.deltaMode === 1 ? 16 : 1);
      setView((v) => zoomView(v, p.x, p.y, Math.exp(dy * 0.0015), proj.H));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [proj]);

  useEffect(() => {
    const onKey = (e) => {
      const t = e.target;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
      const at = levelKeys.findIndex((k) => sameShortcut(e, k)) + 1;
      if (!at || at > nLevels) return;
      e.preventDefault();
      setLevel(at);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [levelKeys, nLevels]);

  // A saved clue opens framed the way it was locked.
  useEffect(() => {
    if (!proj || !locked || viewApplied.current) return;
    viewApplied.current = true;
    const w = W / Math.min(locked.k, locked.kh ?? locked.k); // wide enough to show the whole locked box
    setView(clampView({ w, x: locked.fx * W - w / 2, y: locked.fy * proj.H - (w * proj.H) / W / 2 }, proj.H));
  }, [proj]); // eslint-disable-line react-hooks/exhaustive-deps

  // Lock = keep the zoom and position on screen right now: the card then opens on that framing.
  const toggleLock = () => {
    if (locked) { setLocked(null); onView?.(null); return; }
    const next = lockView(view, proj.H);
    setLocked(next);
    onView?.(next);
  };

  useEffect(() => { if (tool !== "route") setEnds([]); }, [tool]);
  useEffect(() => {
    if (!spotOpen) return undefined;
    const onDown = (e) => { if (spotRef.current && !spotRef.current.contains(e.target)) setSpotOpen(false); };
    const onKey = (e) => { if (e.key === "Escape") setSpotOpen(false); };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("pointerdown", onDown); document.removeEventListener("keydown", onKey); };
  }, [spotOpen]);
  const painting = tool !== "fill" && tool !== "point";

  const toSvg = (e) => {
    const m = svg.current.getScreenCTM();
    if (!m) return null;
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse());
    return [p.x, p.y];
  };

  // Shift + eraser on a subdivision works like the fill bucket: it removes only the connected painted part under the click.
  const eraseIn = async (id, p) => {
    try {
      const sent = () => items.map((it) => ({ ...wire(it, known.current), name: it.op === "erase" ? "" : `s${it.slot}` }));
      const r = await sendItems(known.current, `/clues/${cc}/draw/fill`, () => ({ items: sent(), level, id, point: proj.inv(p), erase: true }));
      markKnown(items, known.current);
      if (r.geometry) {
        known.current.add(r.gid);
        setItems((it) => [...it, { op: "erase", name: "", level, id, gid: r.gid, geometry: r.geometry }]);
      }
    } catch (ex) { setErr(errorText(ex)); }
  };

  const down = (e) => {
    const alt = e.button === 1 || e.button === 2;
    if (alt || ((tool === "fill" || tool === "route" || tool === "point") && e.button === 0)) {
      if (alt) { e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); swallowContextMenu(); }
      drag.current = { kind: "pan", x: e.clientX, y: e.clientY, v: view, moved: alt };
      panned.current = false;
      return;
    }
    if (e.button) return;
    const p = toSvg(e);
    if (!p) return;
    if (tool === "erase" && e.shiftKey) {
      const pt = new DOMPoint(p[0], p[1]);
      const hit = [...svg.current.querySelectorAll(".dm-unit")].find((u) => u.isPointInFill(pt));
      if (hit) eraseIn(Number(hit.dataset.id), p);
      return;
    }
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { kind: "draw", pts: [p] };
    setLive([p]);
  };
  const move = (e) => {
    const d = drag.current;
    if (!d) return;
    if (d.kind === "pan") {
      if (!e.buttons) { drag.current = null; return; } // the release got lost (menu, window edge): forget that old drag
      const dx = e.clientX - d.x;
      const dy = e.clientY - d.y;
      if (!d.moved) {
        if (Math.hypot(dx, dy) < DRAG_PX) return;
        d.moved = true;
        panned.current = true;
        e.currentTarget.setPointerCapture(e.pointerId);
      }
      const r = svg.current.getBoundingClientRect(); // fitted inside the box: the tighter side sets the scale
      const k = Math.max(d.v.w / r.width, (d.v.w * proj.H) / W / r.height);
      setView(clampView({ ...d.v, x: d.v.x - dx * k, y: d.v.y - dy * k }, proj.H));
      return;
    }
    const p = toSvg(e);
    const lastPt = d.pts[d.pts.length - 1];
    if (!p || Math.hypot(p[0] - lastPt[0], p[1] - lastPt[1]) < (2 * view.w) / W) return;
    d.pts.push(p);
    setLive([...d.pts]);
  };
  const up = () => {
    const d = drag.current;
    drag.current = null;
    if (!d || d.kind !== "draw") return;
    setLive(null);
    // The brush is a screen size: zoomed in, the same brush covers less of the map.
    const item = { op: tool === "erase" ? "erase" : "stroke", width: ((size * view.w) / W) / proj.perLat(proj.inv(d.pts[0])), points: d.pts.map(proj.inv), w: (size * view.w) / W, d: pathOf(d.pts) };
    setItems((it) => [...it, tool === "erase" ? item : { ...item, slot: sel }]);
  };

  // Route tool: click the start, then the end. The route becomes a stroke like any other (undo, erase).
  const routeClick = async (e) => {
    if (panned.current || routing.current) return;
    const p = toSvg(e);
    if (!p) return;
    if (ends.length !== 1) { setEnds([p]); return; }
    setEnds([ends[0], p]);
    setErr("");
    routing.current = true;
    try {
      const [lng1, lat1] = proj.inv(ends[0]);
      const [lng2, lat2] = proj.inv(p);
      const r = await api(`/route?lat1=${lat1}&lng1=${lng1}&lat2=${lat2}&lng2=${lng2}&mode=${mode}`);
      const item = routeItem({ id: newGid(), points: r.points }, SPOT_MID, sel);
      setItems((it) => [...it, item]);
      setSpotSel(item.route.id);
    } catch (ex) { setErr(errorText(ex)); }
    routing.current = false;
    setEnds([]);
  };
  // Points and paths share one list: each has its own size on the ground (see spots.js).
  const entries = items.filter((it) => it.spot || it.route).map((it) => ({ ...(it.spot ?? it.route), kind: it.spot ? "spot" : "route", points: it.points ?? it.box }));
  const cur = entries.find((e) => e.id === spotSel) ?? entries[0];
  const label = (e) => t(e.kind === "spot" ? "country.edit.draw.spot" : "country.edit.draw.path", { n: entries.filter((x) => x.kind === e.kind).findIndex((x) => x.id === e.id) + 1 });

  // Centre the view on a point (keeping the zoom when it is already close enough to see it).
  const focus = (p) => {
    if (!proj) return;
    const [x, y] = proj.fwd([p.lng, p.lat]);
    const w = Math.min(view.w, W / 12);
    setView(clampView({ w, x: x - w / 2, y: y - (w * proj.H) / W / 2 }, proj.H));
  };
  // Fit the view to a path.
  const focusPath = (pts) => {
    if (!proj) return;
    const xy = pts.map(proj.fwd);
    const xs = xy.map((p) => p[0]);
    const ys = xy.map((p) => p[1]);
    const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    const w = Math.max((x1 - x0) * 1.3, ((y1 - y0) * 1.3 * W) / proj.H, W / 12);
    setView(clampView({ w, x: (x0 + x1) / 2 - w / 2, y: (y0 + y1) / 2 - (w * proj.H) / W / 2 }, proj.H));
  };
  const select = (e) => { setSpotSel(e.id); if (e.kind === "route") focusPath(e.points); else focus(e); };
  const resizeSpot = (id, v) => setItems((it) => it.map((i) => {
    if (i.spot?.id === id) return spotItem(i.spot, v, i.slot);
    return i.route?.id === id ? { ...i, width: spotWidth(v), route: { ...i.route, v } } : i;
  }));
  const removeSpot = (id) => setItems((it) => it.filter((i) => i.spot?.id !== id && i.route?.id !== id));
  const addPoint = async (text) => {
    if (!proj) return;
    setErr("");
    try {
      const read = await readPoint(text);
      if (!read) { setErr(t("country.edit.draw.pointInvalid")); return; }
      const p = { lat: read.lat, lng: lngIn(base, read.lng) };
      if (!isInside(base, p.lng, p.lat)) { setErr(t("country.edit.draw.pointOutside")); return; }
      const item = spotItem({ id: newGid(), lat: p.lat, lng: p.lng }, SPOT_MID, sel);
      setItems((it) => [...it, item]);
      select(item.spot);
      setPointText("");
    } catch (ex) { setErr(errorText(ex)); }
  };

  const unit = (view.w / W) * size;

  return <>
    <div className={`dm ${tiles ? "tiles" : ""}`}>
      {proj ? <>
        {tiles && (proj.toWorld ? <TileBackdrop proj={proj} view={view} /> : <WarpedBackdrop proj={proj} view={view} />)}
        <div className="dm-levels" role="group" aria-label={t("country.edit.draw.levelsAria")}>
          {(nLevels ? Array.from({ length: nLevels }, (_, i) => [i + 1, t("country.edit.draw.adm", { n: i + 1 })]) : [[0, t("country.sections.national")]]).map(([v, l]) =>
            <button key={l} type="button" className={level === v ? "on" : ""} aria-pressed={level === v} onClick={() => setLevel(v)}>{l}</button>)}
        </div>
        <svg ref={svg} className="dm-svg" viewBox={`${view.x} ${view.y} ${view.w} ${(view.w * proj.H) / W}`} role="img" aria-label={t("country.edit.draw.mapAria")}
          style={{ cursor: painting ? "crosshair" : undefined }} onContextMenu={(e) => e.preventDefault()}
          onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onClick={tool === "route" ? routeClick : undefined}>
          <path className="cl-r" d={landD} fillRule="evenodd" />
          <Units paths={unitPaths} click={tool === "fill"} onPick={onPick} />
          <g className="dm-paint"><PaintedLayer items={items} fwd={proj.fwd} perLat={proj.perLat} H={proj.H} land={landD} fillOf={fillOf} /></g>
          <LockBox locked={locked} setLocked={setLocked} onView={onView} proj={proj} view={view} toSvg={toSvg} />
          {live && <path d={pathOf(live)} fill="none" strokeLinecap="round" strokeLinejoin="round" strokeWidth={unit}
            stroke={tool === "erase" ? "#ff7357" : "#ffffff"} strokeOpacity=".5" style={{ pointerEvents: "none" }} />}
          {tool === "route" && ends.map((p, i) => <circle key={i} cx={p[0]} cy={p[1]} r={(view.w / W) * 6} fill="#ffffff" stroke="#000000" strokeWidth={(view.w / W) * 1.5} style={{ pointerEvents: "none" }} />)}
        </svg>
      </> : err ? <p className="err">{err}</p> : <p className="muted">{t("country.edit.draw.loading")}</p>}
    </div>
    <div className="ed-tools dm-tools" role="toolbar" aria-label={t("country.edit.draw.toolsAria")}>
      {TOOLS.map(([k, icon]) => <button key={k} type="button" className="ed-tool" aria-pressed={tool === k} aria-label={t(`country.edit.draw.tools.${k}`)} title={t(`country.edit.draw.tools.${k}`)}
        onClick={() => setTool(k)}>{icon}</button>)}
      {painting && tool !== "route" && <input type="range" min="4" max="80" value={size} aria-label={t("country.edit.draw.brushSize")} title={t("country.edit.draw.brushSize")} onChange={(e) => setSize(Number(e.target.value))} />}
      {tool === "point" && <input type="text" className="dm-point" value={pointText} placeholder={t("country.edit.draw.pointPlaceholder")} aria-label={t("country.edit.draw.pointAria")}
        onChange={(e) => setPointText(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addPoint(pointText); } }}
        onPaste={(e) => { const x = e.clipboardData.getData("text"); if (x.trim()) { e.preventDefault(); addPoint(x); } }} />}
      {tool === "route" && [["walking", "🚶"], ["driving", "🚗"]].map(([m, icon]) => <button key={m} type="button" className="ed-tool" aria-pressed={mode === m} aria-label={t(`country.edit.draw.routeMode.${m}`)} title={t(`country.edit.draw.routeMode.${m}`)}
        onClick={() => setMode(m)}>{icon}</button>)}
      <i className="ed-sep" />
      <button type="button" className="ed-tool" aria-label={t("country.edit.draw.undo")} title={t("country.edit.draw.undo")} disabled={!items.length} onClick={() => setItems((it) => it.slice(0, -1))}>↶</button>
      <button type="button" className="ed-tool" aria-label={t("common.actions.clear")} title={t("country.edit.draw.clear")} disabled={!items.length} onClick={() => setItems([])}>×</button>
      <button type="button" className="ed-tool" aria-pressed={!!locked} aria-label={locked ? t("country.edit.draw.unlock") : t("country.edit.draw.lock")} disabled={!proj}
        title={locked ? t("country.edit.draw.unlockTitle") : t("country.edit.draw.lockTitle")} onClick={toggleLock}>
        <svg {...ico}><rect x="5" y="11" width="14" height="9" rx="2" /><path d={locked ? "M8 11V8a4 4 0 0 1 8 0v3" : "M8 11V8a4 4 0 0 1 7.5-2"} /></svg></button>
      <button type="button" className="ed-tool" aria-pressed={tiles} aria-label={t("country.edit.draw.tiles")} disabled={!proj}
        title={t("country.edit.draw.tiles")} onClick={() => setTiles((v) => !v)}><TilesIcon /></button>
      <span className={`dm-status ${err && proj ? "err" : "muted"}`}>{proj && err ? err : busy ? t("country.edit.draw.saving") : ""}</span>
    </div>
    {proj && <div className="dm-cats">
      <div className="clue-chips" role="group" aria-label={t("country.edit.draw.shadeAria")}>
        {Array.from({ length: SHADES }, (_, s) => <button key={s} type="button" className={`fchip ${s === sel ? "on" : ""}`} aria-pressed={s === sel}
          onClick={() => setSel(s)}><i className="dm-sw" style={{ background: color, opacity: alpha(s) }} />{t("country.edit.draw.shade", { n: s + 1 })}</button>)}
      </div>
      <span className="muted">{t("country.edit.draw.shiftShade")}</span>
    </div>}
    {proj && cur && <div className="dm-cats dm-spots">
      <div className="dm-spot-size">
        <div className="dm-color" ref={spotRef}>
          <button type="button" className={`dm-color-btn ${entries.length > 1 ? "has-menu" : ""}`} aria-haspopup="menu" aria-expanded={spotOpen}
            aria-label={t("country.edit.draw.spotsAria")} title={t("country.edit.draw.spotsAria")}
            onClick={() => { if (entries.length > 1) setSpotOpen((o) => !o); else select(cur); }}>{label(cur)}</button>
          {spotOpen && entries.length > 1 && <div className="dm-menu" role="menu" aria-label={t("country.edit.draw.spotsAria")}>
            {entries.map((e) => <button key={e.id} type="button" role="menuitemradio" aria-checked={e.id === cur.id} className={`dm-menu-item ${e.id === cur.id ? "on" : ""}`}
              onClick={() => { select(e); setSpotOpen(false); }}>{label(e)}</button>)}
          </div>}
        </div>
        <input type="range" min="0" max={SPOT_STEPS} value={cur.v} aria-label={t("country.edit.draw.spotSize")} title={t("country.edit.draw.spotSize")}
          onChange={(e) => resizeSpot(cur.id, Number(e.target.value))} />
        <button type="button" className="ed-tool" aria-label={t("country.edit.draw.spotRemove")} title={t("country.edit.draw.spotRemove")} onClick={() => removeSpot(cur.id)}>
          <svg {...ico}><path d="M4 7h16" /><path d="M10 11v6" /><path d="M14 11v6" /><path d="M6 7l1 13h10l1-13" /><path d="M9 7V4h6v3" /></svg></button>
      </div>
    </div>}
  </>;
}
