import { useRef, useState } from "react";
import { useI18n } from "../../../../../lib/i18n.jsx";
import "./overrideColorPicker.css";

const clamp = (value) => Math.max(0, Math.min(1, value));

function colorPosition(hex) {
  const [red, green, blue] = [1, 3, 5].map((offset) => parseInt(hex.slice(offset, offset + 2), 16) / 255);
  const brightness = Math.max(red, green, blue);
  const chroma = brightness - Math.min(red, green, blue);
  let hue = 0;
  if (chroma) {
    if (brightness === red) hue = (green - blue) / chroma;
    else if (brightness === green) hue = 2 + (blue - red) / chroma;
    else hue = 4 + (red - green) / chroma;
  }
  return { hue: (hue * 60 + 360) % 360, saturation: brightness ? chroma / brightness : 0, brightness };
}

function hexColor({ hue, saturation, brightness }) {
  const hex = [5, 3, 1].map((channel) => {
    const step = (channel + hue / 60) % 6;
    const value = brightness * (1 - saturation * Math.max(0, Math.min(step, 4 - step, 1)));
    return Math.round(value * 255).toString(16).padStart(2, "0");
  }).join("");
  return "#" + hex;
}

export default function OverrideColorPicker({ color, override, onChange }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState(() => colorPosition(color));
  const [draft, setDraft] = useState(null);
  const trigger = useRef(null);
  const popup = useRef(null);
  const field = useRef(null);
  const initialOverride = useRef();
  const label = t("country.edit.draw.overrideColor");

  const toggle = () => {
    const panel = popup.current;
    if (panel.matches(":popover-open")) {
      panel.hidePopover();
      return;
    }
    initialOverride.current = override;
    setPosition(colorPosition(color));
    setDraft(null);
    panel.showPopover();

    const box = trigger.current.getBoundingClientRect();
    const { offsetWidth: width, offsetHeight: height } = panel;
    const left = Math.max(0, Math.min(box.left, window.innerWidth - width));
    const top = box.bottom + height <= window.innerHeight ? box.bottom : Math.max(0, box.top - height);
    panel.style.left = left + "px";
    panel.style.top = top + "px";
    field.current.focus({ preventScroll: true });
  };

  const pickColor = (next) => {
    setPosition(next);
    setDraft(null);
    onChange(hexColor(next));
  };

  const pickPoint = (e) => {
    const box = e.currentTarget.getBoundingClientRect();
    pickColor({ ...position, saturation: clamp((e.clientX - box.left) / box.width),
      brightness: 1 - clamp((e.clientY - box.top) / box.height) });
  };

  const movePoint = (e) => {
    const delta = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key];
    if (!delta) return;
    e.preventDefault();
    e.stopPropagation();
    const step = e.shiftKey ? 0.1 : 0.01;
    pickColor({ ...position, saturation: clamp(position.saturation + delta[0] * step),
      brightness: clamp(position.brightness + delta[1] * step) });
  };

  const setHex = (hex) => {
    setPosition(colorPosition(hex));
    onChange(hex);
  };

  const pasteHex = (e) => {
    e.preventDefault();
    const text = e.clipboardData.getData("text").trim();
    if (!/^#?(?:[0-9a-f]{3}|[0-9a-f]{6})$/i.test(text)) return;
    const digits = text.replace(/^#/, "").toLowerCase();
    const hex = digits.length === 3 ? digits.replace(/./g, (digit) => digit + digit) : digits;
    setDraft(null);
    setHex("#" + hex);
  };

  const sampleColor = async () => {
    try {
      const { sRGBHex } = await new window.EyeDropper().open();
      if (popup.current?.matches(":popover-open")) {
        setDraft(null);
        setHex(sRGBHex.toLowerCase());
      }
    } catch (error) {
      if (error.name !== "AbortError") throw error;
    }
  };

  const closeOnKey = (e) => {
    if (e.key !== "Enter" && e.key !== "Escape") return;
    if (e.key === "Enter" && e.target.tagName === "BUTTON") return;
    e.preventDefault();
    e.stopPropagation();
    if (e.key === "Escape") onChange(initialOverride.current);
    popup.current.hidePopover();
    trigger.current.focus();
  };

  return <>
    <button type="button" className="dm-override-color" ref={trigger} aria-label={label}
      title={label} aria-haspopup="dialog" aria-expanded={open} onClick={toggle} />
    <div className="dm-override-popup" role="dialog" aria-label={label} popover="auto" ref={popup}
      onToggle={(e) => setOpen(e.newState === "open")} onKeyDown={closeOnKey} onPaste={pasteHex}>
      <div className="dm-override-well" role="group" tabIndex={0} aria-label={t("country.edit.draw.colorWell")}
        style={{ backgroundColor: hexColor({ hue: position.hue, saturation: 1, brightness: 1 }) }}
        onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); pickPoint(e); }}
        onPointerMove={(e) => { if (e.currentTarget.hasPointerCapture(e.pointerId)) pickPoint(e); }}
        onKeyDown={movePoint}>
        <span style={{ left: position.saturation * 100 + "%", top: (1 - position.brightness) * 100 + "%" }} />
      </div>
      <div className="dm-override-strip">
        <button type="button" className="dm-override-eyedropper" disabled={!window.EyeDropper}
          aria-label={t("country.edit.draw.sampleColor")} title={t("country.edit.draw.sampleColor")} onClick={sampleColor}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
            <path d="m14 6 4-4a2.1 2.1 0 0 1 3 3l-4 4m-5-5 7 7m-6-4-9 9-1 5 5-1 9-9" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
        <span className="dm-override-preview" style={{ backgroundColor: color }} />
        <input type="range" className="dm-override-hue" min="0" max="360" step="any" value={position.hue}
          aria-label={t("country.edit.draw.colorHue")} onChange={(e) => pickColor({ ...position, hue: Number(e.target.value) })} />
      </div>
      <label className="dm-override-hex">
        <input type="text" ref={field} value={draft ?? color} maxLength={7} spellCheck={false} autoComplete="off"
          onBlur={() => setDraft(null)} onChange={(e) => {
            const hex = e.target.value;
            setDraft(hex);
            if (/^#?[0-9a-f]{6}$/i.test(hex)) setHex("#" + hex.replace(/^#/, "").toLowerCase());
          }} />
        <span>HEX</span>
      </label>
    </div>
  </>;
}
