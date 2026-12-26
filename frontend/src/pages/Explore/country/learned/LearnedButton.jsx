import { useEffect, useState } from "react";
import { useToast } from "../../../../components/Toast.jsx";
import { api, errorText } from "../../../../lib/api.js";
import { useI18n, useNamespace } from "../../../../lib/i18n.jsx";
import "./learned.css";

// One request per country, shared by all its cards; dropped when the last one leaves the screen.
const countries = new Map(); // cc -> { ids: Set | null, subs: Set }
const publish = (entry) => entry.subs.forEach((fn) => fn(entry.ids));

function useLearnedIds(cc) {
  const [ids, setIds] = useState(null);
  useEffect(() => {
    let entry = countries.get(cc);
    if (!entry) {
      entry = { ids: null, subs: new Set() };
      countries.set(cc, entry);
      api(`/learned/${cc}`).then((list) => { entry.ids = new Set(list); publish(entry); })
        .catch(() => countries.delete(cc));
    }
    entry.subs.add(setIds);
    setIds(entry.ids);
    return () => {
      entry.subs.delete(setIds);
      if (!entry.subs.size && countries.get(cc) === entry) countries.delete(cc);
    };
  }, [cc]);
  return ids;
}

/** Marks a clue (or only its `parts`) as learned or not. `onChange` runs once the change is saved. */
export default function LearnedButton({ cc: code, clue, parts, onChange }) {
  const cc = code.toUpperCase();
  const toast = useToast();
  const { t } = useI18n();
  useNamespace("country");
  const ids = useLearnedIds(cc);
  const [busy, setBusy] = useState(false);
  const keys = parts ? parts.map((part) => `${clue.id}#${part}`) : [clue.id];
  const on = !!ids && (ids.has(clue.id) || keys.every((key) => ids.has(key)));
  const label = t(on ? "country.clue.unmarkLearned" : "country.clue.markLearned");

  const toggle = async () => {
    setBusy(true);
    try {
      await api(`/learned/${cc}/${encodeURIComponent(clue.id)}`, { method: "PUT", body: { learned: !on, parts: on && ids.has(clue.id) ? null : parts } });
      const entry = countries.get(cc);
      if (entry?.ids) {
        entry.ids = new Set(entry.ids);
        if (!on) keys.forEach((key) => entry.ids.add(key));
        else if (parts && !entry.ids.has(clue.id)) keys.forEach((key) => entry.ids.delete(key));
        else [...entry.ids].filter((key) => key === clue.id || key.startsWith(`${clue.id}#`)).forEach((key) => entry.ids.delete(key));
        publish(entry);
      }
      onChange?.();
    } catch (e) { toast.push(errorText(e), { kind: "err", ms: 6000 }); } finally { setBusy(false); }
  };

  return <button type="button" className={`learned-btn${on ? " on" : ""}`} aria-pressed={on} aria-label={label} title={label}
    disabled={!ids || busy} onClick={toggle}>
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6L9 17l-5-5" /></svg>
  </button>;
}
