import { useEffect, useRef, useState } from "react";
import { api } from "../../lib/api.js";
import { num, time, tone } from "../../lib/format.js";
import { useI18n, useNamespace } from "../../lib/i18n.jsx";
import AnkiExport from "../Explore/country/anki/AnkiExport.jsx";
import { AreaInfo, Media } from "../Explore/country/ClueCard.jsx";
import { useCountries } from "../Explore/country/countries.js";
import LearnedButton from "../Explore/country/learned/LearnedButton.jsx";
import RichText from "../Explore/country/richText.jsx";
import GradeIcon from "./GradeIcon.jsx";
import RoundMap from "./RoundMap.jsx";
import StageBars from "./StageBars.jsx";
import StreetPhoto from "./StreetPhoto.jsx";
import Timeline from "./Timeline.jsx";
import { GRADES, clock } from "./stages.js";
import "./replay-report.css";
import "./report-actions.css";

const Grade = ({ id, count }) => {
  const { t } = useI18n();
  return <span className="rr-grade" style={{ "--h": GRADES[id].hue }}>
    <GradeIcon id={id} size={16} /> {t(GRADES[id].key)}{count > 1 && ` ×${count}`}</span>;
};

// "12.4s" under a minute, "1m 05.2s" above.
const saved = (ms) => {
  const tenths = Math.round(ms / 100);
  if (tenths < 600) return `${(tenths / 10).toFixed(1)}s`;
  return `${Math.floor(tenths / 600)}m ${((tenths % 600) / 10).toFixed(1).padStart(4, "0")}s`;
};
// Meters under a kilometer ("523 m"), then "4.2 km", then "1,234 km".
const dist = (km, lang) => {
  const m = Math.round(km * 1000);
  if (m < 1000) return `${m} m`;
  return km < 10 ? `${km.toLocaleString(lang, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} km` : `${Math.round(km).toLocaleString(lang)} km`;
};
const SAVE_STYLE = { color: "var(--sand)", fontWeight: 600 };
const PART_LABELS = { verify: "replay.parts.verify", repeat: "replay.parts.repeat", map: "replay.parts.map", slow: "replay.parts.slow" };
const stepsText = (t, n) => t(n === 1 ? "replay.stepOne" : "replay.stepsMany", { n });
const savedText = (t, ms, steps) => [ms > 0 && saved(ms), steps > 0 && stepsText(t, steps)].filter(Boolean).join(` ${t("replay.and")} `);
const savedTitle = (t, parts) => [...Object.entries(PART_LABELS)
  .filter(([k]) => parts?.[k] && (parts[k].time_ms || parts[k].steps))
  .map(([k, key]) => t("replay.partsTitle", {
    label: t(key),
    time: saved(parts[k].time_ms),
    steps: stepsText(t, parts[k].steps),
  }))].join("\n");
const hasSaved = (x) => x.time_saved_ms > 0 || x.steps_saved > 0;

const Chevron = ({ open }) => <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
  strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" style={{ transform: open ? "rotate(180deg)" : undefined }}>
  <path d="m6 9 6 6 6-6" />
</svg>;

const ERRORS = ["blunder", "mistake", "miss", "inaccuracy"]; // worst first
const isError = (e) => ERRORS.includes(e.grade);
/** Where a round went wrong: its worst mistake, preferring one made before the final guess. */
const errorIndex = (events) => {
  const bad = events.map((e, i) => [e, i]).filter(([e]) => isError(e));
  const before = bad.filter(([e]) => e.kind !== "guess");
  const list = before.length ? before : bad;
  list.sort(([a], [b]) => ERRORS.indexOf(a.grade) - ERRORS.indexOf(b.grade));
  return list.length ? list[0][1] : null;
};

/** A clue like the Explore page shows it: the photo (with its region on top), or the region map for map-only clues. */
/** `action` replaces the corner "learned" button with one of the caller's, under the text. */
export function ClueItem({ c, onLearned, action }) {
  const { t } = useI18n();
  const { idOf } = useCountries();
  const [pick, setPick] = useState(null); // the area of a map-only clue that was clicked
  const pickArea = (a) => setPick((p) => (p?.name === a.name ? null : a)); // click again to close
  const hasMedia = c.image || c.svg || (c.scope === "reg" && (c.overlay || c.polygons || c.lines || c.points || c.csv));
  return <li>
    {(c.scope === "nat" || (c.scope === "reg" && c.polygons)) && <AnkiExport cc={idOf(c.cc)} clue={c} area={c.area} />}
    {!action && <LearnedButton cc={c.cc} clue={c} parts={c.parts} onChange={onLearned} />}
    {hasMedia && <Media cc={idOf(c.cc)} clue={c} onArea={pickArea} selected={pick?.name} />}
    <div className="rr-act-info">
      {c.note && <b className="rr-act-note">{c.note}</b>}
      <RichText text={c.info} />
      {pick && !pick.extra && <p className="clue-note"><b>{t("replay.note")}</b> {pick.name}</p>}
      {pick?.extra && <AreaInfo pick={pick} />}
      {action}
    </div>
  </li>;
}

