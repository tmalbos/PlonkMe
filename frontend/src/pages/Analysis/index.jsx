import { useEffect, useMemo, useState } from "react";
import ErrorBox from "../../components/ErrorBox.jsx";
import FilterBar from "../../components/FilterBar.jsx";
import { SkeletonCard, SkeletonRows } from "../../components/Skeleton.jsx";
import { api, errorText } from "../../lib/api.js";
import { useAppFilters } from "../../lib/filters.js";
import { useI18n, useNamespace } from "../../lib/i18n.jsx";
import { useSync } from "../../lib/sync.jsx";
import "./analysis.css";
import Today from "./Today.jsx";
import Zone from "./Zone.jsx";

const SORTS = {
  weak: ["analysis.sort.weakest", (a, b) => (a.score_high ?? 9999) - (b.score_high ?? 9999)],
  strong: ["analysis.sort.strongest", (a, b) => (b.score_high ?? -1) - (a.score_high ?? -1)],
  rounds: ["analysis.sort.rounds", (a, b) => b.total - a.total],
  name: ["analysis.sort.name", (a, b) => a.name.localeCompare(b.name)],
};

export default function Analysis({ seg, query }) {
  const { t } = useI18n();
  useNamespace("analysis");
  const { f, options, error: optError, reload: reloadOptions, ready } = useAppFilters(true);
  const { start } = useSync();
  const [levels, setLevels] = useState(null);
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [search, setSearch] = useState(query.get("q") ?? "");
  const [sort, setSort] = useState("weak");
  const [open, setOpen] = useState(() => new Set());

  const tiers = options?.tiers ?? [];
  const usable = ready && !!f.matchType && !!f.moveType && f.timeLimit !== "any";
  const qs = `match_type=${f.matchType}&move_type=${f.moveType}&time_limit=${f.timeLimit}`;

  useEffect(() => {
    if (!usable) return undefined;
    let off = false;
    const ac = new AbortController();
    setLevels(null); setData(null); setErr("");
    api(`/analysis/levels?${qs}`, { signal: ac.signal }).then((l) => !off && setLevels(l)).catch((e) => !off && setErr(errorText(e)));
    return () => { off = true; ac.abort(); };
  }, [usable, qs, attempt]);

  const level = levels?.find((l) => l.level === seg[0])?.level ?? levels?.[0]?.level;

  useEffect(() => {
    if (!level) return undefined;
    let off = false;
    const ac = new AbortController();
    setData(null);
    api(`/analysis/${level}?${qs}`, { signal: ac.signal }).then((d) => !off && setData(d)).catch((e) => !off && setErr(errorText(e)));
    return () => { off = true; ac.abort(); };
  }, [level, qs, attempt]);

  // Few zones: show everything open. Many: start collapsed, except the one a link pointed at (?q=Spain).
  useEffect(() => {
    if (!data) return;
    const q = (query.get("q") ?? "").toLowerCase();
    setOpen(new Set(data.zones.filter((z) => data.zones.length <= 3 || (q && z.name.toLowerCase() === q)).map((z) => z.name)));
  }, [data]); // eslint-disable-line react-hooks/exhaustive-deps

  const shown = useMemo(() => {
    const s = search.trim().toLowerCase();
    const zones = (data?.zones ?? []).filter((z) => !s || z.name.toLowerCase().includes(s));
    return [...zones].sort(SORTS[sort][1]);
  }, [data, search, sort]);

  const toggle = (name) => setOpen((o) => { const n = new Set(o); if (!n.delete(name)) n.add(name); return n; });
  const allOpen = shown.length > 0 && shown.every((z) => open.has(z.name));
  const retry = () => { setErr(""); setAttempt((a) => a + 1); };

  const head = <h2>{t("analysis.title")}</h2>;
  if (optError) return <>{head}<ErrorBox message={optError} onRetry={reloadOptions} /></>;
  if (!ready) return <>{head}<SkeletonRows n={3} h={60} /></>;
  if (!options.combos.length) return <>{head}<div className="empty"><p className="muted">{t("analysis.empty.noGames")}</p><button type="button" className="btn" onClick={start}>{t("analysis.empty.sync")}</button></div></>;

  return <>{head}
    <FilterBar f={f} options={options} exact />
    {usable && <Today qs={qs} />}
    {err ? <ErrorBox message={err} onRetry={retry} /> :
     !levels ? <SkeletonRows n={2} h={34} /> :
     !levels.length ? <p className="muted">{t("analysis.empty.noCombination")}</p> : <>
       <div className="tabs">{levels.map((l) =>
         <a key={l.level} href={`#/analysis/${l.level}`} className={l.level === level ? "on" : ""}
           title={l.level === "general" ? undefined : t(l.zones === 1 ? "analysis.tab.zonesOne" : "analysis.tab.zonesMany", { n: l.zones })}>
           {l.label}{l.level !== "general" && <span className="tab-n">{l.zones}</span>}</a>)}</div>
       {!data ? <><SkeletonCard /><SkeletonCard /></> : !data.zones.length ? <p className="muted">{t("analysis.empty.noZones")}</p> : <>
         {data.zones.length > 3 && <div className="zone-tools">
           <input type="search" aria-label={t("analysis.zones.searchLabel")} placeholder={t("analysis.zones.searchPlaceholder")} value={search} onChange={(e) => setSearch(e.target.value)} />
           <select aria-label={t("analysis.zones.sortLabel")} value={sort} onChange={(e) => setSort(e.target.value)}>
             {Object.entries(SORTS).map(([k, [label]]) => <option key={k} value={k}>{t(label)}</option>)}</select>
           <button type="button" className="btn ghost" onClick={() => setOpen(allOpen ? new Set() : new Set(shown.map((z) => z.name)))}>{allOpen ? t("analysis.zones.collapseAll") : t("analysis.zones.expandAll")}</button>
         </div>}
         {shown.length ? shown.map((z) => <Zone key={z.name} z={z} tiers={tiers} open={open.has(z.name)} qs={qs} onToggle={() => toggle(z.name)} />)
           : <p className="muted">{t("analysis.zones.noMatch", { q: search })}</p>}
       </>}
     </>}
  </>;
}
