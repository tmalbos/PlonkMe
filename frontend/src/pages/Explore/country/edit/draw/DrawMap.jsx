import { useEffect, useMemo, useRef, useState } from "react";
import { api, errorText } from "../../../../../lib/api.js";
import { useI18n } from "../../../../../lib/i18n.jsx";
import { DEFAULT_DRAW_LEVEL_SHORTCUTS, sameShortcut } from "../../../../../lib/shortcut.js";
import { bboxOf, shapes } from "../../map/geoDraw.js";
import { LAND_COLOR } from "../../../../../lib/meta.js";
import { markKnown, newGid, reuseGeometry, sendItems, swallowContextMenu, wire } from "./drawItems.js";
import { LabelLayer } from "../../map/RegionPreview.jsx";
import { layoutLabels, visibleView } from "../../map/labels.js";
import { useImageDims } from "../../map/dims.js";
import { useSettled } from "../../map/useSettled.js";
import PaintedLayer, { Units } from "./PaintedLayer.jsx";
import { setDrawBusy, setDrawPending } from "./drawBusy.js";
import { nameColors } from "../../map/prefixColors.js";
import { createPortal } from "react-dom";
import { TileBackdrop, TilesIcon, WarpedBackdrop } from "./drawTiles.jsx";
import { makeProjection } from "../../map/projections.js";
import { clampView, pathOf, W, zoomView } from "./view.js";
import LockBox, { lockView } from "./LockBox.jsx";
import { stageFile } from "../imageTools.js";
import { lngIn, spotWidth } from "./spots.js";
import CategoryImage from "./CategoryImage.jsx";
import OverlayList from "./OverlayList.jsx";
import OverrideColorPicker from "./OverrideColorPicker.jsx";
import "./draw.css";

const DRAG_PX = 4;
const MIN_H = 120; // smallest map height the handle can set (px)
const DEFAULT_H = 336; // height the card gives a map when none is set (keep equal to the .cl-svg max-height in clues.css)

const ico = { width: 19, height: 19, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true };
const TOOLS = [
  ["fill", <svg key="f" {...ico}><path d="M5 11l7-7 8 8-7 7z" /><path d="M5 11l8 8" /><path d="M20 17c0 1.5-1 2.5-1 2.5s-1-1-1-2.5a1 1 0 0 1 2 0z" /></svg>],
  ["paint", <svg key="p" {...ico}><path d="M18 3l3 3-9 9-3-3z" /><path d="M9 12c-3 0-4 2-4 4s-1 3-2 4c3 1 8 0 8-5" /></svg>],
  ["erase", <svg key="e" {...ico}><path d="M4 16l9-9 6 6-6 6H8z" /><path d="M8 20h12" /></svg>],
  ["route", <svg key="r" {...ico}><circle cx="6" cy="18" r="2" /><circle cx="18" cy="6" r="2" /><path d="M8 18h6a3 3 0 0 0 0-6h-4a3 3 0 0 1 0-6h6" /></svg>],
];
const routeLng = (lng) => ((lng + 180) % 360 + 360) % 360 - 180;

const toDataUrl = async (url) => {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  const bytes = new Uint8Array(await r.arrayBuffer());
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return `data:image/webp;base64,${btoa(bin)}`;
};

/** Draw a regional clue as colored categories on its country. Fill = the subdivision you click (level chosen on the map's top-left);
 *  paint = freeform strokes clipped to the outline. Everything you draw goes into the selected category (a color slot, named
 *  "Unnamed N" until renamed in the bar under the toolbar). Shift + wheel cycles through the used colors and one new one
 *  (kept only once something is painted with it). Wheel zooms; drag pans (Fill tool), middle / right button pans with any tool.
 *  The server builds the colored polygons from the list of actions; the server also stages the result, which is handed to `onResult`
 *  (null when nothing is drawn). `trailing` goes at the end of the toolbar row (the Import | Draw switch).
 *  Lock (toolbar): remembers the zoom and position on screen as `{ k, fx, fy }` (see ZoomableRegion) and hands it to `onView`;
 *  the card then opens on that framing instead of the whole country. `storedView` is the framing already locked (null = none).
 *  guideUrl: a map-only clue made of points, as the polygons they stand for (see widened_geojson on the server). They are loaded
 *  exactly like a saved drawing (same categories, colors, names, look), but only to be looked at: nothing can be painted and nothing is
 *  built or sent, so they are never turned into polygons. Only the framing, the height and the tiles can be changed here. */
