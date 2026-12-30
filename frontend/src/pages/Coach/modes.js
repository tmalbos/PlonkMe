const DUELS = ["moving", "no_move", "nmpz"];

/** The modes the coach studies, as the history names them: the daily, and each kind of duel. */
export function modesOf(options) {
  const has = (match, move) => options.combos.some((c) => c.match_type === match && (!move || c.move_type === move));
  return [
    ...(has("daily") ? [{ match_type: "daily", move_type: "any", time_limit: "any" }] : []),
    ...DUELS.filter((move) => has("duel", move)).map((move) => ({ match_type: "duel", move_type: move, time_limit: "any" })),
  ];
}

export const keyOf = (m) => (m.match_type === "daily" ? "daily" : `${m.match_type}|${m.move_type}`);

export const modeName = (m, t) => (m.match_type === "daily" ? t("history.daily")
  : t("history.duel", { move: t(`common.moveTypes.${m.move_type}`) }));
