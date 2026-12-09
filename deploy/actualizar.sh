#!/usr/bin/env bash
# Actualiza Gestión Menú a la última versión de GitHub sin tocar los datos.
set -euo pipefail
cd /opt/menu
git pull --ff-only
# (las 5 primeras líneas no deben cambiar: este archivo se actualiza a sí mismo mientras se ejecuta)
# Si ya se usa Docker (docker-migrar.sh crea .env), se actualiza por esa vía y no se arranca systemd
if [ -f /opt/menu/.env ] && command -v docker >/dev/null 2>&1 && ! systemctl is-enabled --quiet menu 2>/dev/null; then
  exec bash /opt/menu/deploy/docker-actualizar.sh
fi
.venv/bin/pip install -q -r requirements.txt
bash /opt/menu/deploy/instalar-servicios.sh
systemctl restart menu
echo "✅ Actualizado a la versión $(cat VERSION) ($(git log -1 --format='%h %s'))"
