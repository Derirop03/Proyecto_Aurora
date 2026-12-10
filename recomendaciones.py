"""
Proyecto Aurora - Retroalimentación al finalizar una medición.

A partir de la curva registrada se calcula un resumen y se generan
recomendaciones concretas para reducir el ruido, según el modo (sueño/estudio)
y el TIPO de ruido detectado:

  * L90 (nivel superado el 90 % del tiempo) = ruido de FONDO continuo
    (ventilador, nevera, tráfico constante, aire acondicionado).
  * L10 (nivel superado el 10 % del tiempo) = ruido INTERMITENTE
    (conversaciones, portazos, motos, notificaciones).
  * L10 - L90 grande -> el problema son los eventos, no el fondo.

Las reglas son heurísticas del proyecto (SUPUESTO), no una norma.
"""
from __future__ import annotations

import numpy as np


def _fmt_t(s: float) -> str:
    s = int(round(s))
    h, m, x = s // 3600, (s % 3600) // 60, s % 60
    return f"{h}:{m:02d}:{x:02d}" if h else f"{m}:{x:02d}"


def resumen_sesion(t, L, a: dict) -> dict:
    """`a` es el resultado de analisis.analizar() sobre la misma serie."""
    t = np.asarray(t, float)
    L = np.asarray(L, float)
    if len(L) < 2:
        return {"veredicto": "sin datos", "titulo": "No hay datos suficientes",
                "texto": "Mide al menos unos segundos para obtener un resumen.",
                "metricas": {}, "recomendaciones": []}
    modo = a["modo"]
    u = a["umbrales"]

    L90 = float(np.percentile(L, 10))     # fondo
    L10 = float(np.percentile(L, 90))     # eventos
    dur = float(t[-1] - t[0])
    dt = np.diff(t, append=t[-1])          # duración de cada muestra
    pct_idoneo = float(dt[L <= u["idoneo"]].sum() / dur * 100) if dur else 0.0
    pct_sobre_limite = float(dt[L > u["limite"]].sum() / dur * 100) if dur else 0.0
    picos_altos = [p for p in a["picos"] if p["db"] > u["evento_max"]]
    subida_max = max((p["subida_max"] for p in a["picos"]), default=0.0)
    peor = max(a["intervalos"], key=lambda i: i["leq"], default=None)
    mejor = min(a["intervalos"], key=lambda i: i["leq"], default=None)

    leq = a["leq_total"]
    if leq <= u["idoneo"]:
        veredicto = "buena"
    elif leq <= u["limite"]:
        veredicto = "regular"
    else:
        veredicto = "mala"

    accion = "dormir" if modo == "sueno" else "estudiar"
    titulos = {
        "buena": f"¡Tu entorno es idóneo para {accion}!",
        "regular": f"Tu entorno es aceptable para {accion}, pero se puede mejorar",
        "mala": f"Tu entorno es ruidoso para {accion}",
    }
    texto = (f"Durante {_fmt_t(dur)} el nivel equivalente (Leq) fue {leq:.1f} dB "
             f"frente a un ideal de {u['idoneo']:.0f} dB y un límite de {u['limite']:.0f} dB. "
             f"El {pct_idoneo:.0f} % del tiempo estuvo en nivel idóneo y el "
             f"{pct_sobre_limite:.0f} % por encima del límite.")

    recs = []

    def rec(prioridad, titulo, detalle):
        recs.append({"prioridad": prioridad, "titulo": titulo, "detalle": detalle})

    # 1) Ruido de fondo continuo
    if L90 > u["idoneo"]:
        p = "alta" if L90 > u["limite"] else "media"
        if modo == "sueno":
            rec(p, "Reduce el ruido de fondo constante",
                f"Incluso en los momentos más tranquilos hubo unos {L90:.0f} dB. Suele venir de "
                "ventiladores, aire acondicionado, nevera o tráfico. Apaga o aleja los aparatos del "
                "dormitorio, cierra puertas y ventanas, y si el ruido viene de la calle usa "
                "cortinas gruesas o burletes en las ventanas.")
        else:
            rec(p, "Reduce el ruido de fondo constante",
                f"El nivel base fue de unos {L90:.0f} dB. Aléjate de ventanas que dan a la calle "
                "y de aparatos como ventiladores o impresoras, o busca otro espacio (biblioteca o "
                "sala de estudio). Si no puedes moverte, prueba audífonos con cancelación de ruido.")

    # 2) Ruido intermitente (eventos / picos)
    if (L10 - L90) > 10 or len(picos_altos) >= 3:
        p = "alta" if len(picos_altos) >= 5 else "media"
        if modo == "sueno":
            rec(p, "Controla los ruidos intermitentes",
                f"Se detectaron {len(picos_altos)} picos por encima de {u['evento_max']:.0f} dB "
                f"(diferencia de {L10 - L90:.0f} dB entre eventos y fondo). Los ruidos repentinos son "
                "los que más fragmentan el sueño: silencia el celular (modo no molestar), acuerda "
                "horarios de silencio con quienes vives y considera tapones para los oídos.")
        else:
            rec(p, "Evita las interrupciones sonoras",
                f"Hubo {len(picos_altos)} picos sobre {u['evento_max']:.0f} dB. Las conversaciones y "
                "los ruidos repentinos compiten con la memoria de trabajo: silencia notificaciones, "
                "avisa a tu entorno que estás estudiando y cierra la puerta.")

    # 3) Cambios bruscos (derivada alta)
    if subida_max >= 8:
        rec("media", "Atenúa los golpes y ruidos bruscos",
            f"El ruido llegó a subir {subida_max:.0f} dB por segundo (derivada máxima). Esto es "
            "típico de portazos, objetos que caen o motos. Pon topes de fieltro en puertas y "
            "cajones y, si es posible, aleja tu espacio de pasillos o de la puerta de entrada.")

    # 4) Franja más ruidosa
    if peor and mejor and peor["leq"] - mejor["leq"] >= 6:
        if modo == "sueno":
            rec("media", "Identifica la hora más ruidosa",
                f"El peor intervalo fue {_fmt_t(peor['desde'])}–{_fmt_t(peor['hasta'])} "
                f"(Leq {peor['leq']} dB). Revisa qué pasa a esa hora (tráfico, vecinos, "
                "electrodomésticos programados) para atacar esa fuente.")
        else:
            rec("media", "Elige tu mejor momento para estudiar",
                f"El peor intervalo fue {_fmt_t(peor['desde'])}–{_fmt_t(peor['hasta'])} "
                f"(Leq {peor['leq']} dB) y el mejor {_fmt_t(mejor['desde'])}–{_fmt_t(mejor['hasta'])} "
                f"(Leq {mejor['leq']} dB). Deja las tareas que piden más concentración para las "
                "franjas más silenciosas.")

    # 5) Consejos generales por modo
    if modo == "sueno":
        rec("baja", "Acondiciona el dormitorio",
            "Alfombras, cortinas y muebles con tela absorben sonido. Coloca la cama lejos de la "
            "pared que da a la calle o al vecino. Un ruido blanco suave y constante puede tapar "
            "ruidos intermitentes, pero mantenlo por debajo de 35 dB.")
    else:
        rec("baja", "Organiza tu sesión de estudio",
            "Estudia en bloques (por ejemplo 25–50 min) y aprovecha los descansos para moverte "
            "si el lugar se vuelve ruidoso. Si usas música, que sea instrumental y a volumen bajo.")

    if veredicto == "buena" and not alertas_relevantes(a):
        recs.insert(0, {"prioridad": "baja", "titulo": "Mantén estas condiciones",
                        "detalle": "No se superaron los parámetros recomendados. Repite la medición "
                                   "en otros horarios para confirmar que el lugar es estable."})

    orden = {"alta": 0, "media": 1, "baja": 2}
    recs.sort(key=lambda r: orden[r["prioridad"]])

    return {
        "veredicto": veredicto,
        "titulo": titulos[veredicto],
        "texto": texto,
        "metricas": {
            "duracion": _fmt_t(dur),
            "leq": round(leq, 1),
            "l90_fondo": round(L90, 1),
            "l10_eventos": round(L10, 1),
            "pct_idoneo": round(pct_idoneo),
            "pct_sobre_limite": round(pct_sobre_limite),
            "picos_altos": len(picos_altos),
            "subida_max": round(subida_max, 1),
            "peor_intervalo": None if not peor else f"{_fmt_t(peor['desde'])}–{_fmt_t(peor['hasta'])}",
        },
        "recomendaciones": recs,
    }


def alertas_relevantes(a: dict) -> bool:
    return bool(a.get("alertas"))
