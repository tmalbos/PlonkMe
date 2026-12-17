import { useEffect, useRef, useState } from "react";
import ErrorBox from "../../components/ErrorBox.jsx";
import StatusIcon from "../../components/StatusIcon.jsx";
import { api, errorText } from "../../lib/api.js";
import { useI18n } from "../../lib/i18n.jsx";
import { download } from "./export.js";
import PointMap from "./PointMap.jsx";
import "./technical.css";

const MODES = ["prefix", "suffix", "contains"];
const memo = {}; // survives leaving the page: the index lives on the server, this remembers which one
const split = (text) => [...new Set(text.split(/[,\n]/).map((s) => s.trim()).filter(Boolean))];

/** Matches come as: int32 count + 4 spare bytes, then lon and lat (float64) and the point index (int32) of each. */
const unpack = (buf) => {
  const n = new Int32Array(buf, 0, 1)[0];
  return { n, lon: new Float64Array(buf, 8, n), lat: new Float64Array(buf, 8 + 8 * n, n), ids: new Int32Array(buf, 8 + 16 * n, n) };
};

export default function Toponyms() {
  const { t } = useI18n();
  const [ds, setDs] = useState(memo.ds ?? null); // { token, file, count }
  const [mode, setMode] = useState(memo.mode ?? "suffix");
  const [text, setText] = useState(memo.text ?? "");
  const [country, setCountry] = useState(memo.country ?? "");
  const [pts, setPts] = useState(null);
  const [fitKey, setFitKey] = useState(0);
  const [path, setPath] = useState("");
  const [over, setOver] = useState(false);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [err, setErr] = useState("");
  const pick = useRef(null);
  const names = useRef(new Map()); // point index -> tooltip text
  const had = useRef(false); // the last result had points
  memo.ds = ds; memo.mode = mode; memo.text = text; memo.country = country;

  const accept = (d) => {
    names.current.clear(); had.current = false;
    setDs(d); setPts(null); setErr("");
  };

  const upload = async (file) => {
    if (!file) return;
    setLoading(true); setErr("");
    try {
      const r = await fetch(`/api/technical/toponyms/upload?filename=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
      accept(await r.json());
    } catch (e) { setErr(e.message); } finally { setLoading(false); }
  };

  // A file already on this machine: nothing is copied, so big files open much faster.
  const openPath = async (p = path) => {
    if (!p.trim()) return false;
    setLoading(true); setErr("");
    try { accept(await api("/technical/toponyms/open", { method: "POST", body: { path: p } })); return true; }
    catch (e) { setErr(errorText(e)); return false; } finally { setLoading(false); }
  };

  // Search as the user types (the server keeps the last few searches).
  useEffect(() => {
    const strings = split(text);
    if (!ds || !strings.length) { setPts(null); setBusy(false); had.current = false; return undefined; }
    const ctl = new AbortController();
    setBusy(true);
    const timer = setTimeout(async () => {
      try {
        const r = await fetch("/api/technical/toponyms/query", {
          method: "POST", headers: { "Content-Type": "application/json" }, signal: ctl.signal,
          body: JSON.stringify({ token: ds.token, mode, strings }),
        });
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
        const p = unpack(await r.arrayBuffer());
        setPts(p); setErr(""); setBusy(false);
        if (p.n && !had.current) setFitKey((k) => k + 1); // only fly to the results when the map was empty
        had.current = p.n > 0;
      } catch (e) { if (e.name !== "AbortError") { setErr(e.message); setBusy(false); } }
    }, 300);
    return () => { clearTimeout(timer); ctl.abort(); };
  }, [ds, mode, text]);

  const describe = async (id) => {
    const cache = names.current;
    if (!cache.has(id)) {
      const p = await api(`/technical/toponyms/point?token=${ds.token}&i=${id}`);
      cache.set(id, `${p.names.join(" · ")} (${p.kind})`);
    }
    return cache.get(id);
  };

  const exportJson = async () => {
    setExporting(true); setErr("");
    try {
      const strings = split(text);
      const r = await fetch("/api/technical/toponyms/export", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: ds.token, mode, strings, country }),
      });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
      const label = [country.trim(), strings.join(",")].filter(Boolean).join(" - ");
      download(await r.blob(), `${label.replace(/[^\w-]+/g, "_").slice(0, 80) || "toponyms"}.json`);
    } catch (e) { setErr(e.message); } finally { setExporting(false); }
  };

  return <div className="tp">
    <div className="tp-side">
      <div className={`tp-drop ${over ? "over" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); upload(e.dataTransfer.files[0]); }}>
        <h3>{t("technical.toponyms.fileTitle")}</h3>
        <div className="tp-row">
          <input id="topo-path" value={path} placeholder="C:\maps\argentina-latest.osm.pbf" onChange={(e) => setPath(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !loading) openPath(); }} />
          <button type="button" className="btn ghost" disabled={loading}
            onClick={async () => { if (path.trim() && await openPath()) return; pick.current?.click(); }}>{loading ? t("technical.shared.opening") : t("technical.shared.open")}</button>
          <input ref={pick} type="file" accept=".osm.pbf" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; upload(f); }} />
        </div>
        {loading && <span className="muted" role="status"><StatusIcon kind="wait" />{t("technical.fileDrop.openingStatus")}</span>}
      </div>
      {ds && <>
        <p className="muted">{t("technical.toponyms.indexed", { n: ds.count.toLocaleString() })}</p>
        <h3>{t("technical.toponyms.search")}</h3>
        <div className="tabs">
          {MODES.map((m) => <button key={m} type="button" className={m === mode ? "on" : ""} aria-pressed={m === mode}
            onClick={() => setMode(m)}>{t(`technical.toponyms.${m}`)}</button>)}
        </div>
        <div className="tp-field">
          <label htmlFor="topo-strings">{t("technical.toponyms.strings")}</label>
          <textarea id="topo-strings" rows={4} value={text} placeholder="ac, ay, ...." onChange={(e) => setText(e.target.value)} />
        </div>
        <p className="muted" role="status">
          {busy ? <><StatusIcon kind="wait" />{t("technical.toponyms.searching")}</>
            : pts ? t("technical.toponyms.matches", { n: pts.n.toLocaleString() }) : ""}
        </p>
        <h3>{t("technical.shared.export")}</h3>
        <div className="tp-field">
          <label htmlFor="topo-country">{t("technical.toponyms.country")}</label>
          <input id="topo-country" value={country} onChange={(e) => setCountry(e.target.value)} />
        </div>
        <div className="tp-row">
          <button type="button" className="btn ghost" disabled={!pts?.n || busy || exporting} onClick={exportJson}>
            {exporting ? t("technical.shared.building") : t("technical.toponyms.exportJson")}</button>
        </div>
      </>}
    </div>
    <div className="tp-main">
      {err && <ErrorBox message={err} />}
      {ds && <PointMap points={pts} fitKey={fitKey} describe={describe} />}
    </div>
  </div>;
}
