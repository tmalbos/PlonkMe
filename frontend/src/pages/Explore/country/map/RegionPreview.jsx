import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../../../lib/api.js";
import { useI18n } from "../../../../lib/i18n.jsx";
import { bboxOf, shadeFactor, shapes, solidPath } from "./geoDraw.js";
import { spotWidth } from "../edit/draw/spots.js";
import { makeProjection } from "./projections.js";
import { isImageExtra, loadDims, useImageDims } from "./dims.js";
import { FOCUS_K, MAX_PINS, aloneSmall, centre, isSmall, mergePins, polyArea, splitPins, tiers } from "./pins.js";
import { groupsOf, layoutLabels, visibleView } from "./labels.js";
import { useSettled } from "./useSettled.js";
import "./import-extras.css";
import "./areas.css";

// A region (polygons / lines / points, lon/lat GeoJSON) drawn ON its country: the country's outline and
// first-level borders come from the backend (/clues/{cc}/base), so the region is never shown floating alone.
const cache = new Map();
const loadBase = (cc) => {
  const k = cc.toUpperCase();
  if (!cache.has(k)) cache.set(k, api(`/clues/${k}/base`).catch((e) => { cache.delete(k); throw e; }));
  return cache.get(k);
};

// Regional stains are painted in the colour picked in Settings (default: red). Asked once, then shared by every map.
let stainLoad = null;
export const refreshStainColor = () => {
  stainLoad = api("/settings").then((s) => s.stain_color || "#c8283a").catch(() => "#c8283a");
  return stainLoad;
};
const loadStainColor = () => stainLoad ?? refreshStainColor();
const lighten = (hex, k) => `#${[1, 3, 5].map((i) => Math.round(parseInt(hex.slice(i, i + 2), 16) + (255 - parseInt(hex.slice(i, i + 2), 16)) * k).toString(16).padStart(2, "0")).join("")}`;

const SETTLE_MS = 200; // labels are laid out again only after the view has stayed still this long
const viewKeyOf = (zoom, focus, scale) => `${zoom?.k}|${zoom?.kh}|${zoom?.fx}|${zoom?.fy}|${focus}|${scale}`;

const PATHS = new WeakMap();
const AREAS = new WeakMap();
const SOLIDS = new WeakMap();
const CELLS = 4;
const cached = (store, geom, sig, make) => {
  let by = store.get(geom);
  if (!by) { by = new Map(); store.set(geom, by); }
  if (!by.has(sig)) {
    if (by.size > 8) by.clear();
    by.set(sig, make());
  }
  return by.get(sig);
};

function useSame(list) {
  const ref = useRef(list);
  if (list.length !== ref.current.length || list.some((x, i) => x !== ref.current[i])) ref.current = list;
  return ref.current;
}

/** The name written at its spot (one <tspan> per line). */
export function AreaName({ spot }) {
  const x = spot.x.toFixed(1);
  const gap = spot.size * 1.1;
  const text = <text className="cl-area-name" x={x} y={spot.y.toFixed(1)} fontSize={spot.size} strokeWidth={spot.size * 0.3}>
    {spot.lines.map((t, i) => <tspan key={i} x={x} dy={i === 0 ? (-(spot.lines.length - 1) * gap) / 2 : gap}>{t}</tspan>)}
  </text>;
  return spot.angle ? <g transform={`rotate(${spot.angle.toFixed(1)} ${x} ${spot.y.toFixed(1)})`}>{text}</g> : text; // a named line's name runs along the line
}

/** The miniature of an area's image, centred on its spot (spot.w × spot.h: the image's own proportions). */
export function AreaThumb({ spot, href }) {
  const x = (spot.x - spot.w / 2).toFixed(1);
  const y = (spot.y - spot.h / 2).toFixed(1);
  const w = spot.w.toFixed(1);
  const h = spot.h.toFixed(1);
  return <g style={{ pointerEvents: "none" }}>
    <image href={href} x={x} y={y} width={w} height={h} preserveAspectRatio="none" />
  </g>;
}

