import RatingDots from "../RatingDots.jsx";
import { RATINGS } from "../../tags.js";
import { useI18n } from "../../../../../lib/i18n.jsx";

export default function Ratings({ rating, onChange, clue }) {
  const { t } = useI18n();
  return <div className="ed-extra">
    <div className="rates-dots">
      {RATINGS.map(([k]) => <RatingDots key={k} label={t(`country.edit.ratings.${k}`)}
        lo={t(`country.edit.ratings.${k}Lo`)} hi={t(`country.edit.ratings.${k}Hi`)} value={rating[k]}
        onChange={(v) => onChange(k, v)} />)}
      {!clue && <p className="muted">{t("country.edit.ratings.hint")}</p>}
    </div>
  </div>;
}
