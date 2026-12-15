import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, errorText } from "../../../../lib/api.js";
import StatusIcon from "../../../../components/StatusIcon.jsx";
import { discardStaged, stagePath, stagedUrl } from "./imageTools.js";
import { resolveStreetView, streetViewShot } from "./mediaKinds.js";
import ClueMap from "../map/ClueMap.jsx";
import FilePicker from "./FilePicker.jsx";
import ShadeDraw from "./draw/ShadeDraw.jsx";
import RegionPreview from "../map/RegionPreview.jsx";
import { beep, partsOf, shadesOf, stainsOf } from "../map/stain.js";
import { bboxOf } from "../map/geoDraw.js";
import { makeProjection } from "../map/projections.js";
import { MAX_ZOOM, W, unitClamp } from "./draw/view.js";
import { fileUrl } from "../url.js";
import MapmakingPicker from "./MapmakingPicker.jsx";
import { useI18n } from "../../../../lib/i18n.jsx";

const ACCEPT = ".svg,.csv,.geojson,.json,.topojson,.gpkg,.zip,.parquet,.kml,image/*";
const MIN_BOX = 0.04;
const LOCK_PAD = 0.01; // a little room around the box the lock is framed on, as a share of the box (only within the map)

const clamp = (v) => Math.min(1, Math.max(0, v));
const rect = (r) => r && { left: `${r[0] * 100}%`, top: `${r[1] * 100}%`, width: `${(r[2] - r[0]) * 100}%`, height: `${(r[3] - r[1]) * 100}%` };

/** The region slot below the media: an SVG, CSV or geometry file, or a picture of the map, which is
 *  run through the stain tool for this country.
 *  The region itself is NOT drawn here: it is drawn on the clue's photo (portal into `overlayEl`, the map box the
 *  image column provides), exactly where the card shows it. Every single polygon of every stain can be clicked there
 *  to leave it out of the clue (click again to bring it back).
 *  The picture of the map is shown as soon as it is given (before it has been read), always, and a box can be dragged
 *  on it to search again.
 *  A mapmaking.app export dropped / pasted / browsed into the same box is recognised: its locations inside this
 *  country are listed by tag, one tag becomes the region (shape tuned under "Customize"). The staged region then
 *  carries `stats.spread_km` from the server (average distance between the points of each polygon, shades ignored),
 *  which the editor uses to rate the frequency.
 *  `clue` = the clue being edited (its stored region is drawn when nothing new was picked).
 *  `size` = the slider position of a region made of lines / points (drawn that wide), undefined otherwise.
 *  `spots` = [{ lat, lng }] (spotlight import): opens in Draw with one point each, and `onNormal` (async) gives the way back to the
 *  normal flow, where the clue's picture is read by the stain tool. */
