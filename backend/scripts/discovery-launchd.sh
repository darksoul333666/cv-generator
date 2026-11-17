#!/bin/zsh
# Programa la búsqueda de vacantes (modo sombra) una vez al día con launchd.
#   ./scripts/discovery-launchd.sh install [HORA]   # por defecto 9 (9:00 am)
#   ./scripts/discovery-launchd.sh uninstall
#   ./scripts/discovery-launchd.sh status
set -euo pipefail
LABEL="com.cvgenerator.discovery"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
BACKEND="$(cd "$(dirname "$0")/.." && pwd)"
PY="$BACKEND/.venv/bin/python"
LOG="$BACKEND/.cache/discovery.log"

case "${1:-}" in
  install)
    HOUR="${2:-9}"
    mkdir -p "$HOME/Library/LaunchAgents" "$BACKEND/.cache"
    cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>$PY</string><string>-m</string><string>app.discovery</string></array>
  <key>WorkingDirectory</key><string>$BACKEND</string>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>$HOUR</integer><key>Minute</key><integer>0</integer></dict>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
PLIST
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    echo "Instalado: corre diario a las $HOUR:00. Log: $LOG"
    ;;
  uninstall)
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    echo "Desinstalado."
    ;;
  status)
    launchctl print "gui/$(id -u)/$LABEL" 2>/dev/null | grep -E "state|last exit" || echo "No instalado."
    ;;
  *) echo "Uso: $0 install [HORA] | uninstall | status"; exit 1 ;;
esac
