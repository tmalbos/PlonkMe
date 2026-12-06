import { useI18n } from "../../lib/i18n.jsx";
import { GRADES } from "./stages.js";

/** The chess-style icon of a grade (frontend/public/grades/<id>.png). */
export default function GradeIcon({ id, size = 22 }) {
  const { t } = useI18n();
  const g = GRADES[id];
  if (!g) return null;
  return <img className="gi" src={`/grades/${id}.png`} alt={t(g.key)} title={t(g.key)} width={size} height={size} />;
}
