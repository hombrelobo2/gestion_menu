# SPDX-License-Identifier: GPL-3.0-or-later
# Gestión Menú · Code por Hombrelobo
"""Gestión Menú: comensales y elección de menú para la comida de un grupo, desde el móvil."""
import csv
import hmac
import io
import json
import os
import re
import secrets
from datetime import datetime
from functools import wraps
from urllib.parse import quote, unquote

from flask import (Flask, Response, abort, flash, g, make_response, redirect,
                   render_template, request, session, url_for)

from . import copias
from . import db as D
from . import telegram

COOKIE = "menu_persona"
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "https://github.com/hombrelobo2/gestion_menu"
FRASE_REINICIO = "EMPEZAR DE CERO"


def version():
    """('1.0.0', '04241ac'). Lee VERSION y el commit desde .git sin ejecutar git
    (el servicio corre con otro usuario y git se negaría por 'dubious ownership')."""
    try:
        num = open(os.path.join(RAIZ, "VERSION")).read().strip()
    except OSError:
        num = "?"
    commit = ""
    try:
        git = os.path.join(RAIZ, ".git")
        head = open(os.path.join(git, "HEAD")).read().strip()
        if head.startswith("ref: "):
            ref = head[5:]
            ruta = os.path.join(git, ref)
            if os.path.exists(ruta):
                commit = open(ruta).read().strip()
            else:
                for linea in open(os.path.join(git, "packed-refs")):
                    if linea.strip().endswith(" " + ref):
                        commit = linea.split()[0]
        else:
            commit = head
    except OSError:
        commit = os.environ.get("MENU_COMMIT", "")   # en Docker no hay .git: lo pasa la imagen
    return num, commit[:7]


def telefono_wa(tel):
    """'600 11 22 33' / '+34 600...' / '0034...' -> '34600112233' (formato de wa.me). '' si no vale."""
    d = re.sub(r"\D", "", tel or "")
    if d.startswith("00"):
        d = d[2:]
    if len(d) == 9 and d[0] in "6789":      # número español sin prefijo
        d = "34" + d
    return d if 10 <= len(d) <= 15 else ""


def limpiar_telefono(tel):
    return " ".join((tel or "").split())[:20]


def limpiar_nombre(nombre):
    return " ".join((nombre or "").split())[:60]


