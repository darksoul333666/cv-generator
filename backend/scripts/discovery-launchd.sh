#!/bin/zsh
# Programa la búsqueda por APIs con launchd. Desinstalada desde 2026-11-19: solo corre con el botón «Buscar vacantes».
#   ./scripts/discovery-launchd.sh install [HORAS]  # p. ej. 8,10,12,15,17 (por defecto 9)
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
    HOURS="${2:-9}"
    INTERVALS=""
    for H in ${(s:,:)HOURS}; do
      INTERVALS+="<dict><key>Hour</key><integer>$H</integer><key>Minute</key><integer>0</integer></dict>"
    done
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
  <key>StartCalendarInterval</key><array>$INTERVALS</array>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
PLIST
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    echo "Instalado: corre diario a las horas $HOURS (en punto). Log: $LOG"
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
