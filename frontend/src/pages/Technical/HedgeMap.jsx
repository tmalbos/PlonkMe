import { useEffect, useMemo, useRef, useState } from "react";
import ErrorBox from "../../components/ErrorBox.jsx";
import { useI18n } from "../../lib/i18n.jsx";
import { download, toGeoJSON } from "./export.js";
import FileDropPanel from "./FileDropPanel.jsx";
import PointMap from "./PointMap.jsx";
import PolyMap from "./PolyMap.jsx";
import "./technical.css";

export default function HedgeMap() {
  const { t } = useI18n();
  const uploading = useRef(false);
  const [collection, setCollection] = useState(null);
  const [loading, setLoading] = useState(false);
  const [fileName, setFileName] = useState("");
  const [error, setError] = useState("");
  const [selected, setSelected] = useState([]);
  const [combined, setCombined] = useState(null);
  const [search, setSearch] = useState("");

  const [target, setTarget] = useState("4000");
  const [areas, setAreas] = useState(null);
  const run = useRef(null);

  useEffect(() => () => run.current?.abort(), []);

  const closeAreas = () => {
    run.current?.abort();
    setAreas(null);
  };

  const divide = async () => {
    run.current?.abort();
    const controller = new AbortController();
    run.current = controller;
    const countries = collection.features.map((f) => f.properties.code);
    let features = [];
    setError("");
    setAreas({ features, done: 0, total: countries.length, controller });
    let next = 0;
    let done = 0;
    const worker = async () => {
      while (next < countries.length && !controller.signal.aborted) {
        const i = next++;
        const response = await fetch("/api/technical/hedges/areas", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ code: countries[i], target: Number(target) }),
          signal: controller.signal,
        });
        const body = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : response.statusText);
        features = features.concat(body.features.map((f) => ({
          ...f,
          properties: {
            ...f.properties,
            color: `hsl(${Math.round((i + f.properties.index) * 137.5) % 360}, 65%, 55%)`,
            tag: t("technical.hedges.score", { name: f.properties.name, score: f.properties.mean_score.toLocaleString() }),
          },
        })));
        setAreas({ features, done: ++done, total: countries.length, controller });
      }
    };
    try {
      // Browsers allow 6 connections per host.
      await Promise.all(Array.from({ length: Math.min(6, navigator.hardwareConcurrency || 4) }, worker));
    } catch (e) {
      if (!controller.signal.aborted) setError(e.message);
      controller.abort();
    }
  };

  useEffect(() => {
    setCombined(null);
    setError("");
    if (selected.length < 2) return undefined;
    const controller = new AbortController();
    (async () => {
      try {
        const response = await fetch("/api/technical/hedges/combine", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ codes: selected }),
          signal: controller.signal,
        });
        const body = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(body.detail || response.statusText);
        setCombined(body);
      } catch (e) {
        if (!controller.signal.aborted) setError(e.message);
      }
    })();
    return () => controller.abort();
  }, [selected]);

  const shown = useMemo(() => (combined ? [combined] : collection?.features), [collection, combined]);

  const toggle = (code) => setSelected((codes) =>
    codes.includes(code) ? codes.filter((c) => c !== code) : [...codes, code]);

  const points = useMemo(() => {
    if (!shown) return null;
    const features = shown;
    const ids = features.map((_, i) => i).sort((a, b) =>
      features[a].geometry.coordinates[0] - features[b].geometry.coordinates[0]);
    return {
      n: ids.length,
      ids,
      lon: ids.map((id) => features[id].geometry.coordinates[0]),
      lat: ids.map((id) => features[id].geometry.coordinates[1]),
    };
  }, [shown]);

  const upload = async (file) => {
    if (!file || uploading.current) return;
    uploading.current = true;
    setLoading(true);
    setError("");
    try {
      const response = await fetch(`/api/technical/hedges/upload?filename=${encodeURIComponent(file.name)}`,
        { method: "POST", body: file });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || response.statusText);
      }
      setCollection(await response.json());
      setSelected([]);
      closeAreas();
      setFileName(file.name);
    } catch (e) {
      setError(e.message);
    } finally {
      uploading.current = false;
      setLoading(false);
    }
  };

  const describe = (id) => {
    const { name, mean_score } = shown[id].properties;
    return t("technical.hedges.score", { name, score: mean_score.toLocaleString(undefined, { maximumFractionDigits: 1 }) });
  };

  return <div className="tp">
    <div className="tp-side">
      <FileDropPanel title={t("technical.hedges.fileTitle")} accept=".pmtiles" loading={loading} upload={upload}
        value={fileName} placeholder="C:\maps\street-view-coverage.pmtiles" />
      {points && <>
        <p className="muted" role="status">{combined ? describe(0)
          : selected.length > 1 && !error ? t("technical.hedges.calculating")
          : t("technical.hedges.count", { n: points.n.toLocaleString() })}</p>
        <button type="button" className="btn ghost" disabled={!points.n || loading}
          onClick={() => download(new Blob([toGeoJSON(collection)], { type: "application/geo+json" }), "hedges.geojson")}>
          {t("technical.export.points")}
        </button>
        <h3>{t("technical.hedges.target")}</h3>
        <div className="tp-row">
          <input type="number" min="1" max="4900" value={target} aria-label={t("technical.hedges.target")}
            onChange={(e) => setTarget(e.target.value)} />
          <button type="button" className="btn ghost" disabled={!(target > 0 && target <= 4900) || loading} onClick={divide}>
            {t("technical.hedges.divide")}
          </button>
        </div>
        {areas && <>
          <p className="muted" role="status">
            {t("technical.hedges.progress", { done: areas.done, total: areas.total, n: (areas.features.length / 2).toLocaleString() })}
          </p>
          <button type="button" className="link-btn" onClick={closeAreas}>{t("technical.hedges.back")}</button>
        </>}
        <h3>{t("technical.hedges.combine")}</h3>
        <input type="search" value={search} aria-label={t("technical.hedges.search")}
          placeholder={t("technical.hedges.search")} onChange={(e) => setSearch(e.target.value)} />
        {selected.length > 0 && <button type="button" className="link-btn" onClick={() => setSelected([])}>
          {t("technical.hedges.clear")}
        </button>}
        <div className="tp-tags">
          {collection.features.map((f) => f.properties)
            .filter((p) => p.name.toLowerCase().includes(search.trim().toLowerCase()))
            .map((p) => <label className="tp-chk" key={p.code}>
              <input type="checkbox" checked={selected.includes(p.code)} onChange={() => toggle(p.code)} />{p.name}
            </label>)}
        </div>
      </>}
    </div>
    <div className="tp-main">
      {error && <ErrorBox message={error} />}
      {areas
        ? <PolyMap features={{ type: "FeatureCollection", features: areas.features }}
          fitKey={areas.done === areas.total ? areas.controller : null} />
        : <PointMap points={points} fitKey={collection} describe={describe} ariaLabel={t("technical.hedges.mapAria")} />}
    </div>
  </div>;
}
