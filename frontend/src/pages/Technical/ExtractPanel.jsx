import { useEffect, useMemo, useState } from "react";
import ErrorBox from "../../components/ErrorBox.jsx";
import { api, errorText } from "../../lib/api.js";
import { useI18n } from "../../lib/i18n.jsx";
import { download } from "./export.js";
import { fetchGeometry } from "./GlMap.jsx";
import RuleFilters, { activeRules } from "./RuleFilters.jsx";

// Each kind of data is one shortcut: which part of the file to read, what it must have, and (optionally) one
// property whose values you tick. `suggest` = values offered even when the file sample doesn't show them.
export const PRESETS = [
  { id: "coast", label: "technical.modes.coast", layer: "coast", base: [{ key: "natural", values: ["coastline"] }], pick: null, fields: [] },
  { id: "roads", label: "technical.modes.roads", layer: "roads", fast: true, base: [],
    pick: { key: "highway", label: "technical.extract.pick.roads", defaults: ["motorway", "trunk", "primary", "secondary"], suggest: ["motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential"] },
    fields: ["name", "ref", "highway"] },
  { id: "rivers", label: "technical.modes.rivers", layer: "rivers", fast: true, numeric: true, base: [],
    pick: { key: "waterway", label: "technical.extract.pick.rivers", defaults: ["river"], suggest: ["river", "stream", "canal", "drain"] },
    fields: ["name", "waterway"] },
  { id: "water", label: "technical.modes.water", layer: "water", fast: true, numeric: true, base: [],
    pick: { key: "water", label: "technical.extract.pick.water", defaults: [], suggest: ["lake", "reservoir", "pond", "river"] },
    fields: ["name", "water"] },
  { id: "glaciers", label: "technical.modes.glaciers", layer: "multipolygons", base: [{ key: "natural", values: ["glacier"] }], pick: null, fields: ["name"] },
  { id: "parks", label: "technical.modes.parks", layer: "multipolygons", base: [{ key: "boundary", values: [] }],
    pick: { key: "boundary", label: "technical.extract.pick.parks", defaults: ["national_park"], suggest: ["national_park", "protected_area"] },
    fields: ["name", "boundary"] },
];

export const MODES = [
  { id: "admin", label: "technical.modes.admin" },
  ...PRESETS.map((p) => ({ id: p.id, label: p.label })),
  { id: "custom", label: "technical.modes.custom" },
];

const SHAPES = [["multipolygons", "technical.extract.shapes.areas"], ["lines", "technical.extract.shapes.lines"], ["points", "technical.extract.shapes.points"]];
const FEW = 12; // properties shown before "Show all"

const NONE = [];
const deleted = new Map(); // `${token}|${layer}` -> [ids of each deleted feature], kept while the app is open
const unions = new Map(); // same key -> [way ids of each union made by hand]

/** "austria-latest.osm.pbf" + roads -> "austria-roads" */
const defaultName = (file, mode) => `${file.replace(/(\.osm)?\.pbf$/i, "").replace(/-(latest|\d{6})$/i, "").toLowerCase()}-${mode === "coast" ? "coastline" : mode}`;

