export const MATCH_TYPE_LABELS = { daily: "Daily", challenge: "Challenge", duel: "Duel" };
export const MOVE_TYPE_LABELS = { moving: "Moving", no_move: "No Move", nmpz: "NMPZ" };
export const tlKey = (v) => (v == null ? "null" : String(v));
export const tlLabel = (v, t) => (v == null ? t("common.timeLimit.none") : v < 60 ? t("common.timeLimit.seconds", { n: v }) : t("common.timeLimit.minutes", { n: Math.round(v / 60) }));

export const time = (s) => (s == null ? "—" : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`);
export const num = (n, lang) => (n == null ? "—" : n.toLocaleString(lang));
export const tone = (score) => `hsl(${Math.max(0, Math.min(1, (score - 2000) / 3000)) * 150} 65% 60%)`;

const AREA_HUES = { urban: 35, rural: 140 };
export const areaHue = (t) => AREA_HUES[t] ?? 220;
export const areaLabel = (t) => (t ? t[0].toUpperCase() + t.slice(1) : "");
