import Flag from "../../components/Flag.jsx";
import { useI18n } from "../../lib/i18n.jsx";
import { ClueItem } from "../ReplayReport/index.jsx";
import ClueMap from "./ClueMap.jsx";

/** Today's share of the week, each clue with its map underneath. */
export default function Week({ week }) {
  const { t } = useI18n();
  return <section>
    <ul className="week-countries">
      {week.countries.map((c) => <li key={c.code}>
        <Flag code={c.code} width={28} /><b>{c.name}</b>
        <span className="muted">{t("analysis.today.count", { n: c.lessons })}</span>
      </li>)}
    </ul>
    <h3>{t("analysis.today.title")}<span className="muted"> · {t("analysis.today.progress", { n: week.learned, total: week.total })}</span></h3>
    {week.lessons.map((l) => {
      const key = `${l.code}-${l.clue.id}-${l.clue.parts?.join()}`;
      return <article className="today-lesson" key={key}>
        <ul className="rr-act-clues">
          <ClueItem c={{ ...l.clue, note: [l.country, l.clue.parts && t("analysis.coach.only", { parts: l.clue.parts.join(", ") })].filter(Boolean).join(" · ") }} />
        </ul>
        {l.map && <ClueMap id={key} place={week.places[l.code]} map={l.map} />}
      </article>;
    })}
  </section>;
}
