import { useI18n } from "../../../lib/i18n.jsx";
import { LOCATION_TAGS } from "../../../lib/meta.js";
import { tagLabel } from "./tagLabels.js";
import { CATEGORY_ICONS, tagHue } from "./tags.js";
import { LocationIcon } from "./tagUi.jsx";

/** The clue filter chips (category, location, scope), used by the clue list and the export dialog.
 *  `children` are extra controls at the end of the second row. */
export default function ClueFilterChips({ cat, loc, scope, cats, count, onCat, onLoc, onScope, children }) {
  const { t } = useI18n();
  return <div className="clue-filter">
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
      {children}
    </div>
  </div>;
}
