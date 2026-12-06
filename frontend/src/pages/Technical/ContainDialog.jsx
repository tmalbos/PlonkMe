import { useEffect, useMemo, useState } from "react";
import ErrorBox from "../../components/ErrorBox.jsx";
import { errorText } from "../../lib/api.js";
import { suggestAdm } from "./ExportDialog.jsx";

/** Points import: for each level with unnamed polygons, which coarser level holds the Voronoi cells of its points.
 *  levels = OSM levels to fill; info = [{ level, count }] of the country. onConfirm({ level: containing level | null }, name field | "") must throw on failure. */
export default function ContainDialog({ levels, info, fields = [], onClose, onConfirm }) {
  const suggested = useMemo(() => suggestAdm(info), [info]);
  const [chosen, setChosen] = useState({});
  const [nameField, setNameField] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape" && !busy) { e.stopPropagation(); e.preventDefault(); onClose(); } };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [busy, onClose]);

  // Same rule as the export: the level suggested as the previous ADM number, the one with the most polygons.
  const best = (level) => {
    let top = null;
    for (const l of info) if (suggested[l.level] === (suggested[level] ?? 0) - 1 && (!top || l.count > top.count)) top = l;
    return top ? String(top.level) : "";
  };
  const valueOf = (l) => chosen[l] ?? best(l);

  const submit = async () => {
    setBusy(true); setErr("");
    try { await onConfirm(Object.fromEntries(levels.map((l) => [l, valueOf(l) === "" ? null : Number(valueOf(l))])), nameField); }
    catch (e) { setErr(errorText(e)); setBusy(false); }
  };

  return <div className="confirm-back" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
    <div className="confirm" role="dialog" aria-modal="true" aria-label="Place the points" style={{ width: "min(520px, 100%)", maxHeight: "90vh", overflowY: "auto" }}>
      <h3>Place the points</h3>
      <p className="muted">Each point grows (Voronoi) only inside the unnamed part of the polygon that holds it. Pick which level those polygons come from.</p>
      {levels.map((l) => <div className="tp-field" key={l}>
        <label htmlFor={`contain-${l}`}>Level {l} points are held by</label>
        <select id={`contain-${l}`} value={valueOf(l)} onChange={(e) => setChosen((c) => ({ ...c, [l]: e.target.value }))}>
          <option value="">Nothing (the whole unnamed area)</option>
          {info.filter((x) => x.level < l).map((x) => <option key={x.level} value={String(x.level)}>Level {x.level} · {x.count.toLocaleString()}</option>)}
        </select>
      </div>)}
      <div className="tp-field">
        <label htmlFor="contain-name">Name the polygons with</label>
        <select id="contain-name" value={nameField} onChange={(e) => setNameField(e.target.value)}>
          <option value="">Point numbers (point_X)</option>
          {fields.map((f) => <option key={f} value={f}>{f}</option>)}
        </select>
      </div>
      {err && <ErrorBox message={err} />}
      <div className="confirm-actions">
        <button type="button" className="btn ghost" disabled={busy} onClick={onClose}>Cancel</button>
        <button type="button" className="btn" disabled={busy} onClick={submit}>{busy ? "Placing…" : "Place points"}</button>
      </div>
    </div>
  </div>;
}