/** Everything below the mode picker for the non-admin kinds. Reports the map preview up through onView. */
export default function ExtractPanel({ ds, mode, onView }) {
  const { t, lang } = useI18n();
  const preset = PRESETS.find((p) => p.id === mode);
  const [shape, setShape] = useState("multipolygons");
  const [pickKey, setPickKey] = useState("");
  const [picked, setPicked] = useState([]);
  const [rules, setRules] = useState([]);
  const [fileName, setFileName] = useState(null); // null = follow the default
  const [, setEdits] = useState(0); // re-render when `deleted` or `unions` change
  const [fields, setFields] = useState([]);
  const [showAll, setShowAll] = useState(false);
  const [search, setSearch] = useState("");
  const [scan, setScan] = useState(null);
  const [scanning, setScanning] = useState(false);
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [err, setErr] = useState("");

  const layer = preset?.layer ?? shape;
  const key = preset ? preset.pick?.key ?? "" : pickKey;

  useEffect(() => {
    setPicked(preset?.pick?.defaults ?? []);
    setFields(preset?.fields ?? ["name"]);
    setPickKey(""); setShowAll(false); setSearch(""); setErr(""); setRules([]); setFileName(null);
  }, [mode]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    let stale = false;
    setScanning(true); setScan(null);
    api("/technical/osm/fields", { method: "POST", body: { token: ds.token, layer } })
      .then((r) => { if (!stale) { setScan(r); setScanning(false); } })
      .catch((e) => { if (!stale) { setErr(errorText(e)); setScanning(false); } });
    return () => { stale = true; };
  }, [ds.token, layer]);

  const filters = useMemo(() => {
    const f = (preset?.base ?? []).map((b) => ({ ...b }));
    if (key && picked.length) f.push({ key, values: picked });
    return f;
  }, [preset, key, picked]);
  const fast = !!preset?.fast;
  const applied = fast ? activeRules(rules) : [];
  const filtersKey = JSON.stringify([filters, applied]);
  const removedKey = `${ds.token}|${layer}`;
  const removed = deleted.get(removedKey) ?? NONE;
  const excluded = removed.flat();
  const setRemoved = (change) => { deleted.set(removedKey, change(deleted.get(removedKey) ?? [])); setEdits((n) => n + 1); };
  const merged = unions.get(removedKey) ?? NONE;
  const setMerged = (change) => { unions.set(removedKey, change(unions.get(removedKey) ?? [])); setEdits((n) => n + 1); };

  useEffect(() => {
    let stale = false;
    const abort = new AbortController();
    setBusy(true);
    const t = setTimeout(() => {
      const request = fast
        ? fetchGeometry({ token: ds.token, layer, filters, rules: applied, excluded, merged }, abort.signal)
        : api("/technical/osm/preview", { method: "POST", body: { token: ds.token, layer, filters, limit: 2000 } });
      request
        .then((r) => { if (stale || r.stale) return; setRes({ ...r, key: `${mode}|${layer}|${filtersKey}` }); setErr(""); setBusy(false); })
        .catch((e) => { if (!stale) { setErr(fast ? e.message : errorText(e)); setBusy(false); } });
    }, 400);
    return () => { stale = true; abort.abort(); clearTimeout(t); };
  }, [ds.token, mode, layer, filtersKey, removed, merged]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const onMerge = layer === "rivers" ? (ids) => setMerged((l) => [...l, ids]) : null;
    onView({ res, busy, token: ds.token, layer, fields, onDelete: (ids) => setRemoved((l) => [...l, ids]), onMerge });
  }, [res, busy, fields]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => onView(null), []); // eslint-disable-line react-hooks/exhaustive-deps

  const info = useMemo(() => new Map((scan?.fields ?? []).map((f) => [f.key, f])), [scan]);
  const options = useMemo(() => {
    const known = new Map(info.get(key)?.values ?? []);
    const names = [...new Set([...picked, ...(preset?.pick?.suggest ?? []), ...known.keys()])];
    return names.map((v) => [v, known.get(v)]);
  }, [info, key, picked, preset]);

  const allFields = useMemo(
    () => [...(scan?.fields ?? []).filter((f) => f.count > 0), ...fields.filter((k) => !info.get(k)?.count).map((k) => ({ key: k, count: 0 }))],
    [scan, fields, info],
  );
  const shownFields = useMemo(() => {
    const s = search.trim().toLowerCase();
    const list = allFields.filter((f) => !s || f.key.toLowerCase().includes(s));
    return showAll ? list : list.slice(0, FEW);
  }, [allFields, search, showAll]);

  const toggle = (set, v) => set((l) => (l.includes(v) ? l.filter((x) => x !== v) : [...l, v]));

  const suggestion = defaultName(ds.file.name, mode);
  const exportFile = async () => {
    setExporting(true); setErr("");
    try {
      const r = await fetch("/api/technical/osm/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: ds.token, layer, filters, rules: applied, excluded, merged, fields, name: mode }),
      });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
      const base = (fileName ?? "").trim().replace(/\.geojson$/i, "") || suggestion;
      download(await r.blob(), `${base}.geojson`);
    } catch (e) { setErr(e.message); } finally { setExporting(false); }
  };

  const pickTitle = preset ? preset.pick?.label : key;
  return <>
    {err && <ErrorBox message={err} />}

    {mode === "custom" && <>
      <div className="tp-field">
        <label htmlFor="ex-shape">{t("technical.shared.shape")}</label>
        <select id="ex-shape" value={shape} onChange={(e) => { setShape(e.target.value); setPickKey(""); setPicked([]); }}>
          {SHAPES.map(([k, l]) => <option key={k} value={k}>{t(l)}</option>)}
        </select>
      </div>
      <div className="tp-field">
        <label htmlFor="ex-key">{t("technical.extract.onlyWith")}</label>
        <select id="ex-key" value={pickKey} disabled={!scan} onChange={(e) => { setPickKey(e.target.value); setPicked([]); }}>
          <option value="">{scanning ? t("technical.extract.readingFile") : t("technical.extract.nothing")}</option>
          {(scan?.fields ?? []).filter((f) => f.values.length).map((f) => <option key={f.key} value={f.key}>{f.key} ({f.count.toLocaleString(lang)})</option>)}
        </select>
      </div>
    </>}

    {!!key && <>
      <h3>{t(pickTitle)}</h3>
      {scanning && !options.length ? <p className="muted">{t("technical.extract.readingFile")}</p> : <div className="tp-tags">
        {options.map(([v, n]) => <label className="tp-tag" key={v} title={v}>
          <input type="checkbox" checked={picked.includes(v)} onChange={() => toggle(setPicked, v)} />
          <span className="tp-dot" style={{ background: "transparent" }} />
          <span>{v}</span><span className="muted">{n ? n.toLocaleString(lang) : ""}</span>
        </label>)}
      </div>}
      {!picked.length && <p className="muted">{t("technical.extract.noneTicked")}</p>}
    </>}

    {fast && <RuleFilters rules={rules} onChange={setRules} fields={scan?.fields ?? []} numeric={!!preset.numeric} />}

    {fast && removed.length > 0 && <p className="muted">
      {t("technical.extract.deleted", { n: removed.length })}{" "}
      <button type="button" className="link-btn" onClick={() => setRemoved((l) => l.slice(0, -1))}>{t("technical.extract.undo")}</button>{" "}
      <button type="button" className="link-btn" onClick={() => setRemoved(() => [])}>{t("technical.extract.restore")}</button>
    </p>}

    {layer === "rivers" && merged.length > 0 && <p className="muted">
      {t("technical.extract.unions", { n: merged.length })}{" "}
      <button type="button" className="link-btn" onClick={() => setMerged((l) => l.slice(0, -1))}>{t("technical.extract.undo")}</button>{" "}
      <button type="button" className="link-btn" onClick={() => setMerged(() => [])}>{t("technical.extract.splitAll")}</button>
    </p>}

    <h3>{t("technical.extract.properties")}</h3>
    {showAll && <input type="search" aria-label={t("technical.extract.searchProperties")} placeholder={t("technical.extract.searchProperties")} value={search} onChange={(e) => setSearch(e.target.value)} />}
    <div className="tp-tags">
      {shownFields.map((f) => <label className="tp-tag" key={f.key} title={f.key}>
        <input type="checkbox" checked={fields.includes(f.key)} onChange={() => toggle(setFields, f.key)} />
        <span className="tp-dot" style={{ background: "transparent" }} />
        <span>{f.key}</span><span className="muted">{f.count ? f.count.toLocaleString(lang) : ""}</span>
      </label>)}
      {!shownFields.length && <p className="muted">{scanning ? t("technical.extract.readingFile") : t("technical.extract.noProperties")}</p>}
    </div>
    {allFields.length > FEW && <button type="button" className="link-btn" onClick={() => setShowAll((v) => !v)}>{showAll ? t("technical.extract.showFewer") : t("technical.extract.showAll", { n: allFields.length })}</button>}
    {scan?.partial && <p className="muted">{t("technical.extract.sampled", { n: scan.sampled.toLocaleString(lang) })}</p>}

    <h3>{t("technical.shared.export")}</h3>
    <div className="tp-field">
      <label htmlFor="ex-file">{t("technical.exportDialog.fileName")}</label>
      <span className="tp-suffix">
        <input id="ex-file" value={fileName ?? suggestion} onChange={(e) => setFileName(e.target.value)} />
        <span className="muted">.geojson</span>
      </span>
    </div>
    <button type="button" className="btn ghost" disabled={exporting} onClick={exportFile}>{exporting ? t("technical.shared.building") : "GeoJSON"}</button>
  </>;
}
