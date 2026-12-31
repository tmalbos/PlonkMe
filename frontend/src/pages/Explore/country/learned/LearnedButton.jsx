import { useCallback, useEffect, useRef, useState } from "react";
import { useToast } from "../../../../components/Toast.jsx";
import { api, errorText } from "../../../../lib/api.js";
import { useI18n, useNamespace } from "../../../../lib/i18n.jsx";
import PartsMenu from "./PartsMenu.jsx";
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

/** Marks a clue (or only its `parts`) as learned or not. `onChange` runs once the change is saved.
 *  `text`: a regular app button with its label, instead of the corner icon. */
export default function LearnedButton({ cc: code, clue, parts, onChange, text }) {
  const cc = code.toUpperCase();
  const toast = useToast();
  const { t } = useI18n();
  useNamespace("country");
  const ids = useLearnedIds(cc);
  const [busy, setBusy] = useState(false);
  const keys = parts ? parts.map((part) => `${clue.id}#${part}`) : [clue.id];
  const on = !!ids && (ids.has(clue.id) || keys.every((key) => ids.has(key)));
  const [choices, setChoices] = useState(null); // the areas of a map-only clue per depth, while its menu is open
  const button = useRef(null);
  const changed = useRef(false);
  const prefix = `${clue.id}#`;
  const some = !on && !parts && !!ids && [...ids].some((key) => key.startsWith(prefix));
  const label = t(on ? "country.clue.unmarkLearned" : some ? "country.clue.partlyLearned" : "country.clue.markLearned");
  const url = `/learned/${cc}/${encodeURIComponent(clue.id)}`;
  const fail = (e) => toast.push(errorText(e), { kind: "err", ms: 6000 });
  const ofClue = (key) => key === clue.id || key.startsWith(prefix);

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
      return true;
    } catch (e) { fail(e); return false; } finally { setBusy(false); }
  };

  const toggle = async () => {
    const saved = !on ? await save({ learned: true, parts }, () => false, keys)
      : parts && !ids.has(clue.id) ? await save({ learned: false, parts }, (key) => keys.includes(key), [])
        : await save({ learned: false }, ofClue, []);
    if (saved) onChange?.();
  };

  // The card may go away once its clue is known: tell it only when the menu closes.
  const close = useCallback(() => {
    setChoices(null);
    if (changed.current) onChange?.();
    changed.current = false;
  }, [onChange]);

  // A map-only clue is usually learned area by area: ask which ones.
  const click = async () => {
    if (choices) return close();
    if (parts || clue.scope !== "reg" || clue.image) return toggle();
    setBusy(true);
    try {
      const list = await api(`${url}/parts`);
      if (list.length > 1 || list[0]?.parts.length > 1) setChoices(list);
      else await toggle();
    } catch (e) { fail(e); } finally { setBusy(false); }
  };

  const every = () => choices.flatMap((l) => l.parts.map((p) => p.name));
  const pick = async (marked) => {
    // All the finest areas known = the whole clue.
    const saved = choices[choices.length - 1].parts.every((p) => marked.has(p.name))
      ? await save({ learned: true }, ofClue, [clue.id])
      : await save({ learned: true, parts: [...marked], replace: true }, ofClue, [...marked].map((part) => prefix + part));
    changed.current ||= saved;
  };

  return <>
    <button ref={button} type="button" className={text ? `btn learned-text${on ? "" : " ghost"}` : `learned-btn${on ? " on" : some ? " some" : ""}`}
      aria-pressed={on} aria-label={text ? undefined : label} title={label}
      aria-expanded={choices ? true : undefined} disabled={!ids || (busy && !choices)} onClick={click}>
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"
        strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6L9 17l-5-5" /></svg>
      {text && t(on ? "analysis.check.learned" : "analysis.check.mark")}
    </button>
    {choices && <PartsMenu anchor={button.current} levels={choices} onChange={pick} onClose={close}
      marked={new Set(ids.has(clue.id) ? every() : every().filter((part) => ids.has(prefix + part)))} />}
  </>;
}
