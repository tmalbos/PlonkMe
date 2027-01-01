# PlonkMe

PlonkMe is a personal study companion for GeoGuessr. It keeps your games and clues on your computer and helps you decide what to study based on where you lose points.

## Your own clue database

![Country clue sheet](docs/images/clue-database.webp)

Keep a clue sheet for each country. You can attach photos, draw the area where a clue applies, or use both. Filter by category, urban or rural setting, and national or regional scope. The side panel lets you jump straight to a group.

Medals rank clues from bronze to platinum. The score out of 10 combines how often a clue appears, how easy it is to spot, and how reliable it is. Regional clues also factor in how much of the country they cover.

![Editing a clue](docs/images/clue-editor.webp)

In edit mode, you can drag clues to reorder them and undo a deletion for a few seconds. You can also import a country's Plonkit guide one clue at a time, editing or skipping each entry before it reaches your collection. The Plonkit importer is still in development.

From the world map, you can export selected country decks as a single file to share. Importing a pack adds new clues and updates matching clues already in your collection.

## Anki cards made from your clues

![Add to Anki](docs/images/anki-export.webp)

National clues make flashcards that ask you to identify the country from a picture. You can reverse the card if you prefer. Regional clues with a mapped area make interactive cards that you answer by clicking the right area on the map.

You can edit the question and answer before saving. Cards go directly to your chosen deck when Anki is open with AnkiConnect installed.

## The game report

![Replay report](docs/images/replay-report.webp)

**What to work on** picks up to two things to practise. For a wrong country or region, it looks for clues that fit the actual location and its urban or rural setting. In duels, mistakes also get more weight when the country comes up often in your games. Each clue link opens Explore with the relevant filters applied.

![Round detail](docs/images/replay-round.webp)

The report grades decisions on a chess-style scale from Brilliant to Blunder and tracks the cost of mistakes in points, time and steps. The round timeline separates looking for clues, searching the map, pinpointing and verifying. Select a moment to revisit its map and Street View frame.

## History logs

![History](docs/images/history.webp)

Expand a game to see every round. Moving games also link to the replay report. **Sync games** imports your selected game types from daily challenges, challenges and duels, reports progress as it goes, and skips games you've already imported. It records the country, state, city and urban or rural setting for both the actual location and your guess. Those details feed the reports and analysis.

## Where you are weak

![Statistics](docs/images/analysis.webp)

Statistics compares your rounds across games. Each zone's level is based on the median distance from your guess to the actual location over up to 100 recent rounds, and zones appear once you have at least 10 rounds. The trend indicator compares your last 10 rounds with the 20 before them.

## Coach

The Coach uses your game history to suggest countries for the mode you want to improve in. It weighs how often each country comes up and how many points you could gain there. You choose which countries to work on and set how many clues to study per day.

The Coach builds a weekly plan from your clue collection and gives you a few clues at a time for one country. At your next check-in, clues you mark as learned make room for new ones. The others carry over.

![Coach lesson check-in](docs/images/coach-check-in.webp)

For a single country, open **What to learn next** from Statistics. The Coach uses your recent mistakes and the clues you've already marked as learned to suggest what to study next, estimate how many points you could gain, and show where to pin when you recognise a clue.

![Coach recommendations for Canada](docs/images/coach-country.webp)

## Practice the small skills

![Greek transliteration exercise with answer feedback](docs/images/scripts-trainer.webp)

The **scripts trainer** gives you real place names in Greek, Cyrillic, Georgian and Arabic to transliterate. A wrong answer highlights the characters you missed. You can practise freely or run a timed session of 1 to 15 minutes. Timed sessions save your accuracy so you can track it over time.

The **pinpointing extension** adds an arrow next to Play on GeoGuessr's single-player map pages to turn on training for that map. Each round starts with the minimap at your chosen zoom, offset from the actual location, so you can practise finding the exact spot and placing the pin yourself.

## Technical tools

The Technical page has three map-making tools. The polygonizer turns a mapmaking export into shapes, the stain tool traces area outlines from a painted map screenshot, and the admin-boundary extractor reads OpenStreetMap files. You can use the resulting outlines for your own maps and regional clues.
