// Reading a stained map: the stains of a stain-tool result, their polygons, and the shade each colour gets.

// A short low buzz for "that isn't allowed".
export function beep() {
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    const ac = new Ctx();
    const osc = ac.createOscillator();
    const gain = ac.createGain();
    osc.type = "square";
    osc.frequency.value = 160;
    gain.gain.value = 0.03;
    osc.connect(gain);
    gain.connect(ac.destination);
    osc.onended = () => ac.close();
    osc.start();
    osc.stop(ac.currentTime + 0.12);
  } catch { /* no audio available */ }
}

// The clue map draws one hue, lighter for rarer tones. Rank the stains by how light they are found in the
// picture, so two stains of different intensity become the main tone and its lighter equivalent.
export const lum = (hex) => {
  const m = /^#?([0-9a-f]{6})$/i.exec(String(hex ?? ""));
  if (!m) return 0;
  const n = parseInt(m[1], 16);
  return 0.299 * ((n >> 16) & 255) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255);
};
export const withShades = (feats) => {
  const order = feats.map((f, i) => [i, lum(f.properties?.hex ?? f.properties?.color)])
    .sort((a, b) => a[1] - b[1] || a[0] - b[0]);
  const shades = new Array(feats.length);
  order.forEach(([i], rank) => { shades[i] = Math.min(3, rank); });
  return feats.map((f, i) => ({ ...f, properties: { ...f.properties, shade: shades[i] } }));
};

// The stains of a stain-tool result (everything but the base map): one feature per colour.
export const stainsOf = (res) => (res?.geojson?.features ?? []).filter((f) => !f.properties?.base);

// Every single area of every stain, as its own switchable part. A stain (colour) with several areas
// becomes several parts: `id` is unique per area, `tag` is the colour it belongs to (it decides the shade).
// An area cut into islands by the coast stays one part: `groups` says how many polygons each area has.
export const partsOf = (res) => stainsOf(res).flatMap((f) => {
  const g = f.geometry;
  const polys = g?.type === "MultiPolygon" ? g.coordinates : g?.type === "Polygon" ? [g.coordinates] : [];
  const tag = f.properties.tag;
  let at = 0;
  const areas = (f.properties.groups ?? polys.map(() => 1)).map((n) => polys.slice(at, (at += n)));
  return areas.map((area, i) => ({
    id: `${tag}#${i + 1}`,
    tag,
    hex: f.properties.hex ?? f.properties.color,
    label: areas.length > 1 ? `${tag} · part ${i + 1} of ${areas.length}` : tag,
    geometry: area.length > 1 ? { type: "MultiPolygon", coordinates: area, grouped: true } : { type: "Polygon", coordinates: area[0] },
  }));
});

// Shade per colour, ranked among the colours that still have at least one part switched on.
export const shadesOf = (parts, off) => {
  const hexOf = new Map();
  for (const p of parts) if (!off.includes(p.id) && !hexOf.has(p.tag)) hexOf.set(p.tag, p.hex);
  const tags = [...hexOf.keys()];
  const shaded = withShades(tags.map((t) => ({ properties: { hex: hexOf.get(t) } })));
  return new Map(tags.map((t, i) => [t, shaded[i].properties.shade]));
};
