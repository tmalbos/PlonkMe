/* Griego — transliteración basada en ELOT 743, sin acentos. */

const MAP = {
  "α":"a","β":"v","γ":"g","δ":"d","ε":"e","ζ":"z","η":"i","θ":"th",
  "ι":"i","κ":"k","λ":"l","μ":"m","ν":"n","ξ":"x","ο":"o","π":"p",
  "ρ":"r","σ":"s","ς":"s","τ":"t","υ":"y","φ":"f","χ":"ch","ψ":"ps","ω":"o"
};
const DIGRAPHS = {"ου":"ou","γγ":"ng","γξ":"nx","γχ":"nch"};
const VOICELESS = new Set(["κ","ξ","π","σ","ς","τ","φ","χ","ψ"]);

function transliterate(text) {
  const L = [];
  for (const ch of text.toLowerCase().normalize("NFD")) {
    if (/[\u0300-\u036f]/.test(ch)) {
      if (ch === "\u0308" && L.length) L[L.length - 1].d = true;
      continue;
    }
    L.push({ c: ch, d: false });
  }
  const c = i => (i >= 0 && i < L.length) ? L[i].c : "";
  const isGreek = ch => Object.prototype.hasOwnProperty.call(MAP, ch);

  let out = "";
  for (let i = 0; i < L.length; i++) {
    const a = c(i);
    const b = (L[i + 1] && !L[i + 1].d) ? c(i + 1) : "";
    const pair = a + b;

    if (b) {
      if (pair === "αυ" || pair === "ευ") {
        const nx = c(i + 2);
        out += MAP[a] + ((VOICELESS.has(nx) || !isGreek(nx)) ? "f" : "v");
        i++; continue;
      }
      if (pair === "μπ") {
        out += (i === 0 || !isGreek(c(i - 1))) ? "b" : "mp";
        i++; continue;
      }
      if (Object.prototype.hasOwnProperty.call(DIGRAPHS, pair)) {
        out += DIGRAPHS[pair];
        i++; continue;
      }
    }
    out += isGreek(a) ? MAP[a] : a;
  }
  return out;
}

export default {
  id: "el",
  nameKey: "study.scripts.el.name",
  scriptKey: "study.scripts.el.script",
  native: "Ελληνικά",
  dir: "ltr",
  fontFamily: '"Noto Sans", "Segoe UI", "Helvetica Neue", Arial, sans-serif',
  wordSize: "clamp(2.6rem, 10vw, 5rem)",
  difficulty: { labelKey: "study.scripts.el.difficulty", level: "muy-facil" },

  leadKey: "study.scripts.el.lead",
  refLeadKey: "study.scripts.el.refLead",

  countries: ["GR", "CY"],
  letterRe: /[\u0370-\u03ff]/,
  transliterate,

  pairs: [
    ["Α α","a"],["Β β","v"],["Γ γ","g"],["Δ δ","d"],["Ε ε","e"],["Ζ ζ","z"],
    ["Η η","i"],["Θ θ","th"],["Ι ι","i"],["Κ κ","k"],["Λ λ","l"],["Μ μ","m"],
    ["Ν ν","n"],["Ξ ξ","x"],["Ο ο","o"],["Π π","p"],["Ρ ρ","r"],["Σ σ ς","s"],
    ["Τ τ","t"],["Υ υ","y"],["Φ φ","f"],["Χ χ","ch"],["Ψ ψ","ps"],["Ω ω","o"]
  ],

  extraTitleKey: "study.scripts.el.extraTitle",
  extra: [
    ["ου","ou"],
    ["αυ","study.scripts.el.avAf"],
    ["ευ","study.scripts.el.evEf"],
    ["μπ","study.scripts.el.mp"],
    ["γγ","ng"],["γξ","nx"],["γχ","nch"],
    ["ά έ ή ί ό ύ ώ","study.scripts.el.accent"]
  ]
};
