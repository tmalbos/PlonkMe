import { useCallback, useEffect, useRef, useState } from "react";
import { api, errorText } from "../../../lib/api.js";
import { invalidateClueCountries } from "../clueCountries.js";
import { useI18n } from "../../../lib/i18n.jsx";

const UNDO_MS = 5000;

/** The 5-second deletes: a clue leaves the list at once and is really deleted when its toast expires. */
export function useUndoDelete({ id, toast, reload }) {
  const { t } = useI18n();
  const [hidden, setHidden] = useState(() => new Set()); // deleted but still undoable
  const pending = useRef(new Map()); // key -> { cc, clueId }, deletes waiting out their undo window

  const unhide = (key) => setHidden((h) => { const n = new Set(h); n.delete(key); return n; });

  const commit = useCallback(async (key) => {
    const e = pending.current.get(key);
    if (!e) return; // undone, or already flushed
    pending.current.delete(key);
    try { await api(`/clues/${e.cc}/${e.clueId}`, { method: "DELETE" }); }
    catch (ex) { toast.push(errorText(ex), { kind: "err", ms: 6000 }); unhide(key); }
    reload();
  }, [toast, reload]);

  // Leaving the page mid-undo-window: finish the deletes instead of silently dropping them.
  useEffect(() => () => {
    for (const e of pending.current.values()) api(`/clues/${e.cc}/${e.clueId}`, { method: "DELETE" }).catch(() => {}).finally(invalidateClueCountries);
    pending.current.clear();
  }, []);

  const remove = (c) => {
    const key = `${id}/${c.id}`;
    pending.current.set(key, { cc: id, clueId: c.id });
    setHidden((h) => new Set(h).add(key));
    toast.push(t("country.clues.deleted"), {
      ms: UNDO_MS,
      action: { label: t("common.actions.undo"), onClick: () => { pending.current.delete(key); unhide(key); } },
      onExpire: () => commit(key),
    });
  };

  return { hidden, remove, unhide, commit };
}
