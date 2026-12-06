/* Árabe — transliteración, formas posicionales y comparador propio
   (usa símbolos como ʿ ʾ ḥ ṣ ḍ ṭ ẓ). */

const MAP = {
  "ا":"ā","أ":"ʾa","إ":"ʾi","آ":"ʾā","ٱ":"a",
  "ب":"b","ت":"t","ث":"th","ج":"j","ح":"ḥ","خ":"kh",
  "د":"d","ذ":"dh","ر":"r","ز":"z","س":"s","ش":"sh",
  "ص":"ṣ","ض":"ḍ","ط":"ṭ","ظ":"ẓ","ع":"ʿ","غ":"gh",
  "ف":"f","ق":"q","ك":"k","ل":"l","م":"m","ن":"n",
  "ه":"h","و":"w","ي":"y","ى":"ā","ء":"ʾ","ؤ":"ʾw","ئ":"ʾy",
  "ة":"h","ﻻ":"lā","لا":"lā",
  "َ":"a","ِ":"i","ُ":"u","ً":"an","ٍ":"in","ٌ":"un","ْ":"",
  "ّ":"", "ـ":""
};

function transliterate(text) {
  let out = "";
  for (const ch of text.normalize("NFC")) {
    out += Object.prototype.hasOwnProperty.call(MAP, ch) ? MAP[ch] : ch;
  }
  return out;
}

