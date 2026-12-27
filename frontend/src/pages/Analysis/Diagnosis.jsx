import { useEffect, useRef, useState } from "react";
import ErrorBox from "../../components/ErrorBox.jsx";
import { SkeletonRows } from "../../components/Skeleton.jsx";
import { api, errorText } from "../../lib/api.js";
import { useI18n } from "../../lib/i18n.jsx";

const pct = (share) => `${Math.round(share * 100)}%`;

/** Where the points of one country are lost. Each bar is a share of all the lost points. */
export default function Diagnosis({ code, qs }) {
  const { t } = useI18n();
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [attempt, setAttempt] = useState(0);
  const url = `/analysis/diagnosis/${code}?${qs}`;
  // It is heavy to work out and every open card has one: only ask once it is about to be seen.
  const spot = useRef(null);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    if (seen || !spot.current) return undefined;
    const watch = new IntersectionObserver(([entry]) => entry.isIntersecting && setSeen(true), { rootMargin: "200px" });
    watch.observe(spot.current);
    return () => watch.disconnect();
  }, [seen]);

  useEffect(() => {
    if (!seen) return undefined;
    let off = false;
    api(url).then((d) => { if (!off) { setData(d); setErr(""); } }).catch((e) => !off && setErr(errorText(e)));
    return () => { off = true; };
  }, [url, attempt, seen]);

  if (err) return <ErrorBox message={err} onRetry={() => setAttempt((a) => a + 1)} />;
  if (!data) return <div ref={spot}><SkeletonRows n={3} h={40} /></div>;

  const bars = (title, rows) => rows.length > 0 && <section>
    <h4>{title}</h4>
    {rows.map((r) => <div className="diag-row" key={r.label}>
      <span className="diag-name">{r.label}</span>
      <span className="diag-bar"><i style={{ width: pct(r.share) }} /></span>
      <b>{pct(r.share)}</b>
      <span className="muted">{t("analysis.diag.detail", { average: r.average, n: r.rounds })}</span>
    </div>)}
  </section>;
  const named = (list) => list.map((g) => ({ ...g, label: g.name }));
  const use = data.learned;

  return <div className="diag">
    <p className="muted">{t("analysis.diag.intro", { n: data.rounds, average: data.average })}</p>
    {bars(t("analysis.diag.abroad", { share: pct(data.abroad.share) }), named(data.abroad.top))}
    {bars(t("analysis.diag.areas"), data.areas.map((g) => ({ ...g, label: t(`analysis.diag.${g.name}`) })))}
    {bars(t("analysis.diag.regions"), named(data.regions))}
    <section>
      <h4>{t("analysis.diag.learned")}</h4>
      {data.why_not && <p className="muted">{t(`analysis.diag.no_${data.why_not}`)}</p>}
      {use && use.rounds === 0 && <p className="muted">{t("analysis.diag.never")}</p>}
      {use && use.rounds > 0 && <>
        <p>{t("analysis.diag.applied", { n: use.rounds, average: use.average, suggested: use.suggested })}</p>
        {["outside", "loose", "good"].map((kind) => <div className={`diag-row ${kind}`} key={kind}>
          <span className="diag-name">{t(`analysis.diag.${kind}`)}</span>
          <span className="diag-bar"><i style={{ width: pct(use[kind] / use.rounds) }} /></span>
          <b>{use[kind]}</b>
          <span className="muted">{t(`analysis.diag.${kind}Why`)}</span>
        </div>)}
      </>}
    </section>
  </div>;
}
