import { useEffect, useState } from "react";

/** The polygons that a map-only file of lines / points stands for at a size (a GeoJSON like a saved polygons file's, with names and
 *  colors), read from `url`; null until it arrives or when `url` is null. Asked after a short pause so dragging the slider is cheap. */
export default function useWidened(url) {
  const [geo, setGeo] = useState(null);
  useEffect(() => {
    if (!url) { setGeo(null); return undefined; }
    let off = false;
    const timer = setTimeout(() => {
      fetch(url)
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.statusText))))
        .then((g) => !off && setGeo(g))
        .catch(() => {});
    }, 120);
    return () => { off = true; clearTimeout(timer); };
  }, [url]);
  return geo;
}
