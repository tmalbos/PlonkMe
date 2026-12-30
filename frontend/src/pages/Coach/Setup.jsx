import { useEffect, useState } from "react";
import Flag from "../../components/Flag.jsx";
import { api, errorText } from "../../lib/api.js";
import { MATCH_TYPE_LABELS, MOVE_TYPE_LABELS, tlKey, tlLabel } from "../../lib/format.js";
import { useI18n } from "../../lib/i18n.jsx";
import Countries from "./Countries.jsx";
import Steps from "./Steps.jsx";

const keyOf = (m) => `${m.match_type}|${m.move_type}|${m.time_limit}`;

/** The three questions before a week: the mode, what to put first, and the countries. */
export default function Setup({ options, answers, onStart }) {
  const { t } = useI18n();
  const modes = options.combos.map((c) => ({ match_type: c.match_type, move_type: c.move_type, time_limit: tlKey(c.time_limit_sec) }));
  const usual = options.default ? keyOf({ ...options.default, time_limit: tlKey(options.default.time_limit_sec) }) : keyOf(modes[0]);
  const [step, setStep] = useState(0);
  const [mode, setMode] = useState(answers ? keyOf(answers) : usual);
  const [priority, setPriority] = useState(answers?.priority ?? []);
  const [list, setList] = useState(null); // the countries of the chosen mode
  const [chosen, setChosen] = useState([]);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [match_type, move_type, time_limit] = mode.split("|");
  const query = (extra = "") => `/coach/candidates?match_type=${match_type}&move_type=${move_type}&time_limit=${time_limit}${extra}`;
  const toggle = (set) => (code) => set((now) => (now.includes(code) ? now.filter((c) => c !== code) : [...now, code]));
  const fail = (e) => setErr(errorText(e));

  useEffect(() => {
    let off = false;
    setList(null); setErr("");
    api(query()).then((d) => !off && setList(d.countries)).catch((e) => !off && fail(e));
    return () => { off = true; };
  }, [mode]);

  const propose = () => api(query(`&priority=${priority.join(",")}`)).then((d) => { setChosen(d.proposed); setStep(2); }).catch(fail);
  const start = async () => {
    setBusy(true);
    try {
      await api("/coach/plan", { method: "POST", body: { match_type, move_type, time_limit, priority, countries: chosen } });
      onStart();
    } catch (e) { fail(e); setBusy(false); }
  };

  const match = (m) => (MATCH_TYPE_LABELS[m.match_type] ? t(`common.matchTypes.${m.match_type}`) : m.match_type);
  const move = (m) => (MOVE_TYPE_LABELS[m.move_type] ? t(`common.moveTypes.${m.move_type}`) : m.move_type);
  const limit = (m) => tlLabel(m.time_limit === "null" ? null : Number(m.time_limit), t);

  return <div className="coach-setup">
    <Steps at={step} names={["stepMode", "stepPriority", "stepCountries"].map((k) => t(`analysis.setup.${k}`))} />
    {err && <p className="err">{err}</p>}

    {step === 0 && <>
      <h3>{t("analysis.setup.mode")}</h3>
      <div className="modes">
        {modes.map((m) => <button type="button" key={keyOf(m)} className="mode" aria-pressed={keyOf(m) === mode}
          onClick={() => { setMode(keyOf(m)); setPriority([]); }}>
          <b>{move(m)}</b><span>{match(m)}, {limit(m)}</span>
        </button>)}
      </div>
    </>}

    {step === 1 && <>
      <h3>{t("analysis.setup.priority")}</h3>
      <p className="muted">{t("analysis.setup.priorityHint")}</p>
      {list && <Countries all={list} chosen={priority} onToggle={toggle(setPriority)} />}
    </>}

    {step === 2 && <>
      <h3>{t("analysis.setup.countries")}</h3>
      <p className="muted">{t("analysis.setup.countriesHint")}</p>
      <div className="picked">
        {chosen.map((code) => {
          const c = list?.find((x) => x.code === code);
          return c && <div key={code} className="picked-card">
            <Flag code={code} width={80} />
            <b>{c.name}</b>
            <span>{t("analysis.setup.stats", { average: c.average, n: c.rounds })}</span>
            {priority.includes(code) && <em>{t("analysis.setup.first")}</em>}
          </div>;
        })}
      </div>
      <details className="swap">
        <summary>{t("analysis.setup.swap")}</summary>
        {list && <Countries all={list} chosen={chosen} onToggle={toggle(setChosen)} />}
      </details>
    </>}

    {list && !list.length && <p className="muted">{t("analysis.today.none")}</p>}
    <div className="coach-actions">
      {step > 0 && <button type="button" className="btn ghost" onClick={() => setStep(step - 1)}>{t("analysis.setup.back")}</button>}
      {step === 0 && <button type="button" className="btn" disabled={!list?.length} onClick={() => setStep(1)}>{t("analysis.setup.next")}</button>}
      {step === 1 && <button type="button" className="btn" onClick={propose}>{t(priority.length ? "analysis.setup.next" : "analysis.setup.skip")}</button>}
      {step === 2 && <button type="button" className="btn" disabled={busy || !chosen.length} onClick={start}>{t("analysis.setup.confirm")}</button>}
    </div>
  </div>;
}
