import { useEffect, useId, useState } from "react";
import { useI18n } from "../lib/i18n.jsx";

/** A titled block of the Settings page. `id` is what the side index scrolls to. */
export function Section({ id, title, desc, note, children }) {
  return <section id={`set-${id}`} className="set-sec" aria-labelledby={`set-${id}-h`}>
    <header className="set-head">
      <h3 id={`set-${id}-h`}>{title}</h3>
      {note && <span className="badge">{note}</span>}
      {desc && <p className="muted">{desc}</p>}
    </header>
    {children}
  </section>;
}

/** One setting: its name and hint on the left, its control on the right. Pass `htmlFor` when the control is a single input. */
export function Row({ label, htmlFor, hint, children }) {
  const nameId = useId();
  return <div className="set-row">
    <div className="set-what">
      {htmlFor ? <label htmlFor={htmlFor}>{label}</label> : <b id={nameId}>{label}</b>}
      {hint && <p className="muted">{hint}</p>}
    </div>
    <div className="set-ctl" role={htmlFor ? undefined : "group"} aria-labelledby={htmlFor ? undefined : nameId}>{children}</div>
  </div>;
}

/** Side index: jumps to a section and follows the one in view. `items` are { id, label, flag }. */
export function SectionIndex({ items }) {
  const { t } = useI18n();
  const [active, setActive] = useState(items[0]?.id);
  const key = items.map((i) => i.id).join();

  useEffect(() => {
    const els = key.split(",").map((id) => document.getElementById(`set-${id}`)).filter(Boolean);
    if (!els.length || !("IntersectionObserver" in window)) return undefined;
    const seen = new Map();
    const io = new IntersectionObserver((entries) => {
      entries.forEach((e) => seen.set(e.target.id, e.isIntersecting));
      const first = els.find((el) => seen.get(el.id));
      if (first) setActive(first.id.slice(4));
    }, { rootMargin: "-10% 0px -60% 0px" });
    els.forEach((el) => io.observe(el));
    return () => io.disconnect();
  }, [key]);

  const go = (id) => {
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    document.getElementById(`set-${id}`)?.scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "start" });
    setActive(id);
  };

  return <nav className="set-index" aria-label={t("settings.nav")}>
    {items.map((i) => <button key={i.id} type="button" aria-current={i.id === active ? "true" : undefined} onClick={() => go(i.id)}>
      {i.label}{i.flag && <i role="img" aria-label={t("common.statusIcon.bad")} />}
    </button>)}
  </nav>;
}
