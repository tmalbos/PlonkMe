import { Fragment, useEffect, useState } from "react";
import Flag from "../../../components/Flag.jsx";
import { api, errorText } from "../../../lib/api.js";
import { useI18n } from "../../../lib/i18n.jsx";
import { memo } from "react";
import AnkiExport from "./anki/AnkiExport.jsx";
import LearnedButton from "./learned/LearnedButton.jsx";
import ClueMap from "./map/ClueMap.jsx";
import { isImageExtra } from "./map/dims.js";
import RichText from "./richText.jsx";
import { CategoryChip, LocationChip } from "./tagUi.jsx";
import { GENERAL_TAGS, LOCATION_TAGS } from "../../../lib/meta.js";
import { useCountries } from "./countries.js";
import { relsOf, uniq } from "./relations.js";
import { fileUrl, hostOf } from "./url.js";
import { photoFit, useBoxHeight } from "./map/overlayFit.js";
import "./clues.css";
import "./blur.css";
import "./editor.css";
import "./relations.css";
import "./map/areas.css";

const ico = { width: 16, height: 16, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true };
const Trash = () => <svg {...ico}><path d="M3 6h18" /><path d="M8 6V4h8v2" /><path d="M19 6l-1 14H6L5 6" /><path d="M10 11v6M14 11v6" /></svg>;
const Pencil = () => <svg {...ico}><path d="M12 20h9" /><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" /></svg>;
const Grip = () => <svg width="14" height="20" viewBox="0 0 14 20" fill="currentColor" aria-hidden="true">
  {[3, 10, 17].flatMap((y) => [3.5, 10.5].map((x) => <circle key={`${x}-${y}`} cx={x} cy={y} r="1.6" />))}</svg>;

// The site's own icon, taken from its domain. Hidden if it can't be loaded.
export function SourceChip({ source }) {
  const { t } = useI18n();
  const host = source ? hostOf(source) : "";
  if (!host) return null;
  return <a className="chip neutral src" href={source} target="_blank" rel="noopener noreferrer" title={host} aria-label={t("country.clue.source", { host })}>
    <img src={`https://www.google.com/s2/favicons?domain=${encodeURIComponent(host)}&sz=32`} alt="" width="16" height="16"
      onError={(e) => { e.currentTarget.style.display = "none"; }} /></a>;
}

// The extra_info of a clicked area: an embedded image, or text.
export function AreaInfo({ pick }) {
  const { t } = useI18n();
  return <div className="area-info">
    {isImageExtra(pick.extra)
      ? <img src={pick.extra} alt={pick.name} className={pick.blur ? "clue-blur" : undefined} tabIndex={pick.blur ? 0 : undefined}
          title={pick.blur ? t("country.clue.reveal") : undefined} style={pick.maxH ? { maxHeight: pick.maxH, maxWidth: "100%" } : undefined} />
      : <p><RichText text={pick.extra} /></p>}
    <b>{pick.name}</b>
  </div>;
}

// Image (with the regional map overlaid) or, without an image, just the map.
// An SVG stands for the region itself: alone it is the whole card picture, next to a photo it is the overlay.
// `clue.max_height` (px) caps the image: it keeps its proportions, so a tall image just gets narrower.
// If the regional map is taller than that cap, the photo box grows to fit the map and the image stays centred in it.
export function Media({ cc, clue, children, onArea, selected }) {
  const { t } = useI18n();
  const isReg = clue.scope === "reg";
  const hasSvg = !!clue.svg;
  const map = isReg && !clue.image && <ClueMap cc={cc} clue={clue} onArea={onArea} selected={selected} />;
  const limited = !!clue.image && !!clue.max_height;
  const mapLimited = !clue.image && !clue.svg && !!clue.max_height; // map-only clue with a height set in the editor
  const [ovNode, setOvNode] = useState(null);
  const ovH = useBoxHeight(ovNode);
  return <div className={`clue-media ${limited ? "limited" : ""}`} style={limited ? { "--mh": `${clue.max_height}px` } : undefined}>
    <div className="clue-photo" style={photoFit(ovH)}>
      {clue.image
        ? <>
            <img src={fileUrl(cc, clue.image, clue.rev)} alt="" loading="lazy" width={clue.image_size?.[0]} height={clue.image_size?.[1]}
              className={clue.blur ? "clue-blur" : undefined} tabIndex={clue.blur ? 0 : undefined}
              title={clue.blur ? t("country.clue.reveal") : undefined} />
            {isReg && <div className="clue-ov" ref={setOvNode}>
              {hasSvg ? <img src={fileUrl(cc, clue.svg, clue.rev)} alt="" loading="lazy" /> : <ClueMap cc={cc} clue={clue} align="right" />}
            </div>}
          </>
        : clue.svg
          ? <img src={fileUrl(cc, clue.svg, clue.rev)} alt="" loading="lazy" />
          : <div className={`clue-full ${mapLimited ? "limited" : ""}`} style={mapLimited ? { "--mh": `${clue.max_height}px` } : undefined}>{map}</div>}
    </div>
    {children}
  </div>;
}

