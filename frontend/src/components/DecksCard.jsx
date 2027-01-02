import { useEffect, useState } from "react";
import { api, errorText } from "../lib/api.js";
import { useI18n } from "../lib/i18n.jsx";
import { Row } from "./SettingsKit.jsx";
import { useToast } from "./Toast.jsx";

/** Settings card: the decks (groups) clues can belong to. Changes are saved as they are made. */
export default function DecksCard() {
  const { t } = useI18n();
  const toast = useToast();
  const [decks, setDecks] = useState(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false); // one save at a time: each one sends the whole list

  useEffect(() => {
    api("/settings").then((s) => setDecks(s.decks)).catch((e) => toast.push(errorText(e), { kind: "err", ms: 6000 }));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const save = async (next) => {
    setBusy(true);
    try { setDecks((await api("/settings/decks", { method: "PUT", body: { decks: next } })).decks); return true; }
    catch (e) { toast.push(errorText(e), { kind: "err", ms: 6000 }); return false; }
    finally { setBusy(false); }
  };
  const add = async () => { if (!busy && name.trim() && await save([...decks.map((x) => x.name), name.trim()])) setName(""); };

  return <Row label={t("settings.decks.title")} hint={t("settings.decks.desc")}>
    <ul className="decks">{decks?.map((d) => <li key={d.name} className="deck">
      <span className="chip" style={{ "--h": 215 }}>{d.acronym}</span>{d.name}
      <button type="button" disabled={busy || decks.length < 2} aria-label={`${t("common.actions.remove")}: ${d.name}`} onClick={() => save(decks.map((x) => x.name).filter((x) => x !== d.name))}>×</button>
    </li>)}</ul>
    <div className="set-inline">
      <input value={name} placeholder={t("settings.decks.newName")} aria-label={t("settings.decks.newName")} onChange={(e) => setName(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }} />
      <button type="button" className="btn" disabled={busy || !decks || !name.trim()} onClick={add}>{t("common.actions.add")}</button>
    </div>
  </Row>;
}
