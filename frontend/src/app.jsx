import SyncChip from "./components/SyncChip.jsx";
import { useI18n } from "./lib/i18n.jsx";
import { useHashRoute } from "./lib/router.js";
import { useSync } from "./lib/sync.jsx";
import Analysis from "./pages/Analysis/index.jsx";
import Coach from "./pages/Coach/index.jsx";
import Explore from "./pages/Explore/index.jsx";
import History from "./pages/History.jsx";
import Settings from "./pages/Settings.jsx";
import Study from "./pages/Study/index.jsx";
import Technical from "./pages/Technical/index.jsx";

// [url key, rail label, component]. The URL is the source of truth: #/explore/AR, #/analysis/country, ...
const PAGES = [
  ["explore", "common.nav.explore", Explore],
  ["history", "common.nav.history", History],
  ["coach", "common.nav.coach", Coach],
  ["analysis", "common.nav.analysis", Analysis],
  ["study", "common.nav.study", Study],
  ["technical", "common.nav.technical", Technical],
  ["settings", "common.nav.settings", Settings],
];

export default function App() {
  const { segments, query } = useHashRoute();
  const [key, ...seg] = segments;
  const [page, , Page] = PAGES.find((p) => p[0] === key) ?? PAGES[0];
  const { running, types, start } = useSync();
  const { t } = useI18n();
  return <div className="app">
    <div className="rail-wrap">
      <nav className="rail" aria-label={t("common.nav.label")}><h1>{t("common.app.name")}</h1>
        {PAGES.map(([k, label]) => <a key={k} href={`#/${k}`} className={k === page ? "on" : ""} aria-current={k === page ? "page" : undefined}>{t(label)}</a>)}
        <button type="button" className="rail-sync" onClick={start} disabled={running || !types.length}>
          <span className={`split-icon ${running ? "spin" : ""}`} aria-hidden="true">↻</span>{running ? t("common.sync.running") : t("common.sync.button")}
        </button>
      </nav>
    </div>
    <main className={page === "explore" ? "bleed" : undefined}><Page seg={seg} query={query} /></main>
    <SyncChip />
  </div>;
}
