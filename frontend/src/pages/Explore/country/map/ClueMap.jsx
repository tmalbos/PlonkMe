import { memo, useEffect, useRef, useState } from "react";
import { api } from "../../../../lib/api.js";
import { useI18n } from "../../../../lib/i18n.jsx";
import { loadCountryMap } from "../../geo.js";
import RegionPreview from "./RegionPreview.jsx";
import { thinOf } from "./labels.js";
import ZoomableRegion from "./ZoomableRegion.jsx";
import { fileUrl } from "../url.js";
import "./overlay.css";

const GEO_KINDS = ["polygons", "lines", "points"];
const norm = (s) => s.trim().toLowerCase();
// Lines / points of a map-only clue are asked for as the polygons they stand for at the clue's size: the card treats them like any polygon.
const geoUrl = (cc, file, clue, k) => {
  const q = [];
  if (clue.rev) q.push(`v=${clue.rev}`);
  if (k !== "polygons" && clue.geo_size != null) q.push(`size=${clue.geo_size}`);
  return `/api/clues/${cc}/geo/${file}${q.length ? `?${q.join("&")}` : ""}`;
};

// The country with the areas a clue applies to painted on it.
// - Saved geometry clues carry `clue.overlay`: a transparent picture of the region already drawn on its country
//   (made by the server when the clue is saved). It is just an <img>: nothing to download or draw.
// - Geometry files without an overlay (not built yet): drawn on the country's own outline and borders (RegionPreview).
// - CSV: the country's first-level subdivisions, painted.
// align="right": the map sits against the right edge of its box (overlay on a clue photo).
export default memo(ClueMap, (a, b) => a.cc === b.cc && a.clue === b.clue && a.align === b.align && a.selected === b.selected
  && !a.onArea === !b.onArea);

