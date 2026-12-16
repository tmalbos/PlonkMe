/* Ruso (cirílico) — esquema simplificado tipo BGN/PCGN. */

const MAP = {
  "а":"a","б":"b","в":"v","г":"g","д":"d","е":"e","ё":"yo","ж":"zh","з":"z",
  "и":"i","й":"y","к":"k","л":"l","м":"m","н":"n","о":"o","п":"p","р":"r",
  "с":"s","т":"t","у":"u","ф":"f","х":"kh","ц":"ts","ч":"ch","ш":"sh",
  "щ":"shch","ъ":"","ы":"y","ь":"","э":"e","ю":"yu","я":"ya"
};

function transliterate(text) {
  let out = "";
  for (const ch of text.toLowerCase().normalize("NFC")) {
    out += Object.prototype.hasOwnProperty.call(MAP, ch) ? MAP[ch] : ch;
  }
  return out;
}

export default {
  id: "ru",
  nameKey: "study.scripts.ru.name",
  scriptKey: "study.scripts.ru.script",
  native: "Русский",
  dir: "ltr",
  fontFamily: '"Noto Sans", "Segoe UI", "Helvetica Neue", Arial, sans-serif',
  wordSize: "clamp(2.6rem, 10vw, 5rem)",
  difficulty: { labelKey: "study.scripts.ru.difficulty", level: "muy-facil" },

  leadKey: "study.scripts.ru.lead",
  refLeadKey: "study.scripts.ru.refLead",

  // Archivos necesarios: RU.txt (grande, se lee en streaming) y BG.txt
  countries: ["BG", "RU"],
  letterRe: /[\u0410-\u044f\u0401\u0451]/,
  transliterate,

  pairs: [
    ["А а","a"],["Б б","b"],["В в","v"],["Г г","g"],["Д д","d"],["Е е","e"],
    ["Ё ё","yo"],["Ж ж","zh"],["З з","z"],["И и","i"],["Й й","y"],["К к","k"],
    ["Л л","l"],["М м","m"],["Н н","n"],["О о","o"],["П п","p"],["Р р","r"],
    ["С с","s"],["Т т","t"],["У у","u"],["Ф ф","f"],["Х х","kh"],["Ц ц","ts"],
    ["Ч ч","ch"],["Ш ш","sh"],["Щ щ","shch"],["Ъ ъ","study.scripts.ru.omitted"],
    ["Ы ы","y"],["Ь ь","study.scripts.ru.omitted"],["Э э","e"],["Ю ю","yu"],["Я я","ya"]
  ],

  extraTitle: "",
  extra: []
};
