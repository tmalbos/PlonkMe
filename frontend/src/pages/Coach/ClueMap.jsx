import { useMemo, useState } from "react";
import { useI18n, useNamespace } from "../../lib/i18n.jsx";
import { useCountries } from "../Explore/country/countries.js";
import { fileUrl } from "../Explore/country/url.js";
import PolyMap from "../Technical/PolyMap.jsx";
import "../Technical/technical.css";

const COLORS = ["#ff7357", "#6cc0e5", "#cdbf93", "#3fb97a", "#b78cff", "#f2c14e"], BORDER = "#6cc0e5";

const feature = (geometry, properties) => ({ type: "Feature", geometry, properties: { tag: "", ...properties } });
const rings = (g) => (g.type === "Polygon" ? g.coordinates : g.type === "MultiPolygon" ? g.coordinates.flat() : []);
const positions = (c) => (typeof c[0] === "number" ? [c] : c.flatMap(positions));

/** A view with `at` in the middle and the whole area still in sight. */
function around([x, y], area) {
  const all = area ? positions(area.coordinates ?? area.geometries.map((g) => g.coordinates)) : [];
  const w = all.reduce((m, p) => Math.max(m, Math.abs(p[0] - x)), 0.5);
  const h = all.reduce((m, p) => Math.max(m, Math.abs(p[1] - y)), 0.5);
  return { w: x - w, e: x + w, s: y - h, n: y + h };
}

/** One map of the country for all of today's clues: where to guess for each one alone, or with another.
 *  Only the picked point shows its area. */
export default function ClueMap({ id, place, lessons }) {
  const { t } = useI18n();
  useNamespace("technical");
  const { idOf } = useCountries();
  const [picked, setPicked] = useState(null); // index of the point
  const pick = (i) => setPicked((now) => (now === i ? null : i));
  const points = useMemo(() => lessons.filter((l) => l.map).flatMap(({ clue, map }) => {
    const own = { image: clue.image, rev: clue.rev, name: clue.parts?.join(", ") };
    return [
      { at: map.point, area: map.area, seen: [own], label: [t("analysis.today.see"), own.name].filter(Boolean).join(": ") },
      ...map.cross.map((c) => ({ at: c.point, area: c.area, seen: [{ image: c.image, rev: c.rev, name: c.with }, own], label: [c.with, own.name].filter(Boolean).join(" + ") })),
    ];
  }).map((p, i) => ({ ...p, color: COLORS[i % COLORS.length], cc: lessons[0].clue.cc })), [lessons, t]);
  const features = useMemo(() => ({
    type: "FeatureCollection",
    features: [
      feature({ type: "MultiLineString", coordinates: rings(place.outline) }, { color: BORDER }),
      ...(points[picked]?.area ? [feature(points[picked].area, { color: points[picked].color })] : []),
      ...points.map((p, i) => feature({ type: "Point", coordinates: p.at }, { color: p.color, tag: p.label, i, r: i === picked ? 11 : 8 })),
    ],
  }), [place, points, picked]);
  const view = useMemo(() => (points[picked] ? around(points[picked].at, points[picked].area) : null), [points, picked]);
  if (!points.length) return null;

  return <section>
    <h3>{t("analysis.today.where")}</h3>
    <div className="day-map">
      <PolyMap features={features} fitKey={id} view={view} onPick={(p) => p?.i != null && pick(p.i)} />
      <ul>
        {points.map((p, n) => <li key={`${p.label}|${p.at}`}>
          <button type="button" aria-pressed={n === picked} title={p.label} onClick={() => pick(n)}>
            <i style={{ background: p.color }} />
            {p.seen.map((s, i) => <span key={i} style={{ display: "contents" }}>
              {i > 0 && <span className="muted">+</span>}
              {s.image ? <img src={fileUrl(idOf(p.cc), s.image, s.rev)} alt={s.name ?? ""} /> : <span>{s.name}</span>}
            </span>)}
            {p.seen.length === 1 && <span>{p.label}</span>}
          </button>
        </li>)}
      </ul>
    </div>
  </section>;
}
