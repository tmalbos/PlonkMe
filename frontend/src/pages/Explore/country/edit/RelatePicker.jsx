import { useEffect, useState } from "react";
import Flag from "../../../../components/Flag.jsx";
import { api, errorText } from "../../../../lib/api.js";
import { useI18n } from "../../../../lib/i18n.jsx";
import { useCountries } from "../countries.js";
import { REL_TYPES } from "../../../../lib/meta.js";
import { REL_LABEL, sameRel } from "../relations.js";
import { tagLabel } from "../tagLabels.js";
import "../relations.css";

const trunc = (s, n) => (s.length > n ? `${s.slice(0, n)}…` : s);

/** Pick another clue to relate to. same_as / similar_to: subcontinent -> country -> clue. group: a clue of this country.
 *  `tags` = the current clue's { general, location }: other countries' clues are filtered by them
 *  (unless none match, then everything is shown; "Show all" always works). */
export default function RelatePicker({ cc, clueId, tags, taken, onPick, onClose }) {
  const { t } = useI18n();
  const { nameOf } = useCountries();
  const me = cc.toUpperCase();
  const [type, setType] = useState("same_as");
  const [subs, setSubs] = useState(null);
  const [sub, setSub] = useState("");
  const [country, setCountry] = useState("");
  const [clues, setClues] = useState(null);
  const [all, setAll] = useState(false);
  const [err, setErr] = useState("");

  // Escape closes only this picker, not the editor underneath.
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); e.preventDefault(); onClose(); } };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [onClose]);

  useEffect(() => {
    let off = false;
    api("/clues/subcontinents").then((d) => {
      if (off) return;
      setSubs(d);
      setSub((d.find((s) => s.countries.includes(me)) ?? d.find((s) => s.countries.some((c) => c !== me)) ?? d[0])?.id ?? "");
    }).catch((e) => !off && setErr(errorText(e)));
    return () => { off = true; };
  }, [me]);

  const target = type === "group" ? me : country;
  useEffect(() => {
    setClues(null); setAll(false);
    if (!target) return undefined;
    let off = false;
    api(`/clues/${target}`).then((d) => !off && setClues(d)).catch((e) => !off && setErr(errorText(e)));
    return () => { off = true; };
  }, [target]);

  const pickType = (k) => { setType(k); setCountry(""); setErr(""); };
  const current = subs?.find((s) => s.id === sub);
  const countries = (current?.countries ?? []).filter((c) => c !== me);

  const pool = (clues ?? []).filter((c) => !(target === me && c.id === clueId));
  const tagged = type !== "group" && !!tags.general && !!tags.location;
  const matching = tagged ? pool.filter((c) => c.tags.includes(tags.general) && c.tags.includes(tags.location)) : pool;
  const filtering = tagged && matching.length > 0 && matching.length < pool.length;
  const shown = filtering && !all ? matching : pool;

  return <div className="rp-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div className="rp" role="dialog" aria-modal="true" aria-label={t("country.edit.relate.aria")}>
      <h3>{t("country.edit.relate.title")}</h3>
      <div className="tabs" role="group" aria-label={t("country.edit.relate.typeAria")}>
        {REL_TYPES.map((k) => <button key={k} type="button" className={type === k ? "on" : ""} aria-pressed={type === k} onClick={() => pickType(k)}>{REL_LABEL[k] ? t(`country.edit.relate.types.${k}`) : k}</button>)}
      </div>
      {err && <p className="err">{err}</p>}

      {type !== "group" && <>
        <h4>{t("country.edit.relate.subcontinent")}</h4>
        {!subs ? <p className="muted">{t("country.clue.loading")}</p> : <div className="tabs" role="group" aria-label={t("country.edit.relate.subcontinent")}>
          {subs.map((s) => <button key={s.id} type="button" className={sub === s.id ? "on" : ""} aria-pressed={sub === s.id}
            onClick={() => { setSub(s.id); setCountry(""); }}>{s.label}</button>)}
        </div>}
        <h4>{t("country.edit.relate.country")}</h4>
        {subs && !countries.length ? <p className="muted">{t("country.edit.relate.noOther")}</p>
          : <div className="rp-countries">
              {countries.map((c) => <button key={c} type="button" className={`fchip ${country === c ? "on" : ""}`} aria-pressed={country === c}
                onClick={() => setCountry(c)}><Flag code={c} width={18} /> {nameOf(c)}</button>)}
            </div>}
      </>}

      {target && <>
        <h4>{type === "group" ? t("country.edit.relate.cluesOfThis") : t("country.edit.relate.cluesOf", { country: nameOf(target) })}</h4>
        {!clues ? <p className="muted">{t("country.clue.loading")}</p> : !shown.length ? <p className="muted">{t("country.edit.relate.noClues")}</p> : <>
          {filtering && <p className="muted">
            {all ? t("country.edit.relate.showingAll") : t("country.edit.relate.showingFiltered", { shown: matching.length, total: pool.length, general: tagLabel(t, tags.general), location: tagLabel(t, tags.location) })}
            <button type="button" className="link-btn" onClick={() => setAll((a) => !a)}>{all ? t("country.edit.relate.onlyMatching") : t("country.edit.relate.showAll")}</button>
          </p>}
          <div className="rp-list">{shown.map((c) => {
            const rel = { type, cc: target, id: c.id };
            const dup = taken.some((x) => sameRel(x, rel));
            return <button key={c.id} type="button" className="rp-clue" disabled={dup} onClick={() => onPick(rel)}>
              {c.image ? <img src={`/api/clues/${target}/files/${c.image}`} alt="" loading="lazy" /> : <span className="rp-noimg">{t("country.edit.relate.map")}</span>}
              <span className="rp-info">
                <span className="rp-tags">{c.tags.map((x) => tagLabel(t, x)).join(" · ")}{dup ? t("country.edit.relate.alreadyRelated") : ""}</span>
                {trunc(c.info, 140)}
              </span>
            </button>;
          })}</div>
        </>}
      </>}

      <div className="rp-actions"><button type="button" className="btn ghost" onClick={onClose}>{t("common.actions.cancel")}</button></div>
    </div>
  </div>;
}
