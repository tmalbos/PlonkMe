import { useEffect, useMemo, useState } from "react";
import { api, errorText } from "../lib/api.js";
import { useI18n } from "../lib/i18n.jsx";
import { PROJECTION_KINDS } from "../lib/meta.js";
import { loadWorld } from "../pages/Explore/geo.js";
import { useToast } from "./Toast.jsx";

/** Settings card: Country -> map projection rules. Countries without a rule use Standard.
 *  Saving a changed rule redraws that country's saved regional maps (and resets their locked zoom). */
export default function ProjectionsCard() {
  const { t } = useI18n();
  const toast = useToast();
  const [rules, setRules] = useState(null);
  const [world, setWorld] = useState(null);
  const [code, setCode] = useState("");
  const [kind, setKind] = useState(PROJECTION_KINDS[1] ?? "flat");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let off = false;
    api("/settings").then((s) => !off && setRules(s.country_projections ?? {}))
      .catch((e) => toast.push(errorText(e), { kind: "err", ms: 6000 }));
    loadWorld().then((w) => !off && setWorld(w)).catch(() => {});
    return () => { off = true; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const countries = useMemo(() => (world?.countries ?? [])
    .map((c) => ({ code: String(c.id).toUpperCase(), name: c.name }))
    .sort((a, b) => a.name.localeCompare(b.name)), [world]);
  const nameOf = (cc) => countries.find((c) => c.code === cc)?.name ?? cc;

  const save = async (next) => {
    setBusy(true);
    try {
      const r = await api("/settings/projections", { method: "PUT", body: { rules: next } });
      setRules(r.rules);
      toast.push(r.rerendered
        ? t(r.rerendered === 1 ? "settings.projections.savedOne" : "settings.projections.savedMany", { count: r.rerendered })
        : t("settings.projections.saved"), { kind: "ok" });
      return true;
    } catch (e) {
      toast.push(errorText(e), { kind: "err", ms: 6000 });
      return false;
    } finally { setBusy(false); }
  };
  const add = async () => { if (code && await save({ ...rules, [code]: kind })) setCode(""); };
  const remove = (cc) => { const { [cc]: _gone, ...rest } = rules; save(rest); };

  return <div className="card">
    <b>{t("settings.projections.title")}</b>
    <p className="muted">{t("settings.projections.desc")}</p>
    {rules && Object.entries(rules).sort().map(([cc, k]) => <div key={cc} style={{ display: "flex", alignItems: "center", gap: 10, margin: "6px 0" }}>
      <span style={{ flex: 1 }}>{nameOf(cc)}</span>
      <span className="chip" style={{ "--h": 215 }}>{t(`settings.projections.kinds.${k}`)}</span>
      <button type="button" className="link-btn" disabled={busy} onClick={() => remove(cc)}>{t("common.actions.remove")}</button>
    </div>)}
    <div style={{ display: "flex", flexWrap: "wrap", gap: 10, marginTop: 10 }}>
      <select aria-label={t("settings.projections.country")} value={code} onChange={(e) => setCode(e.target.value)}>
        <option value="">{t("settings.projections.countryPlaceholder")}</option>
        {countries.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
      </select>
      <select aria-label={t("settings.projections.projection")} value={kind} onChange={(e) => setKind(e.target.value)}>
        {PROJECTION_KINDS.map((k) => <option key={k} value={k}>{t(`settings.projections.kinds.${k}`)}</option>)}
      </select>
      <button type="button" className="btn" disabled={!rules || !code || busy} onClick={add}>{busy ? t("settings.saving") : t("common.actions.add")}</button>
    </div>
  </div>;
}