/** The (at most two) things worth working on after this game. Computed by the backend (report_actions.py). */
const Mark5K = () => <img className="rr-5k" src="/pins/5k.png" alt="5K" />;
/** Every mention of a perfect score shows GeoGuessr's 5K mark. */
const fiveK = (text) => text.split(/5000 points|5000 puntos|5K/).flatMap((part, i) => (i ? [<Mark5K key={i} />, part] : [part]));

/** The line, with the "this" of "saw this" / "seeing this" linking to what was seen in Street View. */
function Text({ e }) {
  const m = e.view && e.text.match(/^(.*?(?:saw|seeing|stared at|viste|ver|mirando) )(this|esto)(.*)$/);
  if (!m) return fiveK(e.text);
  const { lat, lng, heading, pitch, fov } = e.view;
  const url = `https://www.google.com/maps/@?${new URLSearchParams({
    api: 1, map_action: "pano", viewpoint: `${lat},${lng}`, heading, pitch, fov,
  })}`;
  const stop = (ev) => ev.stopPropagation();
  return <>{m[1]}<a href={url} target="_blank" rel="noreferrer" onClick={stop} onKeyDown={stop}>{m[2]}</a>{m[3]}</>;
}

function Actions({ list, onLearned, onShow }) {
  const { t } = useI18n();
  if (!list?.length) return null;
  return <section className="card rr-actions" aria-label={t("replay.whatToWorkOn")}>
    <h3>{t("replay.whatToWorkOn")}</h3>
    {list.map((a, i) => <div className="rr-act" key={i}>
      <p className="rr-act-text">{a.round != null && <button type="button" className="btn ghost" title={t("replay.showMoment")} onClick={() => onShow(a.round)}>
        {t("replay.round", { n: a.round })}</button>} {fiveK(a.text)}</p>
      {a.clues.length > 0 && <ul className="rr-act-clues">{a.clues.map((c) => <ClueItem key={c.id} c={c} onLearned={onLearned} />)}</ul>}
      {a.link && <a className="btn ghost" href={a.link}>{a.link_label}</a>}
    </div>)}
  </section>;
}

function Summary({ s }) {
  const { t, lang } = useI18n();
  if (!s.rounds_with_replay) return null;
  return <section className="card rr-sum">
    <StageBars steps={s.steps} timeMs={s.time_ms} size="lg" />
    {s.grades.length > 0 && <div className="rr-grades">{s.grades.map((g) => <Grade key={g.grade} id={g.grade} count={g.count} />)}</div>}
    <div style={{ display: "flex", flexWrap: "wrap", gap: "6px 24px" }}>
      {hasSaved(s) && <p className="rr-save" style={{ margin: 0 }} title={savedTitle(t, s.saved_parts)}>
        <span style={SAVE_STYLE}>⏱ {savedText(t, s.time_saved_ms, s.steps_saved)}</span> <span className="muted">{t("replay.savedSuffix")}</span></p>}
      {s.best_score > s.score && <p style={{ ...SAVE_STYLE, margin: 0 }}>
        📍 {t("replay.bestPins", { n: num(s.best_score, lang), gain: num(s.best_score - s.score, lang) })}</p>}
    </div>
    {s.rounds_with_replay < s.rounds_total && <p className="muted" style={{ margin: 0 }}>
      {t("replay.coverage", { withReplay: s.rounds_with_replay, total: s.rounds_total })}</p>}
  </section>;
}

