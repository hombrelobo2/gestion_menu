#!/usr/bin/env bash
# Instalación de Gestión Menú en un LXC Debian 12/13 (como root).
# Puede convivir en el mismo LXC con CestaOLA (8000), Amigo Invidente (8001) y Home Dojo (8080/8443):
# usa su propio puerto (8002), usuario, servicio y carpetas.
#
#   apt update && apt install -y git
#   git clone https://github.com/hombrelobo2/gestion_menu /opt/menu
#   bash /opt/menu/deploy/install.sh
set -euo pipefail
export LC_ALL=C.UTF-8 LANG=C.UTF-8 LANGUAGE=

APP=/opt/menu
DATA=/var/lib/menu
ENVF=/etc/menu/menu.env
PUERTO="${PUERTO:-8002}"

[ "$(id -u)" -eq 0 ] || { echo "Ejecuta como root"; exit 1; }
[ -f "$APP/wsgi.py" ] || { echo "No encuentro $APP/wsgi.py. Clona el repo en $APP primero."; exit 1; }

if ss -ltn 2>/dev/null | awk '{print $4}' | grep -qE ":$PUERTO\$" && ! systemctl is-active --quiet menu; then
  echo "⚠ El puerto $PUERTO ya lo usa otro programa. Elige otro:  PUERTO=8003 bash $0"; exit 1
fi

echo "==> Paquetes del sistema"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip ca-certificates tzdata >/dev/null
ln -sf /usr/share/zoneinfo/Europe/Madrid /etc/localtime

echo "==> Usuario y carpetas"
id menu >/dev/null 2>&1 || useradd --system --home "$DATA" --shell /usr/sbin/nologin menu
mkdir -p "$DATA" /etc/menu
chown -R menu:menu "$DATA"
chmod 750 "$DATA"

echo "==> Entorno Python"
python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --upgrade pip
"$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"

if [ ! -f "$ENVF" ]; then
  echo "==> Configuración ($ENVF)"
  CLAVE=$(python3 -c "import secrets;print(secrets.token_urlsafe(9))")
  cat > "$ENVF" <<FIN
# Contraseña del panel de organizadores (/admin)
MENU_ADMIN_PASSWORD=$CLAVE
# Clave interna para firmar sesiones (no la compartas)
MENU_SECRET_KEY=$(python3 -c "import secrets;print(secrets.token_hex(32))")
# Dirección pública, para los enlaces de WhatsApp. Ej: https://menu.midominio.es
MENU_BASE_URL=
# 1 = solo cookies por HTTPS (déjalo en 1 cuando esté detrás del proxy con HTTPS).
# Pon 0 SOLO para probar por http://IP:$PUERTO en la red local.
MENU_COOKIE_SECURE=0
MENU_DATA=$DATA
FIN
  chmod 640 "$ENVF"; chown root:menu "$ENVF"
  NUEVA=1
fi

echo "==> Servicio systemd"
sed "s/__PUERTO__/$PUERTO/" "$APP/deploy/menu.service" > /etc/systemd/system/menu.service
systemctl daemon-reload
systemctl enable --now menu >/dev/null
systemctl restart menu
bash "$APP/deploy/instalar-servicios.sh"
sleep 2

IP=$(hostname -I | awk '{print $1}')
if python3 -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:$PUERTO/')" 2>/dev/null; then
  echo
  echo "  ✅ Gestión Menú funcionando en  http://$IP:$PUERTO"
  echo "     Panel:                          http://$IP:$PUERTO/admin"
  [ "${NUEVA:-0}" = 1 ] && echo "     Contraseña de admin:            $CLAVE   (cámbiala en $ENVF)"
  echo
  echo "  Siguiente paso: publícala con HTTPS (Nginx Proxy Manager) y pon MENU_BASE_URL y MENU_COOKIE_SECURE=1"
else
  echo "  ⚠ El servicio no responde. Mira:  journalctl -u menu -n 50"
  exit 1
fi
