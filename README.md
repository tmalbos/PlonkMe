# PlonkMe

PlonkMe is a personal study companion for GeoGuessr. It keeps the games you play, the clues you collect and the mistakes you make in one place, and turns each of them into something you can learn from. Your games and clues stay on your own computer.

![Country clue sheet](docs/images/clue-database.webp)

## Your own clue database

Every country has its own sheet of clues. A clue can be a photo, a drawn map, or both, with a short explanation beside it: a bollard, a road line, a licence plate, a language, a landscape. Each clue is tagged with what it is and where it applies — urban, rural or anywhere — and with whether it is national or regional.

The sheets are meant to be edited, not only read. The pencil in the side panel turns the page into an editor: add a clue from scratch, or open an existing one and change its photos, region, text, tags or ratings. Drag the handle to reorder clues, and delete with a few seconds of undo in case you change your mind.

**Filters** narrow the list to what you need: a category such as roads, bollards or licence plates; urban, rural or anywhere; national or regional. The side panel also jumps straight to a group, so a long country never has to be scrolled from the top.

**Medals** show how much a clue is worth trusting. Each one is scored out of 10 from how often it appears, how easy it is to spot, and how reliable it is; regional clues also count how much of the country their area covers. The score becomes a bronze, silver, gold or platinum medal, and the list puts the best clues first. A platinum clue is something you can build a guess on; a bronze one is a hint, not a rule.

**Starting from Plonkit.** In edit mode, the import button opens a country's Plonkit guide and walks through it clue by clue. You see the guide's explanation and picture, change anything you want, then save the clue or skip it. This importer is still in progress, so expect some rough edges.

**Sharing clues.** On the world map, the export button packs the decks you choose into one file you can send to another player. The import button reads one of those packs: new clues are added, and clues that are already in your collection are updated. It is a simple way to trade country knowledge without rebuilding someone else's notes.

![Editing a clue](docs/images/clue-editor.webp)

## Anki cards made from your clues

![Add to Anki](docs/images/anki-export.webp)

Clues can become study cards in Anki. Every national clue, and every regional clue with a mapped area, has an **Add to Anki** button. A national clue makes a normal question card: the picture on the front, the country on the back (or reversed, if you prefer). A regional clue makes a map card: the real map of the country appears with the clue's area shaded, and you answer by clicking the right area on the map.

Before adding it, you choose the deck and can reword the question and answer. The card goes straight into Anki as long as Anki is open with its AnkiConnect add-on installed.

## The game report

![Replay report](docs/images/replay-report.webp)

Every imported game can be opened as a report. The report follows a round the way a player does: looking for clues, searching the map, pinpointing and checking the answer. Each moment gets a chess-style grade — Brilliant, Great, Best, Excellent, Good, Inaccuracy, Miss, Mistake or Blunder — and every mistake is counted in points, time and steps. That makes it clear not only that a decision was wrong, but what it cost.

At the top, **What to work on** picks the two mistakes that lost the most points. For each one it shows only the clues that fit that exact situation: the country and region you mixed up, the setting you were in (urban or rural), and the right national or regional scope. You get the handful of clues that would actually have helped, not the whole country's sheet. The button under them opens Explore already filtered to those clues.

![Round detail](docs/images/replay-round.webp)

Open a round and it splits your time into looking for clues, searching the map, pinpointing and verifying. Click any moment to see the map and the street-view frame behind it. The route shows the real place, your guess and how far you travelled away from it.

## History logs

![History](docs/images/history.webp)

All your games in one list. Each row shows its first five rounds inline — flag, score, time and steps — followed by the totals, and expands to show every round. Filter by game type, movement mode, time limit or score, sort by date or performance, and open any game in its report.

**Sync games** imports daily challenges, challenges and duels. You pick the types, watch the progress live, and games you already have are skipped. Every round is stored with the real place and your guess enriched down to country, state, city and urban or rural — the information the report and the analysis need to be useful.

## Where you are weak

![Analysis](docs/images/analysis.webp)

The Analysis page is the general analytics view. It zooms out from one game to the patterns across many. It ranks zones weakest first at the level you choose: general, continent, biome or country. Each zone shows its current level from the median of your last 100 rounds, your worst 10%, your consistency, whether you are improving or slipping, a small trend line, and the mix-ups that cost you most — down to state level.

The filters follow the kind of game you care about: daily, challenge or duel; moving, no move or NMPZ; and time limit. Zones with fewer than 10 rounds are left out, so the picture stays honest.

## Practice the small skills

![Scripts trainer](docs/images/scripts-trainer.webp)

The **scripts trainer** is a transliterator drill for the alphabets that show up in the game: Greek, Cyrillic, Georgian and Arabic. Real place names appear in their own script and you type the transliteration. A wrong answer shows exactly which characters you missed. Sessions can be free practice or timed from 1 to 15 minutes; timed sessions are saved with your accuracy history, and every alphabet has a reference table.

The **pinpointing extension** is a companion for GeoGuessr itself. On a normal single-player map page it adds a small arrow next to Play to switch training on for that map. Each round then starts with the minimap at the zoom you chose, offset from the real location, so you have to find the exact spot and place the pin yourself. It practises the final step of a round instead of the whole round.

## Technical tools

The Technical page holds the map-making side: a polygonizer that turns a mapmaking export into clean shapes, a stain tool that turns a screenshot of a painted map into area outlines, and an admin-boundary extractor for OpenStreetMap files. These are optional tools for making your own maps and regional clues; normal training does not need them.
