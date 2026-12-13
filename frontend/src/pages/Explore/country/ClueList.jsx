import { useEffect, useRef, useState } from "react";
import ErrorBox from "../../../components/ErrorBox.jsx";
import { SkeletonCard } from "../../../components/Skeleton.jsx";
import { useToast } from "../../../components/Toast.jsx";
import { api, errorText } from "../../../lib/api.js";
import { useI18n, useNamespace } from "../../../lib/i18n.jsx";
import { setHasClues } from "../clueCountries.js";
import ClueCard, { SourceChip } from "./ClueCard.jsx";
import ClueEditor from "./edit/ClueEditor.jsx";
import { loadCountry } from "./clueLoader.js";
import ClueSkeleton from "./ClueSkeleton.jsx";
import EmptyCat from "./EmptyCat.jsx";
import { catOf, groupBlocks, locMatches, sectionsOf } from "./grouping.js";
import { usePlonkitImport } from "./import/plonkit.js";
import { SideTools } from "./SideTools.jsx";
import { GENERAL_TAGS, LOCATION_TAGS } from "../../../lib/meta.js";
import { tagLabel } from "./tagLabels.js";
import { useReorder } from "./useReorder.js";
import { useUndoDelete } from "./useUndoDelete.js";
import "./clues.css";
import "./clues-extra.css";
import "./relations.css";
import "./side-tools.css";

/** `query` (from the URL) sets the filters, e.g. from a replay report action:
 *    scope=nat|reg   National / Regional filter
 *    loc=Urban|Rural location filter (ignored when ids is given)
 *    ids=a,b,c       "From report" filter: only those clues */
const idsOf = (q) => (q ? new Set(q.split(",")) : null);
const scopeOf = (q) => (q === "nat" || q === "reg" ? q : "");
const locOfQuery = (q, ids) => (!ids && LOCATION_TAGS.includes(q) ? q : "");