/** A label in free space: dot on the area, line to the label. `u` = map units per screen px. */
function Callout({ c, u }) {
  const d = `M${c.at[0].toFixed(1)} ${c.at[1].toFixed(1)}L${c.end[0].toFixed(1)} ${c.end[1].toFixed(1)}`;
  return <g style={{ pointerEvents: "none" }}>
    <path d={d} fill="none" stroke="#fff" strokeWidth="3.5" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
    <path d={d} fill="none" stroke="#0d1117" strokeWidth="1.5" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
    <circle cx={c.at[0].toFixed(1)} cy={c.at[1].toFixed(1)} r={(3.5 * u).toFixed(2)} fill="#0d1117" stroke="#fff" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
    {c.image ? <AreaThumb spot={c.spot} href={c.image} /> : <AreaName spot={c.spot} />}
  </g>;
}

/** Everything layoutLabels placed. */
export function LabelLayer({ lay, u }) {
  return <>
    {lay.on.map((l, i) => (l.image
      ? <AreaThumb key={`name-${l.name}-${i}`} spot={l.spot} href={l.image} />
      : <AreaName key={`name-${l.name}-${i}`} spot={l.spot} />))}
    {lay.calls.map((c, i) => <Callout key={`call-${c.name}-${i}`} c={c} u={u} />)}
  </>;
}

// Pin drawn with its tip at (0, 0), about 46 map units tall. The big transparent circle makes it easy to click.
function Pin({ at: [x, y], className = "cl-poly", style, children, size = 1.5, ...rest }) {
  return <g className={className} style={style} transform={`translate(${x.toFixed(1)} ${y.toFixed(1)}) scale(${size})`} {...rest}>
    <circle cy="-26" r="24" fill="transparent" stroke="none" />
    <path d="M0 0C-3 -9 -15 -18 -15 -30A15 15 0 1 1 15 -30C15 -18 3 -9 0 0Z" vectorEffect="non-scaling-stroke" />
    <circle cy="-30" r="5.5" fill="#fff" stroke="none" />
    {children}
  </g>;
}

/** layers: array of GeoJSON geometries. If the country outline can't be loaded, the region is drawn alone.
 *  stains (optional): [{ id, label?, geometry, shade, active }] drawn one by one on top of the layers. Each stain is ONE
 *  polygon. With `onStain(id)` each one can be clicked (or Enter / Space) to switch it off and on; an inactive stain is
 *  drawn grey, faint and dashed. A stain smaller than 2% of the country is drawn as a pin (see above).
 *  size (optional): a slider position of spots.js; the lines and points are then drawn that wide on the ground instead of at a fixed look.
 *  align="right": the country is drawn against the right edge of the box (used by the overlay on a clue photo). */
