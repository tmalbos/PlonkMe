import { useState } from "react";
import Flag from "../../components/Flag.jsx";
import { useI18n } from "../../lib/i18n.jsx";
import { Media } from "../Explore/country/ClueCard.jsx";
import { useCountries } from "../Explore/country/countries.js";
import RichText from "../Explore/country/richText.jsx";

/** Before new clues: which of the last ones were learned. */
export default function CheckIn({ week, onDone }) {
  const { t } = useI18n();
  const { idOf } = useCountries();
  const [chosen, setChosen] = useState(() => week.lessons.filter((l) => l.learned).map((l) => l.index));
  const [busy, setBusy] = useState(false);
  const flip = (i) => setChosen((now) => (now.includes(i) ? now.filter((x) => x !== i) : [...now, i]));

  const send = async () => {
    setBusy(true);
    await onDone(chosen);
    setBusy(false);
  };

  return <div className="check">
    <h3>{t("analysis.check.title")}</h3>
    <p className="muted">{t("analysis.check.hint")}</p>
    <div className="check-cards">
      {week.lessons.map((l) => {
        const on = chosen.includes(l.index);
        const c = l.clue;
        const media = c.image || c.svg || (c.scope === "reg" && (c.overlay || c.polygons || c.lines || c.points || c.csv));
        return <article key={l.index} className={`check-card${on ? " on" : ""}`}>
          <header><Flag code={l.code} width={28} /><b>{l.country}</b></header>
          {media && <div className="check-media"><Media cc={idOf(c.cc)} clue={c} /></div>}
          <div className="check-text">
            {c.parts && <strong>{t("analysis.coach.only", { parts: c.parts.join(", ") })}</strong>}
            <RichText text={c.info} />
          </div>
          <button type="button" aria-pressed={on} disabled={l.learned} onClick={() => flip(l.index)}>
            <i aria-hidden="true">{on ? "✓" : ""}</i>{t(on ? "analysis.check.learned" : "analysis.check.mark")}
          </button>
        </article>;
      })}
    </div>
    <div className="coach-actions">
      <button type="button" className="btn" disabled={busy} onClick={send}>
        {chosen.length ? t("analysis.check.next", { n: chosen.length, total: week.lessons.length }) : t("analysis.check.none")}
      </button>
    </div>
  </div>;
}
