import { useEffect, useState } from "react";
import ErrorBox from "../../components/ErrorBox.jsx";
import { SkeletonRows } from "../../components/Skeleton.jsx";
import { api, errorText } from "../../lib/api.js";
import { useI18n, useNamespace } from "../../lib/i18n.jsx";
import { ClueItem } from "../ReplayReport/index.jsx";

/** Today's share of the week's lessons. */
export default function Today({ qs }) {
  const { t } = useI18n();
  useNamespace("replay");
  useNamespace("country");
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [attempt, setAttempt] = useState(0);
  const url = `/coach/week?${qs}&default_label=${encodeURIComponent(t("analysis.coach.otherwise"))}`;

  useEffect(() => {
    let off = false;
    setData(null); setErr("");
    api(url).then((d) => !off && setData(d)).catch((e) => !off && setErr(errorText(e)));
    return () => { off = true; };
  }, [url, attempt]);

  return <section className="today">
    <h3>{t("analysis.today.title")}{data?.days > 0 && <span className="muted"> · {t("analysis.today.day", { day: data.day, days: data.days })}</span>}</h3>
    {err ? <ErrorBox message={err} onRetry={() => setAttempt((a) => a + 1)} />
      : !data ? <><p className="muted" role="status">{t("analysis.today.preparing")}</p><SkeletonRows n={2} h={80} /></>
        : data.lessons.length === 0 ? <p className="muted">{t("analysis.today.none")}</p>
          : <ul className="rr-act-clues">
            {data.lessons.map((l) => <ClueItem key={`${l.code}-${l.clue.id}-${l.clue.parts?.join()}`}
              c={{ ...l.clue, note: [l.country, l.clue.parts && t("analysis.coach.only", { parts: l.clue.parts.join(", ") })].filter(Boolean).join(" · ") }} />)}
          </ul>}
  </section>;
}
