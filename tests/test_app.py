# SPDX-License-Identifier: GPL-3.0-or-later
# Gestión Menú · Code por Hombrelobo
"""Prueba de extremo a extremo:  python3 tests/test_app.py   (o  python -m pytest -q)"""
import io
import os
import re
import sys
import tempfile
from urllib.parse import unquote

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from menu import create_app, telefono_wa  # noqa: E402


def _csrf(html):
    return re.search(r'name="_csrf" value="([^"]+)"', html).group(1)


def _tok(r):
    return r.headers["Location"].split("/yo/")[1].split("?")[0]


def test_flujo_completo():
    tmp = tempfile.mkdtemp()
    app = create_app({"DATA_DIR": tmp, "ADMIN_PASSWORD": "secreta", "SECRET_KEY": "x",
                      "SESSION_COOKIE_SECURE": False, "TESTING": True, "BASE_URL": "https://menu.test"})
    from menu import telegram as tg
    avisos = []
    tg.enviar_en_segundo_plano = lambda token, chats, texto: avisos.append(texto)
    assert telefono_wa("600 11 22 33") == "34600112233" and telefono_wa("123") == ""

    c = app.test_client()
    r = c.get("/")
    assert r.status_code == 200 and "Me apunto" in r.text
    assert "Versión " + open(os.path.join(RAIZ, "VERSION")).read().strip() in r.text
    tok = _csrf(r.text)
    assert c.post("/admin/login", data={"_csrf": tok, "clave": "mala"}).status_code == 200
    assert c.post("/admin/login", data={"_csrf": tok, "clave": "secreta"}).status_code == 302
    tok = _csrf(c.get("/admin").text)

    # --- el menú
    for grupo, nombre, desc in [("primero", "Ensalada de la casa", ""), ("primero", "Croquetas caseras", "De jamón"),
                                ("primero", "Crema de calabaza", ""), ("segundo", "Merluza en salsa verde", ""),
                                ("segundo", "Solomillo", "Con salsa de setas"), ("postre", "Flan", ""),
                                ("postre", "Tarta de queso", "")]:
        c.post("/admin/menu", data={"_csrf": tok, "accion": "nuevo", "grupo": grupo, "nombre": nombre, "descripcion": desc})
    pl = _platos(app)
    assert len(pl) == 7
    r = c.get("/admin/menu")
    assert "Croquetas caseras" in r.text and "De jamón" in r.text
    # subir la crema al primer puesto de primeros
    c.post("/admin/menu", data={"_csrf": tok, "accion": "subir", "pid": pl["Crema de calabaza"]})
    c.post("/admin/menu", data={"_csrf": tok, "accion": "subir", "pid": pl["Crema de calabaza"]})
    portada = app.test_client().get("/").text
    assert portada.index("Crema de calabaza") < portada.index("Ensalada de la casa") < portada.index("Solomillo")

    c.post("/admin/ajustes", data={"_csrf": tok, "titulo": "Comida de Navidad", "texto": "¡Vamos!", "precio": "35 €",
                                    "precio_incluye": "Bebida incluida", "lugar": "Restaurante El Puerto",
                                    "direccion": "Calle del Mar 3, Bilbao", "comida_dt": "2099-12-19T14:00",
                                    "fecha_comida": "", "cierre_dt": "", "cuenta_atras": "comida", "cierre_auto": "1",
                                    "mostrar_apuntados": "1", "permitir_fuera_lista": "1", "pedir_notas": "1"})
    r = app.test_client().get("/")
    assert "para la comida" in r.text and "35 €" in r.text and "Restaurante El Puerto" in r.text
    assert "google.com/maps/search" in r.text and "19 de diciembre, 14:00" in r.text

    # --- se apuntan
    m = app.test_client()
    t = _csrf(m.get("/").text)
    # falta el segundo: error y se conserva lo escrito
    r = m.post("/apuntarse", data={"_csrf": t, "nombre": "Ana García López", "telefono": "600 111 222",
                                    "primero": pl["Ensalada de la casa"], "postre": pl["Flan"]})
    assert r.status_code == 400 and "Elige un plato de «Segundos»" in r.text and 'value="Ana García López"' in r.text
    r = m.post("/apuntarse", data={"_csrf": t, "nombre": "Ana García López", "telefono": "600 111 222",
                                    "primero": pl["Ensalada de la casa"], "segundo": pl["Merluza en salsa verde"],
                                    "postre": pl["Flan"], "notas": "Celíaca"})
    assert r.status_code == 302
    ana = _tok(r)
    assert "Ensalada de la casa" in avisos[-1] and "Sois 1" in avisos[-1]
    r = m.get(f"/yo/{ana}?nuevo=1")
    assert "¡Apuntado/a!" in r.text and "Merluza en salsa verde" in r.text and "Celíaca" in r.text
    assert "Hola, <b>Ana García López</b>" in m.get("/").text
    # la misma otra vez: no
    r = m.post("/apuntarse", data={"_csrf": t, "nombre": "ana garcía lópez", "telefono": "+34600111222",
                                    "primero": pl["Flan"], "segundo": pl["Solomillo"], "postre": pl["Flan"]})
    assert r.status_code == 400
    # plato de otro grupo como primero: no
    r = m.post("/apuntarse", data={"_csrf": t, "nombre": "Truco Malo", "telefono": "611000000",
                                    "primero": pl["Flan"], "segundo": pl["Solomillo"], "postre": pl["Flan"]})
    assert r.status_code == 400 and "ya no está en el menú" in r.text

    # fuera de lista: dos primeros, sin segundo; sin explicar -> error
    l = app.test_client()
    t2 = _csrf(l.get("/").text)
    r = l.post("/apuntarse", data={"_csrf": t2, "nombre": "Luis Pérez", "telefono": "611222333", "fuera_lista": "1"})
    assert r.status_code == 400 and "explica qué quieres" in r.text
    r = l.post("/apuntarse", data={"_csrf": t2, "nombre": "Luis Pérez", "telefono": "611222333", "fuera_lista": "1",
                                    "fuera_texto": "Dos primeros: croquetas y ensalada", "postre": pl["Tarta de queso"]})
    assert r.status_code == 302
    luis = _tok(r)
    # otra persona con el mismo móvil que Ana (su hija): sí
    h = app.test_client()
    t3 = _csrf(h.get("/").text)
    r = h.post("/apuntarse", data={"_csrf": t3, "nombre": "Lucía García López", "telefono": "600111222",
                                    "primero": pl["Croquetas caseras"], "segundo": pl["Solomillo"], "postre": pl["Flan"]})
    assert r.status_code == 302
    lucia = _tok(r)
    assert "Ya somos 3" in c.get("/").text and "Ana G." in c.get("/").text

    # --- cambiar el menú desde el enlace personal
    r = m.post(f"/yo/{ana}/cambiar", data={"_csrf": t, "primero": pl["Croquetas caseras"],
                                            "segundo": pl["Merluza en salsa verde"], "postre": pl["Tarta de queso"],
                                            "notas": "Celíaca"}, follow_redirects=True)
    assert "Menú cambiado" in r.text and "Croquetas caseras" in r.text and "Cambio de menú" in avisos[-1]

    # retirar un plato: ya no se ofrece, pero quien lo tenía lo conserva y puede guardar sin cambiarlo
    c.post("/admin/menu", data={"_csrf": tok, "accion": "retirar", "pid": pl["Merluza en salsa verde"]})
    assert "Merluza" not in app.test_client().get("/").text
    r = m.post(f"/yo/{ana}/cambiar", data={"_csrf": t, "primero": pl["Croquetas caseras"],
                                            "segundo": pl["Merluza en salsa verde"], "postre": pl["Flan"],
                                            "notas": "Celíaca"}, follow_redirects=True)
    assert "Menú cambiado" in r.text
    r = l.post("/apuntarse", data={"_csrf": t2, "nombre": "Otro Más", "telefono": "622000000",
                                    "primero": pl["Ensalada de la casa"], "segundo": pl["Merluza en salsa verde"],
                                    "postre": pl["Flan"]})
    assert r.status_code == 400
    # borrar un plato elegido: no; uno sin elegir: sí
    r = c.post("/admin/menu", data={"_csrf": tok, "accion": "borrar", "pid": pl["Merluza en salsa verde"]}, follow_redirects=True)
    assert "retíralo en vez de borrarlo" in r.text
    c.post("/admin/menu", data={"_csrf": tok, "accion": "borrar", "pid": pl["Crema de calabaza"]})
    assert "Crema de calabaza" not in c.get("/admin/menu").text
    c.post("/admin/menu", data={"_csrf": tok, "accion": "recuperar", "pid": pl["Merluza en salsa verde"]})

    # --- en Comensales: quién ha pedido cada plato
    r = c.get("/admin")
    i = r.text.index("Quién ha pedido cada plato"); bloque = r.text[i:r.text.index('id="comensales"')]
    assert "Croquetas caseras" in bloque and "Ana García López, Lucía García López" in bloque
    assert "Fuera de lista" in bloque and "Dos primeros: croquetas y ensalada" in bloque

    # --- comanda para el restaurante
    assert "3 comensales" in c.get("/admin/menu").text
    r = c.get("/admin/comanda")
    assert r.status_code == 200 and "Comanda para el restaurante" not in r.text
    texto = _html(re.search(r'data-copiar="([^"]*)"', r.text).group(1))
    assert "*Comanda · Comida de Navidad*" in texto and "📍 Restaurante El Puerto" in texto and "*3 comensales*" in texto
    assert "2 × Croquetas caseras" in texto and "1 × Solomillo" in texto and "*PRIMEROS*" in texto
    assert "1 × sin segundo de la lista (ver abajo)" in texto
    assert "• Luis Pérez: Dos primeros: croquetas y ensalada" in texto and "• Ana García López: Celíaca" in texto
    # sin contactos guardados: WhatsApp para elegir contacto
    r = c.post("/admin/comanda/enviar", data={"_csrf": tok, "contacto": "otro"})
    assert r.headers["Location"].startswith("https://wa.me/?text=") and "3 comensales" in unquote(r.headers["Location"])
    assert "a otro contacto" in c.get("/admin/comanda").text

    # --- admin: alta manual, modificar, anular
    c.post("/admin/alta", data={"_csrf": tok, "nombre": "Juan Moreno", "telefono": "666 777 888",
                                 "primero": pl["Ensalada de la casa"], "segundo": pl["Solomillo"], "postre": ""})
    pers = _personas(app)
    juan = pers["Juan Moreno"]
    r = c.get(f"/admin/comensal/{juan}")
    assert r.status_code == 200 and "Guardar cambios" in r.text
    r = c.post(f"/admin/comensal/{juan}", data={"_csrf": tok, "nombre": "Juan Moreno Ruiz", "telefono": "666 777 888",
                                                 "primero": pl["Ensalada de la casa"], "segundo": pl["Solomillo"],
                                                 "postre": pl["Flan"], "notas": "Sin lactosa"}, follow_redirects=True)
    assert "Cambios de Juan Moreno Ruiz guardados" in r.text and "Sin lactosa" in r.text
    r = c.post(f"/admin/comensal/{pers['Luis Pérez']}", data={"_csrf": tok, "accion": "anular"}, follow_redirects=True)
    assert "anulado/a" in r.text
    assert "Ya somos 3" in app.test_client().get("/").text
    assert "Luis Pérez" in c.get("/admin?ver=anulado").text and "Luis Pérez" not in c.get("/admin").text
    texto = _html(re.search(r'data-copiar="([^"]*)"', c.get("/admin/comanda").text).group(1))
    assert "*3 comensales*" in texto and "Luis" not in texto            # los anulados no cuentan
    # su página dice que está borrado y puede volver
    r = l.get(f"/yo/{luis}")
    assert "Te has borrado" in r.text and "Volver a apuntarme" in r.text
    # borrar del todo solo tras anular
    c.post(f"/admin/comensal/{pers['Luis Pérez']}", data={"_csrf": tok, "accion": "reactivar"})
    assert "Luis Pérez" in c.get("/admin").text

    # la persona se borra sola y vuelve
    r = h.post(f"/yo/{lucia}/anular", data={"_csrf": t3}, follow_redirects=True)
    assert "Te has borrado" in r.text and "ya no viene" in avisos[-1]
    r = h.post(f"/yo/{lucia}/reactivar", data={"_csrf": t3}, follow_redirects=True)
    assert "Vuelves a estar apuntado" in r.text

    # --- recordatorio por WhatsApp: solo con la lista cerrada
    assert "Mandarle su enlace" in c.get("/admin").text              # lista abierta: 💬 de su enlace
    r = c.get("/admin/recordatorios")
    assert "cuando se cierre la lista" in r.text and "Te recordamos" in r.text and "disabled" in r.text
    r = c.post(f"/admin/recordar/{pers['Ana García López']}", data={"_csrf": tok}, follow_redirects=True)
    assert "cuando se cierre la lista" in r.text and "0/4 enviados" in r.text
    c.post("/admin/estado", data={"_csrf": tok, "valor": "cerrada"})
    assert "Mandarle su enlace" not in c.get("/admin").text          # lista cerrada: ya no
    assert "Mandarle su menú" in c.get(f"/admin/comensal/{pers['Ana García López']}").text   # la ficha, siempre
    r = c.get("/admin/recordatorios")
    assert "0/4 enviados" in r.text and "cuando se cierre la lista" not in r.text
    r = c.post(f"/admin/recordar/{pers['Ana García López']}", data={"_csrf": tok})
    assert r.status_code == 302 and r.headers["Location"].startswith("https://wa.me/34600111222?text=")
    msg = unquote(r.headers["Location"])
    for trozo in ("Hola Ana", "*Comida de Navidad*", "19 de diciembre, 14:00", "📍 Restaurante El Puerto",
                  "google.com/maps/search", "1º Croquetas caseras", "2º Merluza en salsa verde", "Postre Flan",
                  "Celíaca", "35 €", "\nhttps://menu.test/yo/" + ana):
        assert trozo in msg, trozo
    assert re.search(r"/yo/[0-9a-f]+$", msg)                      # enlace limpio y al final, en su línea
    assert "1/4 enviados" in c.get("/admin/recordatorios").text
    r = c.post(f"/admin/recordar/{pers['Luis Pérez']}", data={"_csrf": tok})
    assert "Fuera de lista: Dos primeros" in unquote(r.headers["Location"])
    c.post("/admin/recordatorios/reiniciar", data={"_csrf": tok})
    assert "0/4 enviados" in c.get("/admin/recordatorios").text

    # --- cierre: ya no se apunta ni cambia nadie, el organizador sí (sigue cerrada desde los recordatorios)
    assert "Lista cerrada" in app.test_client().get("/").text
    r = m.post(f"/yo/{ana}/cambiar", data={"_csrf": t, "primero": pl["Ensalada de la casa"],
                                            "segundo": pl["Solomillo"], "postre": pl["Flan"]}, follow_redirects=True)
    assert "La lista está cerrada" in r.text
    r = c.post(f"/admin/comensal/{juan}", data={"_csrf": tok, "nombre": "Juan Moreno Ruiz", "telefono": "666777888",
                                                 "primero": pl["Croquetas caseras"], "segundo": pl["Solomillo"],
                                                 "postre": pl["Flan"]}, follow_redirects=True)
    assert "guardados" in r.text
    c.post("/admin/estado", data={"_csrf": tok, "valor": "abierta"})

    # CSV
    r = c.get("/admin/comensales.csv")
    assert "Juan Moreno Ruiz" in r.text and "Croquetas caseras" in r.text

    # --- copia de seguridad
    zip_ = c.get("/admin/copia.zip").data
    assert zip_[:2] == b"PK"
    r = c.post("/admin/importar", data={"_csrf": tok, "confirmo": "1", "copia": (io.BytesIO(zip_), "copia.zip")},
               content_type="multipart/form-data", follow_redirects=True)
    assert "Copia importada: 4 comensales" in r.text

    # --- empezar de cero
    r = c.post("/admin/reiniciar", data={"_csrf": tok, "frase": "empezar"}, follow_redirects=True)
    assert "No se ha borrado nada" in r.text and len(_personas(app)) == 4
    r = c.post("/admin/reiniciar", data={"_csrf": tok, "frase": " empezar  de cero", "fechas": "1", "platos": "1"},
               follow_redirects=True)
    assert "Todo a cero: 4 comensales borrados" in r.text
    assert not _personas(app) and not _platos(app)
    assert any(f.startswith("antes-de-empezar-de-cero-") for f in os.listdir(os.path.join(tmp, "copias")))
    r = c.get("/")
    assert "Comida de Navidad" in r.text and "35 €" in r.text and "Restaurante El Puerto" in r.text
    assert m.get(f"/yo/{ana}").status_code == 404

    # --- contactos para la comanda (en Ajustes) y envío directo
    ajustes = {"_csrf": tok, "titulo": "Comida de Navidad", "precio": "35 €", "lugar": "Restaurante El Puerto",
               "permitir_fuera_lista": "1", "pedir_notas": "1", "cierre_auto": "1"}
    r = c.post("/admin/ajustes", data={**ajustes, "contacto_nombre": ["Restaurante El Puerto", "Marta (organiza)", "Solo nombre", ""],
                                       "contacto_tel": ["944 123 456", "622333444", "", ""]}, follow_redirects=True)
    assert "Contacto incompleto (Solo nombre)" in r.text
    r = c.get("/admin/comanda")
    assert "Restaurante El Puerto" in r.text and "Marta (organiza)" in r.text and "Solo nombre" not in r.text
    t5 = _csrf(r.text)
    c2 = app.test_client()   # (otro cliente sin sesión no puede)
    assert c2.post("/admin/comanda/enviar", data={"contacto": "0"}).status_code == 400
    m2 = app.test_client(); tt = _csrf(m2.get("/").text)
    m2.post("/apuntarse", data={"_csrf": tt, "nombre": "Nueva Persona", "telefono": "655000111", "fuera_lista": "1",
                                 "fuera_texto": "Solo paella"})
    r = c.post("/admin/comanda/enviar", data={"_csrf": t5, "contacto": "1"})
    assert r.headers["Location"].startswith("https://wa.me/34622333444?text=")
    r = c.post("/admin/comanda/enviar", data={"_csrf": t5, "contacto": "0"})
    assert r.headers["Location"].startswith("https://wa.me/34944123456?text=")
    assert "*1 comensal*" in unquote(r.headers["Location"]) and "Solo paella" in unquote(r.headers["Location"])
    assert "Restaurante El Puerto" in c.get("/admin/comanda").text.split("Última vez")[1][:200]
    # quitar un contacto: se borra su fila
    c.post("/admin/ajustes", data={**ajustes, "contacto_nombre": ["", "Marta (organiza)"], "contacto_tel": ["", "622333444"]})
    r = c.get("/admin/comanda")
    assert 'value="0"' in r.text and "944 123 456" not in r.text

    # Docker: hora de la copia nocturna
    from datetime import datetime as _d
    from menu import programador
    assert programador.hora_programada("03:20") == (3, 20) and programador.hora_programada("25:99") == (3, 20)
    assert programador.hora_programada(None) == (3, 20)
    assert programador.siguiente(_d(2026, 12, 8, 2, 0), 3, 20) == _d(2026, 12, 8, 3, 20)
    assert programador.siguiente(_d(2026, 12, 8, 3, 20), 3, 20) == _d(2026, 12, 9, 3, 20)
    print("OK")


def _html(t):
    import html
    return html.unescape(t)


def _personas(app):
    from menu import db as D
    with app.app_context():
        return {p["nombre"]: p["id"] for p in D.comensales()}


def _platos(app):
    from menu import db as D
    with app.app_context():
        return {p["nombre"]: p["id"] for p in D.platos()}


if __name__ == "__main__":
    test_flujo_completo()
