import { useEffect, useRef, useState } from "react";
import { useI18n } from "../lib/i18n.jsx";
import { TYPES, useSync } from "../lib/sync.jsx";
import "./sync-button.css";

/** Split button: main part syncs, caret opens the match-type picker. Status lives in <SyncChip />. */
export default function SyncButton() {
  const { t } = useI18n();
  const { types, setTypes, running, start } = useSync();
  const [menu, setMenu] = useState(false);
  const box = useRef(null);

  useEffect(() => {
    if (!menu) return;
    const onDown = (e) => { if (box.current && !box.current.contains(e.target)) setMenu(false); };
    const onKey = (e) => { if (e.key === "Escape") setMenu(false); };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
  }, [menu]);

  const toggle = (k) => setTypes((t) => (t.includes(k) ? t.filter((x) => x !== k) : [...t, k]));

  return <div className="split" ref={box}>
    <button type="button" className="btn split-main" onClick={() => { setMenu(false); start(); }} disabled={running || !types.length}>
      <span className={`split-icon ${running ? "spin" : ""}`} aria-hidden="true">↻</span>
      {running ? t("common.sync.running") : t("common.sync.button")}
      {!running && types.length < TYPES.length && types.length > 0 && <span className="split-badge">{types.length}/{TYPES.length}</span>}
    </button>
    <button type="button" className="btn split-caret" aria-haspopup="true" aria-expanded={menu}
      aria-label={t("common.sync.choose")} disabled={running} onClick={() => setMenu((o) => !o)}>{menu ? "▲" : "▼"}</button>
    {menu && <div className="split-menu" role="group" aria-label={t("common.sync.match_types")}>
      <h4>{t("common.sync.heading")}</h4>
      {TYPES.map(([k, labelKey]) => <label className="split-option" key={k}>
        <input type="checkbox" checked={types.includes(k)} onChange={() => toggle(k)} />{t(labelKey)}
      </label>)}
      {!types.length && <p className="split-hint">{t("common.sync.pick_one")}</p>}
    </div>}
  </div>;
}
