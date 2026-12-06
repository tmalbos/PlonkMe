import Flag from "../../../../../components/Flag.jsx";
import { useI18n } from "../../../../../lib/i18n.jsx";
import { fileUrl } from "../../url.js";
import { NOTE_TYPES } from "../../../../../lib/meta.js";
import { REL_LABEL, VERBS, joinNames, uniq } from "../../relations.js";

const trunc = (s, n) => (s.length > n ? `${s.slice(0, n)}…` : s);
const relLabel = (t, type) => (REL_LABEL[type] ? t(`country.edit.relate.types.${type}`) : type);

const ico = { width: 16, height: 16, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true };
const LinkIcon = () => <svg {...ico}><path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1" /><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1" /></svg>;
const LinkPlus = () => <svg {...ico} width="18" height="18"><path d="M10 14a4 4 0 0 0 5.7 0l2.3-2.3a4 4 0 0 0-5.7-5.7L11 7" /><path d="M14 10a4 4 0 0 0-5.7 0L6 12.3a4 4 0 0 0 5.7 5.7L13 17" /><path d="M19 2v4M17 4h4" /></svg>;
const REL_ICON = {
  same_as: <svg {...ico}><path d="M5 9h14M5 15h14" /></svg>,
  similar_to: <svg {...ico}><path d="M4 9c2-2 4-2 8 0s6 2 8 0M4 15c2-2 4-2 8 0s6 2 8 0" /></svg>,
  group: <LinkIcon />,
};

/** The relation chips under the media box. */
export function RelationChips({ relations, others, nameOf, onRemove, onOpen }) {
  const { t } = useI18n();
  const snippetOf = (r) => others[r.cc]?.find((c) => c.id === r.id);
  return <div className="ed-rels">
    {relations.map((r) => {
      const o = snippetOf(r);
      const thumb = o?.image ? fileUrl(r.cc, o.image, o.rev) : null;
      return <span key={`${r.type}-${r.cc}-${r.id}`} className={`rel-chip ed-rel ${r.type}`}
        title={`${relLabel(t, r.type)}${r.type === "group" ? "" : ` · ${nameOf(r.cc)}`}${o ? ` — ${trunc(o.info, 80)}` : ""}`}>
        {REL_ICON[r.type]}
        {r.type !== "group" && <Flag code={r.cc} width={16} />}
        {thumb ? <img className="ed-rel-img" src={thumb} alt="" /> : o && <span>{trunc(o.info, 26)}</span>}
        <button type="button" aria-label={t("country.edit.relations.remove")} onClick={() => onRemove(r)}>×</button>
      </span>;
    })}
    <button type="button" className="ed-tool ed-add" aria-label={t("country.edit.relations.add")} title={t("country.edit.relations.add")} onClick={onOpen}><LinkPlus /></button>
  </div>;
}

/** The sentences the card shows under the text. */
export function RelationNotes({ relations, note, setNote, nameOf }) {
  const { t } = useI18n();
  const present = (type) => relations.some((r) => r.type === type);
  return NOTE_TYPES.filter(present).map((type) => {
    const codes = uniq(relations.filter((r) => r.type === type).map((r) => r.cc));
    const n = note(type);
    return <div className={`rel-note ${type}`} key={type}>
      <span>{joinNames(codes.map(nameOf))}</span>
      <select aria-label={t("country.edit.relations.verbAria", { label: relLabel(t, type) })} value={n.verb} onChange={(e) => setNote(type, { verb: e.target.value })}>
        {VERBS.map((v) => <option key={v} value={v}>{t(`country.edit.relations.verbs.${v}${codes.length === 1 ? "One" : "Many"}`)}</option>)}
      </select>
      {type === "similar_to" && <span>{t("country.edit.relations.similar")}</span>}
      <input type="text" aria-label={t("country.edit.relations.sentenceAria", { label: relLabel(t, type) })} value={n.text} placeholder={t("country.edit.relations.finish")}
        onChange={(e) => setNote(type, { text: e.target.value })} />
    </div>;
  });
}