export default function DrawMap({ cc, staged, onResult, trailing, optionsEl, showNames, prefixColors, stored, storedView, onView, maxH, onMaxH, projection, overlaysOn, storedOverlays, onOverlays, buildRef, guideUrl, lineUrl, geoSize, onLines }) {
  const { t } = useI18n();
  const [base, setBase] = useState(null);
  const [err, setErr] = useState("");
  const [level, setLevel] = useState(0);
  const [nLevels, setNLevels] = useState(0);
  const [levelKeys, setLevelKeys] = useState(DEFAULT_DRAW_LEVEL_SHORTCUTS);
  const [units, setUnits] = useState(null);
  const [storedLines] = useState(lineUrl);
  const [drawingLoaded, setDrawingLoaded] = useState(!stored && !storedLines);
  const [tool, setTool] = useState(storedLines ? "route" : "fill");
  const [routeMode, setRouteMode] = useState("driving");
  const [ends, setEnds] = useState([]);
  const [routing, setRouting] = useState(false);
  const [size, setSize] = useState(40);
  const [items, setItems] = useState([]);
  const [live, setLive] = useState(null);
  const [picked, setSel] = useState(0); // color slot the user picked (see `sel` below)
  const [custom, setCustom] = useState({}); // slot -> name given by the user
  const [colorOverrides, setColorOverrides] = useState({});
  const [palette, setPalette] = useState([]); // colors from the server, slot i uses palette[i % length]
  const [view, setView] = useState({ x: 0, y: 0, w: W });
  const [busy, setBusy] = useState(false);
  const [tiles, setTiles] = useState(false); // show the real map behind the drawing
  const [images, setImages] = useState({});
  const [colored, setColored] = useState(true);
  const [colorOpen, setColorOpen] = useState(false);
  const [looks, setLooks] = useState({}); // color slot -> { blur, maxH } of that category's image
  const [ovl, setOvl] = useState({}); // color slot -> overlays of that category (phone number clues)
  const [locked, setLocked] = useState(storedView ?? null); // { k, fx, fy }: the framing the card opens on
  const viewApplied = useRef(false);
  const known = useRef(new Set()); // gids of the shapes the server already holds: their geometry is not sent again
  const geoSeen = useRef(new Map()); // area name -> { s, g }: an unchanged area keeps its geometry object, so its name spot is not recomputed
  const readOnly = !!guideUrl;
  const hasLines = items.some((it) => it.op === "line");
  const routeAllowed = drawingLoaded && items.every((it) => it.op === "line");
  const paintedItems = useMemo(() => hasLines ? items.map((it) => ({ ...it, w: 0, width: spotWidth(geoSize) })) : items, [items, hasLines, geoSize]);
  const [hh, setHh] = useState(null); // live height readout while dragging the height handle
  const hdrag = useRef(null);
  const colorRef = useRef(null);
  const wrap = useRef(null);
  const shiftAt = useRef(0);
  const cycle = useRef({ options: [0], sel: 0 });
  const svg = useRef(null);
  const drag = useRef(null);
  const panned = useRef(false); // the last press-and-drag moved the map: the click that ends it is not a fill
  const had = useRef(false);
  const pristine = useRef(null);
  const hadUpload = useRef(staged);
  const resultRef = useRef(onResult);
  resultRef.current = onResult;
  const nameOf = (s) => custom[s]?.trim() || t("country.edit.draw.unnamed", { n: s + 1 });
  // Areas per category for the name labels, taken from the drawn shapes (strokes and erasers only count once saved).
  const shown = useMemo(() => {
    const by = new Map();
    for (const it of items) {
      if (it.op === "erase" || (!it.geometry && it.op !== "line")) continue;
      const name = nameOf(it.slot);
      if (!by.has(name)) by.set(name, []);
      const g = it.geometry;
      if (it.op === "line") by.get(name).push(it.points);
      else if (g.type === "Polygon") by.get(name).push(g.coordinates);
      else if (g.type === "MultiPolygon") by.get(name).push(...g.coordinates);
    }
    return reuseGeometry(geoSeen.current, [...by].map(([name, coordinates]) => ({ properties: { name }, geometry: { type: hasLines ? "MultiLineString" : "MultiPolygon", coordinates } })));
  }, [items, custom]); // eslint-disable-line react-hooks/exhaustive-deps
  // "Color by prefix": the colour of each category follows the start of its name (see prefixColors.js).
  const slotColors = useMemo(() => {
    if (!prefixColors || !colored) return null;
    const slots = [...new Set(items.filter((i) => i.op !== "erase").map((i) => i.slot))];
    const cols = nameColors(slots.map(nameOf));
    return cols && new Map(slots.map((s, i) => [s, cols[i]]));
  }, [prefixColors, colored, items, custom]); // eslint-disable-line react-hooks/exhaustive-deps
  const canOverrideColor = colored && !prefixColors;
  const colorOf = (s) => (canOverrideColor ? colorOverrides[s] : undefined) ?? slotColors?.get(s) ?? (palette.length ? palette[s % palette.length] : "#8b98a8");

  useEffect(() => {
    let off = false;
    api("/settings").then((s) => {
      if (!off && Array.isArray(s.draw_level_shortcuts)) setLevelKeys(s.draw_level_shortcuts);
    }).catch(() => {});
    return () => { off = true; };
  }, []);

  useEffect(() => {
    let off = false;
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
      setPalette(d.colors ?? []);
      setUnits(d.units);
    }).catch((e) => !off && setErr(errorText(e)));
    return () => { off = true; };
  }, [cc, level]);

  // Editing a saved drawing: its areas (and their images) come back as shapes, so they can be repainted, renamed, erased or recolored.
  useEffect(() => {
    const url = storedLines ?? guideUrl ?? (stored ? `/api/clues/${cc}/geo/${stored}` : null);
    if (!url) return undefined;
    let off = false;
    const load = () => fetch(url)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.statusText))))
      .then(async (g) => {
        if (off) return;
        if (storedLines) {
          const names = [...new Set(g.names ?? [])];
          const at = new Map(names.map((name, slot) => [name, slot]));
          const loaded = {
            custom: Object.fromEntries(names.map((name, slot) => [slot, name])),
            items: g.geometries.flatMap((geom, i) => {
              const lines = geom.type === "LineString" ? [geom.coordinates] : geom.type === "MultiLineString" ? geom.coordinates : [];
              return lines.map((points) => ({ op: "line", slot: at.get(g.names?.[i]) ?? 0, points }));
            }),
            colorOverrides: Object.fromEntries(names.map((name, slot) => [slot, g.colors[g.names.indexOf(name)]])),
            colored: !g.colors || g.colors.some((c) => c.toLowerCase() !== LAND_COLOR),
            images: {},
            looks: {},
          };
          pristine.current = loaded;
          setCustom(loaded.custom);
          setItems(loaded.items);
          setColorOverrides(loaded.colorOverrides);
          setColored(loaded.colored);
          setImages(loaded.images);
          setLooks(loaded.looks);
          setOvl(Object.fromEntries(names.map((name, slot) => [slot, storedOverlays?.[name] ?? []])));
          setDrawingLoaded(true);
          return;
        }
        if (!g.names) { // not made with this tool: all of it becomes one category to repaint or erase
          const coordinates = g.geometries.flatMap((geom) => (geom.type === "Polygon" ? [geom.coordinates] : geom.type === "MultiPolygon" ? geom.coordinates : []));
          if (coordinates.length) setItems([{ op: "shape", slot: 0, gid: newGid(), geometry: { type: "MultiPolygon", coordinates } }]);
          setDrawingLoaded(true);
          return;
        }
        const names = [...new Set(g.names)]; // each saved category takes a color slot, in the order it was saved
        const at = new Map(names.map((n, k) => [n, k]));
        const parts = names.map(() => []);
        g.geometries.forEach((geom, i) => {
          const polys = geom.type === "Polygon" ? [geom.coordinates] : geom.type === "MultiPolygon" ? geom.coordinates : [];
          parts[at.get(g.names[i])].push(...polys);
        });
        const extras = await Promise.all((g.extras ?? []).map((x) => (x.startsWith("/api/") ? toDataUrl(x) : x)));
        if (off) return;
        const loaded = {
          custom: Object.fromEntries(names.map((n, slot) => [slot, n])),
          items: parts.map((coordinates, slot) => ({ op: "shape", slot, gid: newGid(), geometry: { type: "MultiPolygon", coordinates } })),
          images: Object.fromEntries(extras.map((x, i) => [at.get(g.names[i]), x]).filter(([, x]) => x.startsWith("data:image/"))),
          looks: Object.fromEntries(g.names.map((n, i) => [at.get(n), { blur: !!g.extra_blurs?.[i], maxH: g.extra_heights?.[i] || null }])),
          colorOverrides: Object.fromEntries(g.names.flatMap((n, i) => g.color_overridden?.[i] ? [[at.get(n), g.colors[i]]] : [])),
          colored: !!g.color_overridden?.some(Boolean) || g.colors.some((c) => c.toLowerCase() !== LAND_COLOR),
        };
        if (!hadUpload.current) {
          pristine.current = loaded;
        }
        setCustom(loaded.custom);
        setColorOverrides(loaded.colorOverrides);
        setItems(loaded.items);
        setImages(loaded.images);
        setLooks(loaded.looks);
        setOvl(Object.fromEntries(names.map((n, slot) => [slot, storedOverlays?.[n] ?? []])));
        setColored(loaded.colored);
        setDrawingLoaded(true);
      })
      .catch((e) => !off && setErr(errorText(e)));
    const timer = setTimeout(load, guideUrl ? 120 : 0); // a guide follows the size slider: wait for it to rest
    return () => { off = true; clearTimeout(timer); };
  }, [cc, stored, guideUrl]);

  // The server builds the drawing once, when the clue is saved (the editor calls `buildRef.current()`); until then the
  // map is drawn from the items alone, so a fill or a stroke costs no server work beyond its own request.
  const buildAll = async () => {
    if (hasLines) {
      const features = items.map(({ slot, points }) => ({
        type: "Feature",
        properties: { name: nameOf(slot), color: colored ? colorOf(slot) : LAND_COLOR },
        geometry: { type: "LineString", coordinates: points },
      }));
      return stageFile(new File([JSON.stringify({ type: "FeatureCollection", features })], "routes.geojson"), "geometry", cc, true);
    }
    const firstOf = new Map(); // color slot -> index of the first item that paints it (that item carries the category's image)
    items.forEach((x, k) => { if (x.op !== "erase" && !firstOf.has(x.slot)) firstOf.set(x.slot, k); });
    const sent = () => items.map((it, k) => {
      const i = wire(it, known.current);
      const look = looks[i.slot];
      return { ...i, name: i.op === "erase" ? "" : nameOf(i.slot), ...(firstOf.get(i.slot) === k && images[i.slot] ? { extra: images[i.slot], extra_blur: !!look?.blur, extra_max_height: look?.maxH ?? null } : {}) };
    });
    const { upload } = await sendItems(known.current, `/clues/${cc}/draw/build`, () => ({ items: sent(), colored, color_overrides: canOverrideColor ? colorOverrides : {} }));
    markKnown(items, known.current);
    return upload;
  };
  if (buildRef) {
    buildRef.current = async () => {
      setBusy(true); setErr("");
      try {
        const upload = await buildAll();
        resultRef.current(upload);
        setDrawPending(false);
        return upload;
      } catch (e) { setErr(errorText(e)); throw e; } finally { setBusy(false); }
    };
  }

  useEffect(() => {
    if (readOnly) return; // a guide is never built
    if (!items.length) {
      setBusy(false); setDrawPending(false);
      if (had.current) { had.current = false; resultRef.current(null); }
      return;
    }
    had.current = true;
    const was = pristine.current;
    if (was && was.items === items && was.images === images && was.looks === looks && was.custom === custom && was.colored === colored &&
        was.colorOverrides === colorOverrides && !(prefixColors && Object.keys(colorOverrides).length)) {
      setBusy(false); setDrawPending(false);
      return;
    }
    pristine.current = null;
    setErr("");
    setDrawPending(true);
  }, [items, images, looks, custom, cc, colored, colorOverrides, prefixColors]);
  useEffect(() => { setDrawBusy(busy || routing); }, [busy, routing]);
  useEffect(() => () => { setDrawBusy(false); setDrawPending(false); }, []);
  useEffect(() => { onLines?.(hasLines); }, [onLines, hasLines]);
  useEffect(() => () => onLines?.(false), [onLines]);

  // Overlays of every used category, by category name: the clue editor saves them with the clue.
  const overlaysRef = useRef(onOverlays);
  overlaysRef.current = onOverlays;
  const drawn = useRef(false);
  useEffect(() => {
    if (readOnly) return;
    if (items.length) drawn.current = true;
    if (!overlaysRef.current || (stored && !drawn.current)) return;
    const out = {};
    for (const s of new Set(items.filter((i) => i.op !== "erase").map((i) => i.slot))) {
      const list = (ovl[s] ?? []).map((t) => t.trim()).filter(Boolean);
      const key = nameOf(s);
      if (list.length) out[key] = [...new Set([...(out[key] ?? []), ...list])];
    }
    overlaysRef.current(out);
  }, [items, ovl, custom]); // eslint-disable-line react-hooks/exhaustive-deps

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
  const fillOf = useMemo(() => (colored ? colorOf : () => LAND_COLOR), [colored, palette, slotColors, canOverrideColor, colorOverrides]); // eslint-disable-line react-hooks/exhaustive-deps
  // Names on the drawn areas (the "Show category names" setting): printed where they fit, so zooming in adds more.
  const [svgBox, setSvgBox] = useState([0, 0]);
  useEffect(() => {
    const el = svg.current;
    if (!el || typeof ResizeObserver !== "function") return undefined;
    const read = () => {
      const r = el.getBoundingClientRect();
      setSvgBox((b) => (b[0] === r.width && b[1] === r.height ? b : [r.width, r.height]));
    };
    read();
    const ro = new ResizeObserver(read);
    ro.observe(el);
    return () => ro.disconnect();
  }, [proj]);
  // The map is fitted inside its box (height cap), so the tighter side sets the screen px per map unit.
  const nameScale = svgBox[0] && proj ? Math.round(Math.min(svgBox[0] / view.w, svgBox[1] / ((view.w * proj.H) / W)) * 1000) / 1000 : 0;
  const imgVer = useImageDims(Object.values(images));
  const viewKey = `${view.x}|${view.y}|${view.w}|${nameScale}`;
  const settledKey = useSettled(viewKey, 160);
  const lastLabels = useRef(null);
  const labels = useMemo(() => {
    if (!showNames || !proj || !(nameScale > 0)) return null;
    if (viewKey !== settledKey && lastLabels.current) return lastLabels.current; // moving: keep the last layout until the view stops
    const imageOf = new Map();
    for (const it of items) if (it.op !== "erase" && images[it.slot] && !imageOf.has(nameOf(it.slot))) imageOf.set(nameOf(it.slot), images[it.slot]);
    lastLabels.current = layoutLabels({
      groups: shown.map((f) => hasLines ? [f.properties.name, f.geometry, null, "lines"] : [f.properties.name, f.geometry, imageOf.get(f.properties.name) ?? null]),
      project: proj.fwd, outline: base, view: visibleView({ x: view.x, y: view.y, w: view.w, h: (view.w * proj.H) / W }, svgBox, nameScale, false),
      scale: nameScale, sig: `${proj.H}|${proj.s}|${projection}`,
    });
    return lastLabels.current;
  }, [showNames, proj, shown, nameScale, svgBox, items, images, custom, viewKey, settledKey, base, imgVer]); // eslint-disable-line react-hooks/exhaustive-deps

  // Wheel zoom around the cursor (needs a non-passive listener to stop the page from scrolling).
  useEffect(() => {
    const el = svg.current;
    if (!el || !proj) return undefined;
    const onWheel = (e) => {
      e.preventDefault();
      if (e.shiftKey) { // cycle through the used colors plus one new one; both directions wrap around
        const d = e.deltaY || e.deltaX;
        const now = performance.now();
        if (d && now - shiftAt.current > 120) {
          shiftAt.current = now;
          const { options, sel: at } = cycle.current;
          if (options.length > 1) setSel(options[(options.indexOf(at) + (d > 0 ? -1 : 1) + options.length) % options.length]);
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
    if (!colorOpen) return undefined;
    const onDown = (e) => { if (colorRef.current && !colorRef.current.contains(e.target)) setColorOpen(false); };
    const onKey = (e) => { if (e.key === "Escape") setColorOpen(false); };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("pointerdown", onDown); document.removeEventListener("keydown", onKey); };
  }, [colorOpen]);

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
    if (!proj || !locked || viewApplied.current) return undefined;
    viewApplied.current = true;
    const w = W / locked.k;
    setView(clampView({ w, x: locked.fx * W - w / 2, y: locked.fy * proj.H - (w * proj.H) / W / 2 }, proj.H));
    return undefined;
  }, [proj]); // eslint-disable-line react-hooks/exhaustive-deps

  // Lock = keep the zoom and position on screen right now: the card then opens on that framing, not on the whole country.
  // Fractions of the map (same as ZoomableRegion), so they don't depend on the screen size.
  const toggleLock = () => {
    if (locked) { setLocked(null); onView?.(null); return; }
    const next = lockView(view, proj.H);
    setLocked(next);
    onView?.(next);
  };

  const painting = !readOnly && (tool === "paint" || tool === "erase");
  const used = [...new Set(items.filter((i) => i.op !== "erase").map((i) => i.slot))].sort((a, b) => a - b);
  let pending = 0; // the new, unsaved category: the first slot nobody painted with yet
  while (used.includes(pending)) pending += 1;
  const options = [...used, pending];
  const sel = options.includes(picked) ? picked : pending;
  const lineToRemove = hasLines ? items.findLast((it) => it.slot === sel) : undefined;
  cycle.current = { options, sel };
  const dup = used.some((s) => s !== sel && nameOf(s) === nameOf(sel));
  // Typing right after painting goes straight into the category name (no need to click the box first).
  const canType = useRef(false);
  canType.current = used.includes(sel);
  useEffect(() => {
    const onKey = (e) => {
      if (!canType.current || e.ctrlKey || e.metaKey || e.altKey || e.key.length !== 1 || e.key === " ") return;
      const el = e.target;
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable)) return;
      document.querySelector(`input[aria-label="${t("country.edit.draw.categoryNameAria")}"]`)?.focus();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [t]);
  const pickRef = useRef(null);
  // Bucket fill: the server works out the connected empty area (or the clicked colour's area) inside the division under the click.
  pickRef.current = async (u, e) => {
    if (panned.current) return; // the click that ends a pan is not a fill
    const p = toSvg(e);
    if (!p) return;
    const whole = e.shiftKey; // Shift: fill every piece of the division, reachable or not
    const slot = sel;
    try {
      const sent = () => items.map((it) => ({ ...wire(it, known.current), name: it.op === "erase" ? "" : nameOf(it.slot) }));
      const r = await sendItems(known.current, `/clues/${cc}/draw/fill`, () => ({ items: sent(), level, id: u.id, point: proj.inv(p), whole }));
      markKnown(items, known.current);
      known.current.add(r.gid);
      setItems((it) => it.some((i) => i.op === "line") ? it : [...it, { op: "shape", slot, gid: r.gid, geometry: r.geometry }]);
    } catch (ex) { setErr(errorText(ex)); }
  };
  const onPick = useMemo(() => (u, e) => pickRef.current(u, e), []);

  const toSvg = (e) => {
    const m = svg.current.getScreenCTM();
    if (!m) return null;
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse());
    return [p.x, p.y];
  };

  const routeClick = async (e) => {
    if (panned.current || routing || !routeAllowed) return;
    const p = toSvg(e);
    if (!p) return;
    const end = proj.inv(p);
    if (!ends.length) { setEnds([end]); return; }
    setEnds([ends[0], end]);
    setErr("");
    setRouting(true);
    try {
      const [lng1, lat1] = ends[0];
      const [lng2, lat2] = end;
      const r = await api(`/route?lat1=${lat1}&lng1=${routeLng(lng1)}&lat2=${lat2}&lng2=${routeLng(lng2)}&mode=${routeMode}`);
      const points = r.points.map(([lng, lat]) => [lngIn(base, lng), lat]);
      setItems((it) => it.every((i) => i.op === "line") ? [...it, { op: "line", slot: sel, points }] : it);
    } catch (ex) { setErr(errorText(ex)); }
    finally { setRouting(false); setEnds([]); }
  };

  // Shift + eraser on a subdivision works like the fill bucket: it removes only the connected painted part under the click.
  const eraseIn = async (id, p) => {
    try {
      const sent = () => items.map((it) => ({ ...wire(it, known.current), name: it.op === "erase" ? "" : nameOf(it.slot) }));
      const r = await sendItems(known.current, `/clues/${cc}/draw/fill`, () => ({ items: sent(), level, id, point: proj.inv(p), erase: true }));
      markKnown(items, known.current);
      if (r.geometry) {
        known.current.add(r.gid);
        setItems((it) => it.some((i) => i.op === "line") ? it : [...it, { op: "erase", name: "", level, id, gid: r.gid, geometry: r.geometry }]);
      }
    } catch (ex) { setErr(errorText(ex)); }
  };

  const down = (e) => {
    const alt = e.button === 1 || e.button === 2;
    if (alt || (!painting && e.button === 0)) {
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

  const setImage = (n, uri) => setImages(({ [n]: _gone, ...rest }) => (uri ? { ...rest, [n]: uri } : rest));
  const setLook = (n, patch) => setLooks((l) => ({ ...l, [n]: { ...l[n], ...patch } }));

  const unit = (view.w / W) * size;

  // The map's height on the card is the height of this box: drag the bottom handle to set it (the card then shows the same).
  const cap = maxH ?? DEFAULT_H;
  const fullH = () => { const r = svg.current?.getBoundingClientRect(); const k = locked ? locked.k / (locked.kh ?? locked.k) : 1; return r && proj ? Math.round((r.width * proj.H * k) / W) : 9999; };
  const hDown = (e) => {
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    hdrag.current = { y: e.clientY, h: svg.current.getBoundingClientRect().height };
  };
  const hMove = (e) => {
    const d = hdrag.current;
    if (!d) return;
    const h = Math.min(Math.max(Math.round(d.h + e.clientY - d.y), MIN_H), fullH());
    setHh(h);
    onMaxH?.(h);
  };
  const hUp = () => { hdrag.current = null; setHh(null); };
  const hKey = (e) => {
    if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
    e.preventDefault();
    onMaxH?.(Math.min(Math.max(cap + (e.key === "ArrowUp" ? -20 : 20), MIN_H), fullH()));
  };

  return <>
    <div className={`dm named ${tiles ? "tiles" : ""}`} ref={wrap}>
      {proj ? <>
        {tiles && (proj.toWorld ? <TileBackdrop proj={proj} view={view} /> : <WarpedBackdrop proj={proj} view={view} />)}
        {!readOnly && <div className="dm-levels" role="group" aria-label={t("country.edit.draw.levelsAria")}>
          {(nLevels ? Array.from({ length: nLevels }, (_, i) => [i + 1, t("country.edit.draw.adm", { n: i + 1 })]) : [[0, t("country.sections.national")]]).map(([v, l]) =>
            <button key={l} type="button" className={level === v ? "on" : ""} aria-pressed={level === v} onClick={() => setLevel(v)}>{l}</button>)}
        </div>}
        <svg ref={svg} className="dm-svg" viewBox={`${view.x} ${view.y} ${view.w} ${(view.w * proj.H) / W}`} role="img" aria-label={t("country.edit.draw.mapAria")}
          style={{ cursor: painting || tool === "route" ? "crosshair" : undefined, maxHeight: tiles ? undefined : cap, height: locked && !tiles && svgBox[0] ? Math.min(cap, Math.round((svgBox[0] * proj.H * locked.k) / ((locked.kh ?? locked.k) * W))) : undefined }} onContextMenu={(e) => e.preventDefault()}
          onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onClick={tool === "route" ? routeClick : undefined}>
          <path className="cl-r" d={landD} fillRule="evenodd" />
          <Units paths={unitPaths} click={!readOnly && tool === "fill"} onPick={onPick} />
          <g className="dm-paint"><PaintedLayer items={paintedItems} fwd={proj.fwd} perLat={proj.perLat} H={proj.H} land={landD} fillOf={fillOf} /></g>
          {labels && <LabelLayer lay={labels} u={1 / nameScale} />}
          <LockBox locked={locked} setLocked={setLocked} onView={onView} proj={proj} view={view} toSvg={toSvg} />
          {live && <path d={pathOf(live)} fill="none" strokeLinecap="round" strokeLinejoin="round" strokeWidth={unit}
            stroke={tool === "erase" ? "#ff7357" : "#ffffff"} strokeOpacity=".5" style={{ pointerEvents: "none" }} />}
          {tool === "route" && ends.map((end, i) => {
            const [x, y] = proj.fwd(end);
            return <circle key={i} cx={x} cy={y} r={(view.w / W) * 6} fill="#ffffff" stroke="#000000" strokeWidth={(view.w / W) * 1.5} pointerEvents="none" />;
          })}
        </svg>
        {!tiles && <>
          {hh != null && <span className="ed-hval">{hh} px</span>}
          <div className={`ed-hh ${maxH ? "set" : ""} ${hh != null ? "on" : ""}`} role="slider" tabIndex={0} aria-orientation="vertical"
            aria-label={t("country.edit.draw.maxHeightAria")} aria-valuemin={MIN_H} aria-valuenow={cap} title={t("country.edit.draw.maxHeightTitle")}
            onPointerDown={hDown} onPointerMove={hMove} onPointerUp={hUp} onKeyDown={hKey} onDoubleClick={() => onMaxH?.(null)} />
        </>}
      </> : err ? <p className="err">{err}</p> : <p className="muted">{t("country.edit.draw.loading")}</p>}
    </div>
    <div className="ed-tools dm-tools" role="toolbar" aria-label={t("country.edit.draw.toolsAria")}>
      {!readOnly && TOOLS.map(([k, icon]) => <button key={k} type="button" className="ed-tool" aria-pressed={tool === k} aria-label={t(`country.edit.draw.tools.${k}`)} title={t(`country.edit.draw.tools.${k}`)}
        disabled={routing || (k === "route" ? !routeAllowed : hasLines || (!!storedLines && !drawingLoaded))}
        onClick={() => { setTool(k); if (k !== "route") setEnds([]); }}>{icon}</button>)}
      {painting && <input type="range" min="4" max="80" value={size} aria-label={t("country.edit.draw.brushSize")} title={t("country.edit.draw.brushSize")} onChange={(e) => setSize(Number(e.target.value))} />}
      {tool === "route" && [["walking", "🚶"], ["driving", "🚗"]].map(([mode, icon]) => <button key={mode} type="button" className="ed-tool" aria-pressed={routeMode === mode} aria-label={t(`country.edit.draw.routeMode.${mode}`)} title={t(`country.edit.draw.routeMode.${mode}`)}
        disabled={routing} onClick={() => setRouteMode(mode)}>{icon}</button>)}
      {!readOnly && <><i className="ed-sep" />
      <button type="button" className="ed-tool" aria-label={t("country.edit.draw.undo")} title={t("country.edit.draw.undo")} disabled={routing || !items.length} onClick={() => setItems((it) => it.slice(0, -1))}>↶</button>
      <button type="button" className="ed-tool" aria-label={t("common.actions.clear")} title={t("country.edit.draw.clear")} disabled={routing || !items.length} onClick={() => { setItems([]); setImages({}); setLooks({}); setOvl({}); setColorOverrides({}); setEnds([]); }}>×</button></>}
      <button type="button" className="ed-tool" aria-pressed={!!locked} aria-label={locked ? t("country.edit.draw.unlock") : t("country.edit.draw.lock")} disabled={!proj}
        title={locked ? t("country.edit.draw.unlockTitle") : t("country.edit.draw.lockTitle")} onClick={toggleLock}>
        <svg {...ico}><rect x="5" y="11" width="14" height="9" rx="2" /><path d={locked ? "M8 11V8a4 4 0 0 1 8 0v3" : "M8 11V8a4 4 0 0 1 7.5-2"} /></svg></button>
      <button type="button" className="ed-tool" aria-pressed={tiles} aria-label={t("country.edit.draw.tiles")} disabled={!proj}
        title={t("country.edit.draw.tiles")} onClick={() => setTiles((v) => !v)}><TilesIcon /></button>
      <span className={`dm-status ${err && proj ? "err" : "muted"}`}>{proj && err ? err : busy ? t("country.edit.draw.saving") : ""}</span>
      {trailing}
    </div>
    {optionsEl && !readOnly && createPortal(<label className="chk-row"><input type="checkbox" checked={colored} onChange={(e) => setColored(e.target.checked)} />
      {t("country.edit.draw.paintColors")}</label>, optionsEl)}
    {proj && !readOnly && <div className="dm-cats">
      <div className="dm-catbar">
        <div className="dm-color" ref={colorRef}>
          <button type="button" className={`dm-color-btn ${used.length > 0 ? "has-menu" : ""}`} aria-haspopup="menu" aria-expanded={colorOpen} aria-label={t("country.edit.draw.pickColor")} title={t("country.edit.draw.pickColor")}
            onClick={() => setColorOpen((o) => !o)}><i className="dm-sw" style={{ background: colorOf(sel) }} /></button>
          {colorOpen && used.length > 0 && <div className="dm-menu" role="menu" aria-label={t("country.edit.draw.colorsAria")}>
            {used.map((s) => <button key={s} type="button" role="menuitemradio" aria-checked={s === sel} className={`dm-menu-item ${s === sel ? "on" : ""}`}
              onClick={() => { setSel(s); setColorOpen(false); }}><i className="dm-sw" style={{ background: colorOf(s) }} />{nameOf(s)}{images[s] && <span aria-hidden="true"> 🖼️</span>}</button>)}
          </div>}
        </div>
        <input type="text" value={custom[sel] ?? ""} placeholder={t("country.edit.draw.unnamed", { n: sel + 1 })} aria-label={t("country.edit.draw.categoryNameAria")}
          onChange={(e) => setCustom((c) => ({ ...c, [sel]: e.target.value }))} />
        {(canOverrideColor || hasLines) && <div className="dm-spot-size">
          {canOverrideColor && <OverrideColorPicker key={sel} color={colorOf(sel)} override={colorOverrides[sel]}
            onChange={(color) => setColorOverrides((current) => {
              if (current[sel] === color) return current;
              const next = { ...current };
              if (color) next[sel] = color;
              else delete next[sel];
              return next;
            })} />}
          {hasLines && <button type="button" className="ed-tool" aria-label={t("country.edit.draw.removePath")} title={t("country.edit.draw.removePath")}
            disabled={!lineToRemove || routing || busy} onClick={() => setItems((current) => current.filter((it) => it !== lineToRemove))}>
            <svg {...ico}><path d="M4 7h16" /><path d="M10 11v6" /><path d="M14 11v6" /><path d="M6 7l1 13h10l1-13" /><path d="M9 7V4h6v3" /></svg>
          </button>}
        </div>}
        <span className="muted">{t("country.edit.draw.shiftColor")}</span>
        {dup && <span className="err">{t("country.edit.draw.duplicate")}</span>}
      </div>
      {!hasLines && used.includes(sel) && <CategoryImage key={sel} name={sel} value={images[sel]} look={looks[sel]} onChange={setImage} onLook={setLook} />}
      {overlaysOn && used.includes(sel) && <OverlayList key={`ov-${sel}`} items={ovl[sel] ?? []} onChange={(l) => setOvl((o) => ({ ...o, [sel]: l }))} />}
    </div>}
  </>;
}
