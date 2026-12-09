#!/usr/bin/env bash
# Instala o actualiza el temporizador de la copia nocturna por Telegram (03:20).
# Solo envía algo si está activado en Ajustes → Avisos por Telegram.
set -euo pipefail
install -m 644 /opt/menu/deploy/menu-copia.service /etc/systemd/system/menu-copia.service
install -m 644 /opt/menu/deploy/menu-copia.timer /etc/systemd/system/menu-copia.timer
systemctl daemon-reload
systemctl enable --now menu-copia.timer >/dev/null 2>&1
echo "   Copia nocturna: $(systemctl list-timers menu-copia.timer --no-legend 2>/dev/null | awk '{print $1, $2, $3}' || true)"