export default function RegionPreview({ cc, layers, stains, onStain, onArea, selected, showNames, style, align, projection, zoom, onZoom, pan, focus, onUnfocus, onPin, label, size }) {
  const { t } = useI18n();
  const [base, setBase] = useState(undefined); // undefined = loading, null = not available
  const [stainColor, setStainColor] = useState(null);
  const [svgEl, setSvgEl] = useState(null);
  const [scale, setScale] = useState(0); // screen px per map unit: names are sized and fitted in real px
  const [box, setBox] = useState([0, 0]);
  const [hoveredArea, setHoveredArea] = useState(null);
  const dims = useImageDims(showNames ? layers.flatMap((g) => g.extras ?? []) : []);
  const settled = useSettled(viewKeyOf(zoom, focus, scale), SETTLE_MS);
  const [held] = useState(() => ({ lay: null })); // the last layout, kept while the view moves
  const geos = useSame(layers);
  const stainGeoms = useSame((stains ?? []).map((s) => s.geometry));
  useEffect(() => {
    let off = false;
    loadStainColor().then((c) => !off && setStainColor(c));
    return () => { off = true; };
  }, [cc]);
  useEffect(() => {
    if (!svgEl || typeof ResizeObserver !== "function") return undefined;
    const read = () => {
      const r = svgEl.getBoundingClientRect();
      const vb = svgEl.viewBox.baseVal;
      if (r.width && vb.width) {
        setScale(Math.round(Math.min(r.width / vb.width, r.height / vb.height) * 1000) / 1000);
        setBox((b) => (b[0] === r.width && b[1] === r.height ? b : [r.width, r.height]));
      }
    };
    read();
    const ro = new ResizeObserver(read);
    ro.observe(svgEl);
    return () => ro.disconnect();
  }, [svgEl, zoom?.k, focus]);
  useEffect(() => {
    let off = false;
    setBase(undefined);
    loadBase(cc).then((b) => !off && setBase(b)).catch(() => !off && setBase(null));
    return () => { off = true; };
  }, [cc]);

  const outline = base?.outline ?? null;
  const W = 1000;
  const right = align === "right" && !zoom && !focus;
  const scene = useMemo(() => {
    if (base === undefined) return null;
    const all = [...(outline ? [outline] : []), ...geos, ...stainGeoms];
    const bb = bboxOf({ type: "GeometryCollection", geometries: all });
    if (!bb) return null;
    const proj = makeProjection(projection, bb, right, all);
    const sig = `${projection}|${proj.H}|${proj.s}|${proj.fwd([bb[0], bb[1]])}|${proj.fwd([bb[2], bb[3]])}`;
    const pathsOf = (g) => cached(PATHS, g, sig, () => shapes(g, proj.fwd));
    const areaOf = (g) => cached(AREAS, g, sig, () => polyArea(g, proj.fwd));
    const areas = new Map();
    for (const g of geos.filter((x) => x.colors)) {
      g.geometries.forEach((geom, i) => {
        const name = g.names?.[i] ?? "", extra = g.extras?.[i] ?? "", fill = g.colors[i];
        const look = { blur: !!g.extra_blurs?.[i], maxH: g.extra_heights?.[i] || null };
        const thin = geom.type !== "Polygon" && geom.type !== "MultiPolygon"; // a named line / point stays a line / point
        const first = thin ? (geom.type === "Point" ? geom.coordinates : geom.type === "MultiLineString" ? geom.coordinates?.[0]?.[0] : geom.coordinates?.[0])
          : geom.type === "Polygon" ? geom.coordinates[0]?.[0] : geom.coordinates?.[0]?.[0]?.[0];
        if (!first) return;
        const [x, y] = proj.fwd(first);
        const cell = `${Math.floor((x / W) * CELLS)},${Math.floor((y / proj.H) * CELLS)}`;
        const key = JSON.stringify([name, fill, look.blur, look.maxH, cell, extra]);
        if (!areas.has(key)) areas.set(key, { key, name, extra, fill, look, parts: [] });
        if (thin) {
          const s = pathsOf(geom);
          areas.get(key).parts.push({ d: "", lines: s.lines, pts: s.pts, area: 0 });
        } else areas.get(key).parts.push({ d: cached(SOLIDS, geom, sig, () => solidPath(geom, proj.fwd)), area: areaOf(geom) });
      });
    }
    const named = new Set();
    for (const a of areas.values()) {
      a.d = a.parts.map((p) => p.d).join("");
      a.lines = a.parts.map((p) => p.lines ?? "").join("");
      a.pts = a.parts.flatMap((p) => p.pts ?? []);
      a.first = !named.has(a.name);
      named.add(a.name);
    }
    return {
      bb, proj, sig, pathsOf, areaOf, areas: [...areas.values()],
      land: outline ? pathsOf(outline).polys : "",
      borders: base?.borders ? pathsOf(base.borders).lines : "",
      total: outline ? areaOf(outline) : 0,
    };
  }, [base, geos, stainGeoms, projection, right]); // eslint-disable-line react-hooks/exhaustive-deps

  const zoomX = focus ? FOCUS_K : zoom?.k ?? 1;
  const zoomY = focus ? FOCUS_K : zoom?.kh ?? zoomX;
  const focused = !!focus;
  const lastSplit = useRef([]);
  const split = useMemo(() => {
    if (!scene) return [];
    const total = scene.total / (zoomX * zoomY);
    const next = geos.filter((g) => !g.colors).map((g, i) => {
      const cut = focused ? { rest: g, pins: [] } : splitPins(g, total, scene.proj.fwd);
      const was = lastSplit.current[i]?.rest;
      const same = was?.geometries && was.geometries.length === cut.rest.geometries?.length && was.geometries.every((x, k) => x === cut.rest.geometries[k]);
      return same ? { ...cut, rest: was } : cut;
    });
    lastSplit.current = next;
    return next;
  }, [scene, geos, focused, zoomX, zoomY]);
  const tierCache = useRef(new WeakMap());
  const tiersOf = (g) => {
    if (!tierCache.current.has(g)) tierCache.current.set(g, tiers(g));
    return tierCache.current.get(g);
  };

  const viewNow = viewKeyOf(zoom, focus, scale);
  const lay = useMemo(() => {
    if (!scene) return null;
    if (viewNow !== settled) return held.lay;
    const colored = geos.filter((g) => g.colors);
    const { proj, bb } = scene;
    let next = null;
    if (showNames && scale > 0 && colored.length) {
      const zk = focus ? FOCUS_K : zoom?.k ?? 1;
      const vw = W / zk;
      const vh = proj.H / (focus ? FOCUS_K : zoom?.kh ?? zk);
      const fx = focus ? proj.fwd(focus)[0] / W : zoom?.fx ?? 0.5;
      const fy = focus ? proj.fwd(focus)[1] / proj.H : zoom?.fy ?? 0.5;
      const view = { x: Math.min(Math.max(fx * W - vw / 2, 0), W - vw), y: Math.min(Math.max(fy * proj.H - vh / 2, 0), proj.H - vh), w: vw, h: vh };
      next = layoutLabels({ groups: colored.flatMap(groupsOf), project: proj.fwd, outline, view: visibleView(view, box, scale, align === "right"), scale, sig: `${bb.join()}|${W}|${proj.H}|${align}|${projection}` });
    }
    held.lay = next;
    return next;
  }, [scene, showNames, viewNow, settled, box, align, dims]); // eslint-disable-line react-hooks/exhaustive-deps

  const hits = useMemo(() => (scene && onArea && scale > 0 ? scene.areas : [])
    .filter((a) => a.name || a.extra)
    .map((a) => ({ ...a, d: a.parts.filter((p) => Math.sqrt(p.area) * scale < 28).map((p) => p.d).join("") }))
    .filter((a) => a.d), [scene, scale, !!onArea]); // eslint-disable-line react-hooks/exhaustive-deps

  if (base === undefined) return <p className="muted">{t("country.map.loading")}</p>;
  if (!scene) return null;
  const { proj, pathsOf, areaOf, areas, land, borders, total: landArea } = scene;
  const H = proj.H;
  const project = proj.fwd;
  // Lines and points with a size: as wide as `size` is on the ground, never thinner than the fixed look (screen px = 1 / scale).
  const wide = size == null ? 0 : spotWidth(size) * proj.perLat([(scene.bb[0] + scene.bb[2]) / 2, (scene.bb[1] + scene.bb[3]) / 2]);
  const px = 1 / (scale || 1);
  const lineStyle = size == null ? undefined : { strokeWidth: Math.max(wide, 2.5 * px), vectorEffect: "none" };
  const dotR = size == null ? 5 : Math.max(wide / 2, 3 * px);

  // Pins are judged against what is VISIBLE: zoomed in, the country area on screen shrinks by the zoom factors,
  // so a polygon only becomes a pin if it is still tiny compared to the window (not compared to the whole country).
  const total = landArea / (zoomX * zoomY);
  const tinyStains = stainGeoms.map((g, i) => (isSmall(g, total, project) ? i : -1)).filter((i) => i >= 0);
  const smallStains = aloneSmall(stainGeoms, tinyStains, project).map((i) => stains[i]);
  const pinned = new Set(smallStains.length <= MAX_PINS ? smallStains.map((s) => s.id) : []);

  // Zoom (see ZoomableRegion): the view is a 1/k window of the map centred on (fx, fy) and kept inside it.
  // `pan` = a ref object shared with the wrapper: { drag, moved }. A drag never counts as a click on an area.
  const zv = focus ? { k: FOCUS_K, fx: project(focus)[0] / W, fy: project(focus)[1] / H } : zoom;
  const zk = zv?.k ?? 1;
  const vw = W / zk;
  const vh = H / (zv?.kh ?? zk);
  const vx = Math.min(Math.max((zv?.fx ?? 0.5) * W - vw / 2, 0), W - vw);
  const vy = Math.min(Math.max((zv?.fy ?? 0.5) * H - vh / 2, 0), H - vh);
  const fire = (a) => {
    if (pan?.current.moved) return;
    if (!showNames) layers.forEach((g) => (g.extras ?? []).forEach((x) => isImageExtra(x) && loadDims(x)));
    onArea?.(a);
  };
  const panDown = (e) => {
    if (!pan) return;
    pan.current.moved = false;
    if (e.button || (zk <= 1 && (zoom?.kh ?? 1) <= 1)) return;
    pan.current.drag = { x: e.clientX, y: e.clientY, vx, vy };
  };
  const panMove = (e) => {
    const d = pan?.current.drag;
    if (!d) return;
    if (!e.buttons) { pan.current.drag = null; return; } // the release got lost: forget that old drag instead of panning from it
    const live = svgEl?.getScreenCTM()?.a || scale; // screen px per map unit, read now so it is never stale
    if (!live) return;
    const dx = e.clientX - d.x;
    const dy = e.clientY - d.y;
    if (!pan.current.moved && Math.hypot(dx, dy) < 4) return;
    if (!pan.current.moved) e.currentTarget.setPointerCapture(e.pointerId); // keep following the pointer outside the map
    pan.current.moved = true;
    const x = Math.min(Math.max(d.vx - dx / live, 0), W - vw);
    const y = Math.min(Math.max(d.vy - dy / live, 0), H - vh);
    onZoom?.({ ...zoom, k: zk, fx: (x + vw / 2) / W, fy: (y + vh / 2) / H });
  };
  const panEnd = () => { if (pan) pan.current.drag = null; };

  return <svg ref={setSvgEl} className="cl-svg" style={{ ...style, "--stain": stainColor ?? undefined, touchAction: zk > 1 ? "none" : undefined }} viewBox={`${vx} ${vy} ${vw} ${vh}`} role="img" aria-label={label ?? t("country.map.regionAria")}
    onPointerDown={panDown} onPointerMove={panMove} onPointerUp={panEnd} onPointerLeave={panEnd} onPointerCancel={panEnd}
    preserveAspectRatio={align === "right" ? "xMaxYMid meet" : undefined}>
    {land && <path className="cl-r" d={land} fillRule="evenodd" />}
    {borders && <path d={borders} fill="none" stroke="#8b98a8" strokeWidth=".8" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />}
    {split.map(({ rest, pins }, i) => {
      const s = pathsOf(rest);
      const parts = tiersOf(rest);
      return <g key={i}>
        {parts
          ? parts.map(([v, part]) => {
            const op = 0.85 * shadeFactor(v);
            return <path key={v} className={focus ? "cl-poly cl-back" : "cl-poly"} onClick={focus ? onUnfocus : undefined} d={pathsOf(part).polys} fillRule="evenodd"
              style={v ? { fillOpacity: op, strokeOpacity: op } : undefined} />;
          })
          : <path className={focus ? "cl-poly cl-back" : "cl-poly"} onClick={focus ? onUnfocus : undefined} d={s.polys} fillRule="evenodd" />}
        <path className="cl-line" d={s.lines} fill="none" style={lineStyle} />
        {s.pts.map(([x, y], j) => <circle key={j} className="cl-pt" cx={x} cy={y} r={dotR} />)}
        {mergePins(pins, 1.5 / zk).map((p, j) => {
          const op = p.shade ? 0.85 * shadeFactor(p.shade) : null;
          return <Pin key={`pin-${j}`} at={p.at} size={1.5 / zk} style={op != null ? { fillOpacity: op, strokeOpacity: op } : undefined}
            className={onPin ? "cl-poly pin-click" : "cl-poly"} onClick={onPin ? (e) => { e.stopPropagation(); onPin(proj.inv(p.at)); } : undefined} />;
        })}
      </g>;
    })}
    {areas.map(({ key, d, lines, pts, first, name, extra, fill, look }) => {
      const click = !!onArea && !!(name || extra);
      const act = click ? {
        role: "button", tabIndex: first ? 0 : -1, "aria-label": name,
        onClick: () => fire({ name, extra, ...look }),
        onKeyDown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fire({ name, extra, ...look }); } },
      } : {};
      if (!d) {
        // Named lines / points: drawn as lines / points in their own colour, with a wide invisible target to click.
        const ring = selected === name || hoveredArea === name;
        const ringW = size == null ? 6 : Math.max(wide, 2.5 * px) + 4 * px;
        return <g key={key} className={`cl-thin ${click ? "click" : ""} ${selected === name ? "sel" : ""}`}
          onMouseEnter={click ? () => setHoveredArea(name) : undefined}
          onMouseLeave={click ? () => setHoveredArea(null) : undefined} {...act}>
          {ring && lines && <path className="cl-thin-ring" d={lines} fill="none" style={size == null ? { strokeWidth: ringW } : { strokeWidth: ringW, vectorEffect: "none" }} />}
          {ring && pts.map(([x, y], j) => <circle key={`ring-${j}`} className="cl-thin-ring" cx={x} cy={y} r={dotR + 3 * px} fill="none" />)}
          {lines && <path className="cl-thin-line" d={lines} fill="none" style={{ ...lineStyle, stroke: fill }} />}
          {pts.map(([x, y], j) => <circle key={j} className="cl-thin-pt" cx={x} cy={y} r={dotR} style={{ fill }} />)}
          {click && lines && <path className="cl-thin-hit" d={lines} fill="none" />}
          {click && pts.map(([x, y], j) => <circle key={`hit-${j}`} className="cl-thin-hit-pt" cx={x} cy={y} r={dotR + 8 * px} />)}
          <title>{name}</title>
        </g>;
      }
      return <path key={key} className={`cl-area ${click ? "click" : ""} ${selected === name ? "sel" : ""}`}
        onMouseEnter={click ? () => setHoveredArea(name) : undefined}
        onMouseLeave={click ? () => setHoveredArea(null) : undefined}
        d={d} style={{ fill }} {...act}><title>{name}</title></path>;
    })}
    {hits.map(({ key, d, name, extra, look }) => (
      <path key={`hit-${key}`} className="cl-area cl-area-hit" d={d}
        onClick={() => fire({ name, extra, ...look })}
        onMouseEnter={() => setHoveredArea(name)}
        onMouseLeave={() => setHoveredArea(null)}><title>{name}</title></path>
    ))}
    {selected && areas.map(({ key, d, name }) => (name === selected ? <path key={`ring-${key}`} className="cl-area-ring" d={d} /> : null))}
    {hoveredArea && hoveredArea !== selected && areas.map(({ key, d, name }) => (name === hoveredArea
      ? <path key={`hover-${key}`} className="cl-area-ring" d={d} /> : null))}
    {lay && <LabelLayer lay={lay} u={1 / scale} />}
    {(stains ?? []).map((s) => {
      const toggle = () => onStain?.(s.id);
      const name = s.label ?? s.id;
      const cls = `cl-poly cl-stain ${s.active ? "" : "off"}`;
      const tone = stainColor && s.active ? lighten(stainColor, 1 - shadeFactor(s.shade ?? 0)) : null;
      const paint = tone ? { fill: tone, stroke: tone } : null;
      const st = paint ?? undefined;
      const act = onStain ? {
        role: "button", tabIndex: 0, "aria-pressed": s.active, "aria-label": t("country.map.stainState", { name, state: s.active ? t("country.map.included") : t("country.map.leftOut") }),
        onClick: toggle,
        onKeyDown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } },
      } : {};
      const tip = onStain && <title>{t("country.map.stainTip", { name, action: s.active ? t("country.map.excludeAction") : t("country.map.includeAction") })}</title>;
      if (pinned.has(s.id)) return <Pin key={s.id} at={centre(s.geometry, project)} size={1.5 / zk} className={cls} style={st} {...act}>{tip}</Pin>;
      return <path key={s.id} className={cls} d={pathsOf(s.geometry).polys} fillRule="evenodd" style={st} {...act}>{tip}</path>;
    })}
  </svg>;
}
