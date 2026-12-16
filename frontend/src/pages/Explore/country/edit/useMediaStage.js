import { translateError } from "../../../../lib/api.js";
import { useEffect, useState } from "react";
import { streetViewAvailable } from "../../../../lib/mapProviders.js";
import { discardStaged, stageFile, stagePath } from "./imageTools.js";
import { kindOfFile, kindOfName, resolveStreetView, streetViewShot } from "./mediaKinds.js";
import { loadMapmaking } from "./mapmaking.js";

export const GEOM_FIELDS = ["polygons", "lines", "points"];
export const geoKindOf = (c) => (c ? GEOM_FIELDS.find((k) => c[k]) : undefined);
// A geometry upload says polygons / lines / points; the editor calls all of them "geometry".
const uiKind = (k) => (GEOM_FIELDS.includes(k) ? "geometry" : k);

const initialMedia = (c) => {
  if (!c) return { kind: null, upload: null };
  if (c.image) return { kind: "image", upload: null };
  if (c.svg) return { kind: "svg", upload: null };
  if (c.csv) return { kind: "csv", upload: null };
  return geoKindOf(c) ? { kind: "geometry", upload: null } : { kind: null, upload: null };
};
const initialArea = (c) => {
  if (!c || !c.image) return { kind: null, upload: null };
  if (c.svg) return { kind: "svg", upload: null };
  if (c.csv) return { kind: "csv", upload: null };
  return geoKindOf(c) ? { kind: "geometry", upload: null } : { kind: null, upload: null };
};

/** The media slot and the region slot of the editor: what is staged, what is busy, and the handlers that swap them. */
export default function useMediaStage({ cc, clue, prefill }) {
  // The media slot: an image (handled by ClueImage), or an SVG / CSV / geometry staged here.
  const [media, setMedia] = useState(() => initialMedia(clue));
  // The region of a photo: required whenever the media is an image (same SVG / CSV / geometry kinds).
  const [area, setArea] = useState(() => initialArea(clue));
  const [incoming, setIncoming] = useState(prefill?.image ?? null); // a staged image to hand to ClueImage
  const [imageGone, setImageGone] = useState(false);
  const [noRegion, setNoRegion] = useState(false); // import: the photo was dropped, so the second (region) box is gone too
  const [mediaErr, setMediaErr] = useState(prefill?.mediaError ?? "");
  const [mediaBusy, setMediaBusy] = useState(false);
  const [stagedKind] = useState(() => ({ media: initialMedia(clue).kind, area: initialArea(clue).kind }));
  const [mm, setMm] = useState(null); // a mapmaking export waiting for a tag: it becomes the clue's geometry

  // Anything pasted into the media slot ends up here, except plain images (ClueImage edits those itself).
  const stageInput = async (input) => {
    const raw = input.file ? "" : String(input.path ?? input.text ?? "").trim().replace(/^"|"$/g, "");
    // Short links (maps.app.goo.gl) are followed by the backend; this throws if one can't be opened.
    const link = input.file ? null : await resolveStreetView(raw);
    if (link) {
      if (!streetViewAvailable()) throw new Error(translateError("country.edit.image.streetViewUnavailable", "Street View isn't available with the current map source. Pick one in Settings."));
      const up = await stageFile(await streetViewShot(link));
      return { ...up, kind: "image" };
    }
    const kind = input.file ? kindOfFile(input.file) : kindOfName(raw);
    if (!kind) throw new Error(translateError("country.edit.image.unsupportedFile", "That file isn't an image, SVG, CSV or geometry file."));
    // A .json may be a mapmaking.app export: it needs a tag picked before it can be staged (see `mm`).
    if (/\.json$/i.test(input.file ? input.file.name : raw)) {
      const data = await loadMapmaking(cc, { file: input.file, path: raw });
      if (data) return { kind: "mapmaking", mm: data };
    }
    const endpoint = kind === "geometry" ? "geometry" : kind;
    const areasOf = kind === "csv" || (kind === "geometry" && input.named) ? cc : undefined; // a CSV becomes named, colored areas; a geometry in the main box is clipped to the country
    const up = input.file ? await stageFile(input.file, endpoint, areasOf, input.named) : await stagePath(raw, endpoint, areasOf, input.named);
    return { ...up, kind: up.kind ?? kind };
  };

  const takeMedia = async (input, { quiet = false } = {}) => {
    setMediaErr(""); setMediaBusy(true);
    try {
      setMm(null);
      const up = await stageInput({ ...input, named: true });
      if (up.kind === "mapmaking") { setMm(up.mm); return true; }
      if (up.kind === "image") {
        setIncoming(up);
        setImageGone(false);
        setMedia({ kind: "image", upload: null });
      } else {
        discardStaged(media.upload?.token);
        // A file that already shows the region needs no second component.
        if (area.upload) { discardStaged(area.upload.token); setArea({ kind: null, upload: null }); }
        setMedia({ kind: uiKind(up.kind), upload: up });
      }
    } catch (e) { if (!quiet) setMediaErr(e.message); return false; } finally { if (!quiet) setMediaBusy(false); }
    return true;
  };

  const takeArea = (up) => {
    discardStaged(area.upload?.token);
    setArea(up ? { kind: uiKind(up.kind), upload: up } : { kind: null, upload: null });
  };

  const takeDrawn = (up) => {
    discardStaged(media.upload?.token);
    if (area.upload) { discardStaged(area.upload.token); setArea({ kind: null, upload: null }); }
    setMedia(up ? { kind: "geometry", upload: up } : { kind: null, upload: null });
  };

  // Imported regional clue: the Street View picture goes into the media slot as soon as the editor opens;
  // if it can't be loaded, the clue's Plonkit picture takes its place.
  useEffect(() => {
    if (!prefill?.mediaText) return;
    (async () => {
      try {
        const ok = await takeMedia({ text: prefill.mediaText }, { quiet: !!prefill?.fallbackImage });
        if (ok || !prefill?.fallbackImage) return;
        const file = await prefill.fallbackImage();
        if (file) await takeMedia({ file });
      } catch (e) {
        setMediaErr(e.message);
      } finally {
        setMediaBusy(false);
      }
    })();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // The Plonkit picture of a clue without a usable Street View link arrives after the editor opened.
  useEffect(() => { if (prefill?.imageFile) takeMedia({ file: prefill.imageFile }); }, [prefill?.imageFile]); // eslint-disable-line react-hooks/exhaustive-deps

  // Removing the photo leaves its region: that becomes the clue's media instead of losing it.
  const removeMedia = () => {
    setIncoming(null);
    setImageGone(true);
    setNoRegion(true);
    setMedia(area.kind ? { kind: area.kind, upload: area.upload } : { kind: null, upload: null });
    setArea({ kind: null, upload: null });
  };

  return {
    media, setMedia, area, setArea, mediaErr, mediaBusy, incoming, imageGone, noRegion,
    takeMedia, takeArea, takeDrawn, removeMedia, stageInput, mm, setMm,
    storedMedia: stagedKind.media, storedArea: stagedKind.area,
  };
}
