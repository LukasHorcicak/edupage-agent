#!/usr/bin/env bash
# EduPage agent – synchronizácia: jedno prihlásenie na školu, voliteľne lokálny LLM na LAN, bez notifikácií.
# Každý krok je nefatálny, chyba jednej časti nezastaví ostatné.
set -Euo pipefail
umask 077
BASE="${EDUPAGE_AGENT_BASE:-/var/lib/edupage-agent}"
PY="$BASE/.venv/bin/python"
cd "$BASE"
echo "EDUPAGE_SYNC_START: $(date -Is)"
"$PY" "$BASE/edupage_agent.py" || echo "EDUPAGE_AGENT_NONFATAL"
"$PY" "$BASE/ha_export.py"     || echo "HA_EXPORT_NONFATAL"
echo "EDUPAGE_SYNC_OK: $(date -Is)"
