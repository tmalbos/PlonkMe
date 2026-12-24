import { useCallback, useRef, useState } from "react";
import ConfirmDialog from "../components/ConfirmDialog.jsx";
import { useToast } from "../components/Toast.jsx";
import { errorText } from "../lib/api.js";
import { useI18n } from "../lib/i18n.jsx";

/** Export / Import buttons for all the user's data (.plonkme). Import replaces it, so it asks first. */
export default function UserData() {
  const { t } = useI18n();
  const toast = useToast();
  const input = useRef(null);
  const [file, setFile] = useState(null); // chosen, waiting for confirmation
  const [busy, setBusy] = useState(false);
  const [exporting, setExporting] = useState(false);
  const cancel = useCallback(() => setFile(null), []);

  // Fetched rather than linked, so the wait and any error are visible.
  const doExport = async () => {
    setExporting(true);
    try {
      const r = await fetch("/api/user-data/export");
      if (!r.ok) {
        const err = await r.json().catch(() => ({}));
        throw new Error(err.message || `${r.status} ${err.detail || r.statusText}`);
      }
      const url = URL.createObjectURL(await r.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = `plonkme-data-${new Date().toISOString().slice(0, 10)}.plonkme`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      toast.push(errorText(e), { kind: "err", ms: 6000 });
    } finally { setExporting(false); }
  };

  const doImport = async () => {
    const body = file;
    setFile(null);
    setBusy(true);
    try {
      const r = await fetch("/api/user-data/import", { method: "POST", headers: { "Content-Type": "application/zip" }, body });
      if (!r.ok) {
        const err = await r.json().catch(() => ({}));
        throw new Error(typeof err.message === "string" ? err.message : r.statusText);
      }
      window.location.reload(); // everything on screen came from the old data
    } catch (e) {
      toast.push(errorText(e), { kind: "err", ms: 6000 });
      setBusy(false);
    }
  };

  return <div style={{ display: "flex", gap: 8, marginLeft: "auto", marginRight: 8 }}>
    <button type="button" className="btn ghost" disabled={exporting} onClick={doExport}>
      {exporting ? t("history.exporting") : t("history.exportData")}
    </button>
    <button type="button" className="btn ghost" disabled={busy} onClick={() => input.current.click()}>
      {busy ? t("history.importing") : t("history.importData")}
    </button>
    <input ref={input} type="file" accept=".plonkme" hidden onChange={(e) => { setFile(e.target.files[0] ?? null); e.target.value = ""; }} />
    {file && <ConfirmDialog danger title={t("history.importTitle")} body={t("history.importBody", { file: file.name })}
      confirmLabel={t("history.importConfirm")} cancelLabel={t("history.cancel")} onConfirm={doImport} onCancel={cancel} />}
  </div>;
}
