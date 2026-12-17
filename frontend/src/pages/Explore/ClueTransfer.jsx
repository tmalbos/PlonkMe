import { useRef, useState } from "react";
import { api, errorText } from "../../lib/api.js";
import { useToast } from "../../components/Toast.jsx";
import { useI18n } from "../../lib/i18n.jsx";
import ExportDialog from "./ExportDialog.jsx";
import "./clue-transfer.css";

const ExportIcon = () => <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
  strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 14V4" /><path d="m8 8 4-4 4 4" />
  <path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" /></svg>;
const ImportIcon = () => <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
  strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 3v10" /><path d="m8 9 4 4 4-4" />
  <path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" /></svg>;

/** Export / Import buttons for clue packs (.cluepack), pinned to the top right of the world map.
 *  Export opens a dialog to pick and filter the clues (ExportDialog). Import is immediate and reports what changed.
 *  `Map` is the WorldMap component, handed down for the dialog's country picker. */
export default function ClueTransfer({ Map, onImported }) {
  const { t } = useI18n();
  const toast = useToast();
  const input = useRef(null);
  const [busy, setBusy] = useState(false);
  const [clues, setClues] = useState(null); // null = dialog closed | [{ cc, id, deck, scope, tags }]

  const fail = (e) => toast.push(errorText(e), { kind: "err", ms: 6000 });

  const openExport = async () => {
    try {
      const list = await api("/clue-pack/clues");
      if (!list.length) { toast.push(t("explore.transfer.noClues")); return; }
      setClues(list);
    } catch (e) { fail(e); }
  };

  const doImport = async (file) => {
    if (!file) return;
    setBusy(true);
    try {
      const r = await fetch("/api/clue-pack/import", { method: "POST", body: file });
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof body.detail === "string" ? body.detail : r.statusText);
      toast.push(body.skipped
        ? t("explore.transfer.importedSkipped", { added: body.added, updated: body.updated, skipped: body.skipped })
        : t("explore.transfer.imported", { added: body.added, updated: body.updated }), { kind: "ok" });
      onImported?.();
    } catch (e) { fail(e); } finally { setBusy(false); }
  };

  return <>
    <div className="ct">
      <button type="button" className="btn ghost" disabled={busy} onClick={openExport}
        aria-label={t("explore.transfer.exportClues")} title={t("explore.transfer.exportClues")}><ExportIcon /></button>
      <button type="button" className="btn ghost" disabled={busy} onClick={() => input.current.click()}
        aria-label={t("explore.transfer.importClues")} title={t("explore.transfer.importClues")}><ImportIcon /></button>
      <input ref={input} type="file" accept=".cluepack" hidden onChange={(e) => { doImport(e.target.files[0]); e.target.value = ""; }} />
    </div>
    {clues && <ExportDialog clues={clues} Map={Map} onClose={() => setClues(null)} />}
  </>;
}