export default function AreaPicker({ cc, value, current, onChange, stage, initialPicture, overlayEl, clue, loading, reserve, view, onView, projection, size, spots, onNormal }) {
  const { t } = useI18n();
  const [pic, setPic] = useState(null);     // { url, token? } — the picture shown right away
  const [up, setUp] = useState(null);       // { token, map, ... } — the picture once the stain tool has it
  const [crop, setCrop] = useState(null);   // [x0, y0, x1, y1] as fractions of the picture, drawn by hand
  const [res, setRes] = useState(null);     // stain result
  const [off, setOff] = useState([]);       // ids of the polygons the user left out
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const shot = useRef(null);
  const start = useRef(null);
  const drag = useRef(null);
  const staged = useRef(null);              // staged geometry from the last run (thrown away when redone)
  const stageRef = useRef(stage);
  stageRef.current = stage;
  const changeRef = useRef(onChange);
  changeRef.current = onChange;
  const [mm, setMm] = useState(null);       // mapmaking export: { token, name, total, outside, tags }
  const [warn, setWarn] = useState(false);  // tried to leave out the last stain
  const warnTimer = useRef(null);
  const [mode, setMode] = useState(clue?.shaded || spots?.length ? "draw" : "import"); // region source: import | draw

  const strip = (s) => String(s ?? "").trim().replace(/^"|"$/g, "");

  const pictureOf = async (input) => {
    if (input.file) return input.file;
    const raw = strip(input.text ?? input.path);
    const link = await resolveStreetView(raw); // follows short maps.app.goo.gl links
    if (!link) return null; // a local path: the server reads it
    return streetViewShot(link);
  };

  const upload = async (file, path) => {
    const qs = file ? "" : `?path=${encodeURIComponent(path)}`;
    const r = await fetch(`/api/technical/stain/upload${qs}`, file ? { method: "POST", body: file } : { method: "POST" });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    return r.json();
  };

  const takePicture = async (input) => {
    setBusy(true); setErr(""); setRes(null); setOff([]); setCrop(null); setUp(null);
    try {
      const file = await pictureOf(input);
      let preview;
      if (file) preview = { url: URL.createObjectURL(file) };
      else {
        const stagedPicture = await stagePath(strip(input.text ?? input.path));
        preview = { url: stagedUrl(stagedPicture.token), token: stagedPicture.token };
      }
      if (shot.current) {
        if (shot.current.url?.startsWith("blob:")) URL.revokeObjectURL(shot.current.url);
        discardStaged(shot.current.token);
      }
      shot.current = preview;
      setPic(preview); // shown now, before the stain tool has read it
      const d = await upload(file, strip(input.text ?? input.path));
      if (shot.current === preview) setUp(d);
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };

  // Imported clue: the picture Plonkit shows is run through the stain tool right away.
  useEffect(() => { if (initialPicture) takePicture({ file: initialPicture }); }, [initialPicture]); // eslint-disable-line react-hooks/exhaustive-deps

  // A .json given to the box may be a mapmaking export: `stage` says so ("mapmaking", with its dataset), and the
  // picker below takes it from there (undefined = "handled", FilePicker leaves the current region alone).
  const stageArea = async (input) => {
    const out = await stage(input);
    if (out?.kind === "mapmaking") { setMm(out.mm); return undefined; }
    return out;
  };

  // Look for the map (and read its colours) whenever the picture or the hand-drawn box changes.
  // Staging the region from the result is done by the effect below, so it also follows the polygons the user switches off.
  useEffect(() => {
    if (!up) return undefined;
    if (up.map?.found === false && !crop) { setRes(null); setBusy(false); return undefined; }
    let stale = false;
    setBusy(true); setErr("");
    const timer = setTimeout(() => {
      api("/technical/stain/analyze", { method: "POST", body: { token: up.token, country: cc, crop } })
        .then((r) => {
          if (stale) return;
          if (!stainsOf(r).length) throw new Error(t("country.edit.area.noStains"));
          setOff([]);
          setRes(r);
        })
        .catch((e) => { if (!stale) { setErr(errorText(e)); setRes(null); } })
        .finally(() => { if (!stale) setBusy(false); });
    }, 250);
    return () => { stale = true; clearTimeout(timer); };
  }, [up, crop, cc]); // eslint-disable-line react-hooks/exhaustive-deps

  // Every polygon of every stain, each one switchable on its own.
  const parts = useMemo(() => partsOf(res), [res]);

  // The region = the polygons that are switched on. Re-staged whenever the result or the switches change.
  useEffect(() => {
    if (!res) return undefined;
    const active = parts.filter((p) => !off.includes(p.id));
    if (!active.length) return undefined; // the last polygon can't be switched off (see toggleStain)
    const shade = shadesOf(parts, off);
    let stale = false;
    const timer = setTimeout(async () => {
      try {
        const features = active.map((p) => ({
          type: "Feature",
          properties: { tag: p.tag, shade: shade.get(p.tag) ?? 0 },
          geometry: p.geometry,
        }));
        const file = new File([JSON.stringify({ type: "FeatureCollection", features })], "regions.geojson", { type: "application/geo+json" });
        const next = await stageRef.current({ file });
        if (stale) { discardStaged(next?.token); return; }
        discardStaged(staged.current);
        staged.current = next?.token;
        changeRef.current(next);
      } catch (e) { if (!stale) setErr(errorText(e)); }
    }, 150);
    return () => { stale = true; clearTimeout(timer); };
  }, [res, parts, off]);

  // The picture draws only part of the country: lock the view on that part (the box of what the stain tool matched).
  const stainLock = useRef(null);
  useEffect(() => {
    const shown = res?.shown;
    stainLock.current = null;
    if (res && shown?.whole) onView?.(null);
    if (!shown || shown.whole || !parts.length) return undefined;
    let stale = false;
    api(`/clues/${cc}/base`).then((b) => {
      if (stale || !b.outline) return;
      const geoms = [b.outline, ...parts.map((p) => p.geometry)];
      const proj = makeProjection(projection, bboxOf({ type: "GeometryCollection", geometries: geoms }), false, geoms);
      const [lo0, la0, lo1, la1] = shown.bbox;
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (let i = 0; i <= 24; i++) { // the box's edges, so a curved projection still gets the box it spans
        const f = i / 24;
        for (const c of [[lo0 + f * (lo1 - lo0), la0], [lo0 + f * (lo1 - lo0), la1], [lo0, la0 + f * (la1 - la0)], [lo1, la0 + f * (la1 - la0)]]) {
          const [x, y] = proj.fwd(c);
          x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y);
        }
      }
      const px = (x1 - x0) * LOCK_PAD;
      const py = (y1 - y0) * LOCK_PAD;
      const bx0 = Math.max(0, x0 - px), bx1 = Math.min(W, x1 + px);
      const by0 = Math.max(0, y0 - py), by1 = Math.min(proj.H, y1 + py);
      const w = Math.max(bx1 - bx0, W / MAX_ZOOM);
      const h = Math.max(by1 - by0, proj.H / MAX_ZOOM);
      const cx = Math.min(Math.max((bx0 + bx1) / 2, w / 2), W - w / 2);
      const cy = Math.min(Math.max((by0 + by1) / 2, h / 2), proj.H - h / 2);
      stainLock.current = {
        k: Math.round((W / w) * 1000) / 1000,
        kh: Math.round((proj.H / h) * 1000) / 1000,
        fx: unitClamp(Math.round((cx / W) * 10000) / 10000),
        fy: unitClamp(Math.round((cy / proj.H) * 10000) / 10000),
      };
      onView?.(stainLock.current);
    }).catch(() => {});
    return () => { stale = true; };
  }, [res]); // eslint-disable-line react-hooks/exhaustive-deps

  const toggleStain = (id) => {
    if (off.includes(id)) { setOff(off.filter((x) => x !== id)); return; }
    if (parts.length - off.length <= 1) { // at least one polygon stays on
      beep();
      setWarn(true);
      clearTimeout(warnTimer.current);
      warnTimer.current = setTimeout(() => setWarn(false), 2500);
      return;
    }
    setOff([...off, id]);
  };

  // What goes on the photo (the same thing the card shows there). Stains first (clickable), then a freshly staged file,
  // then the region the clue already has.
  const stainsLive = !!(res && value && value.token === staged.current && parts.length);
  let overlayNode = null;
  if (stainsLive) {
    const shade = shadesOf(parts, off);
    const stains = parts.map((p) => ({
      id: p.id,
      label: p.label,
      geometry: p.geometry,
      shade: shade.get(p.tag) ?? 0,
      active: !off.includes(p.id),
    }));
    overlayNode = <RegionPreview cc={cc} layers={[]} stains={stains} onStain={toggleStain} align="right" zoom={view} projection={projection} />;
  } else if (value) {
    if (value.kind === "svg") overlayNode = <img src={stagedUrl(value.token, "svg")} alt="" />;
    else if (value.kind === "csv") overlayNode = <ClueMap cc={cc} clue={{ id: value.token, csv_rows: value.rows, csv_levels: value.levels }} align="right" />;
    else if (value.geojson) overlayNode = <RegionPreview cc={cc} layers={[value.geojson]} align="right" zoom={view} projection={projection} size={size} />;
  } else if (current && clue) {
    overlayNode = clue.svg ? <img src={fileUrl(cc, clue.svg, clue.rev)} alt="" /> : <ClueMap cc={cc} clue={{ ...clue, view, projection, ...(size != null ? { geo_size: size, overlay: undefined } : {}) }} align="right" />;
  }

  // What the Draw view opens on when the region is not saved yet: the stains that are switched on, else the staged region.
  const startWith = value && value.token === staged.current && parts.length
    ? (() => {
      const active = parts.filter((p) => !off.includes(p.id));
      const shade = shadesOf(parts, off);
      return { geometries: active.map((p) => p.geometry), shades: active.map((p) => shade.get(p.tag) ?? 0) };
    })()
    : value?.geojson ?? null;

  // The little note in the Region box (the map itself is on the photo).
  const note = value
    ? stainsLive
      ? <></>
      : <div className="fp-prev"><div className="muted">{t("country.edit.area.shownOnPhoto", { name: value.name })}</div></div>
    : undefined;

  // ── drawing the box ──
  const frac = (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    return [clamp((e.clientX - r.left) / r.width), clamp((e.clientY - r.top) / r.height)];
  };
  const onDown = (e) => {
    if (e.button) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    start.current = frac(e);
    drag.current = [...start.current, ...start.current];
    setDraft(drag.current);
  };
  const onMove = (e) => {
    if (!start.current) return;
    const [x, y] = frac(e);
    const [sx, sy] = start.current;
    drag.current = [Math.min(x, sx), Math.min(y, sy), Math.max(x, sx), Math.max(y, sy)];
    setDraft(drag.current);
  };
  const onUp = () => {
    const d = drag.current;
    start.current = null; drag.current = null; setDraft(null);
    if (d && d[2] - d[0] >= MIN_BOX && d[3] - d[1] >= MIN_BOX) setCrop(d);
  };

  let status;
  if (warn) status = t("country.edit.area.needOneStain");
  else if (busy) status = up ? t("country.edit.area.lookingForMap") : t("country.edit.area.loadingPicture");
  else if (err) status = err;
  else if (res) status = t("country.edit.area.dragBox");
  else status = t("country.edit.area.mapNotFound");
  const count = res && !busy && !err
    ? off.length
      ? t("country.edit.area.areasIncludedOf", { n: parts.length - off.length, total: parts.length })
      : t("country.edit.area.areasIncluded", { n: parts.length - off.length })
    : null;

  const holding = !!reserve && !pic && !err && (loading || !!initialPicture); // keep the picture's box while it downloads
  const inside = <>
    {mm && <MapmakingPicker key={mm.token} cc={cc} mm={mm} stage={stageRef.current} onPick={changeRef.current}
      onClose={() => setMm(null)} />}
    {pic && <div className="ar-stain">
      <div className="ar-shot" onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp}>
        <img src={pic.url} alt={t("country.edit.area.pictureAlt")} draggable={false} style={reserve ? { aspectRatio: `auto ${reserve[0]} / ${reserve[1]}` } : undefined} />
        {rect(draft ?? crop) && <div className="ar-box" style={rect(draft ?? crop)} />}
      </div>
      <div className="ar-row">
        <span className={warn ? "muted err" : "muted"}>{status}</span>
      </div>
    </div>}
    {holding && <div className="ar-shot" style={{ aspectRatio: `${reserve[0]} / ${reserve[1]}`, display: "grid", placeItems: "center", cursor: "default" }}>
      <StatusIcon kind="wait" /></div>}
    {loading && !pic && !holding && <StatusIcon kind="wait" />}
  </>;

  const toggle = <div className="ed-mode" role="group" aria-label={t("country.edit.area.regionSource")} style={{ marginLeft: count ? 8 : "auto" }}>
    {[["import", t("country.edit.area.import")], ["draw", t("country.edit.area.draw")]].map(([k, l]) =>
      <button key={k} type="button" aria-pressed={mode === k} className={mode === k ? "on" : ""} onClick={() => { setMode(k); if (k !== "draw") onView?.(value?.token === staged.current ? stainLock.current : null); }}>{l}</button>)}
  </div>;

  // Spotlight: back to the normal flow. The points go away and the picture (downloaded by `onNormal`) is read by the stain tool.
  const normal = () => { setMode("import"); onChange(null); onView?.(null); onNormal(); };

  return <div className="ar">
    {mode === "draw"
      ? <div className="fp">
          <div className="fp-head"><b>{t("country.edit.area.region")}</b>
            {spots?.length > 0 && onNormal && <button type="button" className="btn ghost ar-normal" onClick={normal}>{t("country.edit.area.normalFlow")}</button>}
            {toggle}</div>
          <ShadeDraw cc={cc} staged={!!value} onResult={onChange} stored={clue?.polygons ?? null} startWith={startWith} storedView={view} onView={onView} projection={projection} spots={spots} />
        </div>
      : <FilePicker kind="geometry" label={t("country.edit.area.region")} hint={t("country.edit.area.hint")} accept={ACCEPT} value={value} current={current}
          onChange={onChange} stage={stageArea} onImage={takePicture} cc={cc} preview={note} inside={inside}
          extra={<>{count && <span className="muted" style={{ marginLeft: "auto" }}>{count}</span>}{toggle}</>} />}
    {overlayEl && overlayNode && createPortal(overlayNode, overlayEl)}
  </div>;
}
