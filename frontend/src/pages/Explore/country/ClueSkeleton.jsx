import { Skeleton } from "../../../components/Skeleton.jsx";
import { useI18n } from "../../../lib/i18n.jsx";

const MAP_H = 336; // height the card gives a map when none is set (keep equal to the .cl-svg max-height in clues.css)

/** Stand-in for a clue that is still loading. Its media box has the size the real card will have, so nothing jumps. */
export default function ClueSkeleton({ clue, collapsed = false }) {
  const { t } = useI18n();
  const [w, h] = clue.image_size ?? [];
  const box = w && h
    ? { aspectRatio: `${w} / ${h}`, maxHeight: clue.max_height ?? undefined }
    : { height: clue.max_height ?? MAP_H };
  return <article className={`clue ${collapsed ? "collapsed" : ""}`} aria-busy="true" aria-label={t("country.clue.loadingAria")}>
    <div className="clue-media"><span className="skel" style={{ display: "block", width: "100%", ...box }} /></div>
    {!collapsed && <div className="clue-body" style={{ display: "grid", gap: 10 }}>
      <Skeleton w="30%" h={20} />
      <Skeleton w="90%" />
      <Skeleton w="75%" />
      <Skeleton w="60%" />
    </div>}
  </article>;
}