// ⚠️ same_as, ℹ️ similar_to (automatic).
function Badges({ clue }) {
  const { t } = useI18n();
  const items = [];
  if (clue.medal) {
    const label = t("country.clue.medal", { medal: t(`country.medals.${clue.medal}`), score: clue.score });
    items.push(<img key="m" className="cb-img medal" src={`/medals/${clue.medal}.png`} alt={label} title={label} />);
  }
  if (relsOf(clue, "same_as").length) items.push(<span key="w" className="cb" role="img" aria-label={t("country.clue.sameAria")} title={t("country.clue.sameTitle")}>⚠️</span>);
  if (relsOf(clue, "similar_to").length) items.push(<span key="i" className="cb" role="img" aria-label={t("country.clue.similarAria")} title={t("country.clue.similarTitle")}>ℹ️</span>);
  return items.length ? <div className="clue-badges">{items}</div> : null;
}

// "Chile and Peru use similar <text>" — country names open the other clue next to this one.
function RelationLine({ type, clue, open, nameOf, onToggle }) {
  const { t } = useI18n();
  const codes = uniq(relsOf(clue, type).map((r) => r.cc));
  if (!codes.length) return null;
  const note = { verb: "uses", text: "", ...clue.relation_notes?.[type] };
  return <p className={`clue-rel ${type}`}>
    {codes.map((c, i) => <Fragment key={c}>
      {i > 0 && (i === codes.length - 1 ? " and " : ", ")}
      <button type="button" className={`rel-c ${open.includes(c) ? "on" : ""}`} aria-pressed={open.includes(c)} onClick={() => onToggle(c)}>{nameOf(c)}</button>
    </Fragment>)}
    {" "}{note.verb === "has"
      ? t(codes.length === 1 ? "country.relations.sameOne" : "country.relations.sameMany")
      : t(codes.length === 1 ? "country.relations.similarOne" : "country.relations.similarMany")} {note.text}
  </p>;
}

// The related clue(s) of one country, shown to the right of the card's own media.
function RelatedMedia({ cc, ids, name, onClose }) {
  const { t } = useI18n();
  const { idOf } = useCountries();
  const [list, setList] = useState(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    let off = false;
    api(`/clues/${cc}`).then((d) => !off && setList(d.filter((c) => ids.includes(c.id)))).catch((e) => !off && setErr(errorText(e)));
    return () => { off = true; };
  }, [cc, ids.join()]); // eslint-disable-line react-hooks/exhaustive-deps
  return <div className="clue-rel-media">
    <div className="rel-cap">
      <Flag code={cc} width={20} /><b>{name}</b>
      <button type="button" aria-label={t("country.clue.closeNamed", { name })} onClick={onClose}>×</button>
    </div>
    {err ? <p className="err">{err}</p>
      : !list ? <p className="muted">{t("country.clue.loading")}</p>
      : list.length ? list.map((c) => <Media key={c.id} cc={idOf(cc)} clue={c} />)
      : <p className="muted">{t("country.clue.gone")}</p>}
  </div>;
}

/** Drag props (edit mode): onGrab (grip drag start), onOver / onDrop (this card as a target), onRelease (drag end),
 *  dragging / over = visual states. showTags / showSource are off for clues inside a group: the group shows them once.
 *  `data-clue-id` lets the list find where each card is on screen (used to add a new clue near the scroll position). */
export default memo(ClueCard, sameCard);

function sameCard(a, b) {
  const keys = Object.keys(a);
  if (keys.length !== Object.keys(b).length) return false;
  return keys.every((k) => (typeof a[k] === "function" && !a.editing) || Object.is(a[k], b[k]));
}

