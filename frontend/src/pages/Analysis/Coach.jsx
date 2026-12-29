import { useEffect, useState } from "react";
import ErrorBox from "../../components/ErrorBox.jsx";
import { SkeletonRows } from "../../components/Skeleton.jsx";
import { api, errorText } from "../../lib/api.js";
import { useI18n, useNamespace } from "../../lib/i18n.jsx";
import LearnedButton from "../Explore/country/learned/LearnedButton.jsx";
import { ClueItem } from "../ReplayReport/index.jsx";
import CoachMap from "./CoachMap.jsx";

/** The clues to learn next in one country, best first. */
export default function Coach({ code, qs }) {
  const { t } = useI18n();
  useNamespace("replay");
  useNamespace("country");
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [full, setFull] = useState(false);
  const url = `/analysis/coach/${code}?${qs}&default_label=${encodeURIComponent(t("analysis.coach.otherwise"))}`;

  useEffect(() => {
    let off = false;
    api(url).then((d) => { if (!off) { setData(d); setErr(""); } }).catch((e) => !off && setErr(errorText(e)));
    return () => { off = true; };
  }, [url, attempt]);

  // Marking a clue as learned asks again without blanking the list.
  const again = () => setAttempt((a) => a + 1);

  if (err) return <ErrorBox message={err} onRetry={again} />;
  if (!data) return <><p className="muted" role="status">{t("analysis.coach.calculating")}</p><SkeletonRows n={2} h={80} /></>;
  return <div className="conf-block">
    <p>{t("analysis.coach.goal", { goal: data.goal, average: data.average, n: data.rounds, cut: data.cut })}</p>
    {data.focus.length > 0 && <ul className="coach-focus">
      {data.focus.map((f) => <li key={f.kind}>{t(`analysis.coach.focus_${f.kind}`, f)}</li>)}
    </ul>}
    {data.steps.length > 0 ? <ul className="rr-act-clues">
      {data.steps.map((s) => <ClueItem key={s.clue.id} onLearned={again}
        c={{ ...s.clue, note: [t("analysis.coach.step", { gain: s.gain, average: s.average }),
          t("analysis.coach.every", { n: s.every }),
          s.clue.parts && t("analysis.coach.only", { parts: s.clue.parts.join(", ") })].filter(Boolean).join(" · ") }} />)}
    </ul> : <p className="muted">{t("analysis.coach.none")}</p>}
    {data.steps.length > 0 && !data.reached && <p className="muted">{t("analysis.coach.short")}</p>}
    {data.steps.length > 0 && <p className="muted">{t("analysis.coach.estimate")}</p>}
    {data.map.hedges.length > 1 && <details className="coach-full" onToggle={(e) => setFull(e.currentTarget.open)}>
      <summary>{t("analysis.coach.fullMap")}</summary>
      {full && <CoachMap code={code} map={data.map} />}
    </details>}
    {data.partly.length > 0 && <>
      <p className="muted conf-title">{t("analysis.coach.partly")}</p>
      {data.partly.map((p) => <div className="coach-partly" key={p.id}>
        <span>{p.title}: {p.parts.join(", ")}</span>
        <LearnedButton cc={code} clue={p} parts={p.parts} onChange={again} />
      </div>)}
    </>}
  </div>;
}
