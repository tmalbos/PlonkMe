import { choices, repair, setFilters } from "../lib/filters.js";
import { MATCH_TYPE_LABELS, MOVE_TYPE_LABELS, tlLabel } from "../lib/format.js";
import { useI18n } from "../lib/i18n.jsx";

/** The one filter bar for History and Analysis. Only offers combinations that have games.
 *  scope = whose filters these are; Analysis has no "All" option. Extra controls go in children. */
export default function FilterBar({ f, options, scope, children }) {
  const { t } = useI18n();
  const exact = scope === "analysis";
  const c = choices(options, f);
  const change = (patch) => setFilters(scope, repair(options, { ...f, ...patch }, exact));
  return <div className="filter-bar">
    <div><label htmlFor="f-match">{t("common.filters.game_type")}</label>
      <select id="f-match" value={f.matchType} onChange={(e) => change({ matchType: e.target.value })}>
        {!exact && <option value="">{t("common.filters.all")}</option>}
        {c.matchTypes.map((m) => <option key={m} value={m}>{MATCH_TYPE_LABELS[m] ? t(`common.matchTypes.${m}`) : m}</option>)}
      </select></div>
    <div><label htmlFor="f-move">{t("common.filters.game_mode")}</label>
      <select id="f-move" value={f.moveType} onChange={(e) => change({ moveType: e.target.value })}>
        {!exact && <option value="">{t("common.filters.all")}</option>}
        {c.moveTypes.map((m) => <option key={m} value={m}>{MOVE_TYPE_LABELS[m] ? t(`common.moveTypes.${m}`) : m}</option>)}
      </select></div>
    <div><label htmlFor="f-time">{t("common.filters.time_limit")}</label>
      <select id="f-time" value={f.timeLimit} onChange={(e) => change({ timeLimit: e.target.value })}>
        {!exact && <option value="any">{t("common.filters.all")}</option>}
        {c.timeLimits.map((tl) => <option key={tl} value={tl}>{tlLabel(tl === "null" ? null : Number(tl), t)}</option>)}
      </select></div>
    {children}
  </div>;
}
