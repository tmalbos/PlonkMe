import { time } from "../../lib/format.js";

// Hues for the stage colors (cool palette) and an emoji to recognise each stage at a glance.
export const STAGES = [
  { id: "clues", key: "replay.stages.clues", emoji: "🔍", hue: 195 },
  { id: "map", key: "replay.stages.map", emoji: "🗺️", hue: 235 },
  { id: "pin", key: "replay.stages.pin", emoji: "📍", hue: 280 },
  { id: "verify", key: "replay.stages.verify", emoji: "✅", hue: 150 },
];
export const stageOf = (id) => STAGES.find((s) => s.id === id);

// Chess-style grade of a single event (see replay_grading.py). The icon for each one is
// /grades/<id>.png (frontend/public/grades). Hue colors the small dots on the timeline and the summary chips.
// big = shown as a badge with its icon on the timeline; the rest are small colored dots.
export const GRADES = {
  brilliant: { key: "replay.grades.brilliant", hue: 180, big: true },
  great: { key: "replay.grades.great", hue: 215, big: true },
  best: { key: "replay.grades.best", hue: 140, big: true },
  excellent: { key: "replay.grades.excellent", hue: 125, big: false },
  good: { key: "replay.grades.good", hue: 100, big: false },
  inaccuracy: { key: "replay.grades.inaccuracy", hue: 50, big: true },
  miss: { key: "replay.grades.miss", hue: 335, big: true },
  mistake: { key: "replay.grades.mistake", hue: 28, big: true },
  blunder: { key: "replay.grades.blunder", hue: 4, big: true },
};

export const clock = (ms) => time(Math.round(ms / 1000));