export default function ClueList({ id, name, editing, collapsed, query }) {
  const { t } = useI18n();
  useNamespace("country");
  const toast = useToast();
  const [items, setItems] = useState(null);
  const [err, setErr] = useState("");
  const [form, setForm] = useState(null); // null | "new" | a clue being edited
  const [version, setVersion] = useState(0);
  const qScope = query?.get("scope") ?? "";
  const qLoc = query?.get("loc") ?? "";
  const qIds = query?.get("ids") ?? "";
  const [cat, setCat] = useState("");
  const [loc, setLoc] = useState(() => locOfQuery(qLoc, qIds));
  const [scope, setScope] = useState(() => scopeOf(qScope));
  const [ids, setIds] = useState(() => idsOf(qIds)); // the "From report" filter
  const [fslot, setFslot] = useState(null); // the side panel element the tools render into
  const itemsRef = useRef(null);
  itemsRef.current = items;
  const addAt = useRef(null); // where the list was on screen when "Add clue" was pressed
  const loader = useRef(null); // the running load of this country's clues (see clueLoader.js)

  const reload = () => setVersion((v) => v + 1);
  const { hidden, remove } = useUndoDelete({ id, toast, reload });
  const { drag, over, release, grab, hover, drop } = useReorder({ id, items, setItems, toast });
  const { imp, plonkitImage, startImport, advance, stopImport, skipItems, loadImport, importSaved, leaveSpotlight } =
    usePlonkitImport({ id, toast, reload, setForm });

  useEffect(() => { setFslot(document.getElementById("clue-filter-slot")); }, []);

  useEffect(() => {
    let off = false;
    // The old list stays on screen while this runs: blanking it first shrank the column and yanked
    // the scroll position back to the top every time a clue was saved or deleted.
    const run = loadCountry(id, {
      groups: (list) => sectionsOf(list).map((s) => s.items.map((c) => c.id)),
      onItems: (list) => {
        if (off) return;
        setItems(list);
        setErr("");
        // This list is the truth about whether the country has clues: tell the world map without refetching.
        setHasClues(id, list.length > 0);
      },
      onError: (e, fatal) => { if (!off) { setErr(errorText(e)); if (fatal) setItems(null); } },
    });
    loader.current = run;
    return () => { off = true; run.stop(); };
  }, [id, version]);

  useEffect(() => { setItems(null); setErr(""); setCat(""); setLoc(""); setForm(null); stopImport(); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (!editing) { setForm(null); stopImport(); } }, [editing]); // eslint-disable-line react-hooks/exhaustive-deps
  // The filters follow the URL (runs after the reset above, so the link wins).
  useEffect(() => {
    const ids0 = idsOf(qIds);
    setCat(""); setLoc(locOfQuery(qLoc, ids0)); setScope(scopeOf(qScope)); setIds(ids0);
  }, [id, qScope, qLoc, qIds]);

  // ── Add clue: remember where the list is on screen, so the new clue lands near it instead of at the end ──
  const startAdd = () => {
    const ys = {}; // clue id -> vertical centre of its card on screen
    document.querySelectorAll("article.clue[data-clue-id]").forEach((el) => {
      const r = el.getBoundingClientRect();
      ys[el.dataset.clueId] = r.top + r.height / 2;
    });
    let ref = window.innerHeight / 2; // the middle of what is visible
    const box = document.querySelector(".cp-main");
    if (box) {
      const r = box.getBoundingClientRect();
      ref = (Math.max(r.top, 0) + Math.min(r.bottom, window.innerHeight)) / 2;
    }
    addAt.current = { ref, ys };
    setForm("new");
  };

  // The server appends new clues at the end. Move the new one into ITS OWN section (national, or its category),
  // one clue further down than the last clue above the middle of the screen: right after the first clue that is
  // below that line. If there is none below, it goes after the last one; if none is above, after the first one.
  const placeNew = async (before) => {
    const at = addAt.current;
    addAt.current = null;
    if (!at) return;
    try {
      const fresh = await api(`/clues/${id}/index`);
      const known = new Set(before.map((c) => c.id));
      const entry = fresh.find((c) => !known.has(c.id));
      if (!entry) return;
      const isReg = entry.scope === "reg";
      const mine = catOf(entry);
      const section = fresh
        .filter((c) => c.id !== entry.id && (c.scope === "reg") === isReg && (!isReg || catOf(c) === mine) && at.ys[c.id] != null)
        .sort((a, b) => at.ys[a.id] - at.ys[b.id]);
      if (!section.length) return; // nothing to be near: the end is fine
      const above = section.filter((c) => at.ys[c.id] <= at.ref);
      const anchor = section[Math.min(above.length, section.length - 1)]; // one more below, when there is one
      const ids = fresh.map((c) => c.id).filter((i) => i !== entry.id);
      ids.splice(ids.indexOf(anchor.id) + 1, 0, entry.id);
      await api(`/clues/${id}/reorder`, { method: "POST", body: { ids } });
    } catch (ex) { toast.push(errorText(ex), { kind: "err", ms: 6000 }); }
  };

  const saved = async () => {
    const adding = form === "new";
    const before = itemsRef.current ?? [];
    toast.push(t("country.clues.saved"), { kind: "ok" });
    setForm(null);
    if (adding) await placeNew(before);
    reload();
  };

  // Clues are shown unless deleted (still undoable) or filtered out by the report link.
  const visible = (items ?? []).filter((c) => !hidden.has(`${id}/${c.id}`));
  const cats = GENERAL_TAGS.filter((t) => visible.some((c) => catOf(c) === t));
  const count = (t) => visible.filter((c) => catOf(c) === t).length;
  const filtered = visible.filter((c) => (!cat || catOf(c) === cat) && locMatches(c, loc)
    && (!scope || c.scope === scope) && (!ids || ids.has(c.id)));
  // `key` = the block the card is shown in (clues can only be dragged inside their own block).
  const card = (c, key, opts = {}) => c.loading ? <ClueSkeleton key={c.id} clue={c} collapsed={collapsed} /> : <ClueCard key={c.id} cc={id} clue={c} editing={editing} onDelete={remove} onEdit={setForm}
    dragging={drag?.id === c.id} over={over === c.id} showTags={opts.showTags !== false} showSource={opts.showSource !== false} collapsed={collapsed}
    onGrab={(e) => grab(e, c, key)} onOver={(e) => hover(e, c, key)} onDrop={(e) => drop(e, c, key)} onRelease={release} />;
  // Clues joined by a "group" relation are drawn together inside one box. The tags of the first clue and
  // the source(s) of the whole group are shown once, for the box, instead of repeating on every clue.
  const flow = (nodes) => (collapsed ? <div className="clue-flow">{nodes}</div> : nodes);
  const blocks = (arr, key) => flow(rawBlocks(arr, key));
  const rawBlocks = (arr, key) => groupBlocks(arr).map((b) => {
    if (b.length === 1) return card(b[0], key);
    const sources = [...new Set(b.map((c) => c.source).filter(Boolean))];
    return <div className="clue-box" key={`box-${b[0].id}`}>
      {b.map((c, i) => card(c, key, { showTags: i === 0, showSource: false }))}
      {sources.length > 0 && <div className="clue-box-src">
        {sources.map((s) => <SourceChip key={s} source={s} />)}
      </div>}
    </div>;
  });
  const clear = () => { setCat(""); setLoc(""); setScope(""); setIds(null); };

  // Clues are ordered by medal score (best first; unscored last, keeping their saved order among themselves).
  // National clues are one group. Regional clues get a group per category with more than MIN_GROUP clues;
  // all the other regional clues share one "Regional" group, shown before the category groups.
  const sections = sectionsOf(filtered);
  const heading = (s) => <h4 className="clue-group" data-group={s.key}>{s.icon && <span aria-hidden="true">{s.icon}</span>} {s.labelKey ? t(s.labelKey) : tagLabel(t, s.label)} <span className="count">{s.items.length}</span></h4>;
  const list = !sections.length ? null
    : sections.length === 1 ? blocks(sections[0].items, sections[0].key)
      : sections.map((s) => <section key={s.key}>{heading(s)}{blocks(s.items, s.key)}</section>);
  // Scrolls the page so the group's title is at the top of the view.
  const jump = (key) => {
    const sec = sections.find((s) => s.key === key);
    if (sec) loader.current?.prioritize(sec.items.map((c) => c.id));
    const el = document.querySelector(`[data-group="${CSS.escape(key)}"]`);
    const box = el?.closest(".cp");
    if (!box) return;
    const gap = () => el.getBoundingClientRect().top - box.getBoundingClientRect().top;
    let stop = false;
    box.addEventListener("wheel", () => { stop = true; }, { once: true, passive: true });
    const t0 = performance.now();
    const step = (now) => {
      if (stop) return;
      const g = gap();
      if (Math.abs(g) < 1 || now - t0 > 2500) { box.scrollTop += g; return; }
      box.scrollTop += Math.sign(g) * Math.max(1, Math.abs(g) * 0.15);
      requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  };

  const showFilter = !!items && (visible.length >= 4 || !!(cat || loc || scope || ids || qScope || qLoc || qIds));
  const ic = imp?.clue;

  return <>
    {/* Normally the button lives in the side panel; this is only a fallback if that panel isn't there. */}
    {editing && !fslot && <div className="clue-bar">
      <button type="button" className="btn" onClick={startAdd}>{t("country.clues.add")}</button>
    </div>}
    {fslot && (editing || showFilter || sections.length > 1) && <SideTools slotEl={fslot} showFilter={showFilter} editing={editing} onAdd={startAdd}
      onImport={startImport} cat={cat} loc={loc} scope={scope} fromReport={!!ids} cats={cats} count={count}
      onCat={setCat} onLoc={setLoc} onScope={setScope} onReport={() => setIds(null)} onClear={clear} sections={sections} onJump={jump} />}
    {err && <ErrorBox message={err} onRetry={() => { setErr(""); reload(); }} />}
    {!items && !err ? <><SkeletonCard /><SkeletonCard /></>
      : items && !visible.length ? (editing ? null : <EmptyCat />)
      : items && list}
    {form && <ClueEditor key={form === "new" ? "new" : form.id} cc={id} name={name} clue={form === "new" ? null : form} onClose={() => setForm(null)}
      onSaved={saved} />}
    {imp?.err && <div className="modal-back" style={{ zIndex: 130 }}><div className="modal">
      <ErrorBox message={imp.err} onRetry={() => loadImport(imp.token, imp.want, imp.total, imp.sections)} />
      <div className="modal-actions">
        <button type="button" className="btn ghost" onClick={stopImport}>{t("common.actions.close")}</button>
        <button type="button" className="btn" onClick={advance}>{t("common.actions.skip")}</button>
      </div>
    </div></div>}
    {imp && ic && <ClueEditor key={`imp-${imp.token}-${ic.index}`} cc={id} name={name} clue={null}
      prefill={{
        scope: ic.scope, info: ic.info, general: ic.category, location: ic.location, source: ic.source,
        mediaText: ic.street_view_url, pending: !!imp.pending,
        areaFile: ic.scope === "reg" ? imp.file : null, imageFile: ic.scope === "reg" ? null : imp.file,
        fallbackImage: ic.scope === "nat" && ic.street_view_url ? () => plonkitImage(imp.token, ic.index) : null,
        aspect: imp.aspect,
        spots: ic.spotlight ? imp.spots : null, onNormal: ic.spotlight ? leaveSpotlight : null,
        progress: t("country.clues.plonkitProgress", { index: imp.index + 1, total: imp.total }),
      }}
      skipTo={skipItems}
      onClose={stopImport} onSaved={importSaved} onSkip={advance} />}
  </>;
}
