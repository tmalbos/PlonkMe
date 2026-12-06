import { useI18n, useNamespace } from "../../lib/i18n.jsx";
import { navigate } from "../../lib/router.js";
import GAMES from "./games.js";
import "./study.css";

// #/study = menu, #/study/scripts = a minigame
export default function Study({ seg }) {
  const { t } = useI18n();
  useNamespace("study");
  const game = GAMES.find((g) => g.id === seg[0]);
  if (game) return <game.Component onExit={() => navigate("/study")} />;
  return <><h2>{t("study.title")}</h2>
    <div className="grid">{GAMES.map((g) =>
      <button key={g.id} className="card study-card" onClick={() => navigate(`/study/${g.id}`)}>
        <b>{t(`study.games.${g.id}.title`)}</b><div className="muted">{t(`study.games.${g.id}.description`)}</div>
      </button>)}</div></>;
}
