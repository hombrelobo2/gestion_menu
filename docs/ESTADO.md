# Gestión Menú · Estado del proyecto

Comensales de la comida de un grupo desde el móvil: la gente se apunta con nombre, apellidos y móvil y elige un plato de cada grupo (primeros, segundos, postres) o «menú fuera de lista»; los organizadores modifican o anulan, sacan el resumen para el restaurante y mandan recordatorios por WhatsApp con el día y el lugar.

- **Repo:** https://github.com/hombrelobo2/gestion_menu (rama `main`, **público**, GPL-3.0, «Code por Hombrelobo»)
- **Origen:** fork de Amigo Invidente 1.3.0 (`43bdb76`), que a su vez viene de CestaOLA: misma estética, CSRF, cookie de persona, cuenta atrás, cierre automático, Telegram, copias, empezar de cero y Docker.
- **Versión actual:** 1.2.0

---

## Despliegue

Previsto en **Portainer** (host Docker 192.168.1.5) con `docker-compose.portainer.yml`; también se puede con systemd (`deploy/install.sh`) en el LXC 114.

### Puertos en uso

| Máquina | Puerto | Qué |
|---|---|---|
| Host Docker 192.168.1.5 | 8000 | ocupado (otro servicio previo) |
| Host Docker 192.168.1.5 | 8500 | CestaOLA (Docker) |
| Host Docker 192.168.1.5 | 8510 | Amigo Invidente (Docker) |
| Host Docker 192.168.1.5 | **8520** | **Gestión Menú (Docker)** → 8000 dentro del contenedor |
| LXC 114 (192.168.1.14) | 8000 | CestaOLA (systemd) |
| LXC 114 (192.168.1.14) | 8001 | Amigo Invidente (systemd) |
| LXC 114 (192.168.1.14) | **8002** | **Gestión Menú (systemd)** |
| LXC 114 (192.168.1.14) | 8080 / 8443 | Home Dojo |

### Variables

| Variable | Por defecto | Para qué |
|---|---|---|
| `PUERTO` | 8520 (Docker) / 8002 (systemd) | Puerto de la máquina |
| `DATOS` | `./datos` | Carpeta de datos (Portainer: volumen `gestion-menu-datos`; systemd: `/var/lib/menu`) |
| `PUID` / `PGID` | 1000 | Usuario de la app dentro del contenedor |
| `TZ` | Europe/Madrid | Zona horaria |
| `MENU_COPIA_HORA` | 03:20 | Copia nocturna (servicio `copia`, `menu/programador.py`; con systemd, `menu-copia.timer`) |
| `MENU_ADMIN_PASSWORD` | se genera en `/data/.admin_password` | Contraseña de `/admin` |
| `MENU_SECRET_KEY` | se genera en `/data/.secret_key` | Firma de sesiones |
| `MENU_BASE_URL` | — | Dominio público (enlaces de WhatsApp). **Pendiente: confirmar dominio** (el compose trae `https://menu.net2wolf.uk` como ejemplo) |
| `MENU_COOKIE_SECURE` | 1 | 0 solo para probar por IP |
| `MENU_DATA` | /data | Carpeta de datos dentro del contenedor |
| `MENU_COMMIT` | — | Commit del pie (`GIT_COMMIT` al construir) |

Nombres propios para no pisar a los hermanos: paquete `menu`, servicio/usuario `menu`, `/opt/menu`, `/var/lib/menu`, `/etc/menu/menu.env`, cookies `menu_persona` y `menu_sesion`, temporizador `menu-copia`, contenedores `gestion-menu` y `gestion-menu-copia`, imagen `gestion-menu:local`.

---

## Estructura

```
menu/__init__.py    create_app(): rutas públicas y de admin, elección de menú, WhatsApp, Telegram, reinicio
menu/db.py          esquema, migraciones, ajustes(), platos, comensales, resumen, enlace de mapa, fechas en español
menu/telegram.py    avisos (alta, cambio, baja), detectar chats, envío de la copia
menu/copias.py      exportar/importar .zip (la BD), copia previa, huella de cambios
menu/nocturna.py    copia nocturna por Telegram;  menu/programador.py: la lanza a su hora en Docker
menu/templates/     base, _cabecera, _eleccion (macro de elegir menú, con context), inicio, yo, error,
                    admin/{login, panel (comensales), comensal (modificar), menu (platos), comanda, recordatorios, ajustes}
menu/static/        estilo.css (familia CestaOLA, terracota de protagonista), app.js
deploy/, docker/, Dockerfile, docker-compose*.yml, .env.example    (como en Amigo Invidente)
tests/test_app.py   prueba de extremo a extremo
```

