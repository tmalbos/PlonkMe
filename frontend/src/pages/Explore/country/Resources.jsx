import { useEffect, useRef, useState } from "react";
import ConfirmDialog from "../../../components/ConfirmDialog.jsx";
import { api, errorText } from "../../../lib/api.js";
import { useI18n } from "../../../lib/i18n.jsx";
import "./resources.css";

const CATEGORIES = { map: "🗺️", video: "🎬", document: "📄" };
const EMPTY = { title: "", url: "", category: "map" };

/** The floating "Resources" button of a country and its menu of links. Edit mode can add, change and remove them. */
export default function Resources({ id, editing }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState([]);
  const [filter, setFilter] = useState(null);
  const [form, setForm] = useState(null); // null = closed; with an id = editing that link
  const [doomed, setDoomed] = useState(null); // link waiting for the delete confirmation
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const root = useRef(null);
  const base = `/countries/${id}/resources`;

  const catLabel = (c) => t(`country.resources.${c}`);
  const present = Object.keys(CATEGORIES).filter((c) => items.some((r) => r.category === c));
  const active = present.includes(filter) ? filter : null; // the last link of a category may be gone
  const shown = active ? items.filter((r) => r.category === active) : items;

  useEffect(() => {
    let off = false;
    api(base).then((d) => !off && setItems(d.items)).catch((e) => !off && setError(errorText(e)));
    return () => { off = true; };
  }, [base]);

  useEffect(() => { if (!editing) { setForm(null); setDoomed(null); } }, [editing]);

  useEffect(() => {
    if (!open) return undefined;
    // A half-written link is not thrown away by a click outside.
    const onDown = (e) => { if (!form && !doomed && !root.current.contains(e.target)) setOpen(false); };
    const onKey = (e) => {
      if (e.key !== "Escape") return;
      if (form) setForm(null); else setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
  }, [open, form, doomed]);

  const send = async (path, opts) => {
    setBusy(true);
    setError("");
    try { setItems((await api(path, opts)).items); return true; }
    catch (e) { setError(errorText(e)); return false; }
    finally { setBusy(false); }
  };

  const submit = async (e) => {
    e.preventDefault();
    const { id: rid, ...body } = form;
    if (await send(rid ? `${base}/${rid}` : base, { method: rid ? "PUT" : "POST", body })) { setForm(null); setFilter(null); }
  };

  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));

  return <div className="res" ref={root}>
    {open && <div className="res-panel" role="dialog" aria-label={t("country.resources.title")}>
      <h3>{t("country.resources.title")}</h3>
      {error && <p className="res-error" role="alert">{error}</p>}
      {present.length > 0 && <div className="res-chips">
        {present.map((c) => <button key={c} type="button" className={`fchip ${active === c ? "on" : ""}`} aria-pressed={active === c}
          onClick={() => setFilter(active === c ? null : c)}>{CATEGORIES[c]} {catLabel(c)}</button>)}
      </div>}
      {shown.length > 0 && <ul className="res-list">
        {shown.map((r) => <li key={r.id}>
          <a href={r.url} target="_blank" rel="noreferrer" title={r.url}>
            <span aria-hidden="true">{CATEGORIES[r.category]}</span><span>{r.title}</span>
          </a>
          {editing && <>
            <button type="button" className="res-icon" aria-label={t("country.resources.edit")} title={t("country.resources.edit")}
              onClick={() => { setError(""); setForm({ ...r }); }}>✎</button>
            <button type="button" className="res-icon" aria-label={t("common.actions.remove")} title={t("common.actions.remove")}
              onClick={() => setDoomed(r)}>×</button>
          </>}
        </li>)}
      </ul>}
      {editing && !form && <button type="button" className="btn ghost" onClick={() => { setError(""); setForm(EMPTY); }}>{t("country.resources.add")}</button>}
      {editing && form && <form className="res-form" onSubmit={submit}>
        <input value={form.title} onChange={set("title")} placeholder={t("country.resources.name")} aria-label={t("country.resources.name")} required autoFocus />
        <input type="url" value={form.url} onChange={set("url")} placeholder="https://…" aria-label={t("country.resources.link")} required />
        <select value={form.category} onChange={set("category")} aria-label={t("country.resources.category")}>
          {Object.keys(CATEGORIES).map((c) => <option key={c} value={c}>{catLabel(c)}</option>)}
        </select>
        <div className="res-actions">
          <button type="button" className="btn ghost" onClick={() => setForm(null)}>{t("common.actions.cancel")}</button>
          <button type="submit" className="btn" disabled={busy}>{t("common.actions.save")}</button>
        </div>
      </form>}
    </div>}
    <button type="button" className="btn res-toggle" aria-expanded={open} onClick={() => setOpen((o) => !o)}>{t("country.resources.title")}</button>
    {doomed && <ConfirmDialog danger title={t("country.resources.confirmRemove")} body={doomed.title}
      confirmLabel={t("common.actions.remove")} cancelLabel={t("common.actions.cancel")} onCancel={() => setDoomed(null)}
      onConfirm={() => { if (form?.id === doomed.id) setForm(null); send(`${base}/${doomed.id}`, { method: "DELETE" }); setDoomed(null); }} />}
  </div>;
}
