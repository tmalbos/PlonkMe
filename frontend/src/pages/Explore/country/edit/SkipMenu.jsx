import { useI18n } from "../../../../lib/i18n.jsx";
import { CATEGORY_ICONS } from "../tags.js";

/** Split button: "Skip" with the section dropdown glued to its right edge. */
export default function SkipMenu({ onSkip, skipTo, saving, open, setOpen, wrapRef }) {
  const { t } = useI18n();
  return skipTo?.length > 0
    ? <div className="ed-skip" ref={wrapRef}>
        <button type="button" className="btn ghost ed-skip-main" disabled={saving} onClick={onSkip}>{t("country.edit.skip.button")}</button>
        <button type="button" className="btn ghost ed-skip-caret" aria-haspopup="menu" aria-expanded={open}
          aria-label={t("country.edit.skip.toSection")} title={t("country.edit.skip.toSection")} disabled={saving} onClick={() => setOpen((o) => !o)}>
          <span aria-hidden="true">{open ? "▴" : "▾"}</span></button>
        {open && <div className="ed-skip-menu" role="menu" aria-label={t("country.edit.skip.toSection")}>
          {skipTo.map((s) => <button key={s.key} type="button" role="menuitem" className="ed-skip-item"
            style={s.head ? { fontWeight: 700 } : { paddingLeft: 24 }}
            onClick={() => { setOpen(false); s.go(); }}>
            {s.head ? t("country.edit.skip.toNamed", { label: s.label }) : <><span aria-hidden="true">{CATEGORY_ICONS[s.category]}</span> {s.label}</>}
          </button>)}
        </div>}
      </div>
    : <button type="button" className="btn ghost" disabled={saving} onClick={onSkip}>{t("country.edit.skip.button")}</button>;
}
