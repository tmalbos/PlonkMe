import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useToast } from "../../../../components/Toast.jsx";
import { api, errorText } from "../../../../lib/api.js";
import { useI18n, useNamespace } from "../../../../lib/i18n.jsx";
import ClueMap from "../map/ClueMap.jsx";
import { shadeFactor } from "../map/geoDraw.js";
import AnkiCard from "./AnkiCard.jsx";
import "./anki-export.css";

const Icon = () => <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
  strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="4" y="3" width="16" height="18" rx="3" />
  <path d="M12 8l1.2 2.8 3 .3-2.3 2 .7 3-2.6-1.6-2.6 1.6.7-3-2.3-2 3-.3z" fill="currentColor" stroke="none" /></svg>;

const TagIcon = () => <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
  strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20.6 13.4l-7.2 7.2a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8z" /><circle cx="7.5" cy="7.5" r="1.2" /></svg>;

const Trash = () => <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
  strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14M10 11v6M14 11v6" /></svg>;

/** The tags: a collapsed "N Tags" line that opens into the tags (each can be removed) and a box to add more. */
function TagEditor({ tags, onChange }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const add = () => {
    const tag = draft.trim().replace(/\s+/g, "_");
    setDraft("");
    if (tag && !tags.includes(tag)) onChange([...tags, tag]);
  };
  return <div className="anki-tags">
    <button type="button" className="anki-tags-n" aria-expanded={open} onClick={() => setOpen(!open)}>
      <span className={`anki-caret${open ? " open" : ""}`}>▸</span> {t("anki.tagsCount", { n: tags.length })}
    </button>
    {open && <div className="anki-tagbox">
      <TagIcon />
      {tags.map((x) => <span key={x} className="anki-tag">{x}
        <button type="button" aria-label={t("anki.removeTag")} title={t("anki.removeTag")} onClick={() => onChange(tags.filter((y) => y !== x))}><Trash /></button>
      </span>)}
      <input className="anki-tag-add" value={draft} placeholder={t("anki.addTag")} aria-label={t("anki.addTag")}
        onChange={(e) => setDraft(e.target.value)} onBlur={add}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(); } else if (e.key === "Backspace" && !draft && tags.length) onChange(tags.slice(0, -1)); }} />
    </div>}
  </div>;
}

/** A pair of options where exactly one is on. */
const Choice = ({ label, value, options, onChange }) => <div className="anki-opt">
  <span>{label}</span>
  <div className="anki-seg" role="group" aria-label={label}>
    {options.map(([v, text]) => <button key={String(v)} type="button" className={value === v ? "on" : ""} aria-pressed={value === v} onClick={() => onChange(v)}>{text}</button>)}
  </div>
</div>;

/** Square button (top right of a national clue) + the popup that sends the clue to Anki through AnkiConnect.
 *  `area`: the area of a map-only clue the card starts on (the real spot, in the replay report). */
