# SPDX-License-Identifier: GPL-3.0-or-later
# Gestión Menú · Code por Hombrelobo
"""Acceso a SQLite: esquema, ajustes y consultas comunes."""
import json
import os
import secrets
import sqlite3
from datetime import datetime

from flask import current_app, g

ARCHIVO_BD = "menu.db"

GRUPOS = (("primero", "Primeros", "1º"), ("segundo", "Segundos", "2º"), ("postre", "Postres", "Postre"))
NOMBRE_GRUPO = {k: n for k, n, _ in GRUPOS}
CORTO_GRUPO = {k: c for k, _, c in GRUPOS}

SCHEMA = """
CREATE TABLE IF NOT EXISTS ajustes (
    clave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS platos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    grupo TEXT NOT NULL CHECK (grupo IN ('primero', 'segundo', 'postre')),
    nombre TEXT NOT NULL,
    descripcion TEXT NOT NULL DEFAULT '',
    orden INTEGER NOT NULL DEFAULT 0,
    activo INTEGER NOT NULL DEFAULT 1        -- 0 = ya no se ofrece (se conserva para quien lo eligió)
);

CREATE TABLE IF NOT EXISTS personas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    token TEXT NOT NULL UNIQUE,              -- enlace personal /yo/<token>
    telefono TEXT NOT NULL DEFAULT '',
    primero_id INTEGER REFERENCES platos(id) ON DELETE SET NULL,
    segundo_id INTEGER REFERENCES platos(id) ON DELETE SET NULL,
    postre_id INTEGER REFERENCES platos(id) ON DELETE SET NULL,
    fuera_lista INTEGER NOT NULL DEFAULT 0,  -- 1 = pide algo fuera de la elección normal (dos primeros...)
    fuera_texto TEXT NOT NULL DEFAULT '',    -- qué pide exactamente
    notas TEXT NOT NULL DEFAULT '',          -- alergias, intolerancias...
    estado TEXT NOT NULL DEFAULT 'activo' CHECK (estado IN ('activo', 'anulado')),
    recordado TEXT,                          -- cuándo se le mandó el recordatorio por WhatsApp
    creado TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    modificado TEXT
);
"""

DEFAULTS = {
    "titulo": "Comida de Navidad",
    "texto": "Apúntate a la comida y elige tu menú: un primero, un segundo y un postre. "
             "Si quieres otra combinación (dos primeros, dos segundos...), marca «Menú fuera de lista».",
    "precio": "35 €",
    "precio_incluye": "Bebida, pan y café incluidos.",
    "fecha_comida": "",            # texto libre: «viernes 19 de diciembre a las 14:00»
    "comida_dt": "",               # AAAA-MM-DDTHH:MM (cuenta atrás y recordatorio)
    "lugar": "",                   # «Restaurante El Puerto»
    "direccion": "",               # dirección o enlace de mapas
    "cuenta_atras": "no",          # no | cierre | comida
    "cierre_dt": "",
    "cierre_auto": "1",
    "estado": "abierta",           # abierta | cerrada
    "mostrar_apuntados": "1",
    "permitir_fuera_lista": "1",
    "pedir_notas": "1",
    "contactos": "[]",             # JSON [{nombre, tel}]: a quién se puede mandar la comanda por WhatsApp
    "comanda_enviada": "",         # «AAAA-MM-DD HH:MM|Nombre» de la última comanda enviada
    "telegram_token": "",
    "telegram_chats": "",
    "telegram_copia": "0",
    "telegram_copia_hash": "",
}


def ruta_bd(data_dir):
    return os.path.join(data_dir, ARCHIVO_BD)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(ruta_bd(current_app.config["DATA_DIR"]), timeout=15)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(app):
    os.makedirs(app.config["DATA_DIR"], exist_ok=True)
    # timeout: en Docker «web» y «copia» arrancan a la vez y los dos preparan la base de datos
    con = sqlite3.connect(ruta_bd(app.config["DATA_DIR"]), timeout=15)
    con.execute("PRAGMA journal_mode = WAL")
    con.executescript(SCHEMA)
    # Migraciones de versiones anteriores (ALTER TABLE si falta la columna)
    cols = {r[1] for r in con.execute("PRAGMA table_info(personas)")}
    for col, tipo in (("notas", "TEXT NOT NULL DEFAULT ''"), ("recordado", "TEXT"), ("modificado", "TEXT")):
        if col not in cols:
            con.execute(f"ALTER TABLE personas ADD COLUMN {col} {tipo}")
    for k, v in DEFAULTS.items():
        con.execute("INSERT OR IGNORE INTO ajustes (clave, valor) VALUES (?, ?)", (k, v))
    con.commit()
    con.close()


DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
         "octubre", "noviembre", "diciembre"]


def fecha_hora(texto):
    try:
        return datetime.strptime(texto or "", "%Y-%m-%dT%H:%M")
    except ValueError:
        return None


def fecha_bonita(d):
    """datetime -> 'miércoles 23 de diciembre, 14:30'"""
    return f"{DIAS[d.weekday()]} {d.day} de {MESES[d.month - 1]}, {d:%H:%M}"


