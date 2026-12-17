import { useEffect, useMemo, useRef, useState } from "react";
import ErrorBox from "../../components/ErrorBox.jsx";
import StatusIcon from "../../components/StatusIcon.jsx";
import { api, errorText } from "../../lib/api.js";
import ContainDialog from "./ContainDialog.jsx";
import { useI18n } from "../../lib/i18n.jsx";
import ExportDialog from "./ExportDialog.jsx";
import ExtractPanel, { MODES } from "./ExtractPanel.jsx";
import GlMap from "./GlMap.jsx";
import { download } from "./export.js";
import PolyMap from "./PolyMap.jsx";
import SplitCard from "./SplitCard.jsx";
import "./technical.css";

const COLORS = ["#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac"];
const UNNAMED_COLOR = "#e5484d"; // keep equal to UNNAMED_COLOR in pbf_admin.py
const colorOf = (level) => COLORS[level % COLORS.length];
const PREVIEW_PCT = 5; // same floor as the server
const DEFAULT_MERGE_SHORTCUT = "Ctrl+G";
const memo = { ds: null, mode: "admin", country: "", levels: [] };

const iconProps = { width: 16, height: 16, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true };
const TrashIcon = () => <svg {...iconProps}><path d="M4 7h16" /><path d="M10 11v6M14 11v6" /><path d="M6 7l1 13h10l1-13" /><path d="M9 7V4h6v3" /></svg>;
const DiffIcon = () => <svg {...iconProps}><circle cx="9" cy="12" r="6" /><circle cx="15" cy="12" r="6" strokeDasharray="3 3" /></svg>;

/** True when the keyboard event matches a shortcut like "Ctrl+Shift+G". */
const sameShortcut = (e, spec) => {
  const parts = String(spec).split("+").map((p) => p.trim().toLowerCase()).filter(Boolean);
  const key = parts.pop();
  const mods = new Set(parts);
  const wantCtrl = mods.has("ctrl") || mods.has("control");
  const wantMeta = mods.has("meta") || mods.has("cmd") || mods.has("win");
  return e.ctrlKey === wantCtrl && e.shiftKey === mods.has("shift") && e.altKey === mods.has("alt")
    && e.metaKey === wantMeta && !!key && e.key.toLowerCase() === key;
};

