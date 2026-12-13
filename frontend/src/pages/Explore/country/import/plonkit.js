import { useCallback, useRef, useState } from "react";
import { api, errorText } from "../../../../lib/api.js";
import { streetViewAvailable } from "../../../../lib/mapProviders.js";
import { pointsOfLinks } from "../edit/draw/spots.js";
import { useI18n } from "../../../../lib/i18n.jsx";

/** "Import from Plonkit": one clue at a time; the text is instant, the image downloads on demand.
 *  `sections` = [{ step, title, index }] from the start call: the guide's sections and where each one begins.
 *  A clue of a "Spotlight" section is not downloaded: every Google Maps link it carries becomes a point (`imp.spots`),
 *  until `leaveSpotlight` turns it into a normal clue (its picture is downloaded and read by the stain tool). */
export function usePlonkitImport({ id, toast, reload, setForm }) {
  const { t } = useI18n();
  const [imp, setImp] = useState(null); // running import: { token, index, want, total, sections, clue, file, pending, err }
  const impRef = useRef(null);
  impRef.current = imp;

  const stopImport = useCallback(() => {
    const p = impRef.current;
    if (p) api(`/import/plonkit/${p.token}`, { method: "DELETE" }).catch(() => {});
    impRef.current = null;
    setImp(null);
  }, []);

  const plonkitImage = async (token, index, onSize) => {
    const r = await fetch(`/api/import/plonkit/${token}/${index}/image`);
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    const w = Number(r.headers.get("X-Image-Width"));
    const h = Number(r.headers.get("X-Image-Height"));
    if (w > 0 && h > 0) onSize?.(w, h); // the headers arrive before the body: the box can be sized now
    const b = await r.blob();
    return new File([b], "plonkit.png", { type: b.type || "image/png" });
  };

  const loadImport = async (token, index, total, sections, clues) => {
    const mine = () => impRef.current?.token === token && impRef.current.want === index;
    const set = (patch) => { impRef.current = { ...impRef.current, ...patch }; setImp(impRef.current); };
    if (impRef.current?.token !== token) impRef.current = { clue: null, file: null, pending: false };
    set({ token, want: index, total, sections, err: "", ...(clues ? { clues } : {}) });
    try {
      const d = await api(`/import/plonkit/${token}/${index}`);
      if (!mine()) return;
      const sv = !!d.link && streetViewAvailable();
      if (d.spotlight && sv && d.links?.length) {
        const spots = await pointsOfLinks(d.links);
        if (!mine()) return;
        if (spots.length) {
          set({ index, clue: { ...d, scope: "reg", street_view_url: d.link }, spots, file: null, aspect: null, pending: false });
          return;
        }
      }
      const needsImage = d.zone || !sv; // before the Regional sections the Street View link is enough
      set({ index, clue: { ...d, spotlight: false, scope: d.zone && sv ? "reg" : "nat", street_view_url: sv ? d.link : null }, spots: null, file: null, aspect: null, pending: needsImage });
      if (!needsImage) return;
      const file = await plonkitImage(token, index, (w, h) => { if (mine()) set({ aspect: [w, h] }); });
      if (mine()) set({ file, pending: false });
    } catch (e) {
      if (mine()) set({ err: errorText(e), pending: false });
    }
  };

  // "Not a spotlight": the clue goes on as a normal one, with its picture downloaded.
  const leaveSpotlight = async () => {
    const p = impRef.current;
    if (!p?.clue?.spotlight) return;
    const { token, index } = p;
    const mine = () => impRef.current?.token === token && impRef.current.index === index;
    const set = (patch) => { impRef.current = { ...impRef.current, ...patch }; setImp(impRef.current); };
    set({ clue: { ...p.clue, spotlight: false }, spots: null, pending: true });
    try {
      const file = await plonkitImage(token, index, (w, h) => { if (mine()) set({ aspect: [w, h] }); });
      if (mine()) set({ file, pending: false });
    } catch (e) {
      if (mine()) set({ err: errorText(e), pending: false });
    }
  };

  const startImport = async () => {
    toast.push(t("country.import.lookingForGuide"), { ms: 2500 });
    try {
      const r = await api("/import/plonkit/start", { method: "POST", body: { cc: id } });
      setForm(null);
      loadImport(r.token, 0, r.total, r.sections ?? [], r.clues ?? []);
    } catch (e) { toast.push(errorText(e), { kind: "err", ms: 6000 }); }
  };

  const advance = () => {
    const p = impRef.current;
    if (!p) return;
    if (p.want + 1 >= p.total) { toast.push(t("country.import.finished"), { kind: "ok" }); stopImport(); return; }
    loadImport(p.token, p.want + 1, p.total, p.sections);
  };

  // "Skip to <section>": jump to the first clue of a later section, leaving the rest of this one (and any in between) out.
  const skipTo = (section) => {
    const p = impRef.current;
    if (!p) return;
    loadImport(p.token, section.index, p.total, p.sections);
  };

  const importSaved = () => {
    toast.push(t("country.clues.saved"), { kind: "ok" });
    reload();
    advance();
  };

  // What the Skip dropdown offers: the clues after the one on screen, each section's name before its first clue.
  const skipItems = [];
  for (const c of imp ? (imp.clues ?? []).filter((x) => x.index > imp.index) : []) {
    const sec = (imp.sections ?? []).find((s) => s.index === c.index);
    if (sec) skipItems.push({ key: `s-${sec.step}`, label: sec.title, head: true, go: () => skipTo(sec) });
    skipItems.push({ key: `c-${c.index}`, label: c.title, category: c.category, go: () => skipTo(c) });
  }

  return { imp, plonkitImage, startImport, advance, skipTo, stopImport, skipItems, loadImport, importSaved, leaveSpotlight };
}
