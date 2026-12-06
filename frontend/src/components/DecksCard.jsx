import { useEffect, useState } from "react";
import { api, errorText } from "../lib/api.js";
import { useI18n } from "../lib/i18n.jsx";
import { useToast } from "./Toast.jsx";

/** Settings card: the decks (groups) clues can belong to. Changes are saved as they are made. */
export default function DecksCard() {
  const { t } = useI18n();
  const toast = useToast();
  const [decks, setDecks] = useState(null);
  const [name, setName] = useState("");

  useEffect(() => {
    api("/settings").then((s) => setDecks(s.decks)).catch((e) => toast.push(errorText(e), { kind: "err", ms: 6000 }));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const save = async (next) => {
    try { setDecks((await api("/settings/decks", { method: "PUT", body: { decks: next } })).decks); return true; }
    catch (e) { toast.push(errorText(e), { kind: "err", ms: 6000 }); return false; }
  };
  const add = async () => { if (name.trim() && await save([...decks.map((x) => x.name), name.trim()])) setName(""); };

  return <div className="card">
    <b>{t("settings.decks.title")}</b>
    <p className="muted">{t("settings.decks.desc")}</p>
    {decks?.map((d) => <div key={d.name} style={{ display: "flex", alignItems: "center", gap: 10, margin: "6px 0" }}>
      <span className="chip" style={{ "--h": 215 }}>{d.acronym}</span>
      <span style={{ flex: 1 }}>{d.name}</span>
      <button type="button" className="link-btn" disabled={decks.length < 2} onClick={() => save(decks.map((x) => x.name).filter((x) => x !== d.name))}>{t("common.actions.remove")}</button>
    </div>)}
    <div style={{ display: "flex", gap: 10, marginTop: 10 }}>
      <input value={name} placeholder={t("settings.decks.newName")} aria-label={t("settings.decks.newName")} onChange={(e) => setName(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }} />
      <button type="button" className="btn" disabled={!decks || !name.trim()} onClick={add}>{t("common.actions.add")}</button>
    </div>
  </div>;
}
