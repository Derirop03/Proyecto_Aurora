"""
Proyecto Aurora - Servidor web (Flask).

El navegador captura el micrófono (Web Audio API) y envía cada segundo el
nivel medido. Python guarda la sesión y hace el análisis matemático
(derivadas e integrales) en analisis.py.

Ejecutar:
    python app.py              -> http://localhost:5000  (inicio; el medidor está en /medir)
    python app.py --https      -> https://<ip-de-tu-pc>:5000 (para usarlo desde el celular)
"""
from __future__ import annotations

import argparse
import csv
import io
import threading
import time
import uuid

from flask import Flask, Response, abort, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

import analisis
import recomendaciones

app = Flask(__name__)

# Sesiones en memoria: {id: {"modo", "creada", "t": [...], "db": [...]}}
# (Supuesto: no se guarda nada en disco ni se envía audio; solo niveles en dB.)
SESIONES: dict[str, dict] = {}
LOCK = threading.Lock()
MAX_MUESTRAS = 12 * 3600          # 12 h a 1 muestra/s

# En Vercel (serverless) cada petición puede llegar a una instancia distinta,
# así que la memoria NO se comparte entre peticiones. Por eso el navegador
# conserva la serie completa y la reenvía cuando el servidor no conoce la
# sesión (y siempre al finalizar). Así la app funciona igual en local y en Vercel.


@app.errorhandler(HTTPException)
def error_http(e):
    """Las rutas /api/* responden errores en JSON (nunca una página HTML)."""
    if request.path.startswith("/api/"):
        return jsonify({"error": e.description, "codigo": e.code}), e.code
    return e


@app.errorhandler(Exception)
def error_interno(e):
    if isinstance(e, HTTPException):
        return error_http(e)
    app.logger.exception("Error no controlado")
    if request.path.startswith("/api/"):
        return jsonify({"error": f"error interno del servidor: {e}", "codigo": 500}), 500
    return "Error interno del servidor", 500


def _limpiar(muestras) -> tuple[list[float], list[float]]:
    """Convierte [[t, dB], ...] en listas ordenadas, sin duplicados ni valores inválidos."""
    t_out: list[float] = []
    db_out: list[float] = []
    for par in muestras or []:
        try:
            t, db = float(par[0]), float(par[1])
        except (TypeError, ValueError, IndexError):
            continue
        if t_out and t <= t_out[-1]:
            continue
        t_out.append(t)
        db_out.append(max(0.0, min(db, 140.0)))
    return t_out[-MAX_MUESTRAS:], db_out[-MAX_MUESTRAS:]


def _sesion(sid: str, datos: dict) -> dict:
    """Devuelve la sesión; si esta instancia no la conoce y el navegador envió
    la serie completa ("todas"), la reconstruye. Llamar con LOCK tomado."""
    s = SESIONES.get(sid)
    if s is None and "todas" in datos:
        modo = datos.get("modo", "estudio")
        if modo not in analisis.UMBRALES:
            modo = "estudio"
        t, db = _limpiar(datos["todas"])
        s = SESIONES[sid] = {"modo": modo, "creada": time.time(), "t": t, "db": db}
    if s is None:
        abort(404, "sesión no encontrada")
    return s


@app.get("/")
def inicio():
    """Página de inicio (presentación del proyecto)."""
    return render_template("inicio.html", umbrales=analisis.UMBRALES, fuentes=analisis.FUENTES)


@app.get("/medir")
def medir():
    """Medidor. ?modo=estudio | sueno"""
    modo = request.args.get("modo", "estudio")
    if modo not in analisis.UMBRALES:
        modo = "estudio"
    return render_template("index.html", modo=modo, umbrales=analisis.UMBRALES, fuentes=analisis.FUENTES)


@app.get("/api/umbrales")
def umbrales():
    return jsonify({**analisis.UMBRALES, "_fuentes": analisis.FUENTES})


@app.post("/api/sesion")
def crear_sesion():
    datos = request.get_json(silent=True) or {}
    modo = datos.get("modo", "estudio")
    if modo not in analisis.UMBRALES:
        abort(400, "modo inválido")
    sid = uuid.uuid4().hex[:12]
    with LOCK:
        SESIONES[sid] = {"modo": modo, "creada": time.time(), "t": [], "db": []}
    return jsonify({"id": sid, "modo": modo, "umbrales": analisis.UMBRALES[modo]})


@app.post("/api/sesion/<sid>/muestras")
def agregar_muestras(sid):
    """Recibe muestras nuevas [[t, dB], ...] y devuelve el análisis completo."""
    datos = request.get_json(silent=True) or {}
    with LOCK:
        s = _sesion(sid, datos)
        nt, ndb = _limpiar(datos.get("muestras", []))
        for t, db in zip(nt, ndb):
            if s["t"] and t <= s["t"][-1]:
                continue                       # ignora duplicados / desorden
            s["t"].append(t)
            s["db"].append(db)
        if len(s["t"]) > MAX_MUESTRAS:
            s["t"] = s["t"][-MAX_MUESTRAS:]
            s["db"] = s["db"][-MAX_MUESTRAS:]
        t, db, modo = list(s["t"]), list(s["db"]), s["modo"]

    periodo = float(datos.get("periodo_s", 10))
    intervalo = float(datos.get("intervalo_s", 30 if modo == "estudio" else 300))
    resultado = analisis.analizar(t, db, modo, max(periodo, 2), max(intervalo, 5))
    return jsonify(resultado)


@app.post("/api/sesion/<sid>/finalizar")
def finalizar(sid):
    """Al detener la medición: análisis final + resumen con recomendaciones."""
    datos = request.get_json(silent=True) or {}
    with LOCK:
        if "todas" in datos:
            SESIONES.pop(sid, None)            # la serie del navegador es la referencia
        s = _sesion(sid, datos)
        t, db, modo = list(s["t"]), list(s["db"]), s["modo"]
    periodo = float(datos.get("periodo_s", 10))
    intervalo = float(datos.get("intervalo_s", 30 if modo == "estudio" else 300))
    a = analisis.analizar(t, db, modo, max(periodo, 2), max(intervalo, 5))
    if not a.get("n"):
        return jsonify({"analisis": a, "resumen": recomendaciones.resumen_sesion([], [], {"modo": modo})})
    return jsonify({"analisis": a, "resumen": recomendaciones.resumen_sesion(t, db, a)})


@app.get("/api/sesion/<sid>/csv")
def exportar_csv(sid):
    s = SESIONES.get(sid)
    if s is None:
        abort(404)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["t_segundos", "db_aprox"])
    w.writerows(zip(s["t"], s["db"]))
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=aurora_{sid}.csv"})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--https", action="store_true",
                    help="certificado autofirmado, necesario para usar el micrófono desde otro dispositivo")
    ap.add_argument("--port", type=int, default=5000)
    args = ap.parse_args()
    app.run(host="0.0.0.0", port=args.port, debug=False,
            ssl_context="adhoc" if args.https else None)
