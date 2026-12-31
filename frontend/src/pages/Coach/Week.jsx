import Flag from "../../components/Flag.jsx";
import { useI18n } from "../../lib/i18n.jsx";
import LearnedButton from "../Explore/country/learned/LearnedButton.jsx";
import { ClueItem } from "../ReplayReport/index.jsx";
import ClueMap from "./ClueMap.jsx";
import practiceMaps from "./practiceMaps.js";

const keyOf = (l) => `${l.code}-${l.clue.id}-${l.clue.parts?.join()}`;

/** Today's share of the week: the clues of a country, one map for all of them and where to practise. */
export default function Week({ week, mode, onChangePlan, onLearned }) {
  const { t } = useI18n();
  // Plans made before days were of one country can still mix two.
  const codes = [...new Set(week.lessons.map((l) => l.code))];
  return <section>
    <details className="week">
      <summary aria-label={`${t("analysis.today.week")}: ${t("analysis.today.progress", { n: week.learned, total: week.total })}`}>
        <progress value={week.learned} max={week.total} />{week.learned}/{week.total}
      </summary>
      <div className="week-panel">
        <ul className="week-countries">
          {week.countries.map((c) => <li key={c.code}>
            <Flag code={c.code} width={28} /><b>{c.name}</b>
            <span className="muted">{t("analysis.today.count", { n: c.lessons })}</span>
          </li>)}
        </ul>
        <span className="muted">{mode}</span>
        <button type="button" className="btn ghost" onClick={onChangePlan}>{t("analysis.setup.change")}</button>
      </div>
    </details>
    {codes.map((code) => <Day key={code} place={week.places[code]} lessons={week.lessons.filter((l) => l.code === code)} onLearned={onLearned} />)}
  </section>;
}

function Day({ place, lessons, onLearned }) {
  const { t } = useI18n();
  const { code, country } = lessons[0];
  const maps = [...new Set(lessons.map((l) => practiceMaps[`${code}/${l.clue.id}`] ?? practiceMaps[code]).filter(Boolean))];
  return <>
    <h2 className="day-title"><Flag code={code} width={36} />{country}</h2>
    {lessons.map((l) => <article className="today-lesson" key={keyOf(l)}>
      <ul className="rr-act-clues">
        <ClueItem c={{ ...l.clue, note: l.clue.parts && t("analysis.coach.only", { parts: l.clue.parts.join(", ") }) }}
          action={<LearnedButton text cc={l.clue.cc} clue={l.clue} parts={l.clue.parts} onChange={onLearned} />} />
      </ul>
    </article>)}
    <ClueMap id={lessons.map(keyOf).join("|")} place={place} lessons={lessons} />
    {maps.length > 0 && <div className="practice">
      {maps.map((url, i) => <a className="btn" key={url} href={url} target="_blank" rel="noreferrer">
        {t("analysis.today.practice", { country })}{maps.length > 1 ? ` (${i + 1})` : ""}
      </a>)}
    </div>}
  </>;
}
