import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { useToast } from "../../components/Toast.jsx";
import { errorText } from "../../lib/api.js";
import { useI18n, useNamespace } from "../../lib/i18n.jsx";
import { GENERAL_TAGS } from "../../lib/meta.js";
import ClueFilterChips from "./country/ClueFilterChips.jsx";
import { catOf, locMatches } from "./country/grouping.js";
import "./country/clues-extra.css";

const toggled = (set, value) => {
  const next = new Set(set);
  if (!next.delete(value)) next.add(value);
  return next;
};

/** Picks which clues go into a pack: decks, the clue list's filters and countries on a map.
 *  Everything starts included; a click on a country leaves it out. */
export default function ExportDialog({ clues, Map, onClose }) {
  const { t } = useI18n();
  useNamespace("country"); // the filter chips' texts
  const toast = useToast();
  const [decks, setDecks] = useState(() => new Set(clues.map((c) => c.deck)));
  const [excluded, setExcluded] = useState(() => new Set()); // upper-case codes
  const [cat, setCat] = useState("");
  const [loc, setLoc] = useState("");
  const [scope, setScope] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const deckNames = [...new Set(clues.map((c) => c.deck))].sort();
  const inDecks = clues.filter((c) => decks.has(c.deck));
  const filtered = inDecks.filter((c) => (!cat || catOf(c) === cat) && locMatches(c, loc) && (!scope || c.scope === scope));
  const chosen = filtered.filter((c) => !excluded.has(c.cc));
  const withClues = new Set(filtered.map((c) => c.cc));
  const included = new Set(chosen.map((c) => c.cc));
  const cats = GENERAL_TAGS.filter((tag) => tag === cat || inDecks.some((c) => catOf(c) === tag));
  const count = (tag) => inDecks.filter((c) => catOf(c) === tag).length;
  const clueCount = (n) => t(n === 1 ? "explore.transfer.clueOne" : "explore.transfer.cluesMany", { n });
  const active = cat || loc || scope || excluded.size;
  const clear = () => { setCat(""); setLoc(""); setScope(""); setExcluded(new Set()); };
  const toggleCountry = (id) => {
    const code = String(id).toUpperCase();
    if (withClues.has(code)) setExcluded((s) => toggled(s, code));
  };

  const doExport = async () => {
    setBusy(true);
    try {
      let only = null;
      if (chosen.length < inDecks.length) {
        only = {};
        for (const c of chosen) (only[c.cc] ??= []).push(c.id);
      }
      const r = await fetch("/api/clue-pack/export", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ decks: [...decks], only }),
      });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
      const url = URL.createObjectURL(await r.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = `clues-${new Date().toISOString().slice(0, 10)}.cluepack`;
      a.click();
      URL.revokeObjectURL(url);
      onClose();
    } catch (e) { toast.push(errorText(e), { kind: "err", ms: 6000 }); } finally { setBusy(false); }
  };

  // Portal: inside the world map's element, clicks and the wheel would also drive the map behind.
  return createPortal(<div className="confirm-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div className="confirm ct-export" role="dialog" aria-modal="true" aria-label={t("explore.transfer.exportClues")}>
      <h3>{t("explore.transfer.exportClues")}</h3>
      <p className="muted">{t("explore.transfer.pickDecks")}</p>
      <div className="ct-decks">
        {deckNames.map((name) => <label className="ct-opt" key={name}>
          <input type="checkbox" checked={decks.has(name)} onChange={() => setDecks((s) => toggled(s, name))} />
          {name}<span className="muted">{clueCount(clues.filter((c) => c.deck === name).length)}</span>
        </label>)}
      </div>
      <ClueFilterChips cat={cat} loc={loc} scope={scope} cats={cats} count={count} onCat={setCat} onLoc={setLoc} onScope={setScope}>
        {!!active && <button type="button" className="link-btn" onClick={clear}>{t("common.actions.clear")}</button>}
      </ClueFilterChips>
      <p className="muted">{t("explore.transfer.pickCountries")}{" "}
        <button type="button" className="link-btn" disabled={!chosen.length}
          onClick={() => setExcluded(new Set(clues.map((c) => c.cc)))}>{t("explore.transfer.deselectAll")}</button>
      </p>
      <div className="ct-map">
        <Map picked={included} withClues={withClues} onSelect={toggleCountry} note={(code) => clueCount(filtered.filter((c) => c.cc === code).length)} />
      </div>
      <div className="confirm-actions">
        <span className="muted" role="status">{t(chosen.length === 1 ? "explore.transfer.willExportOne" : "explore.transfer.willExportMany", { n: chosen.length })}</span>
        <button type="button" className="btn ghost" onClick={onClose}>{t("common.actions.cancel")}</button>
        <button type="button" className="btn" disabled={busy || !chosen.length} onClick={doExport}>{busy ? t("explore.transfer.exporting") : t("explore.transfer.export")}</button>
      </div>
    </div>
  </div>, document.body);
}
