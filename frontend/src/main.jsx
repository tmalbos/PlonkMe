import { createRoot } from "react-dom/client";
import App from "./app.jsx";
import { ToastProvider } from "./components/Toast.jsx";
import { api } from "./lib/api.js";
import { I18nProvider, preloadAll, preloadNamespace, tr } from "./lib/i18n.jsx";
import { initMapProvider } from "./lib/mapProviders.js";
import { loadMeta } from "./lib/meta.js";
import { SyncProvider } from "./lib/sync.jsx";
import "./index.css";
import "./ui.css";

const root = createRoot(document.getElementById("root"));
const POLL_MS = 1000;

let lang = "en";
const bootText = (key, fallback) => tr(lang, key) || fallback;
const loadLang = async () => {
  try { lang = (await api("/i18n")).lang || "en"; } catch { lang = "en"; }
  await preloadNamespace(lang, "common").catch(() => {});
};

function Boot({ message, onRetry }) {
  return <div style={{ maxWidth: 560, margin: "15vh auto", padding: "0 20px" }}>
    <div className="card">
      <b>{bootText("common.app.name", "PlonkMe")}</b>
      <p className="muted">{message}</p>
      {onRetry && <button type="button" className="btn ghost" onClick={onRetry}>{bootText("common.boot.retry", "Retry")}</button>}
    </div>
  </div>;
}

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** One readiness probe. Anything unexpected counts as "not ready yet"; the boot screen stays up. */
async function readReady() {
  let r;
  try {
    r = await fetch("/api/ready");
  } catch {
    return false;
  }
  if (r.status === 503) {
    const body = await r.json().catch(() => null);
    if (body?.checks?.geodata === "error") throw new Error("Geo layers failed to load.");
    return false;
  }
  if (r.status >= 500) return false;
  if (!r.ok) throw new Error(`Readiness check failed (${r.status}).`);
  const body = await r.json().catch(() => null);
  if (body?.checks?.geodata === "error") throw new Error("Geo layers failed to load.");
  return body?.ready === true;
}

async function boot() {
  await loadLang();
  try {
    while (!(await readReady())) {
      root.render(<Boot message={bootText("common.boot.starting", "Starting…")} />);
      await wait(POLL_MS);
    }
    await loadLang();
    root.render(<Boot message={bootText("common.boot.loadingSettings", "Loading your settings…")} />);
    await initMapProvider();
    root.render(<Boot message={bootText("common.boot.loadingClues", "Loading clue settings…")} />);
    await loadMeta();
    await preloadAll(lang).catch(() => {});
    root.render(
      <I18nProvider lang={lang}>
        <ToastProvider><SyncProvider><App /></SyncProvider></ToastProvider>
      </I18nProvider>,
    );
  } catch (e) {
    console.error(e);
    root.render(<Boot message={bootText("common.boot.failed", "The app couldn't start.")} onRetry={boot} />);
  }
}

boot();
