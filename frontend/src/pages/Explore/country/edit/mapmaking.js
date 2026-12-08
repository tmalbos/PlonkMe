// A .json dropped into a slot may be a mapmaking.app export: the server tells them apart.
/** The export read for country `cc`, or null when the file is a normal GeoJSON ({ file } | { path }). */
export async function loadMapmaking(cc, { file, path }) {
  const qs = file ? "" : `?path=${encodeURIComponent(String(path ?? "").trim().replace(/^"|"$/g, ""))}`;
  const r = await fetch(`/api/technical/mapmaking/country/${cc.toUpperCase()}${qs}`, file ? { method: "POST", body: file } : { method: "POST" });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  const d = await r.json();
  return d.mapmaking ? d : null;
}
