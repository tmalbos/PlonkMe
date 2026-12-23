import { useMemo, useRef, useState } from "react";
import ErrorBox from "../../components/ErrorBox.jsx";
import StatusIcon from "../../components/StatusIcon.jsx";
import { useI18n } from "../../lib/i18n.jsx";
import { download, toGeoJSON } from "./export.js";
import PointMap from "./PointMap.jsx";
import "./technical.css";

export default function HedgeMap() {
  const { t } = useI18n();
  const picker = useRef(null);
  const uploading = useRef(false);
  const [collection, setCollection] = useState(null);
  const [loading, setLoading] = useState(false);
  const [over, setOver] = useState(false);
  const [error, setError] = useState("");

  const points = useMemo(() => {
    if (!collection) return null;
    const features = collection.features;
    const ids = features.map((_, i) => i).sort((a, b) =>
      features[a].geometry.coordinates[0] - features[b].geometry.coordinates[0]);
    return {
      n: ids.length,
      ids,
      lon: ids.map((id) => features[id].geometry.coordinates[0]),
      lat: ids.map((id) => features[id].geometry.coordinates[1]),
    };
  }, [collection]);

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
    } catch (e) {
      setError(e.message);
    } finally {
      uploading.current = false;
      setLoading(false);
    }
  };

  const describe = (id) => {
    const { name, mean_score } = collection.features[id].properties;
    return t("technical.hedges.score", { name, score: mean_score.toLocaleString(undefined, { maximumFractionDigits: 1 }) });
  };

  return <div className="tp">
    <div className="tp-side">
      <div className={`tp-drop ${over ? "over" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setOver(!loading); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); upload(e.dataTransfer.files[0]); }}>
        <h3>{t("technical.hedges.fileTitle")}</h3>
        <button type="button" className="btn ghost" disabled={loading} onClick={() => picker.current?.click()}>
          {t(loading ? "technical.shared.opening" : "technical.shared.open")}
        </button>
        <input ref={picker} type="file" accept=".pmtiles" hidden onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = "";
          upload(file);
        }} />
        {loading && <span className="muted" role="status"><StatusIcon kind="wait" />{t("technical.fileDrop.openingStatus")}</span>}
      </div>
      {points && <>
        <p className="muted" role="status">{t("technical.hedges.count", { n: points.n.toLocaleString() })}</p>
        <button type="button" className="btn ghost" disabled={!points.n || loading}
          onClick={() => download(new Blob([toGeoJSON(collection)], { type: "application/geo+json" }), "hedges.geojson")}>
          {t("technical.export.points")}
        </button>
      </>}
    </div>
    <div className="tp-main">
      {error && <ErrorBox message={error} />}
      <PointMap points={points} fitKey={collection} describe={describe} ariaLabel={t("technical.hedges.mapAria")} />
    </div>
  </div>;
}
