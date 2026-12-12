# Installing PlonkMe

Download the installer for your system from the [latest release](https://github.com/tmalbos/PlonkMe/releases/latest).

## Windows

1. Download **PlonkMe-Setup.exe** and double-click it. If Windows SmartScreen warns you, click **More info**, then
   **Run anyway** (the installer is not code-signed).
2. Follow the wizard: app and data folders, shortcuts, and which clues to start with:
   - the default clue pack (recommended),
   - a `.cluepack` file from your computer,
   - a link to a `.cluepack` file (`https://...`),
   - or none.
3. The installer downloads Python, the map data and the clues, so it needs an internet connection and takes a few minutes.
4. Open **PlonkMe** from the Start menu or the desktop.

PlonkMe installs for your user only and needs no administrator rights. To update, run the newer `PlonkMe-Setup.exe`:
your games, settings and clues are kept. To uninstall, use *Apps* in Windows Settings; it asks separately whether to remove the app and whether to delete your data.

## Linux

```bash
tar -xzf PlonkMe-linux.tar.gz
cd PlonkMe
./install.sh            # asks which clues to start with
```

It installs the app to `~/.local/opt/PlonkMe` and keeps your data in `~/.local/share/PlonkMe`, adds an applications-menu entry and a `plonkme` command. Needs `curl` and `tar`.
To update, run `./install.sh` from a newer download. To skip the question: `./install.sh --clues default|none|FILE|URL`.
To uninstall, run `plonkme-uninstall`: it asks whether to remove the app, your data, or both (`--app`, `--data` and `--yes` skip the questions).
To use other folders: `PLONKME_HOME=/app/folder PLONKME_DATA=/data/folder ./install.sh`.

## First run

Open **Settings** and fill in:

- **GeoGuessr cookie**: press *Get it from my browser* (Chrome, Edge and Brave on Windows), or paste it by hand.
  On Linux, paste it by hand.
- **GeoGuessr user ID**: the long code in your profile address, `geoguessr.com/user/<this part>`.

Then press **Sync games**. Anki is optional: open it with the AnkiConnect add-on to create cards.

## Adding clues later

On the world map, use the **Import** button and pick a `.cluepack` file. Several packs can be combined.

## Where things are

The app and your data are in separate folders:

| | App (default) | Data (default) |
|---|---|---|
| Windows | `%LOCALAPPDATA%\Programs\PlonkMe` | `%LOCALAPPDATA%\PlonkMe` |
| Linux | `~/.local/opt/PlonkMe` | `~/.local/share/PlonkMe` |

The data folder holds your games (`geoguessr.db`), settings (`local_settings.json`), GeoGuessr cookie, clues and maps.
The app writes its log to `app.log` there, and the Windows installer to `setup.log`. The app finds the folder through
`data_dir.txt` in the app folder. A source checkout has no such file and uses `./data`.

## Not accepting contributions

This repository does not take pull requests. If you want to change something, fork it.
