# RESQ-BOX Social-Bot

Erstellt jede Woche aus den vorhandenen Fotos und Videos Beiträge, Karussells, Storys und Reels,
holt deine Freigabe ab und veröffentlicht sie automatisch auf Instagram. TikTok-Videos werden fertig
bereitgelegt und von dir in Zoho Social oder TikTok Studio eingeplant.

## Ablauf pro Woche

1. **Erstellen** (Claude, im Projekt RESQ-BOX): wählt unbenutzte Bilder/Videoausschnitte (`bot/catalog.json`,
   `bot/used.json`), schreibt Texte im Stil der bisherigen Posts, rendert alles mit `bot/render.py`.
2. **Vorschau**: `Social-Bot/vorschau/<Woche>.html` im Browser öffnen.
3. **Freigabe**: Claude im Projekt schreiben, z. B. «alles freigeben» oder «alles ausser …». Claude setzt den
   Status auf `freigegeben` und lädt das Paket hier hoch.
4. **Instagram**: GitHub prüft stündlich (`.github/workflows/publish.yml`) und veröffentlicht fällige, freigegebene Beiträge.
   Ergebnis (Link zum Post) steht danach in `posts/<id>/post.json`.
5. **TikTok**: Videos + Texte liegen in `Social-Bot/tiktok/<Woche>/`. In Zoho Social oder TikTok Studio hochladen
   und einplanen (ca. 5 Min./Woche). Grund: TikTok erlaubt Eigenbau-Apps nur private Posts, und Zoho kann Videos
   nicht per Bulk-Upload einplanen.

## Status eines Beitrags

`entwurf` → `freigegeben` → `veröffentlicht` · sonst `fehler` (3 Fehlversuche) oder `verpasst` (mehr als 24 h zu spät,
wird absichtlich nicht mehr gepostet, damit z. B. abgelaufene Aktionen nicht nachträglich erscheinen).

## Medien-Hosting

Instagram holt Bilder und Videos von einer öffentlichen Adresse ab. Das Repo ist deshalb öffentlich und wird über
GitHub Pages ausgeliefert: `https://resq-box.github.io/resq-social-bot/posts/<id>/<datei>`.
Vorschau der Woche: `https://resq-box.github.io/resq-social-bot/vorschau/<Woche>.html`.
(Direkt-Upload ist bei Meta für diese App nicht freigeschaltet.)

## Test

`tests/anfrage.json` ändern und pushen, z. B. `{"modus":"test","nur":"<post-id>"}` oder `{"modus":"check"}`.
Ergebnis steht danach in `tests/ergebnis.txt`. Ein Test veröffentlicht nie etwas.

## Sicherheit

- Der Meta-Zugang liegt **nur** als GitHub-Secret (`META_PAGE_TOKEN`, `META_PAGE_ID`, `IG_USER_ID`), nie im Code.
- Repo ist öffentlich (für die Medien), enthält aber keine Zugangsdaten. Fehlgeschlagene Läufe schickt GitHub per E-Mail.

## Manuell auslösen

GitHub → Actions → «Instagram posten» → Run workflow. Modus `test` legt nur Container an (nichts wird veröffentlicht),
`check` prüft Token und Tageskontingent.
