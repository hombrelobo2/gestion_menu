# SPDX-License-Identifier: GPL-3.0-or-later
# Gestión Menú · Code por Hombrelobo
"""Exportar e importar todos los datos (la base de datos) en un .zip."""
import hashlib
import io
import os
import sqlite3
import tempfile
import zipfile
from datetime import datetime

from .db import ARCHIVO_BD, ruta_bd

TABLAS = {"ajustes", "personas", "platos"}


def exportar(data_dir):
    """Bytes de un .zip con una copia coherente de la base de datos (segura con la web en marcha)."""
    buf = io.BytesIO()
    with tempfile.TemporaryDirectory() as tmp:
        copia = os.path.join(tmp, ARCHIVO_BD)
        src = sqlite3.connect(ruta_bd(data_dir))
        dst = sqlite3.connect(copia)
        src.backup(dst)
        dst.close(); src.close()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(copia, ARCHIVO_BD)
            z.writestr("LEEME.txt", "Copia de Gestión Menú del " + datetime.now().strftime("%d/%m/%Y %H:%M")
                       + ".\nIncluye el menú, los comensales con su elección y los ajustes."
                       + "\nPara restaurarla: panel de admin > Ajustes > Importar copia.\n")
    return buf.getvalue()


def importar(data_dir, fichero):
    """Sustituye todos los datos por los del .zip. Antes guarda una copia automática. (ok, mensaje)"""
    try:
        z = zipfile.ZipFile(fichero)
    except zipfile.BadZipFile:
        return False, "El archivo no es un .zip válido."
    if ARCHIVO_BD not in z.namelist():
        return False, f"El .zip no contiene {ARCHIVO_BD}. ¿Es una copia exportada desde Gestión Menú?"

    with tempfile.TemporaryDirectory() as tmp:
        nueva = os.path.join(tmp, "nueva.db")
        with open(nueva, "wb") as f:
            f.write(z.read(ARCHIVO_BD))
        try:
            con = sqlite3.connect(nueva)
            tablas = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            integra = con.execute("PRAGMA integrity_check").fetchone()[0]
            n = con.execute("SELECT COUNT(*) FROM personas").fetchone()[0] if "personas" in tablas else 0
            con.close()
        except sqlite3.DatabaseError:
            return False, f"{ARCHIVO_BD} está dañada o no es una base de datos."
        if not {"ajustes", "personas"} <= tablas:
            return False, "La base de datos no es de Gestión Menú (faltan tablas)."
        if integra != "ok":
            return False, "La base de datos está dañada (integrity_check)."

        previa = guardar_previa(data_dir, "importar")

        src = sqlite3.connect(nueva)
        dst = sqlite3.connect(ruta_bd(data_dir))
        src.backup(dst)
        dst.close(); src.close()
    return True, (f"Copia importada: {n} comensales. Lo que había antes está guardado en el servidor "
                  f"en copias/{previa}.")


def guardar_previa(data_dir, motivo):
    """Copia automática en DATA_DIR/copias antes de importar o de empezar de cero. Devuelve el nombre."""
    dir_copias = os.path.join(data_dir, "copias")
    os.makedirs(dir_copias, exist_ok=True)
    nombre = f"antes-de-{motivo}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"
    with open(os.path.join(dir_copias, nombre), "wb") as f:
        f.write(exportar(data_dir))
    return nombre


def resumen(data_dir):
    con = sqlite3.connect(ruta_bd(data_dir))
    n = con.execute("SELECT COUNT(*) FROM personas WHERE estado='activo'").fetchone()[0]
    s = con.execute("SELECT COUNT(*) FROM platos").fetchone()[0]
    con.close()
    return n, s


def huella(data_dir):
    """Cambia si cambian los datos (para no mandar copias repetidas por Telegram)."""
    h = hashlib.sha256()
    con = sqlite3.connect(ruta_bd(data_dir))
    for linea in con.iterdump():
        if "telegram_" not in linea:
            h.update(linea.encode())
    con.close()
    return h.hexdigest()
