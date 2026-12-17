import { useI18n } from "../../lib/i18n.jsx";

const TEXT_OPS = ["exists", "missing", "eq", "ne", "regex", "nregex"];
const NUMBER_OPS = ["gt", "ge", "lt", "le"];
const SYMBOL = { eq: "=", ne: "≠", gt: ">", ge: "≥", lt: "<", le: "≤" };
const needsValue = (op) => op !== "exists" && op !== "missing";

/** The rules that are complete enough to send; a half-typed one is ignored. */
export const activeRules = (rules) => rules
  .filter((r) => r.key.trim() && (!needsValue(r.op) || (r.value !== "" && (!NUMBER_OPS.includes(r.op) || /^\s*[-+]?\.?\d/.test(r.value)))))
  .map((r) => ({ key: r.key.trim(), op: r.op, value: needsValue(r.op) ? r.value : "" }));

/** "field condition value" rows, all of them must hold. numeric adds > >= < <=. */
export default function RuleFilters({ rules, onChange, fields, numeric }) {
  const { t } = useI18n();
  const ops = numeric ? [...TEXT_OPS, ...NUMBER_OPS] : TEXT_OPS;
  const set = (i, patch) => onChange(rules.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  return <>
    <h3>{t("technical.extract.rules.title")}</h3>
    <datalist id="ex-rule-fields">{fields.map((f) => <option key={f.key} value={f.key} />)}</datalist>
    {rules.map((r, i) => <div className="tp-rule" key={i}>
      <input list="ex-rule-fields" value={r.key} aria-label={t("technical.extract.rules.field")} placeholder={t("technical.extract.rules.field")} onChange={(e) => set(i, { key: e.target.value })} />
      <select value={r.op} aria-label={t("technical.extract.rules.op")} onChange={(e) => set(i, { op: e.target.value })}>
        {ops.map((op) => <option key={op} value={op}>{SYMBOL[op] ?? t(`technical.extract.rules.${op}`)}</option>)}
      </select>
      <input value={r.value} disabled={!needsValue(r.op)} aria-label={t("technical.extract.rules.value")} placeholder={needsValue(r.op) ? t("technical.extract.rules.value") : ""} onChange={(e) => set(i, { value: e.target.value })} />
      <button type="button" className="btn ghost" aria-label={t("technical.extract.rules.remove")} onClick={() => onChange(rules.filter((_, j) => j !== i))}>×</button>
    </div>)}
    <button type="button" className="link-btn" onClick={() => onChange([...rules, { key: "", op: "exists", value: "" }])}>{t("technical.extract.rules.add")}</button>
  </>;
}