// Las vocales breves no vienen en el nombre original, así que no se inventan.
function normalizeAnswer(s) {
  return s.trim().toLowerCase()
    .normalize("NFD").replace(/[\u0300-\u036f]/g, "")
    .replace(/ʿ/g, "3").replace(/ʾ/g, "'")
    .replace(/ḥ/g, "h").replace(/ṣ/g, "s")
    .replace(/ḍ/g, "d").replace(/ṭ/g, "t").replace(/ẓ/g, "z")
    .replace(/ā/g, "a").replace(/ī/g, "i").replace(/ū/g, "u")
    .replace(/[’']/g, "'")
    .replace(/[^a-z0-9' ]/g, "")
    .replace(/\s+/g, " ");
}

// Formas posicionales (bloque Unicode "Arabic Presentation Forms-B").
const FORMS = {
  "ء": { iso: "\uFE80" },
  "آ": { iso: "\uFE81", fin: "\uFE82" },
  "أ": { iso: "\uFE83", fin: "\uFE84" },
  "ؤ": { iso: "\uFE85", fin: "\uFE86" },
  "إ": { iso: "\uFE87", fin: "\uFE88" },
  "ئ": { iso: "\uFE89", fin: "\uFE8A", init: "\uFE8B", med: "\uFE8C" },
  "ا": { iso: "\uFE8D", fin: "\uFE8E" },
  "ب": { iso: "\uFE8F", fin: "\uFE90", init: "\uFE91", med: "\uFE92" },
  "ة": { iso: "\uFE93", fin: "\uFE94" },
  "ت": { iso: "\uFE95", fin: "\uFE96", init: "\uFE97", med: "\uFE98" },
  "ث": { iso: "\uFE99", fin: "\uFE9A", init: "\uFE9B", med: "\uFE9C" },
  "ج": { iso: "\uFE9D", fin: "\uFE9E", init: "\uFE9F", med: "\uFEA0" },
  "ح": { iso: "\uFEA1", fin: "\uFEA2", init: "\uFEA3", med: "\uFEA4" },
  "خ": { iso: "\uFEA5", fin: "\uFEA6", init: "\uFEA7", med: "\uFEA8" },
  "د": { iso: "\uFEA9", fin: "\uFEAA" },
  "ذ": { iso: "\uFEAB", fin: "\uFEAC" },
  "ر": { iso: "\uFEAD", fin: "\uFEAE" },
  "ز": { iso: "\uFEAF", fin: "\uFEB0" },
  "س": { iso: "\uFEB1", fin: "\uFEB2", init: "\uFEB3", med: "\uFEB4" },
  "ش": { iso: "\uFEB5", fin: "\uFEB6", init: "\uFEB7", med: "\uFEB8" },
  "ص": { iso: "\uFEB9", fin: "\uFEBA", init: "\uFEBB", med: "\uFEBC" },
  "ض": { iso: "\uFEBD", fin: "\uFEBE", init: "\uFEBF", med: "\uFEC0" },
  "ط": { iso: "\uFEC1", fin: "\uFEC2", init: "\uFEC3", med: "\uFEC4" },
  "ظ": { iso: "\uFEC5", fin: "\uFEC6", init: "\uFEC7", med: "\uFEC8" },
  "ع": { iso: "\uFEC9", fin: "\uFECA", init: "\uFECB", med: "\uFECC" },
  "غ": { iso: "\uFECD", fin: "\uFECE", init: "\uFECF", med: "\uFED0" },
  "ف": { iso: "\uFED1", fin: "\uFED2", init: "\uFED3", med: "\uFED4" },
  "ق": { iso: "\uFED5", fin: "\uFED6", init: "\uFED7", med: "\uFED8" },
  "ك": { iso: "\uFED9", fin: "\uFEDA", init: "\uFEDB", med: "\uFEDC" },
  "ل": { iso: "\uFEDD", fin: "\uFEDE", init: "\uFEDF", med: "\uFEE0" },
  "م": { iso: "\uFEE1", fin: "\uFEE2", init: "\uFEE3", med: "\uFEE4" },
  "ن": { iso: "\uFEE5", fin: "\uFEE6", init: "\uFEE7", med: "\uFEE8" },
  "ه": { iso: "\uFEE9", fin: "\uFEEA", init: "\uFEEB", med: "\uFEEC" },
  "و": { iso: "\uFEED", fin: "\uFEEE" },
  "ى": { iso: "\uFEEF", fin: "\uFEF0" },
  "ي": { iso: "\uFEF1", fin: "\uFEF2", init: "\uFEF3", med: "\uFEF4" }
};
const FORMS_ORDER = [
  "ا","ب","ت","ث","ج","ح","خ","د","ذ","ر","ز","س","ش","ص","ض",
  "ط","ظ","ع","غ","ف","ق","ك","ل","م","ن","ه","و","ي",
  "ء","أ","إ","آ","ؤ","ئ","ة"
];

// Agrega la tabla de formas posicionales a la pantalla de referencia.
function renderExtraReference(container, t) {
  const rows = FORMS_ORDER.map(letter => {
    const f = FORMS[letter];
    const cell = glyph => glyph
      ? `<td class="g" dir="rtl">${glyph}</td>`
      : `<td class="na">—</td>`;
    return `<tr><td class="g" dir="rtl">${letter}</td>` +
      cell(f.iso) + cell(f.init) + cell(f.med) + cell(f.fin) + `</tr>`;
  }).join("");

  container.innerHTML =
    `<h2>${t("study.scripts.ar.formsByPosition")}</h2>
     <p class="lead" style="margin:0 0 .8rem">
       ${t("study.scripts.ar.formsLead")}
     </p>
     <table class="pos-table">
       <thead><tr><th>${t("study.scripts.referenceColumns.letter")}</th><th>${t("study.scripts.ar.isolated")}</th><th>${t("study.scripts.ar.initial")}</th><th>${t("study.scripts.ar.medial")}</th><th>${t("study.scripts.ar.final")}</th></tr></thead>
       <tbody>${rows}</tbody>
     </table>`;
}

export default {
  id: "ar",
  nameKey: "study.scripts.ar.name",
  scriptKey: "study.scripts.ar.script",
  native: "العربية",
  dir: "rtl",
  fontFamily: '"Amiri", "Noto Naskh Arabic", "Scheherazade New", "Geeza Pro", "Segoe UI", "Traditional Arabic", serif',
  wordSize: "clamp(3.4rem, 14vw, 7.5rem)",
  difficulty: { labelKey: "study.scripts.ar.difficulty", level: "media" },

  leadKey: "study.scripts.ar.lead",
  refLeadKey: "study.scripts.ar.refLead",

  countries: ["AE", "OM", "KW", "TN", "JO"],
  letterRe: /[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]/,

  transliterate,
  normalizeAnswer,

  pairs: [
    ["ا","ā"],["ب","b"],["ت","t"],["ث","th"],["ج","j"],["ح","ḥ"],
    ["خ","kh"],["د","d"],["ذ","dh"],["ر","r"],["ز","z"],["س","s"],
    ["ش","sh"],["ص","ṣ"],["ض","ḍ"],["ط","ṭ"],["ظ","ẓ"],["ع","ʿ"],
    ["غ","gh"],["ف","f"],["ق","q"],["ك","k"],["ل","l"],["م","m"],
    ["ن","n"],["ه","h"],["و","w"],["ي","y"],["ء","ʾ"]
  ],

  extraTitleKey: "study.scripts.ar.extraTitle",
  extra: [
    ["َ","a"],["ِ","i"],["ُ","u"],["ْ","study.scripts.ar.noVowel"],
    ["ّ","study.scripts.ar.doublesConsonant"],["ً","an"],["ٍ","in"],["ٌ","un"]
  ],

  renderExtraReference
};
