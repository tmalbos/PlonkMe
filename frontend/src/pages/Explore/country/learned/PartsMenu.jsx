import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useI18n } from "../../../../lib/i18n.jsx";

// An area is known when marked, or when every finer area inside it is.
function isKnown(levels, marked, i, name) {
  if (marked.has(name)) return true;
  const inside = levels[i + 1]?.parts.filter((p) => p.up === name) ?? [];
  return inside.length > 0 && inside.every((p) => isKnown(levels, marked, i + 1, p.name));
}

/** Which areas of a map-only clue are already known: a dropdown under its button, saved on every click. */
export default function PartsMenu({ anchor, levels, marked, onChange, onClose }) {
  const { t } = useI18n();
  const ref = useRef(null);
  const [at, setAt] = useState(null);
  const [level, setLevel] = useState(() => Math.max(levels.findLastIndex((l) => l.parts.some((p) => marked.has(p.name))), 0));
  const { parts } = levels[level];
  const short = parts.every((p) => p.name.length <= 6); // codes fit in columns, names get a line each
  const on = (p) => isKnown(levels, marked, level, p.name);
  const count = parts.filter(on).length;
  const groups = [...new Set(parts.map((p) => p.group))].map((title) => ({ title, parts: parts.filter((p) => p.group === title) }));

  // Knowing an area or not; forgetting one forgets what is inside it too.
  const set = (list, value) => {
    const next = new Set(marked);
    const forget = (i, name) => {
      next.delete(name);
      levels[i + 1]?.parts.filter((p) => p.up === name).forEach((p) => forget(i + 1, p.name));
    };
    list.forEach((p) => (value ? next.add(p.name) : forget(level, p.name)));
    onChange(next);
  };

  // In the page, not in the card: the card may clip it, or be draggable.
  useLayoutEffect(() => {
    const place = () => {
      const button = anchor.getBoundingClientRect();
      const { offsetWidth: width, offsetHeight: height } = ref.current;
      const centre = button.left + button.width / 2;
      const left = Math.min(Math.max(centre - width / 2, 8), document.documentElement.clientWidth - width - 8);
      const below = button.bottom + 10 + height <= window.innerHeight || button.top < height + 10;
      setAt({
        left: left + window.scrollX,
        top: (below ? button.bottom + 10 : button.top - height - 10) + window.scrollY,
        "--arrow": `${centre - left}px`,
        below,
      });
    };
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => { window.removeEventListener("resize", place); window.removeEventListener("scroll", place, true); };
  }, [anchor, level]);

  useEffect(() => { ref.current.querySelector("button").focus({ preventScroll: true }); }, []);

  useEffect(() => {
    const away = (e) => { if (!ref.current.contains(e.target) && !anchor.contains(e.target)) onClose(); };
    const key = (e) => { if (e.key === "Escape") { onClose(); anchor.focus(); } };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", key); };
  }, [anchor, onClose]);

  const box = (label, checked, click, key, className) => <button key={key} type="button" role="menuitemcheckbox" className={className}
    aria-checked={checked} onClick={click}><span className="parts-tick" aria-hidden="true" />{label}</button>;
  const { below = true, ...style } = at ?? {};

  return createPortal(
    <div ref={ref} className={`parts-menu${short ? " short" : ""}${below ? "" : " above"}`} role="menu"
      aria-label={t("country.clue.partsTitle")} style={at ? style : { visibility: "hidden" }}>
      {levels.length > 1 && <div className="parts-levels">
        {levels.map((l, i) => <button key={l.depth} type="button" aria-pressed={i === level} onClick={() => setLevel(i)}>
          {t(l.depth === 1 ? "country.clue.partsDigit" : "country.clue.partsDigits", { n: l.depth })}</button>)}
      </div>}
      <div className="parts-head">
        <span>{t("country.clue.partsCount", { n: count, total: parts.length })}</span>
        <button type="button" onClick={() => set(parts, count < parts.length)}>{t(count === parts.length ? "country.clue.partsNone" : "country.clue.partsAll")}</button>
      </div>
      <div className="parts-scroll">
        {groups.map((g) => {
          const known = g.parts.filter(on).length;
          return <div key={g.title ?? ""}>
            {g.title && box(g.title, known === g.parts.length ? true : known ? "mixed" : false,
              () => set(g.parts, known < g.parts.length), "title", "parts-group")}
            <div className="parts-list">
              {g.parts.map((p) => box(p.name, on(p), () => set([p], !on(p)), p.name))}
            </div>
          </div>;
        })}
      </div>
    </div>, document.body);
}