export default function AnkiExport({ cc, clue, area: startArea = null }) {
  const toast = useToast();
  const { t } = useI18n();
  useNamespace("anki");
  const [open, setOpen] = useState(false);
  const [invert, setInvert] = useState(false);
  const [highlight, setHighlight] = useState(false);
  const [shades, setShades] = useState(null); // the shades that are part of the map (null = all of them)
  const [separate, setSeparate] = useState(false); // each shade is its own stain
  const [clusters, setClusters] = useState(false); // each cluster of polygons is its own area
  const [area, setArea] = useState(startArea); // the area of a map-only clue the card is about
  const [picking, setPicking] = useState(false); // the clue's map is shown to click that area
  const [card, setCard] = useState(null);
  const [tags, setTags] = useState(null); // the card's tags, as the person edited them
  const [q, setQ] = useState("");
  const [a, setA] = useState("");
  const [decks, setDecks] = useState(null);
  const [deck, setDeck] = useState("");
  const [deckErr, setDeckErr] = useState(""); // the connection with Anki
  const [err, setErr] = useState(""); // the preview and the export
  const [busy, setBusy] = useState(false);
  const [back, setBack] = useState(false); // which side of the card the preview shows
  const seen = useRef(null); // the `invert` the question and answer texts were taken from

  useEffect(() => {
    if (!open) return undefined;
    let off = false;
    setErr(""); setDeckErr(""); setDecks(null); setTags(null);
    setArea(startArea); setPicking(false);
    seen.current = null;
    api("/anki/decks").then((d) => { if (!off) { setDecks(d.decks); setDeck(d.default); } })
      .catch((e) => !off && setDeckErr(errorText(e)));
    const onKey = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("keydown", onKey);
    return () => { off = true; document.removeEventListener("keydown", onKey); };
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    let off = false;
    const params = new URLSearchParams({ invert, separate_shades: separate, clusters });
    if (shades) params.set("shades", shades.join(","));
    if (area) params.set("area", area);
    api(`/anki/preview/${cc}/${clue.id}?${params}`).then((c) => {
      if (off) return;
      setErr(""); setCard(c); setBack(false); setPicking(c.by_area && !area);
      setTags((cur) => cur ?? c.tags);
      if (seen.current !== invert) { seen.current = invert; setQ(c.question); setA(c.answer); } // what the person typed stays while the areas change
    }).catch((e) => !off && setErr(errorText(e)));
    return () => { off = true; };
  }, [open, invert, shades, separate, clusters, area, cc, clue.id]);

  const send = async () => {
    setBusy(true); setErr("");
    try {
      await api("/anki/export", { method: "POST", body: { cc, clue_id: clue.id, invert, highlight, deck, question: q, answer: invert ? a : undefined, shades: shades ?? undefined, separate_shades: separate, clusters, area: area ?? undefined, tags } });
      toast.push(t("anki.added"), { kind: "ok" });
      setOpen(false);
    } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };

  const onEdit = (field, value) => (field === "question" ? setQ(value) : setA(value));
  const pending = !!card?.by_area && !area; // a map-only clue with no area chosen yet: there is no card to show
  const choose = (a) => { if (a?.name) setArea(a.name); };
  const opts = card?.options;
  const picked = opts?.shades.filter((s) => s.on) ?? [];
  const toggleShade = (id) => {
    const next = opts.shades.filter((s) => (s.id === id ? !s.on : s.on)).map((s) => s.id);
    if (next.length) setShades(next);
  };

  return <>
    <button type="button" className="anki-btn" aria-label={t("anki.title")} title={t("anki.title")} onClick={() => setOpen(true)}><Icon /></button>
    {open && createPortal(<div className="confirm-back" onMouseDown={(e) => { if (e.target === e.currentTarget) setOpen(false); }}>
      <div className="anki-dlg" role="dialog" aria-modal="true" aria-label={t("anki.title")}>
        <header className="anki-head">
          <h3>{t("anki.title")}</h3>
          {card && <div className="anki-field">
            <label htmlFor="anki-type">{t("anki.type")}</label>
            <input id="anki-type" value={card.model} readOnly tabIndex={-1} />
          </div>}
          <div className="anki-field">
            <label htmlFor="anki-deck">{t("anki.deck")}</label>
            <select id="anki-deck" value={deck} disabled={!decks} onChange={(e) => setDeck(e.target.value)}>
              {(decks ?? []).map((d) => <option key={d} value={d}>{d}</option>)}
            </select>
          </div>
          <button type="button" className="anki-x" aria-label={t("anki.cancel")} onClick={() => setOpen(false)}>×</button>
        </header>
        <div className="anki-opts">
          {opts?.shades.length > 0 && <div className="anki-opt">
            <span>{t("anki.shades")}</span>
            <div className="anki-seg" role="group" aria-label={t("anki.shades")}>
              {opts.shades.map((s) => <button key={s.id} type="button" className={s.on ? "on" : ""} aria-pressed={s.on} onClick={() => toggleShade(s.id)}>
                <i className="anki-swatch" style={{ opacity: Math.max(0.25, shadeFactor(s.id)) }} />{t("anki.shade", { n: s.id + 1 })}
              </button>)}
            </div>
          </div>}
          {picked.length > 1 && <Choice label={t("anki.shadesAs")} value={separate} onChange={setSeparate}
            options={[[false, t("anki.oneStain")], [true, t("anki.separateStains")]]} />}
          {opts?.splittable && <Choice label={t("anki.polygonsAs")} value={clusters} onChange={setClusters}
            options={[[false, t("anki.oneArea")], [true, t("anki.byCluster")]]} />}
        </div>
        <div className="anki-stage">
          <div className="anki-rail">
            <div className="anki-flip" role="group">
              {card?.by_area && <button type="button" className={picking ? "on" : ""} aria-pressed={picking} onClick={() => setPicking(!(picking && area))}>{t("anki.pickArea")}</button>}
              <button type="button" className={back || picking ? "" : "on"} aria-pressed={!back && !picking} disabled={pending} onClick={() => { setPicking(false); setBack(false); }}>{t("anki.question")}</button>
              <button type="button" className={back && !picking ? "on" : ""} aria-pressed={back && !picking} disabled={pending} onClick={() => { setPicking(false); setBack(true); }}>{t("anki.answer")}</button>
            </div>
            {card && <div className="anki-checks">
              {card.reg
                ? <label className="anki-check"><input type="checkbox" checked={highlight} onChange={(e) => setHighlight(e.target.checked)} /> {t("anki.highlight")}</label>
                : <label className="anki-check"><input type="checkbox" checked={invert} onChange={(e) => setInvert(e.target.checked)} /> {t("anki.invert")}</label>}
            </div>}
          </div>
          {picking
            ? <div className="anki-prev anki-pick"><div className="clue-media"><div className="clue-photo"><div className="clue-full">
                <ClueMap cc={cc} clue={clue} onArea={choose} selected={area ?? undefined} />
              </div></div></div></div>
            : card && !pending && <div className="anki-prev"><AnkiCard card={card} side={back ? "back" : "front"} highlight={highlight} question={q} answer={a} onEdit={onEdit} /></div>}
        </div>
        {tags && <TagEditor tags={tags} onChange={setTags} />}
        <footer className="anki-foot">
          <span className={`anki-status${decks ? " ok" : deckErr ? " bad" : ""}`} role="status">
            ● {decks ? t("anki.connected") : deckErr || t("anki.connecting")}
          </span>
          {err && <p className="err">{err}</p>}
          <button type="button" className="btn ghost" onClick={() => setOpen(false)}>{t("anki.cancel")}</button>
          <button type="button" className="btn" disabled={busy || !card || !decks || pending} onClick={send}>{busy ? t("anki.adding") : t("anki.add")}</button>
        </footer>
      </div>
    </div>, document.body)}
  </>;
}
