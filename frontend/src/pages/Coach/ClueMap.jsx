import { useMemo } from "react";
import { useI18n, useNamespace } from "../../lib/i18n.jsx";
import { useCountries } from "../Explore/country/countries.js";
import { fileUrl } from "../Explore/country/url.js";
import PolyMap from "../Technical/PolyMap.jsx";
import "../Technical/technical.css";

const COLORS = ["#ff7357", "#6cc0e5", "#cdbf93", "#3fb97a", "#b78cff", "#f2c14e"], AREA = "#2d7ea3", BORDER = "#6cc0e5";

const feature = (geometry, properties) => ({ type: "Feature", geometry, properties: { tag: "", ...properties } });
const rings = (g) => (g.type === "Polygon" ? g.coordinates : g.type === "MultiPolygon" ? g.coordinates.flat() : []);

/** One map of the country for all of today's clues: where to guess for each one alone, or with another. */
export default function ClueMap({ id, place, lessons }) {
  const { t } = useI18n();
  useNamespace("technical");
  const { idOf } = useCountries();
  const points = useMemo(() => lessons.filter((l) => l.map).flatMap(({ clue, map }) => {
    const own = { image: clue.image, rev: clue.rev, name: clue.parts?.join(", ") };
    return [
      { at: map.point, seen: [own], label: [t("analysis.today.see"), own.name].filter(Boolean).join(": ") },
      ...map.cross.map((c) => ({ at: c.point, seen: [{ image: c.image, rev: c.rev, name: c.with }, own], label: [c.with, own.name].filter(Boolean).join(" + ") })),
    ];
  }).map((p, i) => ({ ...p, color: COLORS[i % COLORS.length], cc: lessons[0].clue.cc })), [lessons, t]);
  const features = useMemo(() => ({
    type: "FeatureCollection",
    features: [
      feature({ type: "MultiLineString", coordinates: rings(place.outline) }, { color: BORDER }),
      ...lessons.filter((l) => l.map?.area).map((l) => feature(l.map.area, { color: AREA })),
      ...points.map((p) => feature({ type: "Point", coordinates: p.at }, { color: p.color, tag: p.label, r: 8 })),
    ],
  }), [place, lessons, points]);
  if (!points.length) return null;

  return <section>
    <h3>{t("analysis.today.where")}</h3>
    <div className="day-map">
      <PolyMap features={features} fitKey={id} />
      <ul>
        {points.map((p) => <li key={`${p.label}|${p.at}`}>
          <a href={`https://www.google.com/maps?q=${p.at[1]},${p.at[0]}`} target="_blank" rel="noreferrer" title={p.label}>
            <i style={{ background: p.color }} />
            {p.seen.map((s, i) => <span key={i} style={{ display: "contents" }}>
              {i > 0 && <span className="muted">+</span>}
              {s.image ? <img src={fileUrl(idOf(p.cc), s.image, s.rev)} alt={s.name ?? ""} /> : <span>{s.name}</span>}
            </span>)}
            {p.seen.length === 1 && <span>{p.label}</span>}
          </a>
        </li>)}
      </ul>
    </div>
  </section>;
}
