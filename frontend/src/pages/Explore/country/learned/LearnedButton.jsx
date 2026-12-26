import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { useToast } from "../../../../components/Toast.jsx";
import { api, errorText } from "../../../../lib/api.js";
import { useI18n, useNamespace } from "../../../../lib/i18n.jsx";
import PartsDialog from "./PartsDialog.jsx";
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
  const [choices, setChoices] = useState(null); // the areas of a map-only clue, while picking them
  const prefix = `${clue.id}#`;
  const some = !on && !parts && !!ids && [...ids].some((key) => key.startsWith(prefix));
  const label = t(on ? "country.clue.unmarkLearned" : some ? "country.clue.partlyLearned" : "country.clue.markLearned");
  const url = `/learned/${cc}/${encodeURIComponent(clue.id)}`;
  const fail = (e) => toast.push(errorText(e), { kind: "err", ms: 6000 });

  // Saves, then mirrors it on every card of the country: `drop` are keys to forget, `add` keys to keep.
  const save = async (body, drop, add) => {
    setBusy(true);
    try {
      await api(url, { method: "PUT", body });
      const entry = countries.get(cc);
      if (entry?.ids) {
        entry.ids = new Set([...[...entry.ids].filter((key) => !drop(key)), ...add]);
        publish(entry);
      }
      setChoices(null);
      onChange?.();
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const ofClue = (key) => key === clue.id || key.startsWith(prefix);

  const toggle = () => {
    if (!on) return save({ learned: true, parts }, () => false, keys);
    if (parts && !ids.has(clue.id)) return save({ learned: false, parts }, (key) => keys.includes(key), []);
    return save({ learned: false }, ofClue, []);
  };

  // A map-only clue is usually learned area by area: ask which ones.
  const click = async () => {
    if (parts || clue.scope !== "reg" || clue.image) return toggle();
    setBusy(true);
    try {
      const list = await api(`${url}/parts`);
      if (list.length > 1) setChoices(list);
      else await toggle();
    } catch (e) { fail(e); } finally { setBusy(false); }
  };

  const pick = (chosen) => (chosen.length === choices.length
    ? save({ learned: true }, ofClue, [clue.id])
    : save({ learned: true, parts: chosen, replace: true }, ofClue, chosen.map((part) => prefix + part)));

  // The dialog lives outside the card, which may be draggable or clickable.
  return <>
    <button type="button" className={`learned-btn${on ? " on" : some ? " some" : ""}`} aria-pressed={on} aria-label={label} title={label}
      disabled={!ids || busy} onClick={click}>
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"
        strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6L9 17l-5-5" /></svg>
    </button>
    {choices && createPortal(<PartsDialog parts={choices} busy={busy} onSave={pick} onClose={() => setChoices(null)}
      initial={ids.has(clue.id) ? choices : choices.filter((part) => ids.has(prefix + part))} />, document.body)}
  </>;
}
