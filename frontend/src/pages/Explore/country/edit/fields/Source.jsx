import { useEffect, useRef, useState } from "react";
import { useI18n } from "../../../../../lib/i18n.jsx";
import { URL_OK, hostOf } from "../../url.js";

const ico = { width: 16, height: 16, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true };
const LinkIcon = () => <svg {...ico}><path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1" /><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1" /></svg>;

/** The card's source chip (site icon). Click it to edit the link: it widens into a text box. */
export default function Source({ source, onChange }) {
  const { t } = useI18n();
  const [srcOpen, setSrcOpen] = useState(false);
  const srcRef = useRef(null);
  const srcInput = useRef(null);
  const host = hostOf(source.trim());
  const srcBad = !!source.trim() && !URL_OK.test(source.trim());

  // When the source box opens, focus it; clicking anywhere outside compresses it again.
  useEffect(() => {
    if (!srcOpen) return;
    srcInput.current?.focus();
    const onDown = (e) => { if (srcRef.current && !srcRef.current.contains(e.target)) setSrcOpen(false); };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [srcOpen]);

  return <div className={`chip neutral src ed-src ${srcOpen ? "open" : ""} ${srcBad ? "bad" : ""}`} ref={srcRef}>
    <button type="button" className="ed-src-btn" aria-label={t("country.edit.source.editLink")} title={host || t("country.edit.source.addLink")} aria-expanded={srcOpen}
      onClick={() => setSrcOpen((o) => !o)}>
      {host ? <img src={`https://www.google.com/s2/favicons?domain=${encodeURIComponent(host)}&sz=32`} alt="" width="16" height="16"
        onError={(e) => { e.currentTarget.style.display = "none"; }} /> : <LinkIcon />}
    </button>
    <input type="text" ref={srcInput} value={source} aria-label={t("country.edit.source.link")} placeholder="https://…" aria-invalid={srcBad}
      tabIndex={srcOpen ? 0 : -1} aria-hidden={!srcOpen}
      onChange={(e) => onChange(e.target.value)}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === "Escape") { e.preventDefault(); e.stopPropagation(); setSrcOpen(false); } }} />
  </div>;
}
