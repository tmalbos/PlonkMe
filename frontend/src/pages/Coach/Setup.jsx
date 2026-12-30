import { useEffect, useState } from "react";
import Flag from "../../components/Flag.jsx";
import { api, errorText } from "../../lib/api.js";
import { useI18n } from "../../lib/i18n.jsx";
import Countries from "./Countries.jsx";
import { keyOf, modeName, modesOf } from "./modes.js";
import Steps from "./Steps.jsx";

/** The two questions before a week: the mode and the countries. */
export default function Setup({ options, answers, onStart }) {
  const { t } = useI18n();
  const modes = modesOf(options);
  const [step, setStep] = useState(0);
  const [picked, setPicked] = useState(answers ? keyOf(answers) : "");
  const mode = modes.find((m) => keyOf(m) === picked) ?? modes[0];
  const [list, setList] = useState(null); // the countries of the chosen mode
  const [chosen, setChosen] = useState([]);
  const [adding, setAdding] = useState(false);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const fail = (e) => setErr(errorText(e));

  useEffect(() => {
    let off = false;
    setList(null); setErr("");
    api(`/coach/candidates?match_type=${mode.match_type}&move_type=${mode.move_type}&time_limit=${mode.time_limit}`)
      .then((d) => {
        if (off) return;
        // the last plan's countries, when it was for this mode
        const last = answers && keyOf(answers) === keyOf(mode) ? answers.countries : [];
        const kept = last.filter((code) => d.countries.some((c) => c.code === code));
        setList(d.countries);
        setChosen(kept.length ? kept : d.proposed);
      })
      .catch((e) => !off && fail(e));
    return () => { off = true; };
  }, [keyOf(mode)]);

  const start = async () => {
    setBusy(true);
    try {
      await api("/coach/plan", { method: "POST", body: { ...mode, countries: chosen } });
      onStart();
    } catch (e) { fail(e); setBusy(false); }
  };
  const rest = list?.filter((c) => !chosen.includes(c.code)) ?? [];

  return <div className="coach-setup">
    <Steps at={step} names={["stepMode", "stepCountries"].map((k) => t(`analysis.setup.${k}`))} />
    {err && <p className="err">{err}</p>}

    {step === 0 && <>
      <h3>{t("analysis.setup.mode")}</h3>
      <div className="modes">
        {modes.map((m) => <button type="button" key={keyOf(m)} className="mode" aria-pressed={keyOf(m) === keyOf(mode)}
          onClick={() => setPicked(keyOf(m))}><b>{modeName(m, t)}</b></button>)}
      </div>
    </>}

    {step === 1 && <>
      <h3>{t("analysis.setup.countries")}</h3>
      <div className="picked">
        {chosen.map((code) => {
          const c = list?.find((x) => x.code === code);
          return c && <div key={code} className="picked-card">
            <button type="button" className="picked-remove" aria-label={t("analysis.setup.remove", { name: c.name })}
              onClick={() => setChosen((now) => now.filter((x) => x !== code))}>×</button>
            <Flag code={code} width={80} />
            <b>{c.name}</b>
            <span>{t("analysis.setup.stats", { average: c.average, n: c.rounds })}</span>
          </div>;
        })}
        {rest.length > 0 && <button type="button" className="picked-card picked-add" aria-expanded={adding} onClick={() => setAdding((a) => !a)}>
          <i aria-hidden="true">+</i><b>{t("analysis.setup.more")}</b>
        </button>}
      </div>
      {adding && rest.length > 0 && <Countries all={rest} chosen={[]} onToggle={(code) => setChosen((now) => [...now, code])} />}
    </>}

    {list && !list.length && <p className="muted">{t("analysis.today.none")}</p>}
    <div className="coach-actions">
      {step === 1 && <button type="button" className="btn ghost" onClick={() => setStep(0)}>{t("analysis.setup.back")}</button>}
      {step === 0 && <button type="button" className="btn" disabled={!list?.length} onClick={() => setStep(1)}>{t("analysis.setup.next")}</button>}
      {step === 1 && <button type="button" className="btn" disabled={busy || !chosen.length} onClick={start}>{t("analysis.setup.confirm")}</button>}
    </div>
  </div>;
}