### Modelo de datos
- `ajustes`: título, texto, `precio`, `precio_incluye`, `fecha_comida` (texto libre opcional), `comida_dt`, `lugar`, `direccion` (dirección o enlace de mapas), `cuenta_atras` (no|cierre|comida), `cierre_dt`, `cierre_auto`, `estado` (abierta|cerrada), `mostrar_apuntados`, `permitir_fuera_lista`, `pedir_notas`, `contactos` (JSON `[{nombre, tel}]`, para la comanda), `comanda_enviada` (`fecha|nombre`), `telegram_*`.
- `platos(id, grupo primero|segundo|postre, nombre, descripcion, orden, activo)`.
- `personas(id, nombre, token, telefono, primero_id, segundo_id, postre_id, fuera_lista, fuera_texto, notas, estado activo|anulado, recordado, creado, modificado)`.

## Decisiones

- **Quién ha pedido cada plato** (1.2.0, Comensales, arriba de la lista, plegable y abierto): por grupos, cada plato con cuántos y los nombres completos de quien lo ha pedido (estilo «Paella — Paco, José»), más los «fuera de lista» con lo que piden. Solo apuntados. Sale de `D.resumen()`, que ahora lleva `quien` por plato.

- **WhatsApp según el plazo** (1.1.1): con la lista **abierta**, en Comensales está el 💬 para mandar a cada uno su enlace (para apuntarse o cambiar el menú) y los recordatorios de Avisos están desactivados (también en el servidor), con un aviso y la vista previa tal como saldrá. Con la lista **cerrada** es al revés: desaparece el 💬 de Comensales y se activan los recordatorios, que ya llevan el menú definitivo. La ficha de cada persona mantiene siempre «💬 Mandarle su menú» (para avisar a alguien a quien el organizador le ha cambiado el plato con la lista cerrada).

- **Comanda** (1.1.0, `/admin/comanda`, desde Menú y Comensales): totales por plato («5 × Paella»), los que no tienen plato de un grupo («1 × sin segundo de la lista, ver abajo»), fuera de lista y alergias; solo cuenta a los apuntados. Se manda por WhatsApp **al contacto elegido** de los guardados en *Ajustes → Contactos para la comanda* (restaurante, organizadores…) o a «Otro contacto» (se elige en WhatsApp). También copiar e imprimir/PDF (estilo de impresión sin barra ni botones). Queda anotado cuándo y a quién se mandó la última.

- **Elección:** sin «fuera de lista» hay que elegir uno de cada grupo que tenga platos. Con «fuera de lista» hay que explicarlo y los platos marcados son opcionales. Se comprueba en el servidor que cada plato es de su grupo.
- **Organizador:** puede modificar a cualquiera aunque la lista esté cerrada, elegir platos retirados y dejar grupos en «— Ninguno —».
- **Platos retirados:** dejan de ofrecerse; quien los tenía los conserva (y puede guardar sin cambiarlos). No se puede borrar un plato elegido por alguien.
- **Anular ≠ borrar:** anular saca a la persona de la comida y del resumen pero la conserva; borrar del todo solo tras anular. La persona puede borrarse y volver a apuntarse sola mientras la lista esté abierta.
- **Móvil compartido:** permitido; solo se rechaza la misma persona dos veces (mismo nombre y móvil).
- **Recordatorio:** el enlace personal va al final y en su propia línea, y los tokens son solo hexadecimales (lo aprendido en Amigo: WhatsApp cortaba los enlaces con `_` o `-`). El mapa: si la dirección no es un enlace, se hace uno de búsqueda de Google Maps.
- **Empezar de cero:** borra comensales; casillas (marcadas) para borrar también platos y fechas; mantiene título, precio, lugar, Telegram…; copia previa en `copias/`.
- **Docker:** contraseña y clave generadas de forma atómica (los dos contenedores arrancan a la vez), como en Amigo Invidente 1.3.0.

## Convenciones (las de la familia)

Todo en español; móvil primero; versión en `VERSION` y en cada commit («1.0.1: …»); migraciones con `ALTER TABLE` si falta columna; CSRF en todos los POST; **no cambiar las 5 primeras líneas de `deploy/actualizar.sh`**; antes de subir `python3 tests/test_app.py` y capturas a 390 px si cambia algo visual; commits como `hombrelobo2 <hombrelobo2@users.noreply.github.com>` con co-autoría de Claude.

## Pendiente / ideas

- Confirmar el dominio y ponerlo en `docker-compose.portainer.yml` y en el NPM.
- Precio distinto por persona (niños, menú especial) o cobro, como en CestaOLA (Bizum/en mano), si hiciera falta.

## Historial

| Versión | Cambio |
|---|---|
| 1.0.0 | Fork de Amigo Invidente: menú por grupos, elección con «fuera de lista», modificar/anular desde admin, resumen para el restaurante, recordatorios por WhatsApp con día y lugar, Docker (8520) y systemd (8002) |
| 1.1.0 | Comanda para el restaurante con totales por plato; envío por WhatsApp a un contacto guardado; imprimir |
| 1.1.1 | Botones de WhatsApp según el plazo: enlace personal con la lista abierta, recordatorios con la lista cerrada |
| 1.2.0 | Comensales: quién ha pedido cada plato |
