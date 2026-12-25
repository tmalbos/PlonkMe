import { useEffect, useState } from "react";
import { api, errorText } from "../lib/api.js";
import { useI18n } from "../lib/i18n.jsx";
import { Row } from "./SettingsKit.jsx";

const mb = (bytes) => Math.round(bytes / 2 ** 20).toLocaleString();

/** Settings card: the Street View coverage snapshot used by the Hedge map. */
export default function CoverageCard() {
  const { t } = useI18n();
  const [status, setStatus] = useState(null);
  const [err, setErr] = useState("");

  const call = (path, opts) => api(`/technical/hedges/${path}`, opts)
    .then((s) => { setStatus(s); setErr(""); }).catch((e) => setErr(errorText(e)));
  useEffect(() => { call("coverage"); }, []);
  useEffect(() => {
    if (!status?.downloading) return undefined;
    const timer = setTimeout(() => call("coverage"), 1000);
    return () => clearTimeout(timer);
  }, [status]);

  return <Row label={t("settings.coverage.label")} hint={t("settings.coverage.hint")}>
    {status && <p className="muted" role="status">
      {status.downloading
        ? t("settings.coverage.downloading", { done: mb(status.done), total: status.total ? mb(status.total) : "?" })
        : status.snapshot === null ? t("settings.coverage.missing")
          : t("settings.coverage.present", { name: status.snapshot })}
    </p>}
    {status?.failed && <p className="err">{t("settings.coverage.failed")}</p>}
    {err && <p className="err">{err}</p>}
    <div className="set-inline">
      <button type="button" className="btn" disabled={!status || status.downloading}
        onClick={() => call("coverage/download", { method: "POST" })}>{t("settings.coverage.download")}</button>
    </div>
  </Row>;
}
