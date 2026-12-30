import { useI18n } from "../../lib/i18n.jsx";

/** The confirmed countries being worked out, one after another. */
export default function Progress({ names, done }) {
  const { t } = useI18n();
  return <div className="coach-setup" role="status">
    <h3>{t("analysis.setup.building")}</h3>
    <ul className="progress-list">
      {names.map((name, i) => <li key={name} className={i < done ? "done" : i === done ? "now" : ""}>
        <span>{i < done ? "✓" : ""}</span>{name}
      </li>)}
    </ul>
  </div>;
}
