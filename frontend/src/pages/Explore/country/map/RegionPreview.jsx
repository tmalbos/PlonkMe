import { useEffect, useState } from "react";
import { api } from "../../../../lib/api.js";
import { useI18n } from "../../../../lib/i18n.jsx";
import { bboxOf, shadeFactor, shapes } from "./geoDraw.js";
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

/** The name written at its spot (one <tspan> per line). */
export function AreaName({ spot }) {
  const x = spot.x.toFixed(1);
  const gap = spot.size * 1.1;
  return <text className="cl-area-name" x={x} y={spot.y.toFixed(1)} fontSize={spot.size} strokeWidth={spot.size * 0.3}>
    {spot.lines.map((t, i) => <tspan key={i} x={x} dy={i === 0 ? (-(spot.lines.length - 1) * gap) / 2 : gap}>{t}</tspan>)}
  </text>;
}

/** The miniature of an area's image, centred on its spot (spot.w × spot.h: the image's own proportions). */
export function AreaThumb({ spot, href }) {
  const x = (spot.x - spot.w / 2).toFixed(1);
  const y = (spot.y - spot.h / 2).toFixed(1);
  const w = spot.w.toFixed(1);
  const h = spot.h.toFixed(1);
  return <g style={{ pointerEvents: "none" }}>
    <image href={href} x={x} y={y} width={w} height={h} preserveAspectRatio="none" />
    <rect x={x} y={y} width={w} height={h} fill="none" stroke="#fff" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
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
 *  align="right": the country is drawn against the right edge of the box (used by the overlay on a clue photo). */
export default function RegionPreview({ cc, layers, stains, onStain, onArea, selected, showNames, style, align, projection, zoom, onZoom, pan, focus, onUnfocus, onPin, label }) {
  const { t } = useI18n();
  const [base, setBase] = useState(undefined); // undefined = loading, null = not available
  const [stainColor, setStainColor] = useState(null);
  const [svgEl, setSvgEl] = useState(null);
  const [scale, setScale] = useState(0); // screen px per map unit: names are sized and fitted in real px
  const [box, setBox] = useState([0, 0]);
  const [hoveredArea, setHoveredArea] = useState(null);
  useImageDims(showNames ? layers.flatMap((g) => g.extras ?? []) : []);
  const settled = useSettled(viewKeyOf(zoom, focus, scale), SETTLE_MS);
  const [held] = useState(() => ({ lay: null })); // the last layout, kept while the view moves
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

  if (base === undefined) return <p className="muted">{t("country.map.loading")}</p>;
  const outline = base?.outline ?? null;
  const bb = bboxOf({
    type: "GeometryCollection",
    geometries: [...(outline ? [outline] : []), ...layers, ...(stains ?? []).map((s) => s.geometry)],
  });
  if (!bb) return null;

  const W = 1000;
  // A tall country is narrower than the viewBox: makeProjection would centre it, so right-align it there
  // (and preserveAspectRatio below does the same when the box itself is wider than the drawing).
  const proj = makeProjection(projection, bb, align === "right" && !zoom && !focus,
    [...(outline ? [outline] : []), ...layers, ...(stains ?? []).map((s) => s.geometry)]);
  const H = proj.H;
  const project = proj.fwd;
  const land = outline ? shapes(outline, project).polys : "";
  const borders = base?.borders ? shapes(base.borders, project).lines : "";

  // Pins are judged against what is VISIBLE: zoomed in, the country area on screen shrinks by the zoom factors,
  // so a polygon only becomes a pin if it is still tiny compared to the window (not compared to the whole country).
  const zoomX = focus ? FOCUS_K : zoom?.k ?? 1;
  const zoomY = focus ? FOCUS_K : zoom?.kh ?? zoomX;
  const total = (outline ? polyArea(outline, project) : 0) / (zoomX * zoomY);
  const plain = layers.filter((g) => !g.colors);
  const areaLayers = layers.filter((g) => g.colors); // named, colored areas (see areas.css)
  const split = plain.map((g) => (focus ? { rest: g, pins: [] } : splitPins(g, total, project)));
  const stainGeoms = (stains ?? []).map((s) => s.geometry);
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
  // Names / miniatures of the areas: on the area when they fit, otherwise in free space inside the country's bounding box.
  let lay = held.lay;
  if (viewKeyOf(zoom, focus, scale) === settled) { // while the view moves the last layout stays (it moves with the map)
    lay = showNames && scale > 0 && areaLayers.length
    ? layoutLabels({ groups: areaLayers.flatMap(groupsOf), project, outline, view: visibleView({ x: vx, y: vy, w: vw, h: vh }, box, scale, align === "right"), scale, sig: `${bb.join()}|${W}|${H}|${align}|${projection}` })
    : null;
    held.lay = lay;
  }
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
      const s = shapes(rest, project);
      const parts = tiers(rest);
      return <g key={i}>
        {parts
          ? parts.map(([v, part]) => {
            const op = 0.85 * shadeFactor(v);
            return <path key={v} className={focus ? "cl-poly cl-back" : "cl-poly"} onClick={focus ? onUnfocus : undefined} d={shapes(part, project).polys} fillRule="evenodd"
              style={v ? { fillOpacity: op, strokeOpacity: op } : undefined} />;
          })
          : <path className={focus ? "cl-poly cl-back" : "cl-poly"} onClick={focus ? onUnfocus : undefined} d={s.polys} fillRule="evenodd" />}
        <path className="cl-line" d={s.lines} fill="none" />
        {s.pts.map(([x, y], j) => <circle key={j} className="cl-pt" cx={x} cy={y} r="5" />)}
        {mergePins(pins, 1.5 / zk).map((p, j) => {
          const op = p.shade ? 0.85 * shadeFactor(p.shade) : null;
          return <Pin key={`pin-${j}`} at={p.at} size={1.5 / zk} style={op != null ? { fillOpacity: op, strokeOpacity: op } : undefined}
            className={onPin ? "cl-poly pin-click" : "cl-poly"} onClick={onPin ? (e) => { e.stopPropagation(); onPin(proj.inv(p.at)); } : undefined} />;
        })}
      </g>;
    })}
    {areaLayers.flatMap((g) => g.geometries.map((geom, i) => {
      const name = g.names?.[i] ?? "";
      const extra = g.extras?.[i] ?? "";
      const click = !!onArea && !!(name || extra);
      const look = { blur: !!g.extra_blurs?.[i], maxH: g.extra_heights?.[i] || null };
      const act = click ? {
        role: "button", tabIndex: 0, "aria-label": name,
        onClick: () => fire({ name, extra, ...look }),
        onKeyDown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fire({ name, extra, ...look }); } },
      } : {};
      return <path key={`${name}-${i}`} className={`cl-area ${click ? "click" : ""} ${selected === name ? "sel" : ""}`}
        onMouseEnter={click ? () => setHoveredArea(name) : undefined}
        onMouseLeave={click ? () => setHoveredArea(null) : undefined}
        d={shapes(geom, project).polys} fillRule="evenodd" style={{ fill: g.colors[i] }} {...act}><title>{name}</title></path>;
    }))}
    {onArea && scale > 0 && areaLayers.flatMap((g) => g.geometries.map((geom, i) => {
      const name = g.names?.[i] ?? "";
      const extra = g.extras?.[i] ?? "";
      // An area only a few screen px wide gets an invisible, wider click target on top (CSS .cl-area-hit).
      if (!(name || extra) || Math.sqrt(polyArea(geom, project)) * scale >= 28) return null;
      return <path key={`hit-${name}-${i}`} className="cl-area cl-area-hit" d={shapes(geom, project).polys} fillRule="evenodd"
        onClick={() => fire({ name, extra, blur: !!g.extra_blurs?.[i], maxH: g.extra_heights?.[i] || null })}
        onMouseEnter={() => setHoveredArea(name)}
        onMouseLeave={() => setHoveredArea(null)}><title>{name}</title></path>;
    }))}
    {selected && areaLayers.flatMap((g) => g.geometries.map((geom, i) => (g.names?.[i] === selected
      ? <path key={`ring-${selected}-${i}`} className="cl-area-ring" d={shapes(geom, project).polys} fillRule="evenodd" /> : null)))}
    {hoveredArea && hoveredArea !== selected && areaLayers.flatMap((g) => g.geometries.map((geom, i) => (g.names?.[i] === hoveredArea
      ? <path key={`hover-${hoveredArea}-${i}`} className="cl-area-ring" d={shapes(geom, project).polys} fillRule="evenodd" /> : null)))}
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
      return <path key={s.id} className={cls} d={shapes(s.geometry, project).polys} fillRule="evenodd" style={st} {...act}>{tip}</path>;
    })}
  </svg>;
}
