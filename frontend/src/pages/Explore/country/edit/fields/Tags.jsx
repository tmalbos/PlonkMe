import { GENERAL_TAGS, LOCATION_TAGS } from "../../../../../lib/meta.js";
import { useI18n } from "../../../../../lib/i18n.jsx";
import { CATEGORY_ICONS, tagHue } from "../../tags.js";
import { LocationIcon } from "../../tagUi.jsx";
import { tagLabel } from "../../tagLabels.js";

const ico = { width: 16, height: 16, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true };
const TagPlus = () => <svg {...ico} width="18" height="18"><path d="M20.6 13.4 13.4 20.6a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8z" /><path d="M8 8h.01M16 16v4M14 18h4" /></svg>;

// kind "cat" = neutral chip with an emoji; anything else is a location (icon + color).
const Tag = ({ tag, kind, on, caret, onClick, ...rest }) => {
  const { t } = useI18n();
  return <button type="button" title={tagLabel(t, tag)} className={`tag ${kind === "cat" ? "neutral" : "loc-only"} ${on ? "on" : ""}`} style={{ "--h": tagHue(tag) }}
    aria-pressed={caret ? undefined : on} onClick={onClick} {...rest}>
    {kind === "cat" ? <><span aria-hidden="true">{CATEGORY_ICONS[tag]}</span> {tagLabel(t, tag)}</> : <><LocationIcon t={tag} /><span className="sr">{tagLabel(t, tag)}</span></>}
    {caret && <span aria-hidden="true"> ▾</span>}
  </button>;
};

export default function Tags({ grouped, general, location, menu, toggle, pickCategory, pickLocation, slotRef }) {
  const { t } = useI18n();
  return <div className="ed-tagrow">
    <div className="clue-tags tag-slot" ref={slotRef}>
      {general
        ? grouped
          ? <>
              <Tag tag={location} kind="loc" on disabled aria-pressed={undefined} title={t("country.edit.tags.fromGroup")} />
              <Tag tag={general} kind="cat" on disabled aria-pressed={undefined} title={t("country.edit.tags.fromGroup")} />
            </>
          : <>
              <Tag tag={location} kind="loc" on caret aria-haspopup="true" aria-expanded={menu === "loc"} onClick={() => toggle("loc")} />
              <Tag tag={general} kind="cat" on caret aria-haspopup="true" aria-expanded={menu === "cat"} onClick={() => toggle("cat")} />
            </>
        : <button type="button" className="tag-empty" aria-label={t("country.edit.tags.add")} title={t("country.edit.tags.add")} aria-haspopup="true" aria-expanded={menu === "cat"}
            onClick={() => toggle("cat")}><TagPlus /></button>}
      {menu === "cat" && <div className="tag-pop" role="group" aria-label={t("country.edit.tags.categoryAria")}>
        {GENERAL_TAGS.map((tag) => <Tag key={tag} tag={tag} kind="cat" on={general === tag} onClick={() => pickCategory(tag)} />)}
      </div>}
      {menu === "loc" && <div className="tag-pop small" role="group" aria-label={t("country.edit.tags.whereAria")}>
        {LOCATION_TAGS.map((tag) => <Tag key={tag} tag={tag} kind="loc" on={location === tag} onClick={() => pickLocation(tag)} />)}
      </div>}
    </div>
  </div>;
}
