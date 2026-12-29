import Flag from "../../components/Flag.jsx";
import { useI18n } from "../../lib/i18n.jsx";
import { ClueItem } from "../ReplayReport/index.jsx";
import MiniMap from "./MiniMap.jsx";

/** Today's share of the week, each clue with where to guess when you see it. */
export default function Week({ week }) {
  const { t } = useI18n();
  return <section>
    <h3>{t("analysis.today.title")}<span className="muted"> · {t("analysis.today.day", { day: week.day, days: week.days })}</span></h3>
    {week.lessons.map((l) => {
      const place = week.places[l.code];
      return <div className="today-lesson" key={`${l.code}-${l.clue.id}-${l.clue.parts?.join()}`}>
        <ul className="rr-act-clues">
          <ClueItem c={{ ...l.clue, note: [l.country, l.clue.parts && t("analysis.coach.only", { parts: l.clue.parts.join(", ") })].filter(Boolean).join(" · ") }} />
        </ul>
        {l.map && <div className="today-maps">
          <MiniMap outline={place.outline} area={l.map.area} point={l.map.point} caption={t("analysis.today.see")} />
          {l.map.cross.map((c) => <MiniMap key={c.with} outline={place.outline} area={c.area} point={c.point}
            caption={t("analysis.today.also", { name: c.with })} />)}
        </div>}
      </div>;
    })}
    <h4>{t("analysis.today.nothing")}</h4>
    <div className="today-maps">
      {Object.entries(week.places).map(([code, place]) => <div key={code} className="today-default">
        <span><Flag code={code} width={20} /> {place.name}</span>
        <MiniMap outline={place.outline} point={place.point} caption={t("analysis.today.guessHere")} />
      </div>)}
    </div>
  </section>;
}
