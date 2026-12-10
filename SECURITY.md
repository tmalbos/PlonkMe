# Security

## Reporting a vulnerability
Please do not open a public issue. Use GitHub's private reporting instead:
go to the **Security** tab of this repository and click **Report a vulnerability**.

This is a personal project maintained in spare time, so replies may take a while.

## Things to know when using PlonkMe
- PlonkMe runs a local web server on your own computer. Don't expose it to the internet.
- Your GeoGuessr cookie and any Google API key are stored in plain text in
  `local_settings.json` and `geoguessr_cookie.txt` in the data folder. Never share or commit those files.
- Clue packs (`.cluepack`) and links you import are loaded into the app. Only import
  packs from sources you trust.
