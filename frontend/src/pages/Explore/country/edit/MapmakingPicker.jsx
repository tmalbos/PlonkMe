import { useEffect, useRef, useState } from "react";
import { api, errorText } from "../../../../lib/api.js";
import { useI18n } from "../../../../lib/i18n.jsx";
import { discardStaged } from "./imageTools.js";
import ShapeControls, { SHAPE_DEFAULTS } from "../../../Technical/ShapeControls.jsx";

/** The tags of a mapmaking.app export: the one picked is drawn and staged as `mapmaking.geojson`,
 *  which the caller then takes as the clue's region (AreaPicker) or its geometry (the media slot).
 *  `mm` = the dataset the server read for this country ({ token, name, total, outside, tags });
 *  `stage` ({ file }) -> the staged upload; `onPick(upload)` = what to do with the staged shape;
 *  `onClose` = give up (the caller drops `mm`). */
export default function MapmakingPicker({ cc, mm, stage, onPick, onClose }) {
  const { t, lang } = useI18n();
  const [sel, setSel] = useState("");       // the one tag picked
  const [params, setParams] = useState(SHAPE_DEFAULTS);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const stageRef = useRef(stage);
  stageRef.current = stage;
  const pickRef = useRef(onPick);
  pickRef.current = onPick;

  // Draw the picked tag's shape and hand it over (same way the stain result is).
  useEffect(() => {
    if (!sel) return undefined;
    let stale = false;
    setBusy(true); setErr("");
    const timer = setTimeout(async () => {
      try {
        const r = await api("/technical/polygonize/base", { method: "POST", body: { token: mm.token, tags: [sel], ...params, code: cc.toUpperCase() } });
        if (stale) return;
        if (!r.features.features.length) throw new Error(t("country.edit.area.noTagInside"));
        const file = new File([JSON.stringify(r.features)], "mapmaking.geojson", { type: "application/geo+json" });
        const next = await stageRef.current({ file });
        if (stale) { discardStaged(next?.token); return; }
        // The real spread (from the points of each polygon) replaces the editor's outline-based estimate.
        const withSpread = next && r.spread_km != null ? { ...next, stats: { ...next.stats, spread_km: r.spread_km } } : next;
        pickRef.current(withSpread);
      } catch (e) { if (!stale) setErr(errorText(e)); } finally { if (!stale) setBusy(false); }
    }, 400);
    return () => { stale = true; clearTimeout(timer); };
  }, [mm, sel, params, cc]);

  return <div className="ar-stain">
    <div className="clue-chips" role="group" aria-label={t("country.edit.area.tagAria")} style={{ maxHeight: 150, overflowY: "auto" }}>
      {mm.tags.map((t) => <button key={t.name} type="button" className={`fchip ${sel === t.name ? "on" : ""}`} aria-pressed={sel === t.name}
        onClick={() => setSel(t.name)}>{t.name}<span className="count">{t.count.toLocaleString(lang)}</span></button>)}
    </div>
    <details>
      <summary style={{ cursor: "pointer", fontSize: 13 }}>{t("country.edit.area.customize")}</summary>
      <ShapeControls params={params} onChange={setParams} />
    </details>
    <div className="ar-row">
      <span className="muted">
        {busy ? t("country.edit.area.drawing") : err ? err
          : sel ? t("country.edit.area.regionSet", { tag: sel })
            : mm.outside
              ? t("country.edit.area.mmSummaryOutside", { name: mm.name, count: (mm.total - mm.outside).toLocaleString(lang), outside: mm.outside.toLocaleString(lang) })
              : t("country.edit.area.mmSummary", { name: mm.name, count: (mm.total - mm.outside).toLocaleString(lang) })}
      </span>
      <button type="button" className="btn ghost" onClick={onClose}>{t("common.actions.close")}</button>
    </div>
  </div>;
}
