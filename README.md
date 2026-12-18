# 🍽️ Gestión Menú

Los **comensales de la comida de un grupo**, desde el móvil: la gente se apunta y elige su menú, y los organizadores tienen la lista, el resumen para el restaurante y los recordatorios por WhatsApp. De la familia de [CestaOLA](https://github.com/hombrelobo2/CestaOLA) y [Amigo Invidente](https://github.com/hombrelobo2/amigo_invidente) (mismo estilo, mismo despliegue).

Se manda el enlace al grupo de WhatsApp y cada persona:

1. Ve **el menú** (primeros, segundos y postres), el precio, el día y el sitio (con enlace al mapa).
2. Se **apunta** con nombre y apellidos y su **móvil**, y elige **un plato de cada grupo**. Si quiere otra cosa (dos primeros, dos segundos, sin postre…) marca **«Menú fuera de lista»** y lo explica. Puede indicar **alergias o intolerancias**.
3. Recibe su **enlace personal** para ver o **cambiar su menú**, o **borrarse** si no puede ir, mientras la lista esté abierta. El móvil la recuerda.

Los organizadores, desde `/admin`:

- **Comensales:** cifras (apuntados, fuera de lista, con alergias, anulados), **quién ha pedido cada plato** (*Paella: Paco, José…*), cerrar/reabrir la lista, alta a mano, y por cada persona **✏️ Modificar** (nombre, móvil, menú y notas, aunque la lista esté cerrada), **Anular** / **Recuperar** y, una vez anulada, **Borrar**. Avisos de nombres repetidos, móviles compartidos y móviles no válidos. CSV.
- **Menú:** añadir, editar, ordenar, **retirar** (ya no se ofrece, pero quien lo eligió lo conserva) o borrar platos.
- **Comanda para el restaurante:** el total de cada plato (*5 × Paella*), los «fuera de lista» y las alergias. Se manda por **WhatsApp al contacto elegido** (el restaurante u otro de los guardados en Ajustes), o se copia o imprime.
- **Avisos:** un botón **💬 Enviar** por persona que abre WhatsApp con el **recordatorio** ya escrito: día y hora, lugar con enlace al mapa, su menú, sus notas, el precio y su enlace para cambiarlo. Se marca quién lo tiene enviado; se puede empezar otra ronda.
- **Ajustes:** título, texto, precio y qué incluye, lugar y dirección, fecha y hora de la comida, **cierre automático** de la lista, **cuenta atrás** (al cierre o a la comida), permitir o no «fuera de lista», pedir o no alergias, mostrar quién se ha apuntado, **contactos para la comanda**, **Telegram** (aviso de cada alta, cambio o baja, y copia nocturna), **copia de seguridad** (.zip) y **empezar de cero** para la próxima comida.

> **Sobre WhatsApp:** una web no puede mandar mensajes sola (eso requiere la API de WhatsApp Business, de pago). Los botones 💬 abren el chat de esa persona con el texto escrito y solo hay que pulsar enviar.

---

## 🐳 Instalación con Docker / Portainer (recomendada)

**Con Portainer:** *Stacks → Add stack → Web editor*, pega [`docker-compose.portainer.yml`](docker-compose.portainer.yml), cambia lo marcado con `<-- CAMBIA` (el **dominio** y, si hace falta, el puerto) y *Deploy the stack*. La imagen se construye directamente desde GitHub (`pull_policy: build`), los datos van al volumen `gestion-menu-datos` y la web queda en el puerto **8520**. La contraseña de admin va en *Environment variables* (`MENU_ADMIN_PASSWORD`); si no la pones, se genera y sale en el registro del contenedor `gestion-menu`. Después: proxy en el NPM a `IP:8520` y entrar **por el dominio** (con `MENU_COOKIE_SECURE=1` el login por `http://IP:puerto` falla). Para actualizar, si Portainer no coge lo nuevo: borra la imagen `gestion-menu:local` y vuelve a desplegar el stack.

**Con `git clone` + `.env`:**
```bash
git clone https://github.com/hombrelobo2/gestion_menu menu && cd menu
cp .env.example .env && nano .env               # dominio, puerto, contraseña…
bash deploy/docker-actualizar.sh                # construye y arranca
docker compose logs web | grep contraseña      # si no pusiste contraseña de admin
```

Dos contenedores con la misma imagen: **`web`** (la app, gunicorn) y **`copia`** (la copia nocturna por Telegram). Si Docker va dentro de un LXC de Proxmox: `pct set <id> --features nesting=1,keyctl=1`.

## 🚀 Instalación con systemd (alternativa)

En un LXC Debian 12/13 (puede ser el mismo que CestaOLA y Amigo Invidente: usa el puerto **8002** y su propio usuario, servicio y carpetas). Como root:

```bash
apt update && apt install -y git
git clone https://github.com/hombrelobo2/gestion_menu /opt/menu
bash /opt/menu/deploy/install.sh          # otro puerto:  PUERTO=8003 bash /opt/menu/deploy/install.sh
```

Luego `MENU_BASE_URL` y `MENU_COOKIE_SECURE=1` en `/etc/menu/menu.env` y `systemctl restart menu`. Actualizar: `bash /opt/menu/deploy/actualizar.sh`. Pasar a Docker en la misma máquina: `bash deploy/docker-migrar.sh`.

## Puertos y variables

| Variable | Dónde | Por defecto | Para qué |
|---|---|---|---|
| `PUERTO` | `.env` | `8520` | Puerto de la máquina → 8000 del contenedor (en Portainer, el `8520:8000` del compose). Con systemd: **8002** |
| `DATOS` | `.env` | `./datos` | Carpeta de la máquina montada en `/data` (Portainer: volumen `gestion-menu-datos`; systemd: `/var/lib/menu`) |
| `PUID` / `PGID` | `.env` / compose | `1000` | Usuario y grupo con los que corre la app (no corre como root) |
| `TZ` | `.env` / compose | `Europe/Madrid` | Zona horaria (cierre automático, cuenta atrás, copia) |
| `MENU_COPIA_HORA` | `.env` / compose | `03:20` | Hora de la copia nocturna por Telegram (si está activada en Ajustes) |
| `MENU_ADMIN_PASSWORD` | `.env` / variables de Portainer | se genera | Contraseña de `/admin`; la generada se guarda en `/data/.admin_password` y sale en el registro |
| `MENU_SECRET_KEY` | `.env` | se genera | Firma de sesiones; la generada se guarda en `/data/.secret_key` |
| `MENU_BASE_URL` | `.env` / compose | — | Dominio público: va en los enlaces personales y en los recordatorios de WhatsApp |
| `MENU_COOKIE_SECURE` | `.env` / compose | `1` | `1` con HTTPS; `0` solo para probar por `http://IP:puerto` |
| `MENU_DATA` | imagen | `/data` | Carpeta de datos dentro del contenedor |
| `MENU_COMMIT` | imagen (`GIT_COMMIT` al construir) | — | Commit que sale en el pie |

## 🧪 Desarrollo

```bash
pip install -r requirements.txt
MENU_ADMIN_PASSWORD=algo python3 wsgi.py     # http://127.0.0.1:8002 (modo prueba)
python3 tests/test_app.py                    # prueba de extremo a extremo
```

Python 3 + Flask + SQLite. Sin JS de terceros ni fuentes externas.

---

Code por Hombrelobo · Software libre bajo [GPL-3.0](LICENSE).
