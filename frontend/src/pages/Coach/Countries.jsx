import { useState } from "react";
import Flag from "../../components/Flag.jsx";
import { useI18n } from "../../lib/i18n.jsx";

const SHOWN = 12;

/** Countries as tiles to switch on and off, the most worth studying first. */
export default function Countries({ all, chosen, onToggle }) {
  const { t } = useI18n();
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const found = all.filter((c) => c.name.toLowerCase().includes(query.trim().toLowerCase()));
  const shown = open || query ? found : found.filter((c, i) => i < SHOWN || chosen.includes(c.code));

  return <div className="tiles-block">
    {all.length > SHOWN && <input type="search" className="tiles-search" value={query} onChange={(e) => setQuery(e.target.value)}
      placeholder={t("analysis.setup.search")} aria-label={t("analysis.setup.search")} />}
    <div className="tiles">
      {shown.map((c) => <button type="button" key={c.code} className="tile" aria-pressed={chosen.includes(c.code)} onClick={() => onToggle(c.code)}>
        <Flag code={c.code} width={56} />
        <b>{c.name}</b>
        <span>{t("analysis.setup.stats", { average: c.average, n: c.rounds })}</span>
      </button>)}
    </div>
    {!query && found.length > shown.length && <button type="button" className="tiles-more" onClick={() => setOpen(true)}>
      {t("analysis.setup.all", { n: found.length })}</button>}
  </div>;
}
