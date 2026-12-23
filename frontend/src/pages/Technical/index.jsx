import { navigate } from "../../lib/router.js";
import { useI18n, useNamespace } from "../../lib/i18n.jsx";
import AdminExtractor from "./AdminExtractor.jsx";
import CoastTagger from "./CoastTagger.jsx";
import HedgeMap from "./HedgeMap.jsx";
import Polygonizer from "./Polygonizer.jsx";
import StainTool from "./StainTool.jsx";
import Toponyms from "./Toponyms.jsx";

// To add a tool: build a component, import it and add one entry. Tabs appear once there are 2+.
const TOOLS = [
  { id: "polygonizer", label: "technical.tabs.polygonizer", Component: Polygonizer },
  { id: "stain", label: "technical.tabs.stain", Component: StainTool },
  { id: "admin", label: "technical.modes.admin", Component: AdminExtractor },
  { id: "coast", label: "technical.tabs.coast", Component: CoastTagger },
  { id: "toponyms", label: "technical.tabs.toponyms", Component: Toponyms },
  { id: "hedges", label: "technical.tabs.hedges", Component: HedgeMap },
];

export default function Technical({ seg }) {
  const { t } = useI18n();
  useNamespace("technical");
  const tool = TOOLS.find((x) => x.id === seg[0]) ?? TOOLS[0];
  return <>
    <h2>{t("technical.title")}</h2>
    {TOOLS.length > 1 && <nav className="tabs" aria-label={t("technical.tools")}>
      {TOOLS.map((x) => <button key={x.id} type="button" className={x === tool ? "on" : ""}
        aria-current={x === tool ? "page" : undefined} onClick={() => navigate(`/technical/${x.id}`)}>{t(x.label)}</button>)}
    </nav>}
    <tool.Component />
  </>;
}
