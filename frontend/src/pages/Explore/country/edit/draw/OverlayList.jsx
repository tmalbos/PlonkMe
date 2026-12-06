import { useI18n } from "../../../../../lib/i18n.jsx";

// Phone number clues: the overlays of one category (shown on the card only after its area is clicked).
export default function OverlayList({ items, onChange }) {
  const { t } = useI18n();
  const set = (i, v) => onChange(items.map((x, k) => (k === i ? v : x)));
  return <div className="dm-ovl">
    <div className="dm-ovl-head"><b>{t("country.clue.overlays")}</b>
      <button type="button" className="btn ghost" onClick={() => onChange([...items, ""])}>+ {t("country.edit.overlay.add")}</button></div>
    {items.map((v, i) => <div className="dm-ovl-row" key={i}>
      <input type="text" value={v} aria-label={t("country.edit.overlay.nameAria", { n: i + 1 })} placeholder={t("country.edit.overlay.placeholder")} onChange={(e) => set(i, e.target.value)} />
      <button type="button" className="rate-clear" aria-label={t("country.edit.overlay.removeAria", { n: i + 1 })} onClick={() => onChange(items.filter((_, k) => k !== i))}>×</button>
    </div>)}
  </div>;
}
