import { useEffect, useMemo, useState } from "react";
import ErrorBox from "../../components/ErrorBox.jsx";
import { api, errorText } from "../../lib/api.js";
import { useI18n } from "../../lib/i18n.jsx";
import { download, svgToPng, toGeoJSON, toSVG, toTopoJSON } from "./export.js";
import FileDropPanel from "./FileDropPanel.jsx";
import PolyMap from "./PolyMap.jsx";
import ShapeControls, { SHAPE_DEFAULTS } from "./ShapeControls.jsx";
import "./technical.css";

const memo = {}; // survives leaving the page: the uploaded file lives on the server, this remembers which one

export default function Polygonizer() {
  const { t, lang } = useI18n();
  const [ds, setDs] = useState(memo.ds ?? null); // { token, name, total, tags, points }
  const [sel, setSel] = useState(memo.sel ?? []);
  const [params, setParams] = useState({ ...SHAPE_DEFAULTS, ...memo.params });
  const [colors, setColors] = useState(memo.colors ?? {}); // tag name -> custom colour
  const [search, setSearch] = useState("");
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [picker, setPicker] = useState(null); // { kind, countries, code } while the user picks a country for an image
  const [err, setErr] = useState("");
  memo.ds = ds; memo.sel = sel; memo.params = params; memo.colors = colors;

  const upload = async (file) => {
    if (!file) return;
    setLoading(true); setErr("");
    try {
      const r = await fetch("/api/technical/mapmaking", { method: "POST", body: file });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
      setDs(await r.json()); setSel([]); setRes(null); setColors({}); setPicker(null);
    } catch (e) { setErr(e.message); } finally { setLoading(false); }
  };

  // Recompute as soon as the selection or a parameter changes (server caches every tag/parameter combo).
  useEffect(() => {
    if (!ds || !sel.length) { setRes(null); setBusy(false); return undefined; }
    let stale = false;
    setBusy(true);
    const t = setTimeout(() => {
      api("/technical/polygonize", { method: "POST", body: { token: ds.token, tags: sel, ...params } })
        .then((r) => { if (!stale) { setRes({ ...r, key: sel.join("|") }); setErr(""); setBusy(false); } })
        .catch((e) => { if (!stale) { setErr(errorText(e)); setBusy(false); } });
    }, 200);
    return () => { stale = true; clearTimeout(t); };
  }, [ds, sel, params]);

  const colorOf = (t) => colors[t.name] ?? t.color;

  const recolor = (collection) => ({
    ...collection,
    features: collection.features.map((f) => ({ ...f, properties: { ...f.properties, color: colors[f.properties.tag] ?? f.properties.color } })),
  });

  const shown = useMemo(() => {
    const s = search.trim().toLowerCase();
    return (ds?.tags ?? []).filter((t) => !s || t.name.toLowerCase().includes(s));
  }, [ds, search]);

  const toggle = (n) => setSel((s) => (s.includes(n) ? s.filter((x) => x !== n) : [...s, n]));
  const fc = useMemo(() => (res?.geojson?.features.length ? recolor(res.geojson) : null), [res, colors]); // eslint-disable-line react-hooks/exhaustive-deps
  const base = (ds?.name ?? "map").replace(/[^\w-]+/g, "_") + "-polygons";

  // Images are drawn on top of their country. One country: used straight away. Several: the user picks.
  const exportImage = async (kind, code) => {
    const body = { token: ds.token, tags: sel, ...params };
    let c = code;
    if (!c) {
      const { countries } = await api("/technical/polygonize/base", { method: "POST", body });
      if (!countries.length) throw new Error(t("technical.polygonizer.noOutline"));
      if (countries.length > 1) { setPicker({ kind, countries, code: countries[0].code }); return; }
      c = countries[0].code;
    }
    setPicker(null);
    const { outline, borders, features } = await api("/technical/polygonize/base", { method: "POST", body: { ...body, code: c } });
    if (!features.features.length) throw new Error(t("technical.polygonizer.nothingInside"));
    const img = toSVG(recolor(features), { base: outline, borders });
    download(kind === "svg" ? new Blob([img.svg], { type: "image/svg+xml" }) : await svgToPng(img), `${base}-${c}.${kind}`);
  };

  const exportAs = async (kind, code) => {
    setExporting(true);
    try {
      if (kind === "geojson") download(new Blob([toGeoJSON(fc)], { type: "application/geo+json" }), `${base}.geojson`);
      else if (kind === "topojson") download(new Blob([toTopoJSON(fc)], { type: "application/json" }), `${base}.topojson`);
      else await exportImage(kind, code);
    } catch (e) { setErr(errorText(e)); } finally { setExporting(false); }
  };

  return <div className="tp">
    <div className="tp-side">
      <FileDropPanel title={t("technical.polygonizer.title")} accept=".json,application/json" loading={loading} upload={upload}
        value={ds?.name ?? ""} placeholder="C:\maps\mapmaking-export.json" />

      {ds && <>
        <h3>{t("technical.polygonizer.tags")} {sel.length > 0 && <span className="muted">{t("technical.polygonizer.selected", { n: sel.length })}</span>}</h3>
        <input type="search" aria-label={t("technical.polygonizer.search")} placeholder={t("technical.polygonizer.search")} value={search} onChange={(e) => setSearch(e.target.value)} />
        <div className="tp-row">
          <button type="button" className="btn ghost" onClick={() => setSel((s) => [...new Set([...s, ...shown.slice(0, 30).map((x) => x.name)])])}>{t("technical.polygonizer.addShown")}</button>
          <button type="button" className="btn ghost" disabled={!sel.length} onClick={() => setSel([])}>{t("common.actions.clear")}</button>
        </div>
        <div className="tp-tags">
          {shown.map((x) => <label className="tp-tag" key={x.name} title={x.name}>
            <input type="checkbox" checked={sel.includes(x.name)} onChange={() => toggle(x.name)} />
            <input type="color" aria-label={t("technical.polygonizer.colorOf", { name: x.name })} title={t("technical.polygonizer.changeColor")} value={colorOf(x)}
              onChange={(e) => setColors((c) => ({ ...c, [x.name]: e.target.value }))} />
            <span>{x.name}</span><span className="muted">{x.count.toLocaleString(lang)}</span>
          </label>)}
          {!shown.length && <p className="muted">{t("technical.polygonizer.noMatch")}</p>}
        </div>

        <h3>{t("technical.shared.shape")}</h3>
        <ShapeControls params={params} onChange={setParams} />

        <h3>{t("technical.shared.export")}</h3>
        <div className="tp-row">
          {[["geojson", "technical.export.geojson"], ["topojson", "technical.export.topojson"], ["svg", "technical.export.svg"], ["png", "technical.export.png"]].map(([k, l]) =>
            <button key={k} type="button" className="btn ghost" disabled={!fc || exporting} onClick={() => exportAs(k)}>{t(l)}</button>)}
        </div>
        {picker && <div className="tp-field">
          <label htmlFor="tp-country">{t("technical.polygonizer.pickCountry")}</label>
          <select id="tp-country" value={picker.code} onChange={(e) => setPicker((p) => ({ ...p, code: e.target.value }))}>
            {picker.countries.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
          </select>
          <div className="tp-row">
            <button type="button" className="btn" disabled={exporting} onClick={() => exportAs(picker.kind, picker.code)}>{t("technical.shared.export")}</button>
            <button type="button" className="btn ghost" onClick={() => setPicker(null)}>{t("common.actions.cancel")}</button>
          </div>
        </div>}
      </>}
    </div>

    <div className="tp-main">
      {err && <ErrorBox message={err} />}
      {res?.warning && <p className="muted">{res.warning}</p>}
      <PolyMap features={fc} fitKey={res?.key} />
      {busy && <div className="tp-stats muted">{t("technical.shared.computing")}</div>}
    </div>
  </div>;
}
