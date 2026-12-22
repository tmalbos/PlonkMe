import { useI18n } from "../lib/i18n.jsx";

// [colour, locale key]. The backend only accepts these eight.
const COLORS = [
  ["#c8283a", "red"], ["#e07820", "orange"], ["#e8c020", "yellow"], ["#7ac142", "lightGreen"],
  ["#1f6b3a", "darkGreen"], ["#2f6fd0", "blue"], ["#7b3fa0", "purple"], ["#e0559a", "pink"],
];

// A made-up country cut into six regions. Three are stained, in the same three depths clue maps use.
const REGIONS = [
  ["M14 34L70 16L104 40L92 86L40 96L12 72Z", 0.9],
  ["M70 16L138 10L160 44L104 40Z"],
  ["M104 40L160 44L150 92L92 86Z", 0.55],
  ["M138 10L196 30L206 72L160 44Z"],
  ["M160 44L206 72L188 114L150 92Z"],
  ["M40 96L92 86L150 92L188 114L120 128L58 120Z", 0.3],
];

/** Settings control: pick the colour regions are stained with, and see it on a little map. */
export default function StainPicker({ value, onChange }) {
  const { t } = useI18n();
  const name = (key) => t(`settings.configuration.stainColor.${key}`);
  const current = COLORS.find(([hex]) => hex === value);
  return <div className="stain">
    <div className="stain-pick">
      <div className="swatches">
        {COLORS.map(([hex, key]) => <label key={hex} className="swatch" style={{ "--c": hex }} title={name(key)}>
          <input type="radio" className="sr" name="stain-color" value={hex} checked={value === hex} onChange={() => onChange(hex)} />
          <span className="sr">{name(key)}</span>
        </label>)}
      </div>
      {current && <span className="muted">{name(current[1])}</span>}
    </div>
    <svg className="stain-map" viewBox="0 0 220 140" style={{ "--stain": value }} aria-hidden="true">
      {REGIONS.map(([d, o], i) => <path key={i} d={d} className={o ? "on" : undefined} style={o ? { "--o": o } : undefined} />)}
    </svg>
  </div>;
}
