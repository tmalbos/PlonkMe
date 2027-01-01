import Flag from "../../components/Flag.jsx";
import { useI18n } from "../../lib/i18n.jsx";

/** The confirmed countries being worked out, one after another. */
export default function Progress({ names, codes, done }) {
  const { t } = useI18n();
  return <div className="building" role="status">
    <h3>{t("analysis.setup.building")}</h3>
    {names.length > 0 && <progress value={done} max={names.length} />}
    <ul>
      {names.map((name, i) => <li key={name} className={i < done ? "done" : i === done ? "now" : ""}>
        <Flag code={codes[i]} width={56} />{name}
      </li>)}
    </ul>
  </div>;
}
