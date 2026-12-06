import { useEffect, useState } from "react";
import { useI18n } from "../../lib/i18n.jsx";
import { PHOTO_ASPECT } from "../../lib/meta.js";
import { streetViewAvailable } from "../../lib/mapProviders.js";

// Debug mode: open the app at  #/history?debug  to get editable heading / pitch / fov under each photo.
// Read at render time (not at load), so typing it into an already-open page works.
const isDebug = () => /[?&]debug\b/.test(window.location.hash);
const FOV_AT_ZOOM_0 = 90; // keep equal to FOV_AT_ZOOM_0 in src/analysis/replay_look.py (a VERTICAL fov)
const num = (v) => (v === "" || v == null || Number.isNaN(Number(v)) ? null : Number(v));
const hfov = (vfov) => (2 * Math.atan(Math.tan((vfov * Math.PI) / 360) * PHOTO_ASPECT) * 180) / Math.PI;

/** Street View photo of a look event's view. Rendered by the backend (/api/streetview/photo).
 *  Shows nothing when the selected map source has no photos (OpenStreetMap, or Google without a key). */
export default function StreetPhoto({ view }) {
  const { t } = useI18n();
  const DEBUG = isDebug();
  const [ov, setOv] = useState({}); // debug overrides (strings)
  useEffect(() => { setOv({}); }, [view]);

  const v = { ...view };
  for (const k of ["heading", "pitch", "fov"]) if (num(ov[k]) != null) v[k] = num(ov[k]);

  const src = `/api/streetview/photo?${new URLSearchParams({
    lat: v.lat, lng: v.lng, heading: v.heading, pitch: v.pitch, fov: v.fov,
  })}`;
  const [state, setState] = useState("loading"); // loading | ok | error
  useEffect(() => { setState("loading"); }, [src]);

  if (!streetViewAvailable()) return null;

  return <figure className={`rr-photo ${state}`}>
    {state === "error"
      ? <p className="muted">{t("replay.noImage")}</p>
      : <img src={src} alt={t("replay.streetAlt")} onLoad={() => setState("ok")} onError={() => setState("error")} />}
    {DEBUG && <div className="rr-dbg muted">
      <div>pano {view.lat}, {view.lng} · GeoGuessr zoom ≈ {Math.log2(FOV_AT_ZOOM_0 / view.fov).toFixed(2)} · horizontal fov ≈ {hfov(v.fov).toFixed(0)}°</div>
      <div>{[["heading", t("replay.debug.heading")], ["pitch", t("replay.debug.pitch")], ["fov", t("replay.debug.fov")]].map(([k, l]) => <label key={k}>{l}
        <input type="number" step="any" value={ov[k] ?? view[k]} onChange={(e) => setOv((o) => ({ ...o, [k]: e.target.value }))} /></label>)}
      </div>
      <a href={`https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${v.lat},${v.lng}&heading=${v.heading}&pitch=${v.pitch}&fov=${Math.round(Math.min(100, Math.max(10, hfov(v.fov))))}`}
        target="_blank" rel="noopener noreferrer">{t("replay.googleMaps")}</a>
    </div>}
  </figure>;
}