def ajustes():
    rows = get_db().execute("SELECT clave, valor FROM ajustes").fetchall()
    a = dict(DEFAULTS)
    a.update({r["clave"]: r["valor"] for r in rows})
    ahora = datetime.now()
    cierre, comida = fecha_hora(a["cierre_dt"]), fecha_hora(a["comida_dt"])
    a["cerrada_auto"] = bool(a["estado"] == "abierta" and a["cierre_auto"] == "1" and cierre and ahora >= cierre)
    a["abierta"] = a["estado"] == "abierta" and not a["cerrada_auto"]
    a["cierre_txt"] = fecha_bonita(cierre) if cierre else ""
    # Lo que se enseña como «cuándo»: el texto libre o, si no hay, la fecha de la cuenta atrás
    a["cuando"] = a["fecha_comida"] or (fecha_bonita(comida) if comida else "")
    for k in ("mostrar_apuntados", "permitir_fuera_lista", "pedir_notas"):
        a[k] = a[k] == "1"
    a["mapa"] = enlace_mapa(a["direccion"])
    try:
        a["lista_contactos"] = [c for c in json.loads(a["contactos"] or "[]") if c.get("nombre") and c.get("tel")]
    except (ValueError, AttributeError):
        a["lista_contactos"] = []
    a["cuenta"] = None
    objetivo = {"cierre": cierre, "comida": comida}.get(a["cuenta_atras"])
    if objetivo:
        a["cuenta"] = {
            "tipo": a["cuenta_atras"],
            "restante": max(0, int((objetivo - ahora).total_seconds())),
            "texto": "para cerrar la lista" if a["cuenta_atras"] == "cierre" else "para la comida",
            "fin": "¡Lista cerrada!" if a["cuenta_atras"] == "cierre" else "¡Hoy es la comida! 🍽️",
            "cuando": fecha_bonita(objetivo),
        }
    return a


def enlace_mapa(direccion):
    """Un enlace que se puede pulsar: el que hayan puesto o uno de búsqueda en Google Maps."""
    from urllib.parse import quote_plus
    d = (direccion or "").strip()
    if not d:
        return ""
    if d.startswith(("http://", "https://")):
        return d
    return "https://www.google.com/maps/search/?api=1&query=" + quote_plus(d, safe=",")


def guardar_ajuste(clave, valor):
    get_db().execute(
        "INSERT INTO ajustes (clave, valor) VALUES (?, ?) "
        "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
        (clave, str(valor)),
    )


def nuevo_token():
    # Solo letras y números: WhatsApp a veces corta los enlaces en «_» o «-»
    return secrets.token_hex(12)


def persona_por_token(token):
    if not token:
        return None
    return get_db().execute("SELECT * FROM personas WHERE token = ?", (token,)).fetchone()


def platos(solo_activos=False):
    sql = "SELECT * FROM platos" + (" WHERE activo = 1" if solo_activos else "") + " ORDER BY orden, id"
    return get_db().execute(sql).fetchall()


def platos_por_grupo(solo_activos=True):
    por = {k: [] for k, _, _ in GRUPOS}
    for p in platos(solo_activos):
        por[p["grupo"]].append(p)
    return por


def plato(pid):
    if not pid:
        return None
    return get_db().execute("SELECT * FROM platos WHERE id = ?", (pid,)).fetchone()


CONSULTA_COMENSALES = """
SELECT p.*, a.nombre AS primero, b.nombre AS segundo, c.nombre AS postre
FROM personas p
LEFT JOIN platos a ON a.id = p.primero_id
LEFT JOIN platos b ON b.id = p.segundo_id
LEFT JOIN platos c ON c.id = p.postre_id
"""


def comensales(estado=None):
    sql = CONSULTA_COMENSALES + (" WHERE p.estado = ?" if estado else "") + " ORDER BY p.nombre COLLATE NOCASE"
    return get_db().execute(sql, (estado,) if estado else ()).fetchall()


def comensal(pid):
    return get_db().execute(CONSULTA_COMENSALES + " WHERE p.id = ?", (pid,)).fetchone()


def resumen():
    """Recuento por plato de los comensales activos (para el restaurante)."""
    db = get_db()
    por = {k: [] for k, _, _ in GRUPOS}
    for p in platos():
        quien = [r["nombre"] for r in db.execute(
            f"SELECT nombre FROM personas WHERE estado='activo' AND {p['grupo']}_id = ? ORDER BY nombre COLLATE NOCASE",
            (p["id"],))]
        n = len(quien)
        if n or p["activo"]:
            por[p["grupo"]].append({"nombre": p["nombre"], "n": n, "activo": p["activo"], "quien": quien})
    sin = {k: db.execute(f"SELECT COUNT(*) FROM personas WHERE estado='activo' AND {k}_id IS NULL").fetchone()[0]
           for k, _, _ in GRUPOS}
    total = db.execute("SELECT COUNT(*) FROM personas WHERE estado='activo'").fetchone()[0]
    fuera = db.execute("SELECT nombre, fuera_texto FROM personas WHERE estado='activo' AND fuera_lista=1 "
                       "ORDER BY nombre COLLATE NOCASE").fetchall()
    notas = db.execute("SELECT nombre, notas FROM personas WHERE estado='activo' AND notas != '' "
                       "ORDER BY nombre COLLATE NOCASE").fetchall()
    return {"por": por, "sin": sin, "total": total, "fuera": fuera, "notas": notas}


def texto_menu(c, corto=False):
    """La elección de un comensal en una línea: '1º Ensalada · 2º Merluza · Postre Flan'."""
    partes = []
    for k, nombre, cort in GRUPOS:
        if c[k]:
            partes.append(f"{cort} {c[k]}" if corto else f"{nombre[:-1]}: {c[k]}")
    if c["fuera_lista"]:
        partes.append("Fuera de lista: " + (c["fuera_texto"] or "(sin detallar)"))
    return " · ".join(partes)


def nombre_corto(nombre):
    """'Ana García López' -> 'Ana G.' (para la lista pública de apuntados)."""
    partes = (nombre or "").split()
    if not partes:
        return ""
    return partes[0] + (f" {partes[1][0]}." if len(partes) > 1 else "")
