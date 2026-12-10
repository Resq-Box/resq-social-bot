# RESQ-BOX Social-Bot

Erstellt jede Woche aus den vorhandenen Fotos und Videos Beiträge, Karussells, Storys und Reels,
holt deine Freigabe ab und veröffentlicht sie automatisch auf Instagram und (über Buffer) auf TikTok.

## Ablauf pro Woche

1. **Erstellen** (Claude, im Projekt RESQ-BOX): wählt unbenutzte Bilder/Videoausschnitte (`bot/catalog.json`,
   `bot/used.json`), schreibt Texte im Stil der bisherigen Posts, rendert alles mit `bot/render.py`.
2. **Vorschau**: `Social-Bot/vorschau/<Woche>.html` im Browser öffnen.
3. **Freigabe**: Claude im Projekt schreiben, z. B. «alles freigeben» oder «alles ausser …». Claude setzt den
   Status auf `freigegeben` und lädt das Paket hier hoch.
4. **Instagram**: GitHub prüft stündlich (`.github/workflows/publish.yml`) und veröffentlicht fällige, freigegebene Beiträge.
   Ergebnis (Link zum Post) steht danach in `posts/<id>/post.json`.
5. **TikTok**: Bei jedem Lauf werden freigegebene TikTok-Videos (Feld `tiktok_wann`, Zürcher Zeit) bis 8 Tage im
   Voraus bei **Buffer** eingeplant; Buffer postet sie zur Zeit öffentlich auf TikTok. Ergebnis steht in
   `posts/<id>/post.json` unter `"tiktok"` (`eingeplant`, `gepostet`, `fehler`, `verpasst`). Ohne Secret
   `BUFFER_API_KEY` wird TikTok übersprungen und bleibt manuell (Dateien in `Social-Bot/tiktok/<Woche>/`).
   Warum Buffer: TikTok erlaubt Eigenbau-Apps ohne Audit nur private Posts; Buffer ist offizieller Partner.

## TikTok über Buffer einrichten (einmalig)

1. Konto auf buffer.com anlegen (Gratis-Plan: 3 Kanäle, 10 geplante Posts pro Kanal).
2. In Buffer den TikTok-Kanal verbinden (mit dem RESQ-BOX-TikTok-Konto anmelden, Zugriff erlauben).
3. In Buffer unter Settings → API einen API-Key erstellen.
4. GitHub → Repo → Settings → Secrets and variables → Actions → New repository secret:
   Name `BUFFER_API_KEY`, Wert = der Key.
5. Prüfen: `tests/anfrage.json` auf `{"modus":"check"}` setzen und pushen; in `tests/ergebnis.txt` muss der
   TikTok-Kanal erscheinen. Gibt es mehrere TikTok-Kanäle, dessen `id` als Variable `BUFFER_TIKTOK_CHANNEL_ID` anlegen.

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

- Der Meta-Zugang liegt **nur** als GitHub-Secret (`META_PAGE_TOKEN`, `META_PAGE_ID`, `IG_USER_ID`), nie im Code;
  ebenso der Buffer-Key (`BUFFER_API_KEY`).
- Repo ist öffentlich (für die Medien), enthält aber keine Zugangsdaten. Fehlgeschlagene Läufe schickt GitHub per E-Mail.

## Manuell auslösen

GitHub → Actions → «Instagram posten» → Run workflow. Modus `test` legt nur Container an (nichts wird veröffentlicht),
`check` prüft Token und Tageskontingent.