function ClueCard({ cc, clue, editing, onDelete, onEdit, dragging, over, onGrab, onOver, onDrop, onRelease,
  showTags = true, showSource = true, collapsed = false }) {
  const { t } = useI18n();
  const { nameOf } = useCountries();
  const [open, setOpen] = useState([]); // countries whose related clue is shown next to this one
  const [pick, setPick] = useState(null); // the area of a colored-areas clue that was clicked
  const [unfolded, setUnfolded] = useState(false); // a collapsed clue the user clicked open
  useEffect(() => { setUnfolded(false); }, [collapsed]);
  const toggleOpen = (c) => setOpen((o) => (o.includes(c) ? o.filter((x) => x !== c) : [...o, c]));
  const pickArea = (a) => setPick((p) => (p?.name === a.name ? null : a)); // click again to close
  const loc = clue.tags.find((t) => LOCATION_TAGS.includes(t));
  const cat = clue.tags.find((t) => GENERAL_TAGS.includes(t));
  const idsOf = (c) => (clue.relations ?? []).filter((r) => r.type !== "group" && r.cc === c).map((r) => r.id);
  const shown = open.filter((c) => idsOf(c).length); // a relation removed while open just disappears
  const folded = collapsed && !!(clue.image || clue.svg || clue.overlay || clue.polygons || clue.lines || clue.points || clue.csv) && !unfolded;
  if (folded) return <article data-clue-id={clue.id} className="clue collapsed" role="button" tabIndex={0}
    onClick={() => setUnfolded(true)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setUnfolded(true); } }}>
    <Media cc={cc} clue={clue}><Badges clue={clue} /></Media>
  </article>;
  const refold = (e) => {
    if (e.target.closest(".clue-media") && !e.target.closest(".clue-rel-media, button, a, .cl-area")) setUnfolded(false);
  };
  return <article data-clue-id={clue.id} className={`clue ${shown.length ? "expanded" : ""} ${dragging ? "dragging" : ""} ${over ? "over" : ""}`}
    style={shown.length ? { "--n": shown.length + 1 } : undefined}
    onDragOver={editing ? onOver : undefined} onDrop={editing ? onDrop : undefined}
    onClick={unfolded ? refold : undefined}>
    {editing && <span className="clue-grip" draggable title={t("country.clue.drag")} aria-label={t("country.clue.drag")}
      onDragStart={onGrab} onDragEnd={onRelease}><Grip /></span>}
    {!editing && (clue.scope === "nat" || (clue.scope === "reg" && (clue.polygons || clue.lines || clue.points))) && <AnkiExport cc={cc} clue={clue} />}
    {!editing && <LearnedButton cc={cc} clue={clue} />}
    <Media cc={cc} clue={clue} onArea={pickArea} selected={pick?.name}><Badges clue={clue} /></Media>
    {shown.map((c) => <RelatedMedia key={c} cc={c} ids={idsOf(c)} name={nameOf(c)} onClose={() => toggleOpen(c)} />)}
    <div className={`clue-body ${editing ? "has-tools" : ""}`}>
      <div className="clue-tags">
        {showTags && loc && <LocationChip t={loc} />}
        {showTags && cat && <CategoryChip t={cat} />}
        {editing && <div className="clue-tools">
          <button type="button" className="clue-edit" aria-label={t("country.clue.edit")} title={t("country.clue.edit")} onClick={() => onEdit(clue)}><Pencil /></button>
          <button type="button" className="clue-del" aria-label={t("country.clue.delete")} title={t("country.clue.delete")} onClick={() => onDelete(clue)}><Trash /></button>
        </div>}
      </div>
      <p className="clue-info"><RichText text={clue.info} /></p>
      {pick && !pick.extra && <p className="clue-note"><b>{t("country.clue.note")}</b> {pick.name}</p>}
      {pick?.extra && <AreaInfo pick={pick} />}
      {pick && clue.overlays?.[pick.name]?.length > 0 && <div className="clue-overlays"><b>{t("country.clue.overlays")}</b>
        {clue.overlays[pick.name].map((o) => <span key={o} className="chip neutral">{o}</span>)}</div>}
      <RelationLine type="same_as" clue={clue} open={shown} nameOf={nameOf} onToggle={toggleOpen} />
      <RelationLine type="similar_to" clue={clue} open={shown} nameOf={nameOf} onToggle={toggleOpen} />
    </div>
    {showSource && <SourceChip source={clue.source} />}
  </article>;
}
