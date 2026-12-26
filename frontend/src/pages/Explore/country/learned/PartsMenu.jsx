import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useI18n } from "../../../../lib/i18n.jsx";

/** Which areas of a map-only clue are already known: a dropdown under its button, saved on every click. */
export default function PartsMenu({ anchor, parts, chosen, onChange, onClose }) {
  const { t } = useI18n();
  const ref = useRef(null);
  const [at, setAt] = useState(null);
  const short = parts.every((part) => part.length <= 6); // codes fit in columns, names get a line each
  const all = chosen.size === parts.length;

  // In the page, not in the card: the card may clip it, or be draggable.
  useLayoutEffect(() => {
    const place = () => {
      const button = anchor.getBoundingClientRect();
      const { offsetWidth: width, offsetHeight: height } = ref.current;
      const below = button.bottom + 6 + height <= window.innerHeight || button.top < height + 6;
      setAt({
        left: Math.max(8, button.right - width) + window.scrollX,
        top: (below ? button.bottom + 6 : button.top - height - 6) + window.scrollY,
      });
    };
    place();
    window.addEventListener("resize", place);
    return () => window.removeEventListener("resize", place);
  }, [anchor]);

  useEffect(() => { ref.current.querySelector("button").focus({ preventScroll: true }); }, []);

  useEffect(() => {
    const away = (e) => { if (!ref.current.contains(e.target) && !anchor.contains(e.target)) onClose(); };
    const key = (e) => { if (e.key === "Escape") { onClose(); anchor.focus(); } };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", key); };
  }, [anchor, onClose]);

  const flip = (part) => {
    const next = new Set(chosen);
    if (!next.delete(part)) next.add(part);
    onChange(parts.filter((p) => next.has(p)));
  };

  return createPortal(
    <div ref={ref} className={`parts-menu${short ? " short" : ""}`} role="menu" aria-label={t("country.clue.partsTitle")} style={at ?? { visibility: "hidden" }}>
      <div className="parts-head">
        <span>{t("country.clue.partsCount", { n: chosen.size, total: parts.length })}</span>
        <button type="button" onClick={() => onChange(all ? [] : parts)}>{t(all ? "country.clue.partsNone" : "country.clue.partsAll")}</button>
      </div>
      <div className="parts-list">
        {parts.map((part) => <button key={part} type="button" role="menuitemcheckbox" aria-checked={chosen.has(part)} onClick={() => flip(part)}>
          <span className="parts-tick" aria-hidden="true" />{part}
        </button>)}
      </div>
    </div>, document.body);
}