function Round({ r, show }) {
  const { t, lang } = useI18n();
  const [sel, setSel] = useState(null); // index of the selected event in `events`
  const st = r.has_replay ? r.stages : null;
  const events = [...r.timeline, ...r.summary]; // marked moments, then the round's totals (no time)
  const clean = !!st && !events.some(isError);
  const [open, setOpen] = useState(!clean);
  const picked = sel != null ? events[sel] : null;
  const choose = (i) => { if (events[i]?.focus) setSel((s) => (s === i ? null : i)); };
  const box = useRef(null);
  useEffect(() => { // "What to work on" asked for this round
    if (!show) return;
    setOpen(true);
    setSel(errorIndex(events));
    box.current?.scrollIntoView({ behavior: "smooth" });
  }, [show]);
  return <section className="card rr" ref={box}>
    <div className="rr-head">
      <b>{t("replay.round", { n: r.round_number })}</b>
      <span className="rr-score" style={{ color: tone(r.score) }}>{r.score >= 5000 ? <Mark5K /> : t("replay.pts", { n: num(r.score, lang) })}</span>
      <span className="muted">{dist(r.distance_km, lang)} · {time(r.time_sec)} · {stepsText(t, r.steps)}</span>
      {!open && <div className="rr-grades">{r.grades.map((g) => <Grade key={g.grade} id={g.grade} count={g.count} />)}</div>}
      <button type="button" className="btn ghost rr-toggle" aria-expanded={open} onClick={() => setOpen((o) => !o)}
        aria-label={t(open ? "replay.hideDetails" : "replay.moreDetails")} title={t(open ? "replay.hideDetails" : "replay.moreDetails")}>
        <Chevron open={open} /></button>
    </div>
    {open && <div className="rr-body">
      <div className="rr-main">
        {st ? <>
          <StageBars steps={st.steps} timeMs={st.time_ms} />
          <ol className="rr-list">{events.map((e, i) => {
            const can = !!e.focus;
            return <li key={i} className={`rr-ev ${can ? "can" : ""} ${sel === i ? "sel" : ""} ${i === r.timeline.length ? "totals" : ""}`} title={(e.kind === "saving" ? savedTitle(t, r.saved_parts) : e.note) || undefined}
              role={can ? "button" : undefined} tabIndex={can ? 0 : undefined} aria-pressed={can ? sel === i : undefined}
              onClick={() => choose(i)}
              onKeyDown={(ev) => { if (can && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); choose(i); } }}>
              <span className="rr-t">{e.t_ms != null && clock(e.t_ms)}</span>
              <span className="rr-g"><GradeIcon id={e.grade} size={22} /></span>
              <span><Text e={e} />{e.count > 1 && <span className="muted"> ×{e.count}</span>}</span>
            </li>;
          })}</ol>
        </> : <p className="muted">{t("replay.noReplay")}</p>}
      </div>
      <div className="rr-right">
        <div className="rr-sticky">
          <RoundMap real={r.real} guess={r.guess} path={r.path} searched={r.searched} focus={picked?.focus ?? null} />
          {st && <>
            <Timeline segments={st.segments} events={events} duration={st.duration_ms} selected={sel} onSelect={choose} />
            {picked?.view && <StreetPhoto view={picked.view} />}
          </>}
        </div>
      </div>
    </div>}
  </section>;
}

export default function ReplayReport({ g, title }) {
  const { t } = useI18n();
  useNamespace("replay");
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [show, setShow] = useState(null); // { n, at }: the round to open at its mistake

  const url = `/replay-report/${encodeURIComponent(g.challenge_token)}/${encodeURIComponent(g.game_id)}`;
  // A clue was marked as learned: the next one takes its place, without blanking the report.
  const refresh = () => api(url).then(setData).catch((e) => setErr(e.message));

  useEffect(() => {
    let off = false;
    const ac = new AbortController();
    setData(null); setErr("");
    api(url, { signal: ac.signal })
      .then((d) => !off && setData(d))
      .catch((e) => !off && setErr(e.message));
    return () => { off = true; ac.abort(); };
  }, [g.challenge_token, g.game_id]);

  return <>
    <a className="btn ghost" href="#/history">{t("replay.back")}</a>
    <h2 style={{ marginTop: 16 }}>{t("replay.title")}</h2>
    <p className="muted">{title}</p>
    {err && <p className="err">{err}</p>}
    {!data && !err && <p className="muted">{t("replay.analyzing")}</p>}
    {data && <Actions list={data.actions} onLearned={refresh} onShow={(n) => setShow({ n, at: Date.now() })} />}
    {data && <Summary s={data.summary} />}
    {data?.rounds.map((r) => <Round key={r.round_number} r={r} show={show?.n === r.round_number ? show : null} />)}
  </>;
}