export default function AdminExtractor() {
  const { t, lang } = useI18n();
  const [ds, setDs] = useState(memo.ds);
  const [mode, setMode] = useState(memo.mode); // "admin" or one of the kinds in ExtractPanel
  const [view, setView] = useState(null); // { res, busy } of the preview of a non-admin kind
  const [country, setCountry] = useState(memo.country);
  const [levels, setLevels] = useState(memo.levels);
  const pct = PREVIEW_PCT; // the preview is always lightly simplified; the export dialog sets the real amount
  const [info, setInfo] = useState(null); // { levels: [{ level, count }] } of the selected country only
  const [fills, setFills] = useState({}); // level -> level whose polygons fill its gaps (absent = "Unnamed N")
  const [picked, setPicked] = useState(null); // properties of the clicked polygon
  const [focus, setFocus] = useState(null); // polygon the map should fly to ({ level, idx })
  const [marks, setMarks] = useState([]); // polygons picked with click / Shift+click, to merge
  const [mergeShortcut, setMergeShortcut] = useState(DEFAULT_MERGE_SHORTCUT);
  const [nameDraft, setNameDraft] = useState("");
  const [bump, setBump] = useState(0); // forces a refetch of levels removed from the cache
  const [path, setPath] = useState("");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(false);
  const [extracting, setExtracting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [places, setPlaces] = useState(false);
  const [applying, setApplying] = useState(false);
  const [srcFile, setSrcFile] = useState(null); // { name, kind, count } of the imported fill source
  const [srcLoading, setSrcLoading] = useState(false);
  const [pointsAsk, setPointsAsk] = useState(false);
  const [over, setOver] = useState(false);
  const [err, setErr] = useState("");
  const [ver, setVer] = useState(0);
  const cache = useRef(new Map()); // `${token}|${country}|${level}|${pct}` -> features (a level is fetched once)
  const last = useRef({ k: "", fc: null });
  const pick = useRef(null);
  const srcPick = useRef(null);
  const undoStack = useRef([]);
  const queue = useRef(Promise.resolve());
  memo.ds = ds; memo.mode = mode; memo.country = country; memo.levels = levels;

  const accept = (d) => {
    cache.current.clear();
    setDs(d); setCountry(""); setLevels([]); setInfo(null); setErr(""); setView(null); setPicked(null); setFills({}); setMarks([]); setSrcFile(null);
  };

  useEffect(() => {
    api("/settings").then((s) => { if (s.merge_shortcut) setMergeShortcut(s.merge_shortcut); }).catch(() => {});
  }, []);

  const upload = async (file) => {
    if (!file) return;
    setLoading(true); setErr("");
    try {
      const r = await fetch(`/api/technical/pbf/upload?filename=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
      accept(await r.json());
    } catch (e) { setErr(e.message); } finally { setLoading(false); }
  };

  // A file already on this machine: nothing is copied, so big files open much faster.
  const openPath = async (p = path) => {
    if (!p.trim()) return false;
    setLoading(true); setErr("");
    try { accept(await api("/technical/pbf/open", { method: "POST", body: { path: p } })); return true; }
    catch (e) { setErr(errorText(e)); return false; } finally { setLoading(false); }
  };

  const importSource = async (file) => {
    if (!file) return;
    setSrcLoading(true); setErr("");
    try {
      const r = await fetch(`/api/technical/pbf/fill-source?token=${ds.token}&filename=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
      const f = await r.json();
      setSrcFile(f);
      setPointsAsk(true);
    } catch (e) { setErr(e.message); } finally { setSrcLoading(false); }
  };

  // Step 1: build the selected country (slow once, instant when the server already has it).
  useEffect(() => {
    setInfo(null); setPicked(null); setMarks([]);
    undoStack.current = [];
    if (!ds || !country) { setExtracting(false); return undefined; }
    let stale = false;
    setExtracting(true); setErr("");
    api("/technical/pbf/country", { method: "POST", body: { token: ds.token, country } })
      .then((r) => {
        if (stale) return;
        setInfo(r); setFills(r.fills ?? {}); setExtracting(false);
        setLevels((ls) => ls.filter((l) => r.levels.some((x) => x.level === l)));
      })
      .catch((e) => { if (!stale) { setErr(errorText(e)); setExtracting(false); } });
    return () => { stale = true; };
  }, [ds, country]);

  // Step 2: only fetch levels we don't have yet. Toggling a level that was already shown is purely local.
  // The server finishes a new level on its first request (cut to the coast, gaps filled).
  useEffect(() => {
    if (!ds || !country || !info) return undefined;
    const suffix = `|${pct}`;
    for (const k of [...cache.current.keys()]) if (!k.endsWith(suffix)) cache.current.delete(k);
    const prefix = `${ds.token}|${country}|`;
    const missing = levels.filter((l) => !cache.current.has(`${prefix}${l}${suffix}`));
    if (!missing.length) { setBusy(false); return undefined; }
    let stale = false;
    setBusy(true);
    api("/technical/pbf/preview", { method: "POST", body: { token: ds.token, country, levels: missing, simplify: pct } })
      .then((r) => {
        for (const [l, feats] of Object.entries(r.levels)) cache.current.set(`${prefix}${l}${suffix}`, feats);
        setVer((v) => v + 1);
        if (!stale) { setBusy(false); setErr(""); }
      })
      .catch((e) => { if (!stale) { setErr(errorText(e)); setBusy(false); } });
    return () => { stale = true; };
  }, [ds, country, info, levels, pct, bump]);

  // What the map shows: the cached levels that are ticked. While a new level loads, the rest stays on screen.
  const fc = useMemo(() => {
    const k = ds && country ? `${ds.token}|${country}` : "";
    if (!k || !levels.length) { last.current = { k, fc: null }; return null; }
    const features = levels.flatMap((l) => cache.current.get(`${k}|${l}|${pct}`) ?? []);
    if (features.length) last.current = { k, fc: { type: "FeatureCollection", features } };
    else if (last.current.k !== k) last.current = { k, fc: null };
    return last.current.fc;
  }, [ds, country, levels, pct, ver]);

  // Imported polygons: step false puts them in the unnamed gaps (on upload), step true expands them with Voronoi (button).
  const runSource = async (step, contain, nameField) => {
    const r = await api("/technical/pbf/apply-source", { method: "POST", body: { token: ds.token, country, levels, expand: step, contain, name_field: nameField || undefined } });
    if (!step && !r.levels.length) setErr(t("technical.admin.noGapMatch"));
    for (const l of r.levels) {
      const key = `${ds.token}|${country}|${l}|${pct}`;
      pushUndo({ key, feats: cache.current.get(key) ?? null });
      cache.current.delete(key);
    }
    setBump((n) => n + 1); setMarks([]); setPicked(null);
    setVer((v) => v + 1);
  };

  const expandSource = async () => {
    setApplying(true); setErr("");
    try { await runSource(true); } catch (e) { setErr(errorText(e)); } finally { setApplying(false); }
  };

  // The clicked polygon, while its level is still shown.
  const sel = picked && levels.includes(picked.admin_level) ? picked : null;
  useEffect(() => { setNameDraft(sel && !sel.unnamed ? sel.name : ""); }, [sel?.tag]); // eslint-disable-line react-hooks/exhaustive-deps

  const renameGap = async () => {
    if (!sel) return;
    const { admin_level: level, gap, idx } = sel;
    const name = nameDraft.trim();
    setErr("");
    try {
      await api("/technical/pbf/rename", { method: "POST", body: { token: ds.token, country, level, gap, idx, name } });
      const patch = (p) => {
        if (gap != null ? p.gap !== gap : p.idx !== idx) return p;
        const nm = name || (gap != null ? `Unnamed ${gap}` : p.orig_name || p.name);
        return { ...p, name: nm, orig_name: p.orig_name || p.name, unnamed: gap != null && !name, tag: `ADM${level} · ${nm}`, color: gap == null || name ? colorOf(level) : UNNAMED_COLOR };
      };
      const key = `${ds.token}|${country}|${level}|${pct}`;
      const feats = cache.current.get(key);
      if (feats) cache.current.set(key, feats.map((f) => ({ ...f, properties: patch(f.properties) })));
      setPicked(patch(sel));
      setVer((v) => v + 1);
    } catch (e) { setErr(errorText(e)); }
  };

  const enqueue = (fn) => {
    const run = queue.current.then(fn);
    queue.current = run.catch(() => {});
    return run;
  };

  const pushUndo = (snap) => {
    undoStack.current.push(snap);
    if (undoStack.current.length > 50) undoStack.current.shift();
  };

  const dropUndo = (snap) => { undoStack.current = undoStack.current.filter((s) => s !== snap); };

  // Delete/Backspace removes the picked polygon (or every Shift-selected one) from the server's copy of the level,
  // so exports and coarser-layer lookups don't see it either.
  const removePicked = (only) => {
    const list = only ?? (marks.length ? marks : picked?.idx != null ? [picked] : []);
    if (!list.length) return;
    const level = list[0].admin_level;
    const key = `${ds.token}|${country}|${level}|${pct}`;
    const feats = cache.current.get(key) ?? null;
    const gone = [...new Set(list.map((m) => m.idx))].sort((a, b) => a - b);
    const snap = { key, feats };
    const body = { token: ds.token, country, level, idxs: list.map((m) => m.idx) };
    setErr("");
    pushUndo(snap);
    if (feats) {
      const shift = (i) => i - gone.filter((g) => g < i).length;
      cache.current.set(key, feats.filter((f) => !gone.includes(f.properties.idx)).map((f) => {
        const { overlaps, ...rest } = f.properties;
        const o = overlaps?.filter((x) => !gone.includes(x)).map(shift);
        return { ...f, properties: { ...rest, idx: shift(f.properties.idx), ...(o?.length ? { overlaps: o } : {}) } };
      }));
    }
    setMarks([]); setPicked(null);
    setVer((v) => v + 1);
    enqueue(() => api("/technical/pbf/delete", { method: "POST", body })).catch((e) => {
      setErr(errorText(e)); dropUndo(snap);
      cache.current.delete(key);
      setBump((n) => n + 1);
    });
  };

  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== "Delete" && e.key !== "Backspace" && e.keyCode !== 46 && e.keyCode !== 8) return;
      const t = e.target;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
      if (mode !== "admin" || !picked) return;
      e.preventDefault();
      removePicked();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [picked, marks, ds, country, pct, mode]); // eslint-disable-line react-hooks/exhaustive-deps

  const diffOne = async (p) => {
    const key = `${ds.token}|${country}|${p.admin_level}|${pct}`;
    const snap = { key, feats: cache.current.get(key) ?? null };
    setErr("");
    pushUndo(snap);
    try {
      await enqueue(() => api("/technical/pbf/diff", { method: "POST", body: { token: ds.token, country, level: p.admin_level, idx: p.idx } }));
      cache.current.delete(key);
      setBump((n) => n + 1);
      setMarks([]); setPicked(null);
      setVer((v) => v + 1);
    } catch (e) { dropUndo(snap); setErr(errorText(e)); }
  };

  const setFill = async (level, value) => {
    const source = value === "" ? null : Number(value);
    setErr("");
    try {
      await api("/technical/pbf/fill", { method: "POST", body: { token: ds.token, country, level, source } });
      setFills((f) => {
        const next = { ...f };
        if (source == null) delete next[level]; else next[level] = source;
        return next;
      });
      cache.current.delete(`${ds.token}|${country}|${level}|${pct}`);
      setPicked(null); setMarks([]);
      setVer((v) => v + 1);
      setBump((b) => b + 1);
    } catch (e) { setErr(errorText(e)); }
  };

  const onPick = (p, shift) => {
    const m = p && p.idx != null ? p : null;
    if (!shift) { setPicked(p); setMarks(m ? [m] : []); return; }
    if (!m) return;
    setMarks((ms) => {
      const same = ms.filter((x) => x.admin_level === m.admin_level);
      if (same.some((x) => x.idx === m.idx)) return same.filter((x) => x.idx !== m.idx);
      return [...same, m];
    });
  };

  const jump = (p) => { onPick(p, false); setFocus({ level: p.admin_level, idx: p.idx }); };

  const mergeMarked = async () => {
    const first = marks[0];
    const key = `${ds.token}|${country}|${first.admin_level}|${pct}`;
    const snap = { key, feats: cache.current.get(key) ?? null };
    setErr("");
    pushUndo(snap);
    try {
      const r = await enqueue(() => api("/technical/pbf/merge", { method: "POST", body: { token: ds.token, country, level: first.admin_level, idxs: marks.map((m) => m.idx) } }));
      if (snap.feats && r.geometry) { // join them here too: no need to download the whole level again
        const ids = [...new Set(marks.map((m) => m.idx))].sort((a, b) => a - b);
        const head = ids[0];
        const drop = new Set(ids.slice(1));
        const mapIdx = (i) => (drop.has(i) ? head : i - ids.slice(1).filter((g) => g < i).length);
        const joined = new Set(snap.feats.filter((f) => ids.includes(f.properties.idx)).flatMap((f) => (f.properties.overlaps ?? []).map(mapIdx)));
        joined.delete(head);
        cache.current.set(key, snap.feats.filter((f) => !drop.has(f.properties.idx)).map((f) => {
          const { overlaps, ...rest } = f.properties;
          const isHead = f.properties.idx === head;
          const ov = isHead ? [...joined] : [...new Set((overlaps ?? []).map(mapIdx))];
          return { ...f, properties: { ...(isHead ? r.props : rest), idx: mapIdx(f.properties.idx), ...(ov.length ? { overlaps: ov } : {}) }, ...(isHead ? { geometry: r.geometry } : {}) };
        }));
      } else {
        cache.current.delete(key);
        setBump((n) => n + 1);
      }
      setMarks([]); setPicked(null);
      setVer((v) => v + 1);
    } catch (e) { dropUndo(snap); setErr(errorText(e)); }
  };

  useEffect(() => {
    const onKey = (e) => {
      const t = e.target;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
      if (mode !== "admin" || marks.length < 2 || !levels.includes(marks[0].admin_level)) return;
      if (!sameShortcut(e, mergeShortcut)) return;
      e.preventDefault();
      mergeMarked();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mode, marks, levels, mergeShortcut, ds, country, pct]); // eslint-disable-line react-hooks/exhaustive-deps

  const undo = () => {
    const snap = undoStack.current.pop();
    if (!snap) return;
    if (snap.feats) cache.current.set(snap.key, snap.feats);
    else { cache.current.delete(snap.key); setBump((n) => n + 1); }
    setMarks([]); setPicked(null);
    setVer((v) => v + 1);
    enqueue(() => api("/technical/pbf/undo", { method: "POST", body: { token: ds.token, country } })).catch((e) => {
      setErr(errorText(e));
      cache.current.delete(snap.key);
      setBump((n) => n + 1);
    });
  };

  useEffect(() => {
    const onKey = (e) => {
      const t = e.target;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
      if (mode !== "admin" || !ds || !country || !sameShortcut(e, "Ctrl+Z")) return;
      e.preventDefault();
      undo();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mode, ds, country, pct]); // eslint-disable-line react-hooks/exhaustive-deps

  // Called by the export dialog (name, adm, simplify, parents). It throws so the dialog can show the error.
  const exportTopo = async (settings) => {
    const r = await fetch("/api/technical/pbf/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: ds.token, country, levels, ...settings }),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    const name = (r.headers.get("Content-Disposition") || "").match(/filename="?([^";]+)/)?.[1] || "ADM.topojson";
    download(await r.blob(), name);
    setExportOpen(false);
  };

  const exportPoints = async () => {
    setErr("");
    try {
      const fc = await api("/technical/pbf/points", { method: "POST", body: { token: ds.token, country, levels, places } });
      download(new Blob([JSON.stringify(fc)], { type: "application/geo+json" }), `${country}-points.geojson`);
    } catch (e) { setErr(errorText(e)); }
  };

  const shown = useMemo(() => {
    const s = search.trim().toLowerCase();
    return (ds?.countries ?? []).filter((c) => !s || c.name.toLowerCase().includes(s) || c.code.toLowerCase().includes(s));
  }, [ds, search]);

  const toggleLevel = (level) => setLevels((ls) => (ls.includes(level) ? ls.filter((x) => x !== level) : [...ls, level].sort((a, b) => a - b)));

  const admin = mode === "admin";
  const other = view?.res;
  const cacheKey = ds && country ? `${ds.token}|${country}` : "";
  const active = (l) => cache.current.get(`${cacheKey}|${l}|${pct}`)?.length;
  const unnamed = (fc?.features ?? []).map((f) => f.properties).filter((p) => p.unnamed);
  const overlapping = (fc?.features ?? []).map((f) => f.properties).filter((p) => p.overlaps?.length);
  const byIdx = new Map((fc?.features ?? []).map((f) => [`${f.properties.admin_level}|${f.properties.idx}`, f.properties.name]));

  return <div className="tp">
    <div className="tp-side">
      <div className={`tp-drop ${over ? "over" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); upload(e.dataTransfer.files[0]); }}>
        <h3>{t("technical.admin.pbfTitle")}</h3>
        <div className="tp-row">
          <input id="pbf-path" value={path} placeholder="C:\maps\argentina-latest.osm.pbf" onChange={(e) => setPath(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !loading) openPath(); }} />
          <button type="button" className="btn ghost" disabled={loading}
            onClick={async () => { if (path.trim() && await openPath()) return; pick.current?.click(); }}>{loading ? t("technical.shared.opening") : t("technical.shared.open")}</button>
          <input ref={pick} type="file" accept=".osm.pbf" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; upload(f); }} />
        </div>
        {loading && <span className="muted" role="status"><StatusIcon kind="wait" />{t("technical.fileDrop.openingStatus")}</span>}
      </div>

      {ds && <SplitCard ds={ds} onOpen={(p) => { setPath(p); openPath(p); }} />}

      {ds && <>
        <h3>{t("technical.admin.whatToExtract")}</h3>
        <div className="tabs">
          {MODES.map((m) => <button key={m.id} type="button" className={m.id === mode ? "on" : ""} aria-pressed={m.id === mode}
            onClick={() => { setMode(m.id); setErr(""); }}>{t(m.label)}</button>)}
        </div>
      </>}

      {ds && !admin && <ExtractPanel ds={ds} mode={mode} onView={setView} />}

      {ds && admin && <>
        <h3>{t("technical.shared.country")}</h3>
        <input type="search" aria-label={t("technical.admin.searchCountries")} placeholder={t("technical.admin.searchCountries")} value={search} onChange={(e) => setSearch(e.target.value)} />
        <div className="tp-tags">
          {shown.map((c) => <label className="tp-tag" key={c.id} title={c.name}>
            <input type="radio" name="pbf-country" checked={country === c.id} onChange={() => setCountry(c.id)} />
            <span className="tp-dot" style={{ background: c.code ? "var(--line)" : "transparent" }} />
            <span>{c.name}</span><span className="muted">{c.code || c.id}</span>
          </label>)}
          {!shown.length && <p className="muted">{t("technical.admin.noMatch")}</p>}
        </div>

        {country && extracting && <p className="muted" role="status"><StatusIcon kind="wait" />{t("technical.admin.buildingCountry")}</p>}

        {country && info && <>
          <h3>{t("technical.admin.adminLevels")} <span className="muted">{t("technical.admin.inThisCountry")}</span></h3>
          <div className="tp-tags">
            {info.levels.map((l) => <label className="tp-tag" key={l.level} title={`admin_level=${l.level}`}>
              <input type="checkbox" checked={levels.includes(l.level)} onChange={() => toggleLevel(l.level)} />
              <span className="tp-dot" style={{ background: colorOf(l.level) }} />
              <span>{t("technical.shared.level", { n: l.level })}</span><span className="muted">{levels.includes(l.level) && active(l.level) != null ? `${active(l.level).toLocaleString(lang)} / ` : ""}{l.count.toLocaleString(lang)}</span>
            </label>)}
          </div>

          {!!levels.length && (!!unnamed.length || levels.some((l) => fills[l] != null)) && <>
            <h3>{t("technical.admin.gaps")} <span className="muted">{t("technical.admin.unnamedCount", { n: unnamed.length })}</span></h3>
            <p className="muted">{t("technical.admin.gapsHint")}</p>
            {!!unnamed.length && <div className="tp-tags">
              {unnamed.map((p) => <button type="button" key={p.tag} className="link-btn" style={{ textAlign: "left", fontWeight: sel?.tag === p.tag ? 700 : 400 }}
                onClick={() => jump(p)}>{t("technical.admin.levelName", { level: p.admin_level, name: p.name })}</button>)}
            </div>}
            {!!unnamed.length && <div className="tp-row">
              <button type="button" className="btn ghost" disabled={srcLoading} onClick={() => srcPick.current?.click()}>{srcLoading ? t("technical.shared.reading") : srcFile ? t("technical.admin.replaceSource") : t("technical.admin.importSource")}</button>
              <input ref={srcPick} type="file" accept=".json,.geojson,.topojson" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; importSource(f); }} />
              {srcFile?.kind === "polygons" && <button type="button" className="btn ghost" disabled={applying || srcLoading} onClick={expandSource}>{applying ? t("technical.admin.expanding") : t("technical.admin.expandSource")}</button>}
            </div>}
            {levels.map((l) => <div className="tp-field" key={l}>
              <label htmlFor={`fill-${l}`}>{t("technical.admin.gapsFilledWith", { level: l })}</label>
              <select id={`fill-${l}`} value={fills[l] ?? ""} onChange={(e) => setFill(l, e.target.value)}>
                <option value="">{t("technical.admin.unnamedPolygons")}</option>
                {info.levels.filter((x) => x.level !== l).map((x) => <option key={x.level} value={x.level}>{t("technical.admin.levelPolygons", { level: x.level })}</option>)}
              </select>
            </div>)}
          </>}

          {!!overlapping.length && <>
            <h3>{t("technical.admin.overlaps")} <span className="muted">{t("technical.admin.overlapCount", { n: overlapping.length })}</span></h3>
            <p className="muted">{t("technical.admin.overlapsHint")}</p>
            <div className="tp-tags">
              {overlapping.map((p) => <div key={`${p.admin_level}|${p.idx}`} style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <button type="button" className="link-btn" style={{ textAlign: "left", flex: 1, fontWeight: sel?.admin_level === p.admin_level && sel?.idx === p.idx ? 700 : 400 }}
                  onClick={() => jump(p)}>{t("technical.admin.levelName", { level: p.admin_level, name: p.name })} <span className="muted">↔ {p.overlaps.slice(0, 3).map((i) => byIdx.get(`${p.admin_level}|${i}`) ?? "?").join(", ")}{p.overlaps.length > 3 ? "…" : ""}</span></button>
                <button type="button" className="btn ghost" style={{ padding: "3px 6px" }} aria-label={t("technical.admin.cutOverlaps")} title={t("technical.admin.cutOverlaps")} onClick={() => diffOne(p)}><DiffIcon /></button>
                <button type="button" className="btn ghost" style={{ padding: "3px 6px" }} aria-label={t("technical.admin.deletePolygon")} title={t("technical.admin.deletePolygon")} onClick={() => removePicked([p])}><TrashIcon /></button>
              </div>)}
            </div>
          </>}

          {sel && <div className="tp-field">
            <label htmlFor="gap-name">{t("technical.admin.selected", { level: sel.admin_level, name: sel.name })}</label>
            <div className="tp-row">
              <input id="gap-name" value={nameDraft} placeholder={sel.gap != null ? `Unnamed ${sel.gap}` : sel.name} onChange={(e) => setNameDraft(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") renameGap(); }} />
              <button type="button" className="btn ghost" disabled={nameDraft.trim() === (sel.unnamed ? "" : sel.name)} onClick={renameGap}>{t("technical.admin.rename")}</button>
            </div>
          </div>}

          {!!levels.length && <div className="tp-field">
            <label>{t("technical.admin.merge")} <span className="muted">{t("technical.admin.selectedCount", { n: marks.length })}</span></label>
            <p className="muted">{t("technical.admin.mergeHint")}</p>
            <button type="button" className="btn ghost" disabled={marks.length < 2 || !levels.includes(marks[0].admin_level)} onClick={mergeMarked}>{t("technical.admin.mergeSelected")}</button>
          </div>}

          <h3>{t("technical.shared.export")}</h3>
          <div className="tp-row">
            <button type="button" className="btn ghost" disabled={!levels.length} onClick={() => setExportOpen(true)}>{t("technical.export.topojson")}</button>
            <button type="button" className="btn ghost" disabled={!levels.length} onClick={exportPoints}>{t("technical.export.points")}</button>
          </div>
          <label className="tp-chk"><input type="checkbox" checked={places} onChange={(e) => setPlaces(e.target.checked)} />{t("technical.admin.includePlaces")}</label>
        </>}
      </>}
    </div>

    <div className="tp-main">
      {exportOpen && info && <ExportDialog ds={ds} levels={info.levels} selected={levels} onClose={() => setExportOpen(false)} onExport={exportTopo} />}
      {pointsAsk && info && <ContainDialog levels={[...new Set(unnamed.map((p) => p.admin_level))].sort((a, b) => a - b)} info={info.levels} fields={srcFile?.fields ?? []} polygons={srcFile?.kind === "polygons"}
        onClose={() => setPointsAsk(false)} onConfirm={(contain, field) => runSource(false, contain, field).then(() => setPointsAsk(false))} />}
      {err && <ErrorBox message={err} />}
      {admin && (extracting || busy) && <p className="muted" role="status"><StatusIcon kind="wait" />{extracting ? t("technical.admin.buildingThis") : t("technical.admin.loadingLevel")}</p>}
      {admin && ds && country && <PolyMap features={fc} fitKey={fc ? `${ds.token}|${country}` : null} onPick={onPick} selected={sel} marked={marks} focus={focus} />}
      {!admin && ds && <>
        {other?.gl
          ? <GlMap data={other.gl} fitKey={other.key} view={view} mergeShortcut={mergeShortcut} isMergeKey={(e) => sameShortcut(e, mergeShortcut)} />
          : <PolyMap features={other?.geojson?.features.length ? other.geojson : null} fitKey={other?.key} />}
        <div className="tp-stats muted">
          {view?.busy ? t("technical.admin.searching") : other
            ? (other.count ? `${t("technical.admin.shown", { n: other.count.toLocaleString(lang) })}${other.truncated ? t("technical.admin.shownTruncated") : ""}` : t("technical.admin.nothingMatches"))
            : ""}
        </div>
      </>}
    </div>
  </div>;
}
