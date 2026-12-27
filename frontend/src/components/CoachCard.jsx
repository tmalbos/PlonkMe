import { useEffect, useState } from "react";
import { api, errorText } from "../lib/api.js";
import { useI18n } from "../lib/i18n.jsx";
import { Row } from "./SettingsKit.jsx";
import { useToast } from "./Toast.jsx";

/** Settings card: how many new clues the coach gives each day. */
export default function CoachCard() {
  const { t } = useI18n();
  const toast = useToast();
  const [perDay, setPerDay] = useState(null);
  const fail = (e) => toast.push(errorText(e), { kind: "err", ms: 6000 });
  useEffect(() => { api("/coach/settings").then((s) => setPerDay(s.per_day)).catch(fail); }, []);

  const change = (e) => api("/coach/settings", { method: "PUT", body: { per_day: Number(e.target.value) } })
    .then((s) => setPerDay(s.per_day)).catch(fail);

  return <Row label={t("settings.coach.label")} htmlFor="per-day" hint={t("settings.coach.hint")}>
    <select id="per-day" value={perDay ?? ""} disabled={perDay === null} onChange={change}>
      {Array.from({ length: 10 }, (_, i) => <option key={i + 1} value={i + 1}>{i + 1}</option>)}
    </select>
  </Row>;
}
