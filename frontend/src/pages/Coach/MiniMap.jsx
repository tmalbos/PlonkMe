/** A country drawn small: an area and where to guess when the clue is seen. Opens the point in a map. */

const polygons = (g) => (!g ? [] : g.type === "Polygon" ? [g.coordinates]
  : g.type === "MultiPolygon" ? g.coordinates : (g.geometries ?? []).flatMap(polygons));

// Far islands would shrink the country to a dot: frame its bigger pieces.
function frame(outline, point) {
  const boxes = polygons(outline).map((rings) => {
    const xs = rings[0].map((p) => p[0]);
    const ys = rings[0].map((p) => p[1]);
    return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
  });
  const size = (b) => (b[2] - b[0]) * (b[3] - b[1]);
  const biggest = Math.max(...boxes.map(size));
  const main = [...boxes.filter((b) => size(b) >= biggest * 0.05), [...point, ...point]];
  return [0, 1, 2, 3].map((i) => (i < 2 ? Math.min : Math.max)(...main.map((b) => b[i])));
}

export default function MiniMap({ outline, area, point, caption }) {
  const [west, south, east, north] = frame(outline, point);
  const k = Math.cos((((south + north) / 2) * Math.PI) / 180);
  const x = (lon) => (lon - west) * k;
  const y = (lat) => north - lat;
  const width = x(east);
  const height = y(south);
  const pad = Math.max(width, height) * 0.05;
  const path = (g) => polygons(g).flat().map((ring) => `M${ring.map(([lon, lat]) => `${x(lon).toFixed(2)},${y(lat).toFixed(2)}`).join("L")}Z`).join("");

  return <figure className="mini-map">
    <a href={`https://www.google.com/maps?q=${point[1]},${point[0]}`} target="_blank" rel="noreferrer">
      <svg viewBox={`${-pad} ${-pad} ${width + 2 * pad} ${height + 2 * pad}`} role="img" aria-label={caption}>
        <path className="land" d={path(outline)} />
        {area && <path className="area" d={path(area)} />}
        <circle cx={x(point[0])} cy={y(point[1])} r={Math.max(width, height) * 0.03} />
      </svg>
    </a>
    <figcaption>{caption}</figcaption>
  </figure>;
}
