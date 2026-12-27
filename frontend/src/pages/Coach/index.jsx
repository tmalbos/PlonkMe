import { useEffect, useState } from "react";
import ErrorBox from "../../components/ErrorBox.jsx";
import FilterBar from "../../components/FilterBar.jsx";
import Flag from "../../components/Flag.jsx";
import { SkeletonRows } from "../../components/Skeleton.jsx";
import { api, errorText } from "../../lib/api.js";
import { useAppFilters } from "../../lib/filters.js";
import { useI18n, useNamespace } from "../../lib/i18n.jsx";
import { useSync } from "../../lib/sync.jsx";
import CountryPlan from "../Analysis/Coach.jsx";
import Today from "../Analysis/Today.jsx";
import "../Analysis/analysis.css";

/** What to study: today's clues, and the plan for any one country (#/coach?country=BR). */
export default function CoachPage({ query }) {
  const { t } = useI18n();
  useNamespace("analysis");
  const { f, options, error: optError, reload, ready } = useAppFilters(true);
  const { start } = useSync();
  const [countries, setCountries] = useState(null);
  const [err, setErr] = useState("");
  const [attempt, setAttempt] = useState(0);
  const code = query.get("country") ?? "";

  const usable = ready && !!f.matchType && !!f.moveType && f.timeLimit !== "any";
  const qs = `match_type=${f.matchType}&move_type=${f.moveType}&time_limit=${f.timeLimit}`;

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
  if (!ready) return <>{head}<SkeletonRows n={3} h={60} /></>;
  if (!options.combos.length) return <>{head}<div className="empty"><p className="muted">{t("analysis.empty.noGames")}</p><button type="button" className="btn" onClick={start}>{t("analysis.empty.sync")}</button></div></>;

  const chosen = countries?.find((c) => c.code === code);
  return <>{head}
    <FilterBar f={f} options={options} exact />
    {usable && <Today qs={qs} />}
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
