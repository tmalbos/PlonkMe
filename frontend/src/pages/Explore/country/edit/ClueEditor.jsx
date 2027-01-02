import { useEffect, useRef, useState } from "react";
import ConfirmDialog from "../../../../components/ConfirmDialog.jsx";
import { api, errorText } from "../../../../lib/api.js";
import { useI18n } from "../../../../lib/i18n.jsx";
import AreaPicker from "./AreaPicker.jsx";
import ClueImage from "./ClueImage.jsx";
import ClueMap from "../map/ClueMap.jsx";
import DrawMap from "./draw/DrawMap.jsx";
import { Preview } from "./FilePicker.jsx";
import MapmakingPicker from "./MapmakingPicker.jsx";
import RelatePicker from "./RelatePicker.jsx";
import RichEditor from "./RichEditor.jsx";
import { useCountries } from "../countries.js";
import { useDrawBusy, useDrawPending } from "./draw/drawBusy.js";
import { URL_OK, fileUrl } from "../url.js";
import { discardStaged } from "./imageTools.js";
import { SPOT_MID, SPOT_STEPS } from "./draw/spots.js";
import useWidened from "./useWidened.js";
import { thinOf } from "../map/labels.js";
import { NOTE_TYPES } from "../../../../lib/meta.js";
import { REL_LABEL, sameRel } from "../relations.js";
import { DEFAULT_LOCATION, GENERAL_TAGS, LOCATION_TAGS } from "../../../../lib/meta.js";
import { RATINGS } from "../tags.js";
import { RelationChips, RelationNotes } from "./fields/Relations.jsx";
import Ratings from "./fields/Ratings.jsx";
import Source from "./fields/Source.jsx";
import Tags from "./fields/Tags.jsx";
import SkipMenu from "./SkipMenu.jsx";
import useMediaStage, { GEOM_FIELDS, geoKindOf } from "./useMediaStage.js";
import "../blur.css";
import "../clues.css";
import "../editor.css";
import "../map/import-extras.css";
import "../relations.css";

const ico = { width: 16, height: 16, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true };
const LinkIcon = () => <svg {...ico}><path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1" /><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1" /></svg>;

/** `clue` set = editing that clue; otherwise adding a new one.
 *  `prefill` (import) = a new clue with its fields already filled in: { scope, info, general, location, source,
 *  image (a staged image), mediaText (a Street View link for the media slot), streetViewLink (one offered by a button instead), mediaError, areaFile (picture of the
 *  map for the region slot), spots ([{ lat, lng }]: the region opens as one point each) with onNormal (gives the picture
 *  back to the stain tool), progress }. `onSkip` adds a Skip button next to Save; `skipTo` ([{ key, label, go }])
 *  turns it into a split button (Skip | ▾) whose caret opens one "Skip to <label>" entry each (import: the guide's later sections).
 *  The top part has the same layout as the clue card (image left; tags, text and sentences right);
 *  everything else sits below it. The region of a regional photo is drawn ON the photo (like the card),
 *  by AreaPicker, through a portal into the map box ClueImage renders.
 *  Ratings: on a NEW clue (created or imported) the server fills them (from the preview response) and they follow the
 *  text, the relations and the region until the user sets that rating by hand (× on a rating gives it back to the
 *  automation). Each rating is independent. Editing an existing clue never touches its ratings. */
