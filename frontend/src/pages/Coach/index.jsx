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

/** What to study: today's clues, or the plan for one country (#/coach?country=BR, linked from Analysis). */
export default function CoachPage(props) {
  return <div className="coach-page"><CoachContent {...props} /></div>;
}

function CoachContent({ query }) {
  const { t, lang } = useI18n();
  useNamespace("analysis");
  useNamespace("replay");
  useNamespace("country");
  useNamespace("history");
  const { options, error: optError, reload, ready } = useAppFilters("history", { persist: false });
  const [state, setState] = useState(null);
  const [asking, setAsking] = useState(false);
  const [poll, setPoll] = useState(0);
  const { start } = useSync();
  const [err, setErr] = useState("");
  const code = (query.get("country") ?? "").toUpperCase();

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
  const qs = mode ? `match_type=${mode.match_type}&move_type=${mode.move_type}&time_limit=${mode.time_limit}` : "";

  const head = <h2>{t("analysis.coachPage.title")}</h2>;
  if (optError) return <>{head}<ErrorBox message={optError} onRetry={reload} /></>;
  if (!ready || !state) return <>{head}{err ? <ErrorBox message={err} onRetry={() => { setErr(""); setPoll((p) => p + 1); }} /> : <SkeletonRows n={3} h={60} />}</>;
  if (!modesOf(options).length) return <>{head}<div className="empty"><p className="muted">{t("analysis.empty.noGames")}</p><button type="button" className="btn" onClick={start}>{t("analysis.empty.sync")}</button></div></>;

  const { building, week } = state;
  if (building) return <>{head}<Progress names={building.names} codes={building.codes} done={building.done} /></>;
  if (/^[A-Z]{2}$/.test(code) && mode) return <>
    <a className="btn ghost" href="#/coach">← {t("analysis.coachPage.title")}</a>
    <h2><Flag code={code} width={28} /> {new Intl.DisplayNames([lang], { type: "region" }).of(code)}</h2>
    <CountryPlan key={`${code}|${qs}`} code={code} qs={qs} />
  </>;
  // No plan yet, a week that ran out, or "change plan": the questions, starting from the last answers.
  if (asking || (!week && mode)) return <>{head}
    {state.failed && <p className="err">{t("analysis.setup.failed")}</p>}
    <Setup options={options} answers={mode} onStart={() => { setAsking(false); setPoll((p) => p + 1); }} />
  </>;
  if (!week) return <>{head}<Intro options={options} onStart={() => setAsking(true)} /></>;

  const review = (done) => api("/coach/review", { method: "POST", body: { learned: done } })
    .then(() => setPoll((p) => p + 1)).catch((e) => setErr(errorText(e)));
  if (week.ask) return <>{head}{err && <p className="err">{err}</p>}<CheckIn week={week} onDone={review} /></>;

  return <>
    {err && <p className="err">{err}</p>}
    <Week week={week} mode={modeName(mode, t)} onChangePlan={() => setAsking(true)} onLearned={() => setPoll((p) => p + 1)} />
  </>;
}
