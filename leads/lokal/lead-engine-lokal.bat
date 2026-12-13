@echo off
REM Lead-Engine lokal (Windows). Voraussetzungen: Ollama laeuft, Modell geladen, SearXNG laeuft (siehe LIESMICH.md).
cd /d "%~dp0\..\.."
git pull --quiet
set MODUS=lokal
set LOKAL_MODELL=qwen3:14b
set LLM_BASE=http://localhost:11434/v1
set SEARXNG_URL=http://localhost:8888
python leads\leads.py
git add leads\out leads\gesehen.tsv
git commit -m "Lead-Engine lokal: Ergebnis %date%" --quiet
git push --quiet
