# Lead-Engine lokal betreiben

Lokal kostet ein Lauf nur Strom. Statt drei Suchwinkeln am Tag laufen alle 15, und statt 30 Firmen
werden bis zu 300 geprueft. Die Websuche macht eine eigene Suchmaschine (SearXNG), Denken und
Pruefen ein Sprachmodell auf deiner Grafikkarte.

## Einmal einrichten (ca. 30 Minuten)
1. Docker Desktop installieren, dann im Ordner `leads/lokal`: `docker compose up -d`
   Test im Browser: http://localhost:8888 muss eine Suchseite zeigen.
   In `searxng/settings.yml` vorher `secret_key` auf eine beliebige lange Zeichenfolge aendern.
2. Ollama installieren (ollama.com), dann `ollama pull qwen3:14b`
   (passt mit 16 GB Grafikspeicher; mit mehr Speicher ein groesseres Modell nehmen und
   `LOKAL_MODELL` im Startskript anpassen).
3. Python 3 installieren. Das Projekt mit `git clone` holen und einmal `git push` testen,
   damit die Ergebnisse spaeter bei GitHub landen (dort liest sie die Spur-B-Aufgabe).
4. Probelauf: `leads\lokal\lead-engine-lokal.bat` (Windows) bzw. `leads/lokal/lead-engine-lokal.sh`.

## Taeglich automatisch
- Windows: Aufgabenplanung -> Einfache Aufgabe -> taeglich 04:30 -> Programm `lead-engine-lokal.bat`.
  Haken "Aufgabe so schnell wie moeglich nach einem verpassten Start ausfuehren" setzen.
- Linux: `crontab -e` und `30 4 * * * /pfad/zu/leads/lokal/lead-engine-lokal.sh`

## Danach
Laeuft die lokale Engine zuverlaessig, im GitHub-Projekt in `.github/workflows/leads.yml`
den `schedule`-Block entfernen, damit nicht beide laufen (spart das OpenRouter-Guthaben).
