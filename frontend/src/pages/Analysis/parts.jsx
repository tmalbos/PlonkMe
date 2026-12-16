import Flag from "../../components/Flag.jsx";
import { num } from "../../lib/format.js";
import { useI18n } from "../../lib/i18n.jsx";
import { tierHue, tierIndex } from "../../lib/tiers.js";

export function TierChip({ tiers, label }) {
  const i = tierIndex(tiers, label);
  if (i < 0) return <span className="tier none">{label || "—"}</span>;
  return <span className="tier" style={{ "--h": tierHue(i, tiers.length) }}>{label}</span>;
}

// Backend arrows already mean "better" (↑) or "worse" (↓), whatever the underlying number does.
const TREND = {
  "↑": { cls: "up", icon: "▲", key: "analysis.trend.improving" },
  "↓": { cls: "down", icon: "▼", key: "analysis.trend.slipping" },
  "→": { cls: "flat", icon: "●", key: "analysis.trend.steady" },
};
export function TrendBadge({ arrow, hint }) {
  const { t } = useI18n();
  const trend = TREND[arrow] ?? TREND["→"];
  return <span className={`trend ${trend.cls}`} title={hint ?? t("analysis.trend.hint")}><span aria-hidden="true">{trend.icon}</span>{t(trend.key)}</span>;
}

const Place = ({ name, code }) => <span className="conf-place">{code && <Flag code={code} width={22} />}{name}</span>;

/** "Spain → Portugal ×5 ~300 km": the real place, what you guessed, how often, how far off. */
export function ConfusionRow({ c }) {
  const { t, lang } = useI18n();
  return <div className="conf-row" title={t("analysis.confusion.realToGuess")}>
    <Place name={c.real} code={c.real_code} />
    <span className="conf-arrow" role="img" aria-label={t("analysis.confusion.guessedAs")}>→</span>
    <Place name={c.guess} code={c.guess_code} />
    <span className="conf-n" title={t("analysis.confusion.times")}>×{c.freq}</span>
    <span className="muted">~{num(c.avg_km, lang)} km</span>
  </div>;
}
