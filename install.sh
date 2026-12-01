#!/usr/bin/env bash
# Inštalácia EduPage agenta na Debian/Ubuntu (spustiť ako root). Nič nespúšťa ani nezapína, kým nie je nastavený.
set -euo pipefail
BASE=/var/lib/edupage-agent
SRC="$(cd "$(dirname "$0")" && pwd)"
U=edupage-agent
as_user() { runuser -u "$U" -- "$@"; }

[ "$(id -u)" -eq 0 ] || { echo "Spusti ako root: sudo ./install.sh"; exit 1; }
chyba=()
command -v python3 >/dev/null || chyba+=(python3)
python3 -c "import ensurepip, venv" 2>/dev/null || chyba+=(python3-venv)
command -v flock >/dev/null || chyba+=(util-linux)
command -v systemctl >/dev/null || { echo "Chýba systemd, agent potrebuje systemd timery."; exit 1; }
if [ ${#chyba[@]} -gt 0 ]; then
  echo "Chýbajú balíky: ${chyba[*]}"
  echo "Nainštaluj ich:  apt install ${chyba[*]}   a spusti install.sh znova."
  exit 1
fi
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || { echo "Treba Python 3.10 alebo novší."; exit 1; }

id "$U" >/dev/null 2>&1 || useradd --system --home "$BASE" --shell /usr/sbin/nologin "$U"
# kód a priečinok patria rootu (služba ich nezmení), službe patria iba config/, data/, secrets/ a .venv
install -d -o root -g "$U" -m 750 "$BASE"
install -d -o "$U" -g "$U" -m 700 "$BASE/config" "$BASE/data" "$BASE/secrets" "$BASE/.venv"
install -o root -g root -m 644 "$SRC"/agent/*.py "$SRC/agent/requirements.txt" "$BASE/"
install -o root -g root -m 755 "$SRC"/agent/edupage-sync.sh "$BASE/"
[ -e "$BASE/config/agent.json" ] || install -o "$U" -g "$U" -m 600 "$SRC/config/agent.example.json" "$BASE/config/agent.json"
# config/children.json sa nekopíruje: je voliteľný (vzor v config/children.example.json), mená sa inak vezmú z EduPage
[ -x "$BASE/.venv/bin/python" ] || as_user python3 -m venv "$BASE/.venv"
as_user "$BASE/.venv/bin/pip" install -q --no-cache-dir --disable-pip-version-check -r "$BASE/requirements.txt"
install -m 644 "$SRC"/systemd/edupage-agent-*.service "$SRC"/systemd/edupage-agent-*.timer /etc/systemd/system/
systemctl daemon-reload
cat <<EOF
Hotovo. Ďalej:
 1. $BASE/secrets/accounts.json a $BASE/secrets/ha_token (0600, vlastník $U), pozri secrets/README.md
 2. uprav $BASE/config/agent.json; config/children.json je voliteľný (mená sa inak vezmú z EduPage)
 3. test:  runuser -u $U -- env EDUPAGE_AGENT_BASE=$BASE $BASE/.venv/bin/python $BASE/edupage_agent.py
           runuser -u $U -- env EDUPAGE_AGENT_BASE=$BASE $BASE/.venv/bin/python $BASE/ha_export.py --dry-run
 4. zapni: systemctl enable --now edupage-agent-sync.timer edupage-agent-export.timer edupage-agent-backup.timer
 5. v HA: homeassistant/packages/edupage_agent.yaml + prompt z homeassistant/prompt/
EOF
