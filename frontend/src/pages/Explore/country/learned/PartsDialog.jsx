import { useEffect, useRef, useState } from "react";
import { useI18n } from "../../../../lib/i18n.jsx";

/** Which areas of a map-only clue are already known. */
export default function PartsDialog({ parts, initial, busy, onSave, onClose }) {
  const { t } = useI18n();
  const ref = useRef(null);
  const [chosen, setChosen] = useState(() => new Set(initial));
  useEffect(() => { ref.current.showModal(); }, []);

  const flip = (part) => setChosen((current) => {
    const next = new Set(current);
    if (!next.delete(part)) next.add(part);
    return next;
  });

  return <dialog ref={ref} className="parts-dialog" onClose={onClose} aria-label={t("country.clue.partsTitle")}>
    <b>{t("country.clue.partsTitle")}</b>
    <div className="parts-tools">
      <button type="button" className="btn ghost" onClick={() => setChosen(new Set(parts))}>{t("country.clue.partsAll")}</button>
      <button type="button" className="btn ghost" onClick={() => setChosen(new Set())}>{t("country.clue.partsNone")}</button>
    </div>
    <div className="parts-list">
      {parts.map((part) => <label key={part}>
        <input type="checkbox" checked={chosen.has(part)} onChange={() => flip(part)} /> {part}
      </label>)}
    </div>
    <div className="parts-tools">
      <button type="button" className="btn ghost" onClick={onClose}>{t("country.clue.partsCancel")}</button>
      <button type="button" className="btn" disabled={busy} onClick={() => onSave(parts.filter((part) => chosen.has(part)))}>{t("country.clue.partsSave")}</button>
    </div>
  </dialog>;
}