def limpiar_texto(texto, limite=400):
    lineas = [" ".join(l.split()) for l in (texto or "").replace("\r", "").split("\n")]
    return "\n".join(l for l in lineas if l)[:limite]


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        DATA_DIR=os.environ.get("MENU_DATA", os.path.join(os.getcwd(), "data")),
        SECRET_KEY=os.environ.get("MENU_SECRET_KEY") or secrets.token_hex(32),
        ADMIN_PASSWORD=os.environ.get("MENU_ADMIN_PASSWORD", ""),
        BASE_URL=os.environ.get("MENU_BASE_URL", "").rstrip("/"),
        MAX_CONTENT_LENGTH=25 * 1024 * 1024,
        SESSION_COOKIE_NAME="menu_sesion",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("MENU_COOKIE_SECURE", "1") == "1",
    )
    if test_config:
        app.config.update(test_config)

    # Detrás de un proxy inverso (Nginx Proxy Manager, Cloudflare...)
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    D.init_db(app)
    app.teardown_appcontext(D.close_db)
    app.config["VERSION"], app.config["COMMIT"] = version()
    app.jinja_env.globals.update(version=app.config["VERSION"], commit=app.config["COMMIT"], repo=REPO,
                                 nombre_corto=D.nombre_corto, GRUPOS=D.GRUPOS, texto_menu=D.texto_menu,
                                 telefono_wa=telefono_wa)
    app.jinja_env.filters["fecha"] = lambda t: (f"{t[8:10]}/{t[5:7]}/{t[:4]} {t[11:16]}".strip()
                                                if t and len(t) >= 10 and t[4] == "-" else (t or ""))

    # ---------------------------------------------------------------- utilidades
    def csrf_token():
        if "_csrf" not in session:
            session["_csrf"] = secrets.token_urlsafe(24)
        return session["_csrf"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def comprobar_csrf():
        if request.method == "POST":
            enviado = request.form.get("_csrf", "")
            if not enviado or not hmac.compare_digest(enviado, session.get("_csrf", "")):
                abort(400, "La sesión ha caducado. Vuelve atrás, recarga la página e inténtalo de nuevo.")

    @app.after_request
    def sin_cache(resp):
        if request.endpoint == "yo" or (request.endpoint or "").startswith("admin"):
            resp.headers["Cache-Control"] = "no-store, max-age=0"
            resp.headers["Referrer-Policy"] = "no-referrer"
        return resp

    def aj():
        if "aj" not in g:
            g.aj = D.ajustes()
        return g.aj

    @app.context_processor
    def comunes():
        return {"aj": aj(), "es_admin": session.get("admin", False)}

    def url_externa(endpoint, **kw):
        if app.config["BASE_URL"]:
            return app.config["BASE_URL"] + url_for(endpoint, **kw)
        return url_for(endpoint, _external=True, **kw)

    def pila(nombre):
        return (nombre or "").split()[0] if nombre else ""

    def wa(num, lineas):
        return f"https://wa.me/{num}?text={quote(chr(10).join(lineas))}" if num else \
               f"https://wa.me/?text={quote(chr(10).join(lineas))}"

    def wa_enlace_personal(p):
        """WhatsApp con el enlace personal (para quien lo ha perdido)."""
        num = telefono_wa(p["telefono"])
        if not num:
            return ""
        return wa(num, [f"Hola {pila(p['nombre'])} 👋",
                        f"Estás apuntado/a a *{aj()['titulo']}* 🍽️",
                        "Tu enlace para ver o cambiar tu menú:",
                        url_externa("yo", token=p["token"])])

    def wa_recordatorio(c, como_cerrada=False):
        """El recordatorio: día, lugar, su menú y el enlace para cambiarlo. El enlace va solo en su línea."""
        num = telefono_wa(c["telefono"])
        if not num:
            return ""
        a = aj()
        lineas = [f"Hola {pila(c['nombre'])} 👋", f"Te recordamos la *{a['titulo']}* 🍽️"]
        if a["cuando"]:
            lineas.append(f"📅 {a['cuando']}")
        if a["lugar"]:
            lineas.append(f"📍 {a['lugar']}")
        if a["mapa"]:
            lineas.append(a["mapa"])
        menu = D.texto_menu(c, corto=True)
        if menu:
            lineas.append(f"🍴 Tu menú: {menu}")
        if c["notas"]:
            lineas.append(f"⚠️ Tus notas: {c['notas']}")
        if a["precio"]:
            lineas.append(f"💶 {a['precio']}")
        lineas += ["", "Para ver o cambiar tu menú:" if a["abierta"] and not como_cerrada else "Tu menú:",
                   url_externa("yo", token=c["token"])]
        return wa(num, lineas)

    def val_de(c=None, form=None):
        """Valores para rellenar el bloque de elegir menú: del formulario enviado (si hubo error) o de la persona."""
        if form:
            return {**{k: form.get(k, type=int) or 0 for k, _, _ in D.GRUPOS},
                    "fuera_lista": bool(form.get("fuera_lista")), "fuera_texto": form.get("fuera_texto", ""),
                    "notas": form.get("notas", "")}
        if c:
            return {**{k: c[f"{k}_id"] or 0 for k, _, _ in D.GRUPOS},
                    "fuera_lista": bool(c["fuera_lista"]), "fuera_texto": c["fuera_texto"], "notas": c["notas"]}
        return {"primero": 0, "segundo": 0, "postre": 0, "fuera_lista": False, "fuera_texto": "", "notas": ""}

    app.jinja_env.globals.update(wa_enlace_personal=wa_enlace_personal, url_externa=url_externa, val_de=val_de)

    def solo_admin(f):
        @wraps(f)
        def w(*a, **kw):
            if not session.get("admin"):
                return redirect(url_for("admin_login", siguiente=request.path))
            return f(*a, **kw)
        return w

    def recordar_persona(resp, token, sustituir):
        """El móvil recuerda a quién pertenece.
        - Nunca en el móvil de un organizador con sesión abierta: abre enlaces de otros a diario.
        - Al abrir un enlace no se pisa a quien ya estaba recordado (enlaces reenviados).
        - Al apuntarse (sustituir=True) sí: quien se apunta en ese móvil es esa persona."""
        if session.get("admin"):
            return
        if not sustituir and D.persona_por_token(request.cookies.get(COOKIE)):
            return
        resp.set_cookie(COOKIE, token, max_age=3600 * 24 * 400, httponly=True, samesite="Lax",
                        secure=app.config["SESSION_COOKIE_SECURE"])

    def ya_apuntada(nombre, telefono, salvo_id=None):
        """Misma persona dos veces (mismo nombre y mismo móvil). Varias personas SÍ pueden compartir móvil."""
        num = telefono_wa(telefono)
        return next((p for p in D.comensales() if p["id"] != salvo_id and num and telefono_wa(p["telefono"]) == num
                     and p["nombre"].casefold() == nombre.casefold()), None)

    def leer_eleccion(form, actual=None, admin=False):
        """Elección del formulario -> (dict, error).
        Normal: un plato de cada grupo (de los grupos que tengan platos).
        Fuera de lista: hay que explicar qué quiere; los platos marcados son opcionales.
        Se aceptan platos retirados si ya los tenía elegidos (o si lo cambia un organizador).
        El organizador puede dejar grupos sin plato («— Ninguno —»)."""
        por = D.platos_por_grupo(solo_activos=False)
        fuera = bool(form.get("fuera_lista")) and (aj()["permitir_fuera_lista"] or admin or
                                                  bool(actual and actual["fuera_lista"]))
        datos = {"fuera_lista": 1 if fuera else 0,
                 "fuera_texto": limpiar_texto(form.get("fuera_texto"), 300) if fuera else "",
                 "notas": limpiar_texto(form.get("notas"), 300)}
        for k, nombre, _ in D.GRUPOS:
            validos = {p["id"] for p in por[k] if p["activo"] or admin or (actual and actual[f"{k}_id"] == p["id"])}
            pid = form.get(k, type=int)
            if pid and pid not in validos:
                return None, "Ese plato ya no está en el menú. Elige otro."
            hay = any(p["activo"] for p in por[k])
            if not pid and hay and not fuera and not admin:     # el organizador puede dejar un grupo vacío
                return None, f"Elige un plato de «{nombre}» (o marca «Menú fuera de lista» y explica qué quieres)."
            datos[f"{k}_id"] = pid or None
        if fuera and not datos["fuera_texto"]:
            return None, "Con «Menú fuera de lista» explica qué quieres (por ejemplo: dos primeros, ensalada y croquetas)."
        return datos, None

    def guardar_eleccion(pid, datos):
        D.get_db().execute(
            "UPDATE personas SET primero_id=?, segundo_id=?, postre_id=?, fuera_lista=?, fuera_texto=?, notas=?, "
            "modificado=? WHERE id=?",
            (datos["primero_id"], datos["segundo_id"], datos["postre_id"], datos["fuera_lista"], datos["fuera_texto"],
             datos["notas"], datetime.now().strftime("%Y-%m-%d %H:%M"), pid))

    def total_activos():
        return D.get_db().execute("SELECT COUNT(*) FROM personas WHERE estado='activo'").fetchone()[0]

    def avisar(c, cambio=False):
        a = aj()
        telegram.enviar_en_segundo_plano(
            a["telegram_token"], a["telegram_chats"],
            telegram.mensaje_alta(a, c["nombre"], c["telefono"], D.texto_menu(c, corto=True), total_activos(),
                                  url_externa("admin"), cambio=cambio))

    # ---------------------------------------------------------------- público
    @app.get("/")
    def inicio():
        persona = D.persona_por_token(request.cookies.get(COOKIE))
        if persona:
            persona = D.comensal(persona["id"])
        return render_template("inicio.html", persona=persona, apuntados=D.comensales("activo"),
                               carta=D.platos_por_grupo(), formulario={})

    @app.post("/apuntarse")
    def apuntarse():
        a = aj()
        if not a["abierta"]:
            flash("La lista está cerrada. Habla con un organizador.", "error")
            return redirect(url_for("inicio"))
        if request.form.get("web"):          # trampa para bots
            return redirect(url_for("inicio"))
        nombre = limpiar_nombre(request.form.get("nombre"))
        telefono = limpiar_telefono(request.form.get("telefono"))

        def otra_vez(msg):
            flash(msg, "error")
            persona = D.persona_por_token(request.cookies.get(COOKIE))
            return render_template("inicio.html", persona=D.comensal(persona["id"]) if persona else None,
                                   apuntados=D.comensales("activo"), carta=D.platos_por_grupo(),
                                   formulario=request.form, otra=True), 400

        if len(nombre.split()) < 2 or len(nombre) < 4:
            return otra_vez("Escribe tu nombre y apellidos.")
        if not telefono_wa(telefono):
            return otra_vez("Escribe tu móvil: por WhatsApp te llegará el recordatorio con el día y el sitio.")
        if ya_apuntada(nombre, telefono):
            return otra_vez(f"{nombre} ya está apuntado/a con ese móvil. Abre tu enlace para cambiar el menú, "
                            "o pide a un organizador que te lo reenvíe.")
        datos, error = leer_eleccion(request.form)
        if error:
            return otra_vez(error)
        db = D.get_db()
        token = D.nuevo_token()
        cur = db.execute("INSERT INTO personas (nombre, token, telefono) VALUES (?, ?, ?)", (nombre, token, telefono))
        guardar_eleccion(cur.lastrowid, datos)
        db.execute("UPDATE personas SET modificado=NULL WHERE id=?", (cur.lastrowid,))
        db.commit()
        avisar(D.comensal(cur.lastrowid))
        resp = make_response(redirect(url_for("yo", token=token, nuevo=1)))
        recordar_persona(resp, token, sustituir=True)
        return resp

    @app.get("/yo/<token>")
    def yo(token):
        persona = D.persona_por_token(token)
        if not persona:
            abort(404, "Este enlace no corresponde a ningún comensal.")
        resp = make_response(render_template(
            "yo.html", persona=D.comensal(persona["id"]), enlace=url_externa("yo", token=token),
            carta=D.platos_por_grupo(solo_activos=False), nuevo=request.args.get("nuevo") == "1",
            editar=request.args.get("editar") == "1"))
        recordar_persona(resp, token, sustituir=False)
        return resp

    @app.post("/yo/<token>/cambiar")
    def yo_cambiar(token):
        persona = D.persona_por_token(token)
        if not persona:
            abort(404)
        if not aj()["abierta"] or persona["estado"] != "activo":
            flash("La lista está cerrada: para cambiar tu menú habla con un organizador.", "error")
            return redirect(url_for("yo", token=token))
        datos, error = leer_eleccion(request.form, actual=persona)
        if error:
            flash(error, "error")
            return redirect(url_for("yo", token=token, editar=1) + "#cambiar")
        guardar_eleccion(persona["id"], datos)
        D.get_db().commit()
        avisar(D.comensal(persona["id"]), cambio=True)
        flash("Menú cambiado ✓", "ok")
        return redirect(url_for("yo", token=token))

    @app.post("/yo/<token>/anular")
    def yo_anular(token):
        persona = D.persona_por_token(token)
        if not persona:
            abort(404)
        if not aj()["abierta"]:
            flash("La lista ya está cerrada: para borrarte habla con un organizador.", "error")
            return redirect(url_for("yo", token=token))
        D.get_db().execute("UPDATE personas SET estado='anulado', modificado=? WHERE id=?",
                           (datetime.now().strftime("%Y-%m-%d %H:%M"), persona["id"]))
        D.get_db().commit()
        a = aj()
        telegram.enviar_en_segundo_plano(a["telegram_token"], a["telegram_chats"],
                                         f"❌ <b>{telegram.html.escape(persona['nombre'])}</b> ya no viene a "
                                         f"{telegram.html.escape(a['titulo'])}. Sois {total_activos()}.")
        flash("Te has borrado de la comida. Si cambias de idea, puedes volver a apuntarte desde aquí.", "ok")
        return redirect(url_for("yo", token=token))

    @app.post("/yo/<token>/reactivar")
    def yo_reactivar(token):
        persona = D.persona_por_token(token)
        if not persona:
            abort(404)
        if not aj()["abierta"]:
            flash("La lista ya está cerrada: habla con un organizador.", "error")
        else:
            D.get_db().execute("UPDATE personas SET estado='activo', modificado=? WHERE id=?",
                               (datetime.now().strftime("%Y-%m-%d %H:%M"), persona["id"]))
            D.get_db().commit()
            avisar(D.comensal(persona["id"]))
            flash("¡Vuelves a estar apuntado/a! Revisa tu menú.", "ok")
        return redirect(url_for("yo", token=token))

    @app.get("/olvidar")
    def olvidar():
        resp = make_response(redirect(url_for("inicio")))
        resp.delete_cookie(COOKIE)
        return resp

    # ---------------------------------------------------------------- admin
    @app.route("/admin/login", methods=["GET", "POST"])
    def admin_login():
        if request.method == "POST":
            clave = app.config["ADMIN_PASSWORD"]
            dada = request.form.get("clave", "")
            if clave and hmac.compare_digest(dada.encode(), clave.encode()):
                session.clear()
                session["admin"] = True
                session.permanent = True
                sig = request.args.get("siguiente", "")
                return redirect(sig if sig.startswith("/admin") else url_for("admin"))
            flash("Contraseña incorrecta." if clave else
                  "No hay contraseña de administración configurada (MENU_ADMIN_PASSWORD).", "error")
        return render_template("admin/login.html")

    @app.get("/admin/salir")
    def admin_salir():
        session.clear()
        resp = make_response(redirect(url_for("inicio")))
        resp.delete_cookie(COOKIE)          # olvida también a quién «era» este móvil
        return resp

    def compartidos(personas):
        """{id: [nombres con los que comparte móvil]}"""
        por_num = {}
        for p in personas:
            if telefono_wa(p["telefono"]):
                por_num.setdefault(telefono_wa(p["telefono"]), []).append(p)
        return {p["id"]: [o["nombre"] for o in grupo if o["id"] != p["id"]]
                for grupo in por_num.values() if len(grupo) > 1 for p in grupo}

    @app.get("/admin")
    @solo_admin
    def admin():
        todos = D.comensales()
        vistos, repetidos = {}, set()
        for p in todos:
            k = p["nombre"].casefold()
            if k in vistos:
                repetidos.add(k)
            vistos[k] = True
        filtro = request.args.get("ver", "activo")
        lista = [p for p in todos if filtro == "todos" or p["estado"] == filtro]
        return render_template("admin/panel.html", comensales=lista, filtro=filtro, repetidos=repetidos,
                               resumen=D.resumen(),
                               compartido=compartidos(todos), carta=D.platos_por_grupo(solo_activos=False),
                               activos=sum(1 for p in todos if p["estado"] == "activo"),
                               anulados=sum(1 for p in todos if p["estado"] == "anulado"),
                               fuera=sum(1 for p in todos if p["estado"] == "activo" and p["fuera_lista"]),
                               con_notas=sum(1 for p in todos if p["estado"] == "activo" and p["notas"]))

    @app.post("/admin/estado")
    @solo_admin
    def admin_estado():
        valor = "cerrada" if request.form.get("valor") == "cerrada" else "abierta"
        D.guardar_ajuste("estado", valor)
        if valor == "abierta" and aj()["cerrada_auto"]:
            D.guardar_ajuste("cierre_auto", "0")     # reabrir a mano gana al cierre automático
            flash("Se ha desactivado el cierre automático (la hora de cierre ya había pasado).", "info")
        D.get_db().commit()
        flash("Lista " + ("cerrada: ya no se puede apuntar nadie ni cambiar el menú." if valor == "cerrada"
                          else "abierta."), "ok")
        return redirect(request.form.get("volver") or url_for("admin"))

    @app.post("/admin/alta")
    @solo_admin
    def admin_alta():
        """Alta manual (alguien que no usa la web). Se puede aunque la lista esté cerrada."""
        nombre = limpiar_nombre(request.form.get("nombre"))
        telefono = limpiar_telefono(request.form.get("telefono"))
        if len(nombre) < 2:
            flash("Escribe al menos el nombre.", "error")
            return redirect(url_for("admin") + "#alta")
        if ya_apuntada(nombre, telefono):
            flash(f"{nombre} ya está apuntado/a con ese móvil.", "error")
            return redirect(url_for("admin") + "#alta")
        datos, error = leer_eleccion(request.form, admin=True)
        if error:
            flash(error, "error")
            return redirect(url_for("admin") + "#alta")
        cur = D.get_db().execute("INSERT INTO personas (nombre, token, telefono) VALUES (?, ?, ?)",
                                 (nombre, D.nuevo_token(), telefono))
        guardar_eleccion(cur.lastrowid, datos)
        D.get_db().execute("UPDATE personas SET modificado=NULL WHERE id=?", (cur.lastrowid,))
        D.get_db().commit()
        flash(f"{nombre} apuntado/a." + ("" if telefono_wa(telefono) else
              " Sin móvil válido: no se le podrá mandar el recordatorio."), "ok")
        return redirect(url_for("admin") + "#comensales")

    @app.route("/admin/comensal/<int:pid>", methods=["GET", "POST"])
    @solo_admin
    def admin_comensal(pid):
        """Modificar a alguien: nombre, móvil, menú, notas; anularlo, recuperarlo o borrarlo."""
        db = D.get_db()
        c = D.comensal(pid)
        if not c:
            abort(404)
        if request.method == "POST":
            accion = request.form.get("accion")
            ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
            if accion == "anular":
                db.execute("UPDATE personas SET estado='anulado', modificado=? WHERE id=?", (ahora, pid))
                flash(f"{c['nombre']} anulado/a: ya no cuenta para la comida.", "ok")
            elif accion == "reactivar":
                db.execute("UPDATE personas SET estado='activo', modificado=? WHERE id=?", (ahora, pid))
                flash(f"{c['nombre']} vuelve a estar apuntado/a.", "ok")
            elif accion == "borrar":
                db.execute("DELETE FROM personas WHERE id=?", (pid,))
                db.commit()
                flash(f"{c['nombre']} borrado/a del todo.", "ok")
                return redirect(url_for("admin", ver="anulado"))
            else:
                nombre = limpiar_nombre(request.form.get("nombre"))
                telefono = limpiar_telefono(request.form.get("telefono"))
                if len(nombre) < 2:
                    flash("Escribe al menos el nombre.", "error")
                    return redirect(url_for("admin_comensal", pid=pid))
                datos, error = leer_eleccion(request.form, actual=c, admin=True)
                if error:
                    flash(error, "error")
                    return redirect(url_for("admin_comensal", pid=pid))
                db.execute("UPDATE personas SET nombre=?, telefono=? WHERE id=?", (nombre, telefono, pid))
                guardar_eleccion(pid, datos)
                flash(f"Cambios de {nombre} guardados.", "ok")
            db.commit()
            return redirect(request.form.get("volver") or url_for("admin") + f"#c-{pid}")
        return render_template("admin/comensal.html", c=c, carta=D.platos_por_grupo(solo_activos=False),
                               wa_recordatorio=wa_recordatorio(c) if c["estado"] == "activo" else "")

    @app.route("/admin/menu", methods=["GET", "POST"])
    @solo_admin
    def admin_menu():
        db = D.get_db()
        if request.method == "POST":
            accion = request.form.get("accion")
            pid = request.form.get("pid", type=int)
            if accion == "nuevo":
                grupo = request.form.get("grupo")
                nombre = " ".join((request.form.get("nombre") or "").split())[:80]
                if grupo not in D.NOMBRE_GRUPO or not nombre:
                    flash("Elige el grupo y escribe el nombre del plato.", "error")
                else:
                    orden = db.execute("SELECT COALESCE(MAX(orden), 0) + 1 FROM platos WHERE grupo=?", (grupo,)).fetchone()[0]
                    db.execute("INSERT INTO platos (grupo, nombre, descripcion, orden) VALUES (?, ?, ?, ?)",
                               (grupo, nombre, limpiar_texto(request.form.get("descripcion"), 200), orden))
                    flash(f"«{nombre}» añadido a {D.NOMBRE_GRUPO[grupo].lower()}.", "ok")
                    db.commit()
                    return redirect(url_for("admin_menu") + f"#g-{grupo}")
            elif accion == "editar" and pid:
                nombre = " ".join((request.form.get("nombre") or "").split())[:80]
                if nombre:
                    db.execute("UPDATE platos SET nombre=?, descripcion=? WHERE id=?",
                               (nombre, limpiar_texto(request.form.get("descripcion"), 200), pid))
                    flash("Plato guardado.", "ok")
            elif accion in ("subir", "bajar") and pid:
                p = D.plato(pid)
                hermanos = [x["id"] for x in D.platos() if x["grupo"] == p["grupo"]]
                i = hermanos.index(pid)
                j = i - 1 if accion == "subir" else i + 1
                if 0 <= j < len(hermanos):
                    hermanos[i], hermanos[j] = hermanos[j], hermanos[i]
                    for n, x in enumerate(hermanos):
                        db.execute("UPDATE platos SET orden=? WHERE id=?", (n, x))
            elif accion in ("retirar", "recuperar") and pid:
                db.execute("UPDATE platos SET activo=? WHERE id=?", (0 if accion == "retirar" else 1, pid))
                flash("Plato retirado: ya no se ofrece, pero quien lo eligió lo conserva." if accion == "retirar"
                      else "Plato de nuevo en el menú.", "ok")
            elif accion == "borrar" and pid:
                p = D.plato(pid)
                n = db.execute(f"SELECT COUNT(*) FROM personas WHERE {p['grupo']}_id=?", (pid,)).fetchone()[0]
                if n:
                    flash(f"{n} persona(s) lo han elegido: retíralo en vez de borrarlo, o cámbiales el plato antes.", "error")
                else:
                    db.execute("DELETE FROM platos WHERE id=?", (pid,))
                    flash("Plato borrado.", "ok")
            db.commit()
            p = D.plato(pid) if pid else None
            return redirect(url_for("admin_menu") + (f"#p-{pid}" if p else ""))
        return render_template("admin/menu.html", carta=D.platos_por_grupo(solo_activos=False), resumen=D.resumen())

    def texto_comanda(r):
        """La comanda para el restaurante: totales por plato («5 × Paella»), fuera de lista y alergias."""
        a = aj()
        lineas = [f"🍽️ *Comanda · {a['titulo']}*"]
        if a["cuando"]:
            lineas.append(f"📅 {a['cuando']}")
        if a["lugar"]:
            lineas.append(f"📍 {a['lugar']}")
        lineas += [f"👥 *{r['total']} comensal{'es' if r['total'] != 1 else ''}*", ""]
        for k, nombre, _ in D.GRUPOS:
            filas = [x for x in r["por"][k] if x["n"]]
            if filas or (r["sin"][k] and r["sin"][k] != r["total"]):
                lineas.append(f"*{nombre.upper()}*")
                lineas += [f"{x['n']} × {x['nombre']}" for x in filas]
                if r["sin"][k] and r["sin"][k] != r["total"]:
                    lineas.append(f"{r['sin'][k]} × sin {nombre[:-1].lower()} de la lista (ver abajo)")
                lineas.append("")
        if r["fuera"]:
            lineas.append("*FUERA DE LISTA*")
            lineas += [f"• {f['nombre']}: {f['fuera_texto']}" for f in r["fuera"]]
            lineas.append("")
        if r["notas"]:
            lineas.append("*⚠️ ALERGIAS E INTOLERANCIAS*")
            lineas += [f"• {n['nombre']}: {n['notas']}" for n in r["notas"]]
        return "\n".join(lineas).strip()

    @app.get("/admin/comanda")
    @solo_admin
    def admin_comanda():
        r = D.resumen()
        enviada = (aj()["comanda_enviada"] or "").split("|", 1)
        return render_template("admin/comanda.html", resumen=r, texto=texto_comanda(r),
                               enviada={"cuando": enviada[0], "a": enviada[1] if len(enviada) > 1 else ""}
                               if enviada[0] else None)

    @app.post("/admin/comanda/enviar")
    @solo_admin
    def admin_comanda_enviar():
        """Abre WhatsApp con la comanda escrita, dirigida al contacto elegido (o a elegir en WhatsApp)."""
        texto = texto_comanda(D.resumen())
        elegido = request.form.get("contacto", "")
        contactos = aj()["lista_contactos"]
        if elegido.isdigit() and int(elegido) < len(contactos):
            c = contactos[int(elegido)]
            num = telefono_wa(c["tel"])
            if not num:
                flash(f"El móvil de {c['nombre']} no es válido. Corrígelo en Ajustes.", "error")
                return redirect(url_for("admin_comanda"))
            quien = c["nombre"]
        else:
            num, quien = "", "otro contacto"
        D.guardar_ajuste("comanda_enviada", datetime.now().strftime("%Y-%m-%d %H:%M") + "|" + quien)
        D.get_db().commit()
        return redirect(wa(num, texto.split("\n")))

    @app.get("/admin/recordatorios")
    @solo_admin
    def admin_recordatorios():
        lista = D.comensales("activo")
        return render_template("admin/recordatorios.html", comensales=lista, compartido=compartidos(lista),
                               enviados=sum(1 for p in lista if p["recordado"]),
                               # la vista previa, tal como saldrá (los recordatorios se mandan con la lista cerrada)
                               ejemplo=unquote(wa_recordatorio(lista[0], como_cerrada=True).split("text=", 1)[1])
                               if lista and wa_recordatorio(lista[0]) else "")

    @app.post("/admin/recordar/<int:pid>")
    @solo_admin
    def admin_recordar(pid):
        """Marca el recordatorio como enviado y abre WhatsApp con el mensaje ya escrito."""
        c = D.comensal(pid)
        if not c or c["estado"] != "activo":
            abort(404)
        if aj()["abierta"]:     # con la lista abierta el menú aún puede cambiar
            flash("Los recordatorios se mandan cuando se cierre la lista, para que lleven el menú definitivo.", "error")
            return redirect(url_for("admin_recordatorios"))
        enlace = wa_recordatorio(c)
        if not enlace:
            flash(f"{c['nombre']} no tiene un móvil válido. Corrígelo en Comensales.", "error")
            return redirect(url_for("admin_recordatorios"))
        D.get_db().execute("UPDATE personas SET recordado=? WHERE id=?", (datetime.now().strftime("%Y-%m-%d %H:%M"), pid))
        D.get_db().commit()
        return redirect(enlace)

    @app.post("/admin/recordatorios/reiniciar")
    @solo_admin
    def admin_recordatorios_reiniciar():
        D.get_db().execute("UPDATE personas SET recordado=NULL")
        D.get_db().commit()
        flash("Marcas de «enviado» quitadas: puedes mandar otra ronda de recordatorios.", "ok")
        return redirect(url_for("admin_recordatorios"))

    @app.route("/admin/ajustes", methods=["GET", "POST"])
    @solo_admin
    def admin_ajustes():
        if request.method == "POST":
            accion = request.form.get("accion") or ""
            if accion.startswith("tg_"):
                session["tg_msgs"] = acciones_telegram(accion)
                return redirect(url_for("admin_ajustes") + "#telegram")
            for k, lim in (("titulo", 120), ("texto", 2000), ("precio", 40), ("precio_incluye", 200),
                           ("fecha_comida", 100), ("lugar", 120), ("direccion", 300)):
                D.guardar_ajuste(k, (request.form.get(k) or "").strip()[:lim])
            for k in ("cierre_dt", "comida_dt"):
                v = (request.form.get(k) or "").strip()[:16]
                D.guardar_ajuste(k, v if D.fecha_hora(v) else "")
            cuenta = request.form.get("cuenta_atras", "no")
            cuenta = cuenta if cuenta in ("no", "cierre", "comida") else "no"
            if cuenta != "no" and not D.fecha_hora(request.form.get(f"{cuenta}_dt", "")):
                flash("Para la cuenta atrás falta la fecha y hora " +
                      ("del cierre." if cuenta == "cierre" else "de la comida."), "error")
                cuenta = "no"
            D.guardar_ajuste("cuenta_atras", cuenta)
            contactos = []
            for nombre, tel in zip(request.form.getlist("contacto_nombre"), request.form.getlist("contacto_tel")):
                nombre, tel = " ".join(nombre.split())[:60], limpiar_telefono(tel)
                if nombre and tel:
                    contactos.append({"nombre": nombre, "tel": tel})
                elif nombre or tel:
                    flash(f"Contacto incompleto ({nombre or tel}): hace falta nombre y móvil. No se ha guardado.", "error")
            D.guardar_ajuste("contactos", json.dumps(contactos[:20], ensure_ascii=False))
            for k in ("cierre_auto", "mostrar_apuntados", "permitir_fuera_lista", "pedir_notas"):
                D.guardar_ajuste(k, "1" if request.form.get(k) else "0")
            D.get_db().commit()
            flash("Ajustes guardados.", "ok")
            return redirect(url_for("admin_ajustes"))
        return render_template("admin/ajustes.html", tg_msgs=session.pop("tg_msgs", []))

    def acciones_telegram(accion):
        """Guarda los datos de Telegram del formulario y hace la acción pedida. [(tipo, texto)]"""
        f = request.form
        nuevo = (f.get("telegram_token") or "").strip().replace(" ", "")
        if f.get("telegram_quitar"):
            D.guardar_ajuste("telegram_token", "")
        elif nuevo:
            D.guardar_ajuste("telegram_token", nuevo[:100])
        D.guardar_ajuste("telegram_chats", ", ".join(telegram.chats_de(f.get("telegram_chats")))[:300])
        D.guardar_ajuste("telegram_copia", "1" if f.get("telegram_copia") else "0")
        D.get_db().commit()
        g.pop("aj", None)
        a = D.ajustes()
        msgs = []
        if accion == "tg_guardar":
            msgs.append(("ok", "Ajustes de Telegram guardados."))
        elif not a["telegram_token"]:
            msgs.append(("error", "Falta el token del bot. Pégalo arriba (te lo da @BotFather)."))
        elif accion == "tg_detectar":
            ok, res = telegram.detectar_chats(a["telegram_token"])
            if not ok:
                msgs.append(("error", res))
            elif not res["chats"]:
                msgs.append(("info", f"El bot {res['bot']} funciona, pero no le ha llegado ningún mensaje todavía. "
                                     f"En Telegram abre {res['bot']}, pulsa Iniciar (o escribe /start) y vuelve a pulsar "
                                     f"Detectar chats. En un grupo, escribe /start@{res['bot'][1:]}."))
            else:
                actuales = telegram.chats_de(a["telegram_chats"])
                nuevos = [c for c in res["chats"] if c not in actuales]
                if nuevos:
                    D.guardar_ajuste("telegram_chats", ", ".join(actuales + nuevos))
                    D.get_db().commit()
                for cid, nombre in res["chats"].items():
                    msgs.append(("ok", f"{nombre} → {cid}" + (" (añadido)" if cid in nuevos else " (ya estaba)")))
                msgs.append(("info", "Ahora pulsa «Enviar prueba». Quita de la lista los chats que no quieras."))
        elif not telegram.chats_de(a["telegram_chats"]):
            msgs.append(("error", "No hay ningún chat. Pulsa «Detectar chats» primero."))
        elif accion == "tg_prueba":
            for chat, ok, det in telegram.enviar(a["telegram_token"], a["telegram_chats"],
                                                 f"✅ <b>{a['titulo']}</b>\nLos avisos de nuevos comensales llegarán a este chat."):
                msgs.append(("ok" if ok else "error", f"Chat {chat}: " + ("mensaje enviado ✓" if ok else f"error: {det}")))
        elif accion == "tg_copia":
            from .nocturna import enviar_copia
            _, res = enviar_copia(app.config["DATA_DIR"], forzar=True)
            msgs += [("ok" if "✓" in m else "error", m) for m in res]
        return msgs

    @app.get("/admin/copia.zip")
    @solo_admin
    def admin_copia():
        nombre = f"menu-copia-{datetime.now().strftime('%Y%m%d-%H%M')}.zip"
        return Response(copias.exportar(app.config["DATA_DIR"]), mimetype="application/zip",
                        headers={"Content-Disposition": f"attachment; filename={nombre}",
                                 "Cache-Control": "no-store"})

    @app.post("/admin/reiniciar")
    @solo_admin
    def admin_reiniciar():
        """Deja la instalación lista para otra comida: borra los comensales (y, si se marca, el menú y
        las fechas). Mantiene título, textos, precio, lugar, Telegram y demás ajustes. Antes guarda una
        copia automática en copias/. Pide escribir la frase de confirmación."""
        escrito = " ".join((request.form.get("frase") or "").split()).upper()
        if escrito != FRASE_REINICIO:
            flash(f"Para empezar de cero escribe exactamente «{FRASE_REINICIO}». No se ha borrado nada.", "error")
            return redirect(url_for("admin_ajustes") + "#reinicio")
        previa = copias.guardar_previa(app.config["DATA_DIR"], "empezar-de-cero")
        db = D.get_db()
        n = db.execute("SELECT COUNT(*) FROM personas").fetchone()[0]
        db.execute("DELETE FROM personas")
        db.execute("DELETE FROM sqlite_sequence WHERE name='personas'")
        if request.form.get("platos"):
            db.execute("DELETE FROM platos")
            db.execute("DELETE FROM sqlite_sequence WHERE name='platos'")
        D.guardar_ajuste("estado", "abierta")
        if request.form.get("fechas"):           # las de la comida anterior ya no sirven (y cerrarían solas)
            for k in ("cierre_dt", "comida_dt", "fecha_comida"):
                D.guardar_ajuste(k, "")
            D.guardar_ajuste("cuenta_atras", "no")
        db.commit()
        g.pop("aj", None)
        a = aj()
        telegram.enviar_en_segundo_plano(a["telegram_token"], a["telegram_chats"],
                                         f"🧹 <b>{telegram.html.escape(a['titulo'])}</b>\nSe ha empezado de cero "
                                         f"({n} comensales borrados). Copia previa: copias/{previa}")
        flash(f"🧹 Todo a cero: {n} comensales borrados y lista abierta. "
              f"Lo de antes está guardado en el servidor en copias/{previa}. "
              "Revisa el menú, las fechas y el lugar de la nueva comida.", "ok")
        return redirect(url_for("admin_ajustes"))

    @app.post("/admin/importar")
    @solo_admin
    def admin_importar():
        f = request.files.get("copia")
        if not f or not f.filename:
            flash("Elige el archivo .zip de la copia.", "error")
        elif request.form.get("confirmo") != "1":
            flash("Marca la casilla para confirmar que quieres sustituir todos los datos.", "error")
        else:
            ok, msg = copias.importar(app.config["DATA_DIR"], f.stream)
            if ok:
                D.init_db(app)          # adapta copias de versiones anteriores
                g.pop("aj", None)
            flash(msg, "ok" if ok else "error")
        return redirect(url_for("admin_ajustes") + "#copias")

    @app.get("/admin/comensales.csv")
    @solo_admin
    def admin_csv():
        out = io.StringIO()
        w = csv.writer(out, delimiter=";")
        w.writerow(["nombre", "movil", "estado", "primero", "segundo", "postre", "fuera de lista", "notas",
                    "apuntado", "modificado", "recordatorio"])
        for p in D.comensales():
            w.writerow([p["nombre"], p["telefono"], p["estado"], p["primero"] or "", p["segundo"] or "",
                        p["postre"] or "", p["fuera_texto"] if p["fuera_lista"] else "", p["notas"].replace("\n", " · "),
                        p["creado"], p["modificado"] or "", p["recordado"] or ""])
        return Response("﻿" + out.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=comensales.csv"})

    @app.errorhandler(400)
    @app.errorhandler(404)
    @app.errorhandler(413)
    def error(e):
        msg = getattr(e, "description", "") or "Algo ha ido mal."
        if e.code == 413:
            msg = "El archivo es demasiado grande (máximo 25 MB)."
        return render_template("error.html", codigo=e.code, mensaje=msg), e.code

    return app
