import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { useI18n } from "../../../lib/i18n.jsx";
import { LocationIcon } from "./tagUi.jsx";
import { LOCATION_TAGS } from "../../../lib/meta.js";
import { CATEGORY_ICONS, tagHue } from "./tags.js";
import { tagLabel } from "./tagLabels.js";

const Funnel = () => <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
  strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 4h18l-7 8v6l-4 2v-8z" /></svg>;
const ImportIcon = () => <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
  strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 3v10" /><path d="m8 9 4 4 4-4" />
  <path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" /></svg>;

/** The tools drawn into the page's side panel (`slotEl`): the filter toggle on the left and, in edit mode,
 *  "Import from…" and "+ Add clue" on the far right of the same line. The filter chips open in a box below the
 *  line; the import sources open in a small dropdown under their button. A click outside (or Escape) closes both. */
export function SideTools({ slotEl, showFilter, editing, onAdd, onImport, cat, loc, scope, fromReport, cats, count, onCat, onLoc, onScope, onReport, onClear, sections, onJump }) {
  const { t } = useI18n();
  const sectionLabel = (s) => (s.labelKey ? t(s.labelKey) : tagLabel(t, s.label));
  const [open, setOpen] = useState(false);
  const [srcOpen, setSrcOpen] = useState(false);
  const active = (cat ? 1 : 0) + (loc ? 1 : 0) + (scope ? 1 : 0) + (fromReport ? 1 : 0);
  const anyOpen = open || srcOpen;

  useEffect(() => {
    if (!anyOpen) return undefined;
    const onDown = (e) => {
      if (e.target.closest?.(".cf-toggle, .clue-filter, .cf-import-wrap")) return;
      setOpen(false); setSrcOpen(false);
    };
    const onKey = (e) => { if (e.key === "Escape") { setOpen(false); setSrcOpen(false); } };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
  }, [anyOpen]);

  return createPortal(<>
    <div className="cf-bar">
      {showFilter && <div className="cf-filter-wrap">
        <button type="button" className="cf-toggle" aria-expanded={open}
          aria-label={t("country.filters.toggle")} title={t("country.filters.toggle")} onClick={() => { setSrcOpen(false); setOpen((o) => !o); }}>
          <Funnel />
          {active > 0 && <span className="count">{active}</span>}
        </button>
        {open && <div className="clue-filter">
          <div className="clue-chips" role="group" aria-label={t("country.filters.category")}>
            <button type="button" className={`fchip ${!cat ? "on" : ""}`} aria-pressed={!cat} onClick={() => onCat("")}>{t("common.filters.all")}</button>
            {cats.map((tag) => <button key={tag} type="button" className={`fchip ${cat === tag ? "on" : ""}`} aria-pressed={cat === tag} onClick={() => onCat(cat === tag ? "" : tag)}>
              <span aria-hidden="true">{CATEGORY_ICONS[tag]}</span> {tagLabel(t, tag)}<span className="count">{count(tag)}</span></button>)}
          </div>
          <div className="clue-filter-row">
            <div className="clue-chips" role="group" aria-label={t("country.filters.location")}>
              {LOCATION_TAGS.map((tag) => <button key={tag} type="button" className={`fchip loc ${loc === tag ? "on" : ""}`} style={{ "--h": tagHue(tag) }}
                aria-pressed={loc === tag} onClick={() => onLoc(loc === tag ? "" : tag)}><LocationIcon t={tag} /> {tagLabel(t, tag)}</button>)}
            </div>
            <div className="clue-chips" role="group" aria-label={t("country.filters.scope")}>
              {[["nat", "country.sections.national"], ["reg", "country.sections.regional"]].map(([k, key]) => <button key={k} type="button" className={`fchip ${scope === k ? "on" : ""}`}
                aria-pressed={scope === k} onClick={() => onScope(scope === k ? "" : k)}>{t(key)}</button>)}
            </div>
            {fromReport && <div className="clue-chips"><button type="button" className="fchip on" aria-pressed="true" onClick={onReport}>{t("country.filters.fromReport")}</button></div>}
            {active > 0 && <button type="button" className="link-btn" onClick={onClear}>{t("common.actions.clear")}</button>}
          </div>
        </div>}
      </div>}
      {sections.length > 1 && <nav className="cf-jump" aria-label={t("country.filters.jump")}>
        {sections.map((s) => <button key={s.key} type="button" className="cf-jump-item" title={`${sectionLabel(s)} · ${t(s.items.length === 1 ? "country.clue.countOne" : "country.clue.countMany", { n: s.items.length })}`} onClick={() => onJump(s.key)}>
          <span className="cf-jump-ico" aria-hidden="true">{s.icon}</span><span className="cf-jump-name">{sectionLabel(s)}</span>
        </button>)}
      </nav>}
      {editing && <div className="cf-right">
        <div className="cf-import-wrap">
          <button type="button" className="btn ghost cf-import" aria-haspopup="menu" aria-expanded={srcOpen}
            aria-label={t("country.import.clues")} title={t("country.import.clues")}
            onClick={() => { setOpen(false); setSrcOpen((o) => !o); }}><ImportIcon /></button>
          {srcOpen && <div className="cf-menu" role="menu" aria-label={t("country.import.source")}>
            <button type="button" role="menuitem" className="cf-menu-item" onClick={() => { setSrcOpen(false); onImport("plonkit"); }}>
              <img src="https://www.google.com/s2/favicons?domain=plonkit.net&sz=32" alt="" width="20" height="20"
                onError={(e) => { e.currentTarget.style.display = "none"; }} />
              <span><b>{t("country.import.plonkit")}</b><small>{t("country.import.plonkitDesc")}</small></span>
            </button>
          </div>}
        </div>
        <button type="button" className="btn cf-add" onClick={onAdd}>{t("country.clues.add")}</button>
      </div>}
    </div>
  </>, slotEl);
}
