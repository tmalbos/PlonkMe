import { useState } from "react";
import { errorText } from "../lib/api.js";
import { useI18n } from "../lib/i18n.jsx";
import { mapConfig, providerOptions, saveMapSettings } from "../lib/mapProviders.js";
import { Row } from "./SettingsKit.jsx";

/** Settings card: where map tiles (and Street View photos) come from. Saving reloads the page. */
export default function MapSourceCard() {
  const { t } = useI18n();
  const cfg = mapConfig();
  const options = providerOptions();
  const [provider, setProvider] = useState(cfg.provider);
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  const save = async (body) => {
    setBusy(true); setErr("");
    try {
      await saveMapSettings(body);
      window.location.reload();
    } catch (e) { setErr(errorText(e)); setBusy(false); }
  };

  return <Row label={t("settings.mapSource.tiles")} hint={t("settings.mapSource.reloadNote")}>
    <div className="seg">
      {options.map((o) => <label key={o.id}>
        <input type="radio" className="sr" name="map-source" value={o.id} checked={provider === o.id} onChange={() => setProvider(o.id)} />
        <span>{o.labelKey ? t(o.labelKey) : o.label}</span>
      </label>)}
    </div>
    {provider === "osm" && <p className="muted">{t("settings.mapSource.osmNote")}</p>}
    {provider === "google" && <>
      <label htmlFor="map-key">{cfg.google_key ? t("settings.mapSource.googleKeySaved") : t("settings.mapSource.googleKey")}</label>
      <input id="map-key" type="password" autoComplete="off" value={key} placeholder={cfg.google_key ? t("settings.mapSource.keyPlaceholderKeep") : t("settings.mapSource.keyPlaceholderNew")}
        onChange={(e) => setKey(e.target.value)} />
      <p className="muted">{t("settings.mapSource.googleNote")}</p>
    </>}
    {cfg.provider === "google" && cfg.error && <p className="err">{cfg.error}</p>}
    {err && <p className="err">{err}</p>}
    <div className="set-inline">
      <button type="button" className="btn" disabled={busy} onClick={() => save({ provider, google_key: key.trim() || undefined })}>{t("common.actions.save")}</button>
      {cfg.google_key && <button type="button" className="btn ghost" disabled={busy}
        onClick={() => save({ provider: provider === "google" ? "osm" : provider, google_key: "" })}>{t("settings.mapSource.removeKey")}</button>}
    </div>
  </Row>;
}