function ClueMap({ cc, clue, align, onArea, selected }) {
  const { t } = useI18n();
  const [map, setMap] = useState(null);
  const [geo, setGeo] = useState({});
  const [err, setErr] = useState("");
  const [focus, setFocus] = useState(null);
  const [ovSvg, setOvSvg] = useState("");
  const kinds = GEO_KINDS.filter((k) => clue[k]);
  const hasGeo = kinds.length > 0;
  const overlay = !focus && hasGeo && !clue.areas && !clue.view ? clue.overlay : null;

  // A prefix-coloured clue keeps one map per depth (clue.levels); the lowest one is shown until the user picks another.
  const depths = Object.keys(clue.levels ?? {}).map(Number).sort((a, b) => a - b);
  const [saved, setSaved] = useState(clue.depth ?? null);
  const depth = depths.includes(saved) ? saved : depths[0];
  const fileOf = (k) => (k === "polygons" && depths.length ? clue.levels[depth] : clue[k]);
  const loaded = useRef(null); // the polygons file on screen

  useEffect(() => {
    let off = false;
    setMap(null); setGeo(clue.geo ?? {}); setErr("");
    if (overlay) return () => { off = true; };
    if (!hasGeo) loadCountryMap(cc).then((d) => !off && setMap(d)).catch((e) => !off && setErr(e.message));
    for (const k of kinds) {
      const file = fileOf(k);
      if (k === "polygons") loaded.current = file;
      if (clue.geo?.[k]) continue;
      fetch(geoUrl(cc, file, clue, k))
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`${file}: HTTP ${r.status}`))))
        .then((g) => !off && setGeo((p) => ({ ...p, [k]: g })))
        .catch((e) => !off && setErr(t("explore.geo.clueLoadFailed", { file, message: e.message })));
      if (k === "lines" && clue.geo_size != null) { // the real lines too: their names are placed from them, as in the draw tab
        fetch(geoUrl(cc, file, { ...clue, geo_size: null }, k))
          .then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.statusText))))
          .then((g) => !off && setGeo((p) => ({ ...p, linesRaw: g })))
          .catch(() => {});
      }
    }
    return () => { off = true; };
  }, [cc, clue.id, clue.rev, clue.geo_size, overlay]); // eslint-disable-line react-hooks/exhaustive-deps

  // Picking another depth swaps the map in place: no reload flash, the zoom is kept.
  useEffect(() => {
    const file = fileOf("polygons");
    if (!depths.length || overlay || loaded.current === file) return undefined;
    loaded.current = file;
    let off = false;
    fetch(`/api/clues/${cc}/geo/${file}${clue.rev ? `?v=${clue.rev}` : ""}`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`${file}: HTTP ${r.status}`))))
      .then((g) => !off && setGeo((p) => ({ ...p, polygons: g })))
      .catch((e) => !off && setErr(t("explore.geo.clueLoadFailed", { file, message: e.message })));
    return () => { off = true; };
  }, [depth]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    setOvSvg(clue.overlay_svg ?? "");
    if (!overlay || clue.overlay_svg !== undefined) return undefined;
    let off = false;
    fetch(fileUrl(cc, overlay, clue.rev)).then((r) => r.text()).then((t) => !off && setOvSvg(t)).catch(() => {});
    return () => { off = true; };
  }, [cc, overlay, clue.rev]);

  const pickDepth = (d) => {
    setSaved(d);
    if (clue.id) api(`/clues/${cc}/${clue.id}/depth`, { method: "PUT", body: { depth: d } }).catch(() => {});
  };

  if (overlay) {
    if (ovSvg.includes('class="ov-pin"')) {
      const svgText = align === "right" ? ovSvg.replace("<svg ", '<svg preserveAspectRatio="xMaxYMid meet" ') : ovSvg;
      return <div className="cl-overlay-svg" role="img" aria-label={t("country.map.clueAria")}
        onClick={(e) => {
          const pin = e.target.closest?.(".ov-pin");
          if (!pin) return;
          e.stopPropagation();
          setFocus([Number(pin.dataset.lon), Number(pin.dataset.lat)]);
        }}
        dangerouslySetInnerHTML={{ __html: svgText }} />;
    }
    return <img className={`cl-overlay-img ${align === "right" ? "right" : ""}`} src={fileUrl(cc, overlay, clue.rev)}
      alt={t("country.map.clueAria")} draggable={false} />;
  }

  if (err) return <p className="err">{err}</p>;

  if (hasGeo) {
    if (!kinds.every((k) => geo[k])) return <p className="muted">{t("country.map.loading")}</p>;
    const zoomable = !!onArea && !focus; // map-only clues with clickable areas get zoom
    const Preview = zoomable ? ZoomableRegion : RegionPreview;
    // A locked view (drawn clues) is where the map starts, and the furthest it zooms out. Zooming in is free.
    return <>
      <Preview key={zoomable ? JSON.stringify(clue.view ?? null) : "fixed"} cc={cc} layers={kinds.map((k) => thinOf(geo[k], k, geo.linesRaw))} align={align} onArea={onArea} selected={selected} showNames={clue.show_names !== false}
        {...(zoomable ? { initial: clue.view ?? undefined, lock: clue.view ?? undefined } : clue.view ? { zoom: clue.view } : {})} projection={clue.projection} focus={focus} onUnfocus={() => setFocus(null)} onPin={setFocus} />
      {depths.length > 1 && <div className="tabs" style={{ margin: "8px 0 0" }} role="group" aria-label={t("country.map.depthAria")}>
        {depths.map((d) => <button key={d} type="button" className={d === depth ? "on" : ""} aria-pressed={d === depth} onClick={() => pickDepth(d)}>{d}</button>)}
      </div>}
    </>;
  }

  if (!map) return <p className="muted">{t("country.map.loading")}</p>;
  const levels = new Map(Object.entries(clue.csv_levels ?? {}));
  const pad = 8;
  return <svg className="cl-svg" viewBox={`${-pad} ${-pad} ${map.w + pad * 2} ${map.h + pad * 2}`} role="img"
    preserveAspectRatio={align === "right" ? "xMaxYMid meet" : undefined}
    aria-label={t("country.map.clueAriaNamed", { name: map.name })}>
    {map.regions.map((r) => {
      const cls = `cl-r ${levels.get(norm(r.name)) ?? ""}`;
      return <g key={r.name}>
        <path className={cls} d={r.d} fillRule="evenodd" />
        {(r.dots ?? []).map(([x, y], i) => <circle key={i} className={cls} cx={x} cy={y} r="11" />)}
      </g>;
    })}
  </svg>;
}
