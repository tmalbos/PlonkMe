import { useEffect, useState } from "react";
import Flag from "../../components/Flag.jsx";
import { api, errorText } from "../../lib/api.js";
import { MATCH_TYPE_LABELS, MOVE_TYPE_LABELS, tlKey, tlLabel } from "../../lib/format.js";
import { useI18n } from "../../lib/i18n.jsx";

const keyOf = (m) => `${m.match_type}|${m.move_type}|${m.time_limit}`;

/** Countries as removable chips, plus a dropdown to add more. */
function Countries({ all, chosen, onChange, label }) {
  const { t } = useI18n();
  const byCode = Object.fromEntries(all.map((c) => [c.code, c]));
  return <>
    <div className="coach-chips">
      {chosen.filter((code) => byCode[code]).map((code) => <span className="coach-chip" key={code}>
        <Flag code={code} width={20} />{byCode[code].name}
        <button type="button" aria-label={t("analysis.setup.remove", { name: byCode[code].name })}
          onClick={() => onChange(chosen.filter((c) => c !== code))}>×</button>
      </span>)}
    </div>
    <select aria-label={label} value="" onChange={(e) => onChange([...chosen, e.target.value])}>
      <option value="" disabled>{label}</option>
      {all.filter((c) => !chosen.includes(c.code)).map((c) => <option key={c.code} value={c.code}>{c.name} · {t("analysis.rounds", { n: c.rounds })}</option>)}
    </select>
  </>;
}

/** The questions before a week: mode and priorities, then the countries to study. */
export default function Setup({ options, answers, onStart }) {
  const { t } = useI18n();
  const modes = options.combos.map((c) => ({ match_type: c.match_type, move_type: c.move_type, time_limit: tlKey(c.time_limit_sec) }));
  const usual = options.default ? keyOf({ ...options.default, time_limit: tlKey(options.default.time_limit_sec) }) : keyOf(modes[0]);
  const [mode, setMode] = useState(answers ? keyOf(answers) : usual);
  const [priority, setPriority] = useState(answers?.priority ?? []);
  const [list, setList] = useState(null); // the candidates of the chosen mode
  const [chosen, setChosen] = useState(null); // set on the second step
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [match_type, move_type, time_limit] = mode.split("|");
  const query = (extra = "") => `/coach/candidates?match_type=${match_type}&move_type=${move_type}&time_limit=${time_limit}${extra}`;

  useEffect(() => {
    let off = false;
    setList(null); setErr("");
    api(query()).then((d) => !off && setList(d.countries)).catch((e) => !off && setErr(errorText(e)));
    return () => { off = true; };
  }, [mode]);

  const next = () => api(query(`&priority=${priority.join(",")}`)).then((d) => setChosen(d.proposed)).catch((e) => setErr(errorText(e)));
  const start = async () => {
    setBusy(true);
    try {
      await api("/coach/plan", { method: "POST", body: { match_type, move_type, time_limit, priority, countries: chosen } });
      onStart();
    } catch (e) { setErr(errorText(e)); setBusy(false); }
  };

  const name = (m) => [
    MATCH_TYPE_LABELS[m.match_type] ? t(`common.matchTypes.${m.match_type}`) : m.match_type,
    MOVE_TYPE_LABELS[m.move_type] ? t(`common.moveTypes.${m.move_type}`) : m.move_type,
    tlLabel(m.time_limit === "null" ? null : Number(m.time_limit), t),
  ].join(" · ");

  return <div className="coach-setup">
    {err && <p className="err">{err}</p>}
    {!chosen ? <>
      <label htmlFor="coach-mode">{t("analysis.setup.mode")}</label>
      <select id="coach-mode" value={mode} onChange={(e) => setMode(e.target.value)}>
        {modes.map((m) => <option key={keyOf(m)} value={keyOf(m)}>{name(m)}</option>)}
      </select>
      <p>{t("analysis.setup.priority")}</p>
      {list && <Countries all={list} chosen={priority} onChange={setPriority} label={t("analysis.setup.add")} />}
      <div className="coach-actions">
        <button type="button" className="btn" disabled={!list?.length} onClick={next}>{t("analysis.setup.next")}</button>
      </div>
      {list && !list.length && <p className="muted">{t("analysis.today.none")}</p>}
    </> : <>
      <p>{t("analysis.setup.countries")}</p>
      <Countries all={list ?? []} chosen={chosen} onChange={setChosen} label={t("analysis.setup.add")} />
      <div className="coach-actions">
        <button type="button" className="btn ghost" onClick={() => setChosen(null)}>{t("analysis.setup.back")}</button>
        <button type="button" className="btn" disabled={busy || !chosen.length} onClick={start}>{t("analysis.setup.confirm")}</button>
      </div>
    </>}
  </div>;
}
