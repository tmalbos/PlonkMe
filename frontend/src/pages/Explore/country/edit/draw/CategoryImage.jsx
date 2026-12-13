import { useRef, useState } from "react";
import { useI18n } from "../../../../../lib/i18n.jsx";
import { streetViewAvailable } from "../../../../../lib/mapProviders.js";
import { loadImage, stageFile, stagedUrl } from "../imageTools.js";
import { resolveStreetView, streetViewShot } from "../mediaKinds.js";
import ClueImage from "../ClueImage.jsx";

const MAX_PX = 640;

// Final pixels of an image slot -> a small data URI (the area's own "extra").
async function toDataUri(url) {
  const img = await loadImage(url);
  const k = Math.min(1, MAX_PX / Math.max(img.naturalWidth, img.naturalHeight));
  const c = document.createElement("canvas");
  c.width = Math.max(1, Math.round(img.naturalWidth * k));
  c.height = Math.max(1, Math.round(img.naturalHeight * k));
  c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
  return c.toDataURL("image/webp", 0.8);
}

// The same image slot a regional clue's photo uses, for one category. `value` = its stored data URI (or undefined).
export default function CategoryImage({ name, value, look, onChange, onLook }) {
  const { t } = useI18n();
  const ed = useRef(null);
  const col = useRef(null);
  const seq = useRef(0);
  const valueRef = useRef(value);
  valueRef.current = value;
  const [initial] = useState(value ?? null);
  const [gone, setGone] = useState(false);
  const [incoming, setIncoming] = useState(null);
  const [err, setErr] = useState("");
  const blur = !!look?.blur; // blur + height cap live in DrawMap, so they are saved with the area's image
  const maxH = look?.maxH ?? null;
  const setBlur = (b) => onLook(name, { blur: b });
  const setMaxH = (h) => onLook(name, { maxH: h });
  const takeText = async (text) => {
    setErr("");
    try {
      const link = await resolveStreetView(text);
      if (!link) throw new Error(t("country.edit.image.notImage"));
      if (!streetViewAvailable()) throw new Error(t("country.edit.image.streetViewUnavailable"));
      setIncoming(await stageFile(await streetViewShot(link)));
    } catch (e) { setErr(e.message); }
  };
  const onState = (has, sig) => {
    const n = ++seq.current;
    if (!has) { if (valueRef.current) onChange(name, null); return; }
    if (sig === ":0") return; // untouched: still the stored image
    ed.current.resolve().then((token) => token && toDataUri(stagedUrl(token)))
      .then((uri) => { if (uri && n === seq.current) onChange(name, uri); }).catch(() => {});
  };
  return <div className="dm-cat" ref={col}>
    <ClueImage ref={ed} current={gone ? null : initial} colRef={col} onState={onState} blur={blur} onBlur={setBlur} maxH={maxH} onMaxH={setMaxH}
      incoming={incoming} onOtherText={takeText} onRemove={() => { setGone(true); onChange(name, null); }} />
    {err && <p className="err">{err}</p>}
  </div>;
}
