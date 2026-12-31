import { useEffect, useState } from "react";
import ErrorBox from "../../components/ErrorBox.jsx";
import Flag from "../../components/Flag.jsx";
import { SkeletonRows } from "../../components/Skeleton.jsx";
import { api, errorText } from "../../lib/api.js";
import { useAppFilters } from "../../lib/filters.js";
import { useI18n, useNamespace } from "../../lib/i18n.jsx";
import { useSync } from "../../lib/sync.jsx";
import CountryPlan from "../Analysis/Coach.jsx";
import "../Analysis/analysis.css";
import CheckIn from "./CheckIn.jsx";
import Intro from "./Intro.jsx";
import { modeName, modesOf } from "./modes.js";
import Progress from "./Progress.jsx";
import Setup from "./Setup.jsx";
import Week from "./Week.jsx";
import "./coach.css";

/** What to study: today's clues, and the plan for any one country (#/coach?country=BR). */
export default function CoachPage(props) {
  return <div className="coach-page"><CoachContent {...props} /></div>;
}

function CoachContent({ query }) {
  const { t } = useI18n();
  useNamespace("analysis");
  useNamespace("replay");
  useNamespace("country");
  useNamespace("history");
  const { options, error: optError, reload, ready } = useAppFilters(false, { persist: false });
  const [state, setState] = useState(null);
  const [asking, setAsking] = useState(false);
  const [poll, setPoll] = useState(0);
  const { start } = useSync();
  const [countries, setCountries] = useState(null);
  const [err, setErr] = useState("");
  const [attempt, setAttempt] = useState(0);
  const code = query.get("country") ?? "";

  useEffect(() => {
    let off = false;
    api("/coach/state").then((d) => !off && setState(d)).catch((e) => !off && setErr(errorText(e)));
    return () => { off = true; };
  }, [poll]);
  useEffect(() => {
    if (!state?.building) return undefined;
    const timer = setTimeout(() => setPoll((p) => p + 1), 1000);
    return () => clearTimeout(timer);
  }, [state]);

  const mode = state?.answers;
  const usable = !!state?.week && !!mode;
  const qs = mode ? `match_type=${mode.match_type}&move_type=${mode.move_type}&time_limit=${mode.time_limit}` : "";

  useEffect(() => {
    if (!usable) return undefined;
    let off = false;
    setCountries(null); setErr("");
    api(`/analysis/country?${qs}`)
      .then((d) => !off && setCountries(d.zones.filter((z) => z.code).sort((a, b) => b.total - a.total)))
      .catch((e) => !off && setErr(errorText(e)));
    return () => { off = true; };
  }, [usable, qs, attempt]);

  const head = <h2>{t("analysis.coachPage.title")}</h2>;
  if (optError) return <>{head}<ErrorBox message={optError} onRetry={reload} /></>;
  if (!ready || !state) return <>{head}{err ? <ErrorBox message={err} onRetry={() => { setErr(""); setPoll((p) => p + 1); }} /> : <SkeletonRows n={3} h={60} />}</>;
  if (!modesOf(options).length) return <>{head}<div className="empty"><p className="muted">{t("analysis.empty.noGames")}</p><button type="button" className="btn" onClick={start}>{t("analysis.empty.sync")}</button></div></>;

  const { building, week } = state;
  if (building) return <>{head}<Progress names={building.names} done={building.done} /></>;
  // No plan yet, a week that ran out, or "change plan": the questions, starting from the last answers.
  if (asking || (!week && mode)) return <>{head}
    {state.failed && <p className="err">{t("analysis.setup.failed")}</p>}
    <Setup options={options} answers={mode} onStart={() => { setAsking(false); setPoll((p) => p + 1); }} />
  </>;
  if (!week) return <>{head}<Intro options={options} onStart={() => setAsking(true)} /></>;

  const review = (done) => api("/coach/review", { method: "POST", body: { learned: done } })
    .then(() => setPoll((p) => p + 1)).catch((e) => setErr(errorText(e)));
  if (week.ask) return <>{head}{err && <p className="err">{err}</p>}<CheckIn week={week} onDone={review} /></>;

  const chosen = countries?.find((c) => c.code === code);
  return <>{head}
    <div className="coach-mode">
      <span className="muted">{modeName(mode, t)}</span>
      <button type="button" className="btn ghost" onClick={() => setAsking(true)}>{t("analysis.setup.change")}</button>
    </div>
    <Week week={week} />
    <h3>{t("analysis.coachPage.byCountry")}</h3>
    {err ? <ErrorBox message={err} onRetry={() => setAttempt((a) => a + 1)} />
      : !countries ? <SkeletonRows n={1} h={34} />
        : <>
          <div className="coach-pick">
            {chosen && <Flag code={chosen.code} width={28} />}
            <select aria-label={t("analysis.coachPage.country")} value={chosen?.code ?? ""}
              onChange={(e) => { window.location.hash = `#/coach?country=${e.target.value}`; }}>
              <option value="" disabled>{t("analysis.coachPage.choose")}</option>
              {countries.map((c) => <option key={c.code} value={c.code}>{c.name} · {t("analysis.rounds", { n: c.total })}</option>)}
            </select>
          </div>
          {chosen && <CountryPlan key={`${chosen.code}|${qs}`} code={chosen.code} qs={qs} />}
        </>}
  </>;
}
