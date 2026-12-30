import { useEffect, useState } from "react";
import Flag from "../../components/Flag.jsx";
import { api } from "../../lib/api.js";
import { useI18n } from "../../lib/i18n.jsx";
import { modesOf } from "./modes.js";

/** The first screen: the player's own countries, and one button. */
export default function Intro({ options, onStart }) {
  const { t } = useI18n();
  const [countries, setCountries] = useState([]);
  useEffect(() => {
    const [m] = modesOf(options);
    api(`/coach/candidates?match_type=${m.match_type}&move_type=${m.move_type}&time_limit=${m.time_limit}`)
      .then((d) => setCountries(d.countries.slice(0, 7))).catch(() => {}); // only decoration: the questions report errors
  }, [options]);

  return <div className="intro">
    <div className="intro-flags" aria-hidden="true">
      {countries.map((c, i) => <span key={c.code} style={{ "--turn": `${(i - (countries.length - 1) / 2) * 6}deg` }}><Flag code={c.code} width={96} /></span>)}
    </div>
    <h3>{t("analysis.setup.headline")}</h3>
    <p>{t("analysis.setup.intro")}</p>
    <button type="button" className="btn" onClick={onStart}>{t("analysis.setup.start")}</button>
  </div>;
}
