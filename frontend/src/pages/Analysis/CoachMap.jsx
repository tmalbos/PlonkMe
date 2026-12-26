import { useMemo, useState } from "react";
import { useI18n, useNamespace } from "../../lib/i18n.jsx";
import PolyMap from "../Technical/PolyMap.jsx";
import "../Technical/technical.css";

/** Where to guess for each clue seen. Picking a row (or a point) shows the area it applies to. */
export default function CoachMap({ code, map }) {
  const { t } = useI18n();
  useNamespace("technical");
  const [picked, setPicked] = useState(null);

  const features = useMemo(() => ({
    type: "FeatureCollection",
    features: [map.outline, ...map.areas.filter((a) => a.properties.tag === picked), ...map.points],
  }), [map, picked]);

  return <div className="coach-map">
    <p className="muted conf-title">{t("analysis.coach.mapTitle")}</p>
    <PolyMap features={features} fitKey={code} selected={picked} onPick={(props) => setPicked(props?.tag || null)} />
    <ul className="coach-hedges">
      {map.hedges.map((h) => <li key={h.tag}>
        <button type="button" aria-pressed={h.tag === picked} onClick={() => setPicked(h.tag === picked ? null : h.tag)}>
          <span className="coach-dot" style={{ background: h.color }} />
          <span>{h.tag}{h.known && ` · ${t("analysis.coach.known")}`}</span>
        </button>
        <a className="muted" href={`https://www.google.com/maps?q=${h.lat},${h.lon}`} target="_blank" rel="noreferrer">
          {h.lat.toFixed(2)}, {h.lon.toFixed(2)}
        </a>
      </li>)}
    </ul>
  </div>;
}