export default function ClueEditor({ cc, name, clue, prefill, onClose, onSaved, onSkip, skipTo }) {
  const { t } = useI18n();
  const { nameOf } = useCountries();
  const drawPending = useDrawPending(); // the drawing has changes the server has not built yet: they are built when saving
  const drawRef = useRef(null);
  const drawBusy = useDrawBusy(); // a drawing is still being built: saving now would lose its last changes
  const [scope, setScope] = useState(clue?.scope ?? prefill?.scope ?? "nat");
  const [info, setInfo] = useState(clue?.info ?? prefill?.info ?? "");
  const [location, setLocation] = useState(clue?.tags?.find((t) => LOCATION_TAGS.includes(t)) ?? prefill?.location ?? "");
  const [general, setGeneral] = useState(clue?.tags?.find((t) => GENERAL_TAGS.includes(t)) ?? prefill?.general ?? "");
  const [locTouched, setLocTouched] = useState(!!clue || !!prefill); // user picked "where it applies" by hand
  const [genAuto, setGenAuto] = useState(false); // the category was guessed from the text
  const [menu, setMenu] = useState(null); // null | "cat" | "loc"
  const [skipOpen, setSkipOpen] = useState(false); // the "Skip to <section>" dropdown
  const [tab, setTab] = useState(clue?.drawn ? "draw" : "import"); // regional media slot: import | draw
  const [rating, setRating] = useState(() => Object.fromEntries(RATINGS.map(([k]) => [k, clue?.[k] != null ? String(clue[k]) : ""])));
  // manual[k] = the user set this rating by hand, so the automation leaves it alone. An existing clue is all manual.
  const [manual, setManual] = useState(() => Object.fromEntries(RATINGS.map(([k]) => [k, !!clue])));
  const [deck, setDeck] = useState(clue?.deck ?? "");
  const [decks, setDecks] = useState([]);
  // New clues start in the deck used last (the server also falls back to it when this is empty).
  useEffect(() => {
    let off = false;
    api("/settings").then((s) => {
      if (off) return;
      setDecks(s.decks ?? []);
      setDeck((d) => d || s.last_deck || s.decks?.[0]?.name || "");
      setProjection(s.country_projections?.[cc.toUpperCase()] ?? "flat");
    }).catch(() => {});
    return () => { off = true; };
  }, []);
  const [blur, setBlur] = useState(!!clue?.blur);
  const [maxH, setMaxH] = useState(clue?.max_height ?? null); // px cap for the image on the card
  const [showNames, setShowNames] = useState(clue?.show_names !== false); // drawn areas: print their names on the map (on by default)
  const [prefixColors, setPrefixColors] = useState(!!clue?.prefix_colors); // drawn areas: colour by the start of the names (area codes...)
  const [view, setView] = useState(clue?.view ?? null); // drawn areas: the zoom / pan the card opens on (null = the whole country)
  const [overlays, setOverlays] = useState(clue?.overlays ?? {}); // phone number map clues: category name -> overlays
  const [projection, setProjection] = useState(clue?.projection ?? "flat"); // the country's rule from Settings (not editable per clue)
  const [geoSize, setGeoSize] = useState(clue?.geo_size ?? SPOT_MID); // map-only lines / points: one size for all of them (slider position)
  const [drawLines, setDrawLines] = useState(false);
  const [img, setImg] = useState({ has: !!clue?.image, sig: ":0" }); // reported by ClueImage
  const { media, setMedia, area, mediaErr, mediaBusy, incoming, imageGone, noRegion,
    takeMedia, takeArea, takeDrawn, removeMedia, stageInput, mm, setMm, storedMedia, storedArea } = useMediaStage({ cc, clue, prefill });
  const [ovEl, setOvEl] = useState(null); // the map box on the photo, where the region is drawn
  const [chkEl, setChkEl] = useState(null); // slot next to "Show category names" where Draw puts its own checkbox
  const [source, setSource] = useState(clue?.source ?? prefill?.source ?? "");
  const [relations, setRelations] = useState(clue?.relations ?? []);
  const [notes, setNotes] = useState(clue?.relation_notes ?? {});
  const [live, setLive] = useState(null); // last /preview response: score, medal, ratings, guessed category
  const [picking, setPicking] = useState(false);
  const [others, setOthers] = useState({}); // cc -> that country's clues, only to describe the relation chips
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");
  const [confirm, setConfirm] = useState(false);
  const textEd = useRef(null);
  const slot = useRef(null);
  const skipRef = useRef(null);
  const colRef = useRef(null);
  const imgApi = useRef(null);
  const asked = useRef(new Set());

  const mainKind = media.kind ?? (img.has ? "image" : null); // what the media slot is showing now
  const isImage = mainKind === "image";
  const importRegion = !clue && prefill?.scope === "reg" && !!prefill?.mediaText && !noRegion && tab !== "draw" && (!mainKind || isImage); // import: the region slot is there from the start, not after the photo loads
  const showArea = scope === "reg" && (isImage || importRegion); // a photo needs a region; an SVG/CSV/geometry is its own
  const drawing = scope === "reg" && tab === "draw";
  const thinKind = media.kind === "geometry" ? media.upload?.kind ?? geoKindOf(clue) : null;
  const sized = scope === "reg" && (drawLines || thinKind === "lines" || thinKind === "points"); // map-only lines / points have a size
  const phoneOverlays = drawing && !isImage && general === "Phone Numbers"; // each category can list overlays (phone number map clues)
  // Import: the size the incoming picture will have, so its box has the final height before it has downloaded.
  const streetView = prefill?.mediaText ? [16, 9] : null;
  const reserve = prefill?.scope === "reg" ? streetView : prefill?.aspect ?? streetView;
  // named, colored areas (drawn here, or a stored drawn clue): they can show their names on the map
  const namedAreas = scope === "reg" && !isImage && (drawing || (media.upload ? !!media.upload.geojson?.colors : mainKind === "geometry" && !!(clue?.polygons || clue?.lines || clue?.points)));
  // Map-only lines / points are shown as the polygons they stand for at their size (the server widens them, nothing is stored).
  const widenedUrl = !thinKind || thinKind === "polygons" ? null : media.upload ? `/api/clues/staged/${media.upload.token}/${media.upload.kind}/geo?cc=${cc}&size=${geoSize}`
    : clue?.lines || clue?.points ? `/api/clues/${cc}/geo/${clue.lines ?? clue.points}?v=${clue.rev ?? 0}&size=${geoSize}` : null;
  const lineUrl = thinKind !== "lines" ? null : media.upload ? `/api/clues/staged/${media.upload.token}/lines/geo?cc=${cc}&raw=true`
    : `/api/clues/${cc}/geo/${clue.lines}?v=${clue.rev ?? 0}`;
  const widened = useWidened(media.upload ? widenedUrl : null);
  const modeToggle = scope === "reg" && (tab === "draw" || !isImage)
    ? <div className="ed-mode" role="group" aria-label={t("country.edit.editor.regionSource")}>
        {[["import", t("country.edit.editor.import")], ["draw", t("country.edit.editor.draw")]].map(([k, l]) =>
          <button key={k} type="button" aria-pressed={tab === k} className={tab === k ? "on" : ""} onClick={() => { setTab(k); if (k === "draw") setMm(null); }}>{l}</button>)}
      </div>
    : null;

  // ── automatic ratings (new clues only) ──
  // The server grades the clue from its text, relations and staged region; the ratings set by hand win.
  useEffect(() => {
    if (clue || !live) return;
    setRating((r) => {
      const next = { ...r };
      let changed = false;
      for (const [k] of RATINGS) if (!manual[k] && next[k] !== live.ratings[k]) { next[k] = live.ratings[k]; changed = true; }
      return changed ? next : r;
    });
  }, [live, manual, clue]);
  const setRatingByHand = (k, v) => {
    setRating((r) => ({ ...r, [k]: v }));
    // Setting a value takes the rating over; clearing it (×) hands it back to the automation (new clues only).
    setManual((m) => ({ ...m, [k]: !!clue || v !== "" }));
  };

  // Only ratings set by hand count as "changes": the automatic ones alone shouldn't make a fresh form look dirty.
  const snapshot = () => JSON.stringify([scope, info, general, location, RATINGS.map(([k]) => (manual[k] ? rating[k] : null)), blur, maxH, showNames, prefixColors,
    view, overlays, img.sig, source, relations, notes, mainKind, media.upload?.token ?? "", area.kind, area.upload?.token ?? "", drawPending, sized ? geoSize : null]);
  const initial = useRef(snapshot());
  const dirty = snapshot() !== initial.current;
  const requestClose = () => (dirty ? setConfirm(true) : onClose());
  const closeRef = useRef(requestClose);
  closeRef.current = requestClose;

  // Escape closes the open tag menu / skip menu first, then asks before throwing work away.
  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== "Escape") return;
      if (menu) setMenu(null);
      else if (skipOpen) setSkipOpen(false);
      else closeRef.current();
    };
    const onDown = (e) => {
      if (menu && slot.current && !slot.current.contains(e.target)) setMenu(null);
      if (skipOpen && skipRef.current && !skipRef.current.contains(e.target)) setSkipOpen(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    return () => { document.removeEventListener("keydown", onKey); document.removeEventListener("mousedown", onDown); };
  }, [menu, skipOpen]);

  // Load the clues on the other end of each relation, so the chips can say which clue they point at.
  useEffect(() => {
    for (const code of new Set(relations.map((r) => r.cc))) {
      if (asked.current.has(code)) continue;
      asked.current.add(code);
      api(`/clues/${code}`).then((d) => setOthers((o) => ({ ...o, [code]: d }))).catch(() => {});
    }
  }, [relations]);

  const pickCategory = (t) => { setGeneral(t); setGenAuto(false); if (!locTouched) setLocation(DEFAULT_LOCATION[t] ?? "Anywhere"); setMenu(null); };
  const pickLocation = (t) => { setLocation(t); setLocTouched(true); setMenu(null); };
  const toggle = (m) => setMenu((cur) => (cur === m ? null : m));

  const present = (t) => relations.some((r) => r.type === t);
  const note = (t) => ({ verb: "uses", text: "", ...notes[t] });
  const setNote = (t, patch) => setNotes((n) => ({ ...n, [t]: { verb: "uses", text: "", ...n[t], ...patch } }));
  const addRelation = (r) => { setRelations((rs) => (rs.some((x) => sameRel(x, r)) ? rs : [...rs, r])); setPicking(false); };
  const removeRelation = (r) => setRelations((rs) => rs.filter((x) => !sameRel(x, r)));
  const snippetOf = (r) => others[r.cc]?.find((c) => c.id === r.id);
  // Grouped clues share the tags of the clue they are grouped with. A new clue gets them filled in;
  // once grouped, the tags can't be changed by hand (ungroup to edit them).
  const grouped = relations.some((r) => r.type === "group");
  useEffect(() => {
    if (general || location) return;
    const g = relations.find((r) => r.type === "group");
    const o = g && snippetOf(g);
    if (!o) return;
    const t = o.tags ?? [];
    setLocation(t.find((x) => LOCATION_TAGS.includes(x)) ?? "");
    setGeneral(t.find((x) => GENERAL_TAGS.includes(x)) ?? "");
  }, [relations, others]); // eslint-disable-line react-hooks/exhaustive-deps
  // Until the user picks a category, take it (and where it applies) from the server's guess.
  useEffect(() => {
    if (!live) return;
    if (clue || grouped || (general && !genAuto)) return;
    const g = live.category ?? "";
    if (g === general) return;
    setGeneral(g);
    setGenAuto(!!g);
    if (!locTouched) setLocation(g ? DEFAULT_LOCATION[g] ?? "Anywhere" : "");
  }, [live, grouped]); // eslint-disable-line react-hooks/exhaustive-deps

  const mediaChanged = mainKind !== storedMedia, areaChanged = (showArea ? area.kind : null) !== storedArea;

  // Files of a kind the clue no longer uses are deleted with it. Shared by the save payload and the preview.
  const removedKinds = (upload) => {
    if (!(clue && (mediaChanged || areaChanged))) return [];
    const used = new Set(Object.keys(upload));
    if (isImage) used.add("image");
    if (!isImage && mainKind === "svg") used.add("svg");
    if (showArea && area.kind === "svg") used.add("svg");
    if (!isImage && mainKind === "csv") used.add("csv");
    if (showArea && area.kind === "csv") used.add("csv");
    if (!isImage && mainKind === "geometry") used.add(media.upload?.kind ?? geoKindOf(clue) ?? "");
    if (showArea && area.kind === "geometry") used.add(area.upload?.kind ?? geoKindOf(clue) ?? "");
    return ["image", ...GEOM_FIELDS, "svg", "csv"].filter((k) => clue[k] && !used.has(k));
  };

  const problems = [];
  if (!info.trim()) problems.push(t("country.edit.editor.problems.info"));
  if (!general || !location) problems.push(t("country.edit.editor.problems.tags"));
  if (scope === "nat" && !isImage) problems.push(t("country.edit.editor.problems.image"));
  if (scope === "reg" && !mainKind && !drawPending) problems.push(t("country.edit.editor.problems.media"));
  if (showArea && !area.kind) problems.push(t("country.edit.editor.problems.region"));
  if (source.trim() && !URL_OK.test(source.trim())) problems.push(t("country.edit.editor.problems.source"));
  for (const type of NOTE_TYPES) if (present(type) && !note(type).text.trim()) problems.push(t("country.edit.editor.problems.sentence", { relation: REL_LABEL[type] ? t(`country.edit.relate.types.${type}`) : type }));
  if (drawBusy) problems.push(t("country.edit.editor.problems.drawing"));

  const payload = (imageToken, built) => {
    const num = (v) => (v === "" ? null : Number(v));
    const upload = {};
    if (imageToken) upload.image = imageToken;
    const put = (u) => { if (u?.token) upload[u.kind] = u.token; };
    put(built ?? (showArea ? area.upload : media.upload));
    const remove = removedKinds(upload);
    return {
        scope, info, tags: [location, general], deck, blur: isImage && blur,
      max_height: isImage || scope === "reg" ? maxH : null, // a regional clue keeps its height whatever is imported
      show_names: isImage || showNames,
      prefix_colors: namedAreas && !sized && prefixColors,
      overlays: phoneOverlays ? overlays : {},
      view: scope === "reg" ? view : null, // ...and its lock
      geo_size: sized ? geoSize : null,
      frequency: manual.frequency ? num(rating.frequency) : null,
      ease: manual.ease ? num(rating.ease) : null,
      reliability: manual.reliability ? num(rating.reliability) : null,
      source: source.trim(),
      relations,
      relation_notes: Object.fromEntries(NOTE_TYPES.filter(present).map((t) => [t, note(t)])),
      files: upload,
      remove,
    };
  };

  // What the preview needs: only the inputs the score and the ratings read. Hand-set ratings only.
  const previewBody = () => {
    const hand = (k) => (manual[k] && rating[k] ? Number(rating[k]) : null);
    const staged = showArea ? area.upload : media.upload;
    const files = staged?.token && staged.kind !== "image" ? { [staged.kind]: staged.token } : {};
    return {
      clue_id: clue?.id ?? null,
      scope, info, general,
      frequency: hand("frequency"), ease: hand("ease"), reliability: hand("reliability"),
      relations,
      files,
      remove: removedKinds(files),
      map_only: scope === "reg" && !isImage,
      geo_size: sized ? geoSize : null,
    };
  };

  // The score, medal, ratings and guessed category the clue would get if it were saved now: 400 ms after the last
  // change, so one request instead of one per keystroke, and none while the form sits still.
  const previewKey = JSON.stringify([scope, info, general, location, relations, mainKind, media.upload?.token ?? "", area.kind, area.upload?.token ?? "",
    RATINGS.map(([k]) => (manual[k] ? rating[k] : null)), sized ? geoSize : null]);
  const firstPreviewKey = useRef(previewKey);
  useEffect(() => {
    if (clue && previewKey === firstPreviewKey.current) { setLive(null); return undefined; }
    let off = false;
    const t = setTimeout(() => {
      api(`/clues/${cc}/preview`, { method: "POST", body: previewBody() })
        .then((r) => !off && setLive(r)).catch(() => {});
    }, 400);
    return () => { off = true; clearTimeout(t); };
  }, [previewKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = async () => {
    setSaving(true); setErr("");
    try {
      // Edits to the image stay in memory until now; this uploads the final pixels (or reuses the staged file).
      const imageToken = isImage ? await imgApi.current?.resolve() : null;
      const built = drawing && drawPending ? await drawRef.current?.() : null; // the drawing is built on the server once, here
      await api(clue ? `/clues/${cc}/${clue.id}` : `/clues/${cc}`, { method: clue ? "PUT" : "POST", body: payload(imageToken, built) });
      onSaved();
    } catch (e) { setErr(errorText(e)); setSaving(false); }
  };

  // Same badges as the card. The warning / info ones follow the relations by themselves.
  // The medal shows once both tags are set; an existing clue keeps its stored one until the first preview response.
  const medal = !(general && location) ? null
    : live ? (live.medal ? { medal: live.medal, score: live.score } : null)
      : clue?.medal ? { medal: clue.medal, score: clue.score } : null;
  const badges = <div className="clue-badges ed-badges">
    {medal && <img className="cb-img medal" src={`/medals/${medal.medal}.png`} alt={t("country.edit.editor.medalAlt", { medal: medal.medal })}
      title={t("country.edit.editor.medalTitle", { medal: medal.medal, score: medal.score })} />}
    {present("same_as") && <span className="cb" role="img" aria-label={t("country.edit.editor.sameTitle")} title={t("country.edit.editor.sameTitle")}>⚠️</span>}
    {present("similar_to") && <span className="cb" role="img" aria-label={t("country.edit.editor.similarTitle")} title={t("country.edit.editor.similarTitle")}>ℹ️</span>}
  </div>;

  // What the media box shows when it is not a picture. A stored CSV / geometry is drawn on its country.
  const mediaPreview = media.kind && media.kind !== "image"
    ? media.upload
      ? <Preview kind={media.kind} v={sized ? { ...media.upload, geojson: thinOf(widened, thinKind, media.upload.geojson) } : media.upload} cc={cc} showNames={showNames} projection={projection} />
      : media.kind === "svg"
        ? <img className="ed-media-img" src={fileUrl(cc, clue?.svg, clue?.rev)} alt="" />
        : clue ? <div className="clue-full"><ClueMap cc={cc} clue={{ ...clue, show_names: showNames, projection, ...(sized ? { geo_size: geoSize, overlay: undefined, geo: undefined } : {}) }} /></div> : undefined
    : undefined;

  // The region a stored photo already has. It is drawn on the photo (AreaPicker), so the slot only names it.
  const areaCurrent = clue && showArea
    ? area.kind === "svg" && clue.svg ? { text: t("country.edit.editor.currentSvg") }
      : area.kind === "csv" && clue.csv ? { text: `${t("country.edit.editor.currentCsv")}${clue.csv_rows ? t("country.edit.editor.csvRows", { n: clue.csv_rows.length - 1 }) : ""}` }
        : area.kind === "geometry" && geoKindOf(clue) ? { text: t("country.edit.editor.currentGeometry", { kind: t(`country.edit.file.geometryKinds.${geoKindOf(clue)}`) }) } : null
    : null;

  // National clues only take an image: switching back drops an SVG / CSV / geometry picked for a region.
  const changeScope = (k) => {
    setScope(k);
    if (k === "nat" && media.kind && media.kind !== "image") {
      discardStaged(media.upload?.token);
      setMedia({ kind: null, upload: null });
    }
    if (k === "nat" && area.upload) takeArea(null);
  };

  // Toolbar buttons must not steal the text selection from the editor.
  const keepSel = (e) => e.preventDefault();

  return <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) requestClose(); }}>
    <div className="modal wide" role="dialog" aria-modal="true" aria-label={clue ? t("country.edit.editor.editAria", { name }) : t("country.edit.editor.addAria", { name })}>
      <div className="modal-head">
        <h3>{clue ? t("country.edit.editor.editTitle") : t("country.edit.editor.addTitle")} · {name}{prefill?.progress ? ` · ${prefill.progress}` : ""}</h3>
        <div className="tabs" role="group" aria-label={t("country.edit.editor.scope")}>
          {[["nat", t("country.sections.national")], ["reg", t("country.sections.regional")]].map(([k, l]) =>
            <button key={k} type="button" aria-pressed={scope === k} className={scope === k ? "on" : ""} disabled={!!clue && scope !== k} onClick={() => changeScope(k)}>{l}</button>)}
        </div>
      </div>

      {/* Same grid as the clue card: media on the left, body on the right. */}
      <div className="clue ed-clue">
        <div className="ed-left" ref={colRef}>
          {drawing ? <DrawMap buildRef={drawRef} cc={cc} staged={!!media.upload} onResult={takeDrawn} trailing={modeToggle} optionsEl={chkEl} showNames={showNames} prefixColors={prefixColors && !sized} stored={clue?.polygons ?? null} storedView={view} onView={setView} maxH={maxH} onMaxH={setMaxH} projection={projection} overlaysOn={phoneOverlays} storedOverlays={clue?.overlays ?? null} onOverlays={setOverlays}
            guideUrl={thinKind === "points" ? widenedUrl : null} lineUrl={lineUrl} geoSize={geoSize} onLines={setDrawLines} /> : <ClueImage ref={imgApi} current={imageGone ? null : clue?.image ? fileUrl(cc, clue.image, clue.rev) : null} colRef={colRef} overlay={badges}
            preview={mediaPreview} incoming={incoming}
            regionSlot={showArea} onOverlay={setOvEl} loading={mediaBusy || (!!prefill?.pending && !mainKind)} reserve={reserve}
            onOtherFile={(f) => takeMedia({ file: f })} onOtherText={(t) => takeMedia({ text: t })} onRemove={removeMedia}
            blur={blur} onBlur={setBlur} maxH={maxH} onMaxH={setMaxH} trailing={modeToggle}
            onState={(h, sig) => setImg((p) => (p.has === h && p.sig === sig ? p : { has: h, sig }))} />}
          {prefill?.streetViewLink && !drawing && <button type="button" className="btn ghost" disabled={prefill.pending || mediaBusy}
            onClick={() => takeMedia({ text: prefill.streetViewLink })}>{t("country.edit.editor.useStreetView")}</button>}
          {mediaErr && <p className="err">{mediaErr}</p>}
          {/* A mapmaking export has no region of its own until a tag is picked; that tag becomes the clue's geometry. */}
          {mm && <MapmakingPicker key={mm.token} cc={cc} mm={mm} stage={stageInput} onPick={takeDrawn} onClose={() => setMm(null)} />}
          {sized && <label className="chk-row">{t("country.edit.draw.spotSize")}
            <input type="range" min="0" max={SPOT_STEPS} value={geoSize} aria-label={t("country.edit.draw.spotSize")} title={t("country.edit.draw.spotSize")} onChange={(e) => setGeoSize(Number(e.target.value))} /></label>}
          {namedAreas && <div className="chk-line">
            <label className="chk-row"><input type="checkbox" checked={showNames} onChange={(e) => setShowNames(e.target.checked)} />
              {t("country.edit.editor.showCategories")}</label>
            <span ref={setChkEl} />
          </div>}
          {namedAreas && !sized && <label className="chk-row"><input type="checkbox" checked={prefixColors} onChange={(e) => setPrefixColors(e.target.checked)} />
            {t("country.edit.editor.colorByPrefix")}</label>}
          {/* A photo can't say which region it is: the region is mandatory in that case. It is drawn on the photo above. */}
          {showArea && <AreaPicker cc={cc} value={area.upload} current={areaCurrent} onChange={takeArea} stage={stageInput}
            initialPicture={prefill?.areaFile} overlayEl={ovEl} clue={clue} loading={!!prefill?.pending} reserve={prefill?.aspect ?? (importRegion ? [16, 9] : undefined)} view={view} onView={setView} projection={projection}
            spots={prefill?.spots} onNormal={prefill?.onNormal} />}
          <RelationChips relations={relations} others={others} nameOf={nameOf} onRemove={removeRelation} onOpen={() => setPicking(true)} />
        </div>
        <div className="clue-body ed-body">
          <Tags grouped={grouped} general={general} location={location} menu={menu} toggle={toggle}
            pickCategory={pickCategory} pickLocation={pickLocation} slotRef={slot} />

          {/* Bold / italic / underline show formatted as you type; only links stay as [text](url). */}
          <RichEditor ref={textEd} value={info} onChange={setInfo} label={t("country.edit.editor.infoLabel")} placeholder={t("country.edit.editor.infoPlaceholder")} />
          <div className="rt-row">
            <div className="rt-bar" role="toolbar" aria-label={t("country.edit.editor.formatting")}>
              <button type="button" title={t("country.edit.editor.boldKey")} aria-label={t("country.edit.editor.bold")} onMouseDown={keepSel} onClick={() => textEd.current.format("bold")}><b>B</b></button>
              <button type="button" title={t("country.edit.editor.italicKey")} aria-label={t("country.edit.editor.italic")} onMouseDown={keepSel} onClick={() => textEd.current.format("italic")}><i>I</i></button>
              <button type="button" title={t("country.edit.editor.underlineKey")} aria-label={t("country.edit.editor.underline")} onMouseDown={keepSel} onClick={() => textEd.current.format("underline")}><u>U</u></button>
              <button type="button" title={t("country.edit.editor.link")} aria-label={t("country.edit.editor.link")} onMouseDown={keepSel} onClick={() => textEd.current.link()}><LinkIcon /></button>
            </div>
            <Source source={source} onChange={setSource} />
          </div>

          <RelationNotes relations={relations} note={note} setNote={setNote} nameOf={nameOf} />
        </div>
      </div>

      <Ratings rating={rating} onChange={setRatingByHand} clue={clue} />

      {err && <p className="err">{err}</p>}
      <div className="ed-foot">
        {problems.length > 0 && <p className="muted problems">{problems[0]}</p>}
        <button type="button" className="btn ghost" onClick={requestClose}>{t("common.actions.cancel")}</button>
        {onSkip && <SkipMenu onSkip={onSkip} skipTo={skipTo} saving={saving} open={skipOpen} setOpen={setSkipOpen} wrapRef={skipRef} />}
        <button type="button" className="btn" title={problems[0]} disabled={saving || problems.length > 0} onClick={save}>{saving ? t("country.edit.editor.saving") : t("country.edit.editor.save")}</button>
      </div>
    </div>
    {picking && <RelatePicker cc={cc} clueId={clue?.id ?? null} tags={{ general, location }} taken={relations}
      onPick={addRelation} onClose={() => setPicking(false)} />}
    {confirm && <ConfirmDialog title={clue ? t("country.edit.editor.discardTitleEdit") : t("country.edit.editor.discardTitleNew")} body={t("country.edit.editor.discardBody")}
      confirmLabel={t("country.edit.editor.discard")} cancelLabel={t("country.edit.editor.keepEditing")} danger onConfirm={onClose} onCancel={() => setConfirm(false)} />}
  </div>;
}
