#!/usr/bin/env bash
# Lead-Engine lokal (Linux/macOS). Voraussetzungen: Ollama laeuft, Modell geladen, SearXNG laeuft (siehe LIESMICH.md).
set -e
cd "$(dirname "$0")/../.."
git pull --quiet
MODUS=lokal LOKAL_MODELL="${LOKAL_MODELL:-qwen3:14b}" LLM_BASE="${LLM_BASE:-http://localhost:11434/v1}" \
  SEARXNG_URL="${SEARXNG_URL:-http://localhost:8888}" python3 leads/leads.py
git add leads/out leads/gesehen.tsv
git diff --cached --quiet || git commit -qm "Lead-Engine lokal: Ergebnis $(date +%F)"
git push --quiet
