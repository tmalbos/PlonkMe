import { Fragment, useCallback, useEffect, useState } from "react";
import ErrorBox from "../components/ErrorBox.jsx";
import CoachCard from "../components/CoachCard.jsx";
import CoverageCard from "../components/CoverageCard.jsx";
import DecksCard from "../components/DecksCard.jsx";
import MapSourceCard from "../components/MapSourceCard.jsx";
import ProjectionsCard from "../components/ProjectionsCard.jsx";
import { Row, Section, SectionIndex } from "../components/SettingsKit.jsx";
import { SkeletonRows } from "../components/Skeleton.jsx";
import StainPicker from "../components/StainPicker.jsx";
import StatusGrid from "../components/StatusGrid.jsx";
import { useToast } from "../components/Toast.jsx";
import { api, errorText } from "../lib/api.js";
import { useI18n, useNamespace } from "../lib/i18n.jsx";
import { DEFAULT_DRAW_LEVEL_SHORTCUTS } from "../lib/shortcut.js";
import "./settings.css";

const MODS = ["Control", "Shift", "Alt", "Meta"];
function ShortcutBind({ value, onChange }) {
  const { t } = useI18n();
  useNamespace("settings");
  const [binding, setBinding] = useState(false);
  useEffect(() => {
    if (!binding) return undefined;
    const onKey = (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (e.key === "Escape") { setBinding(false); return; }
      if (MODS.includes(e.key)) return;
      const key = e.key.length === 1 ? e.key.toUpperCase() : e.key;
      const parts = [e.ctrlKey && "Ctrl", e.shiftKey && "Shift", e.altKey && "Alt", e.metaKey && "Meta", key].filter(Boolean);
      onChange(parts.join("+"));
      setBinding(false);
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [binding, onChange]);
  return <button type="button" className={`keybind${binding ? " listening" : ""}`} onClick={() => setBinding((b) => !b)}>
    {binding ? t("settings.shortcuts.pressKeys")
      : value ? value.match(/[^+]+|\+$/g).map((k, i) => <Fragment key={i}>{i > 0 && <span className="plus" aria-hidden="true">+</span>}<kbd>{k}</kbd></Fragment>)
        : <span className="muted">{t("settings.shortcuts.notSet")}</span>}
  </button>;
}

export default function Settings() {
  const toast = useToast();
  const { t, setLang } = useI18n();
  useNamespace("settings");
  const [saved, setSaved] = useState(null);
  const [draft, setDraft] = useState({ cookie: "", userId: "", lang: "en", mergeShortcut: "Shift+G", stainColor: "#c8283a", drawLevels: DEFAULT_DRAW_LEVEL_SHORTCUTS });
  const [loadErr, setLoadErr] = useState("");
  const [saving, setSaving] = useState(false);

  const load = useCallback(() => {
    setLoadErr("");
    return api("/settings")
      .then((s) => { setSaved(s); setDraft({ cookie: "", userId: s.user_id, lang: s.lang, mergeShortcut: s.merge_shortcut, stainColor: s.stain_color, drawLevels: s.draw_level_shortcuts }); })
      .catch((e) => setLoadErr(errorText(e)));
  }, []);
  useEffect(() => { load(); }, [load]);

  const set = (k) => (e) => setDraft((d) => ({ ...d, [k]: e.target.value }));
  const idEmpty = !draft.userId.trim();
  const mergeEmpty = !draft.mergeShortcut.trim();
  const dirty = !!saved && (draft.cookie.trim() !== "" || draft.userId.trim() !== saved.user_id || draft.lang !== saved.lang
    || draft.mergeShortcut.trim() !== saved.merge_shortcut || draft.stainColor !== saved.stain_color
    || draft.drawLevels.join() !== saved.draw_level_shortcuts.join());

  const save = async () => {
    setSaving(true);
    try {
      if (draft.cookie.trim()) await api("/settings/cookie", { method: "PUT", body: { cookie: draft.cookie } });
      if (draft.userId.trim() !== saved.user_id) await api("/settings/user", { method: "PUT", body: { user_id: draft.userId } });
      if (draft.lang !== saved.lang) {
        await api("/settings/lang", { method: "PUT", body: { lang: draft.lang } });
        setLang(draft.lang);
      }
      if (draft.mergeShortcut.trim() !== saved.merge_shortcut) await api("/settings/merge-shortcut", { method: "PUT", body: { shortcut: draft.mergeShortcut.trim() } });
      if (draft.drawLevels.join() !== saved.draw_level_shortcuts.join()) await api("/settings/draw-levels", { method: "PUT", body: { shortcuts: draft.drawLevels } });
      if (draft.stainColor !== saved.stain_color) await api("/settings/stain-color", { method: "PUT", body: { color: draft.stainColor } });
      toast.push(t("settings.toasts.saved"), { kind: "ok" });
      await load();
    } catch (e) {
      toast.push(errorText(e), { kind: "err", ms: 6000 });
    } finally { setSaving(false); }
  };

  const refreshCookie = async () => {
    try { await api("/settings/cookie/refresh", { method: "POST" }); toast.push(t("settings.toasts.cookieRefreshed"), { kind: "ok" }); load(); }
    catch (e) { toast.push(errorText(e), { kind: "err", ms: 6000 }); }
  };

  const discard = () => setDraft({ cookie: "", userId: saved.user_id, lang: saved.lang, mergeShortcut: saved.merge_shortcut, stainColor: saved.stain_color, drawLevels: saved.draw_level_shortcuts });
  const wait = <SkeletonRows n={2} h={44} />;
  const index = [
    ...(loadErr ? [] : [
      { id: "account", label: t("settings.sections.account.title"), flag: !!saved && (!saved.cookie || !saved.user_id) },
      { id: "keys", label: t("settings.sections.keys.title") },
      { id: "look", label: t("settings.sections.look.title") },
    ]),
    { id: "coach", label: t("settings.coach.heading") },
    { id: "clues", label: t("settings.clues.heading") },
    { id: "maps", label: t("settings.maps.heading") },
  ];

  return <><h2>{t("settings.title")}</h2>
    <StatusGrid />
    <div className="set">
      <SectionIndex items={index} />
      <div className="set-main">
        {loadErr && <ErrorBox message={loadErr} onRetry={load} />}
        {!loadErr && <>
          <Section id="account" title={t("settings.sections.account.title")} desc={t("settings.sections.account.desc")}>
            {!saved ? wait : <>
              <Row label={t("settings.configuration.cookie.label")} htmlFor="ck" hint={t("settings.configuration.cookie.hint")}>
                <div className="set-inline">
                  <input id="ck" type="password" autoComplete="off" value={draft.cookie} onChange={set("cookie")} placeholder={saved.cookie ? t("settings.configuration.cookie.placeholderNew") : t("settings.configuration.cookie.placeholder")} />
                  {saved.cookie && <span className="badge on">{t("settings.configuration.cookie.saved")}</span>}
                </div>
                <button type="button" className="btn ghost" onClick={refreshCookie}>{t("settings.configuration.cookie.refresh")}</button>
              </Row>
              <Row label={t("settings.configuration.userId.label")} htmlFor="uid" hint={t("settings.configuration.userId.hint")}>
                <input id="uid" value={draft.userId} onChange={set("userId")} aria-invalid={idEmpty} />
                {idEmpty && <p className="err">{t("settings.configuration.userId.empty")}</p>}
              </Row>
            </>}
          </Section>
          <Section id="keys" title={t("settings.sections.keys.title")} desc={t("settings.sections.keys.desc")}>
            {!saved ? wait : <>
              <Row label={t("settings.configuration.mergeShortcut.label")} hint={t("settings.configuration.mergeShortcut.hint")}>
                <ShortcutBind value={draft.mergeShortcut} onChange={(v) => setDraft((d) => ({ ...d, mergeShortcut: v }))} />
                {mergeEmpty && <p className="err">{t("settings.configuration.mergeShortcut.empty")}</p>}
              </Row>
              <Row label={t("settings.configuration.adminLevels.label")} hint={t("settings.configuration.adminLevels.hint")}>
                <div className="keygrid">
                  {draft.drawLevels.map((v, i) => <div key={i} className="keycell">
                    <span className="muted">{t("settings.configuration.adminLevels.item", { level: i + 1 })}</span>
                    <ShortcutBind value={v} onChange={(x) => setDraft((d) => ({ ...d, drawLevels: d.drawLevels.map((y, j) => (j === i ? x : y)) }))} />
                  </div>)}
                </div>
              </Row>
            </>}
          </Section>
          <Section id="look" title={t("settings.sections.look.title")} desc={t("settings.sections.look.desc")}>
            {!saved ? wait : <>
              <Row label={t("settings.configuration.language.label")}>
                <div className="seg">
                  {["en", "es"].map((code) => <label key={code}>
                    <input type="radio" className="sr" name="lang" value={code} checked={draft.lang === code} onChange={set("lang")} />
                    <span>{t(`settings.configuration.language.${code}`)}</span>
                  </label>)}
                </div>
              </Row>
              <Row label={t("settings.configuration.stainColor.label")} hint={t("settings.configuration.stainColor.hint")}>
                <StainPicker value={draft.stainColor} onChange={(c) => setDraft((d) => ({ ...d, stainColor: c }))} />
              </Row>
            </>}
          </Section>
        </>}
        <Section id="coach" title={t("settings.coach.heading")} desc={t("settings.coach.desc")} note={t("settings.autosave")}>
          <CoachCard />
        </Section>
        <Section id="clues" title={t("settings.clues.heading")} desc={t("settings.clues.desc")} note={t("settings.autosave")}>
          <DecksCard />
          <ProjectionsCard />
        </Section>
        <Section id="maps" title={t("settings.maps.heading")} desc={t("settings.maps.desc")}>
          <MapSourceCard />
          <CoverageCard />
        </Section>
        {dirty && <div className="set-save" role="status">
          <span>{t("settings.unsaved")}</span>
          <button type="button" className="btn ghost" disabled={saving} onClick={discard}>{t("settings.discard")}</button>
          <button type="button" className="btn" disabled={idEmpty || mergeEmpty || saving} onClick={save}>{saving ? t("settings.saving") : t("settings.save")}</button>
        </div>}
      </div>
    </div>
  </>;
}
