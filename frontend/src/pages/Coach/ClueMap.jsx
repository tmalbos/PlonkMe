import { useMemo } from "react";
import { useI18n, useNamespace } from "../../lib/i18n.jsx";
import PolyMap from "../Technical/PolyMap.jsx";
import "../Technical/technical.css";

const SEE = "#ff7357", ALSO = "#cdbf93", NONE = "#8b98a8", AREA = "#2d7ea3", BORDER = "#6cc0e5";

const feature = (geometry, color, tag = "") => ({ type: "Feature", geometry, properties: { color, tag } });
const dot = (coordinates, color, tag) => feature({ type: "Point", coordinates }, color, tag);
const rings = (g) => (g.type === "Polygon" ? g.coordinates : g.type === "MultiPolygon" ? g.coordinates.flat() : []);

/** The country's map under a clue: the clue's area and only the points to guess. */
export default function ClueMap({ id, place, map }) {
  const { t } = useI18n();
  useNamespace("technical");
  const points = useMemo(() => [
    { color: SEE, label: t("analysis.today.see"), at: map.point },
    ...map.cross.map((c) => ({ color: ALSO, label: t("analysis.today.also", { name: c.with }), at: c.point })),
    { color: NONE, label: t("analysis.today.nothing"), at: place.point },
  ], [map, place, t]);
  const features = useMemo(() => ({
    type: "FeatureCollection",
    features: [
      feature({ type: "MultiLineString", coordinates: rings(place.outline) }, BORDER),
      ...(map.area ? [feature(map.area, AREA)] : []),
      ...[...points].reverse().map((p) => dot(p.at, p.color, p.label)),
    ],
  }), [place, map, points]);

  return <div className="clue-map">
    <PolyMap features={features} fitKey={id} />
    <ul>
      {points.map((p) => <li key={p.label}>
        <span style={{ background: p.color }} />
        <a href={`https://www.google.com/maps?q=${p.at[1]},${p.at[0]}`} target="_blank" rel="noreferrer">{p.label}</a>
      </li>)}
    </ul>
  </div>;
}
