"""
Proyecto Aurora - Módulo de análisis matemático del ruido.

Aquí está todo el cálculo que pide el proyecto:
  * DERIVADAS  -> dL/dt por diferencias finitas, picos (cambio de signo de la
                  derivada) y tasa de cambio por periodos.
  * INTEGRALES -> nivel sonoro continuo equivalente (Leq), que es la integral
                  de la energía acústica en el tiempo, comparada con umbrales
                  internacionales (OMS 2009, BB93 2015, ANSI S12.60-2010).

Entrada: una serie de muestras (t en segundos, L en dB aproximados).
"""
from __future__ import annotations

import numpy as np

# ---------------------------------------------------------------------------
# Umbrales de referencia (fuentes de 2005 en adelante; ver README.md)
#
# La app mide DENTRO de la habitación, así que se usan valores interiores:
#   * Sueño: OMS, Night Noise Guidelines for Europe (2009), Tabla 1, umbrales
#     LAmax,inside con evidencia suficiente.
#   * Estudio: BB93 (Reino Unido, 2015), Tabla 1, y ANSI/ASA S12.60-2010.
# Los valores exteriores (Lnight,outside) se muestran solo como contexto.
# ---------------------------------------------------------------------------
FUENTES = {
    "oms2009": {
        "cita": "WHO Regional Office for Europe (2009). Night Noise Guidelines for Europe. Copenhague: OMS.",
        "url": "https://www.who.int/europe/publications/i/item/9789289041737",
    },
    "oms2018": {
        "cita": "WHO Regional Office for Europe (2018). Environmental Noise Guidelines for the European Region. Copenhague: OMS.",
        "url": "https://www.who.int/europe/publications/i/item/9789289053563",
    },
    "bb93": {
        "cita": "Department for Education, Reino Unido (2015). Building Bulletin 93: Acoustic design of schools – performance standards.",
        "url": "https://assets.publishing.service.gov.uk/media/5a8170d3e5274a2e8ab54012/BB93_February_2015.pdf",
    },
    "ansi": {
        "cita": "ANSI/ASA S12.60-2010/Part 1 (R2020). Acoustical performance criteria, design requirements, and guidelines for schools.",
        "url": "https://blog.ansi.org/ansi-asa-s12-60-part-1-2010-r2020-school-acoustics/",
    },
    "hume2012": {
        "cita": "Hume, K. I., Brink, M. y Basner, M. (2012). Effects of environmental noise on sleep. Noise & Health, 14(61), 297-302.",
        "url": "https://pubmed.ncbi.nlm.nih.gov/23257581/",
    },
}

UMBRALES = {
    "sueno": {
        "nombre": "Calidad de sueño",
        # OMS 2009, Tabla 1: el inicio de movimientos durante el sueño
        # (motilidad) aparece desde 32 dB LAmax,inside -> por debajo de ~30 dB
        # el ambiente no produce efectos observables.
        "idoneo": 30.0,
        # OMS 2009, Tabla 1: 35 dB LAmax,inside = despertar en el EEG y cambios
        # en la estructura / fragmentación del sueño. Si el nivel CONTINUO
        # supera 35 dB, todo el tiempo se está por encima de ese umbral.
        "limite": 35.0,
        # OMS 2009, Tabla 1: 42 dB LAmax,inside = despertarse durante la noche
        # o demasiado temprano.
        "evento_max": 42.0,
        # SUPUESTO del proyecto (la OMS 2009 no fija un número de eventos).
        "eventos_permitidos_por_hora": 10,
        "ventana_alerta": 300,           # Leq móvil de 5 min
        "fuente": "OMS, Night Noise Guidelines for Europe (2009): 32 dB inicio de movimientos, "
                  "35 dB despertar EEG y fragmentación del sueño, 42 dB despertarse (LAmax,inside)",
        "referencias": [
            {"valor": "≤ 30 dB", "uso": "Idóneo (Leq interior)",
             "detalle": "Por debajo de 32 dB LAmax,inside, umbral de inicio de movimientos durante el sueño.",
             "fuente": "oms2009"},
            {"valor": "35 dB", "uso": "Límite / alerta (Leq interior)",
             "detalle": "Umbral de despertar en el EEG y de cambios en la estructura y fragmentación del sueño (LAmax,inside).",
             "fuente": "oms2009"},
            {"valor": "42 dB", "uso": "Pico que despierta",
             "detalle": "Umbral de despertarse durante la noche o demasiado temprano (LAmax,inside).",
             "fuente": "oms2009"},
            {"valor": "40 dB", "uso": "Contexto (exterior)",
             "detalle": "Guía nocturna Lnight,outside; 30 dB es el nivel sin efectos observados y 55 dB el objetivo intermedio.",
             "fuente": "oms2009"},
            {"valor": "45 / 44 / 40 dB", "uso": "Contexto (exterior)",
             "detalle": "Lnight recomendado para tráfico rodado / ferrocarril / aviones.",
             "fuente": "oms2018"},
            {"valor": "40–55 dB", "uso": "Contexto",
             "detalle": "Rango nocturno asociado a fragmentación del sueño y menos sueño REM.",
             "fuente": "hume2012"},
        ],
    },
    "estudio": {
        "nombre": "Entorno de estudio",
        # BB93 (2015) Tabla 1: aulas y salas de lectura nuevas 35 dB LAeq,30min;
        # ANSI/ASA S12.60-2010: 35 dBA de fondo en espacios de aprendizaje.
        "idoneo": 35.0,
        # BB93 (2015) Tabla 1: sala de estudio individual y zona de estudio
        # silencioso de biblioteca: 40 dB (obra nueva) y 45 dB (renovada).
        # Se usa 45 dB, el máximo admitido para un espacio de estudio.
        "limite": 45.0,
        # BB93 (2015) 1.1.2: los eventos discretos no deben superar 60 dB LA1,30min.
        "evento_max": 60.0,
        # SUPUESTO del proyecto.
        "eventos_permitidos_por_hora": 30,
        "ventana_alerta": 300,           # Leq móvil de 5 min (BB93 promedia 30 min)
        "fuente": "BB93 (2015): aulas 35 dB, salas de estudio y bibliotecas 40–45 dB LAeq,30min, "
                  "eventos ≤ 60 dB LA1; ANSI/ASA S12.60-2010: 35 dBA",
        "referencias": [
            {"valor": "≤ 35 dB", "uso": "Idóneo (Leq)",
             "detalle": "Aulas, seminarios y salas de clase de obra nueva (LAeq,30min).",
             "fuente": "bb93"},
            {"valor": "35 dBA", "uso": "Idóneo (Leq)",
             "detalle": "Ruido de fondo máximo en espacios de aprendizaje (promedio de 1 hora).",
             "fuente": "ansi"},
            {"valor": "40 / 45 dB", "uso": "Aceptable / límite (Leq)",
             "detalle": "Sala de estudio individual y zona de estudio silencioso de biblioteca, obra nueva / renovada (LAeq,30min).",
             "fuente": "bb93"},
            {"valor": "60 dB", "uso": "Pico máximo",
             "detalle": "Los eventos discretos (aviones, trenes…) no deben superar 60 dB LA1,30min.",
             "fuente": "bb93"},
        ],
    },
}


# ---------------------------------------------------------------------------
# INTEGRALES
# ---------------------------------------------------------------------------
def leq(t: np.ndarray, L: np.ndarray) -> float | None:
    """Nivel continuo equivalente:

        Leq = 10 * log10( (1/T) * ∫ 10^(L(t)/10) dt )

    La integral se resuelve numéricamente con la regla del trapecio.
    """
    t = np.asarray(t, dtype=float)
    L = np.asarray(L, dtype=float)
    if len(L) == 0:
        return None
    if len(L) == 1:
        return float(L[0])
    T = t[-1] - t[0]
    if T <= 0:
        return float(L.mean())
    energia = 10.0 ** (L / 10.0)                 # intensidad relativa
    integral = np.trapezoid(energia, t)          # ∫ I(t) dt
    return float(10.0 * np.log10(integral / T))


def dosis_exceso(t: np.ndarray, L: np.ndarray, umbral: float) -> float:
    """Área (dB·s) en la que la curva supera el umbral:  ∫ max(L - umbral, 0) dt.

    Sirve como medida de "cuánto" y "durante cuánto tiempo" se excedió.
    """
    if len(L) < 2:
        return 0.0
    exceso = np.clip(np.asarray(L, float) - umbral, 0, None)
    return float(np.trapezoid(exceso, np.asarray(t, float)))


# ---------------------------------------------------------------------------
# DERIVADAS
# ---------------------------------------------------------------------------
def suavizar(L: np.ndarray, n: int = 3) -> np.ndarray:
    """Media móvil para que el ruido del micrófono no domine la derivada."""
    if len(L) < n or n <= 1:
        return np.asarray(L, float)
    k = np.ones(n) / n
    pad = n // 2
    Lp = np.pad(np.asarray(L, float), pad, mode="edge")
    return np.convolve(Lp, k, mode="valid")


def derivada(t: np.ndarray, L: np.ndarray) -> np.ndarray:
    """dL/dt (dB/s) con diferencias finitas centradas (numpy.gradient)."""
    if len(L) < 2:
        return np.zeros(len(L))
    return np.gradient(np.asarray(L, float), np.asarray(t, float))


def picos(t, L, dLdt, L_real=None, prominencia_min: float = 6.0, ventana_s: float = 5.0):
    """Un pico es un máximo local: la derivada pasa de positiva a negativa
    (criterio de la primera derivada). Se exige además una prominencia mínima
    (altura sobre el valle más alto a cada lado, dentro de ±ventana_s) para
    descartar fluctuaciones pequeñas. Se detecta sobre la curva suavizada
    `L` y se reporta el nivel de la curva real `L_real`.
    """
    t = np.asarray(t, float)
    L = np.asarray(L, float)
    Lr = L if L_real is None else np.asarray(L_real, float)
    res = []
    for i in range(1, len(L) - 1):
        if dLdt[i - 1] > 0 and dLdt[i + 1] < 0:      # + -> - : máximo local
            j = i - 1 + int(np.argmax(L[i - 1:i + 2]))
            izq = (t >= t[j] - ventana_s) & (t <= t[j])
            der = (t >= t[j]) & (t <= t[j] + ventana_s)
            prom = L[j] - max(L[izq].min(), L[der].min())
            if prom >= prominencia_min and (not res or res[-1]["indice"] != j):
                k0, k1 = max(j - 1, 0), min(j + 2, len(Lr))
                k = k0 + int(np.argmax(Lr[k0:k1]))   # máximo real junto al pico suavizado
                res.append({
                    "indice": int(j),
                    "t": float(t[k]),
                    "db": round(float(Lr[k]), 1),
                    "prominencia": round(float(prom), 1),
                    "subida_max": round(float(dLdt[max(j - 2, 0):j + 1].max()), 2),
                })
    return res


def tasas_por_periodo(t, L, dLdt, periodo_s: float):
    """Para cada periodo [a, b]:
      * tasa media = (L(b) - L(a)) / (b - a)   (= promedio de dL/dt, por el
        teorema fundamental del cálculo)
      * tasa máxima de subida y de bajada (max / min de dL/dt)
    """
    t = np.asarray(t, float)
    L = np.asarray(L, float)
    out = []
    if len(t) < 2:
        return out
    inicio = t[0]
    while inicio < t[-1]:
        fin = inicio + periodo_s
        m = (t >= inicio) & (t < fin) if fin < t[-1] else (t >= inicio)
        if m.sum() >= 2:
            tt, LL, dd = t[m], L[m], dLdt[m]
            out.append({
                "desde": round(float(tt[0]), 1),
                "hasta": round(float(tt[-1]), 1),
                "tasa_media": round(float((LL[-1] - LL[0]) / (tt[-1] - tt[0])), 3),
                "subida_max": round(float(dd.max()), 2),
                "bajada_max": round(float(dd.min()), 2),
            })
        inicio = fin
    return out


# ---------------------------------------------------------------------------
# Calidad por intervalos y veredicto
# ---------------------------------------------------------------------------
def clasificar(valor: float | None, u: dict) -> str:
    if valor is None:
        return "sin datos"
    if valor <= u["idoneo"]:
        return "buena"
    if valor <= u["limite"]:
        return "regular"
    return "mala"


def calidad_por_intervalos(t, L, intervalo_s: float, u: dict):
    t = np.asarray(t, float)
    L = np.asarray(L, float)
    out = []
    if len(t) == 0:
        return out
    inicio = t[0]
    while inicio <= t[-1]:
        fin = inicio + intervalo_s
        m = (t >= inicio) & (t < fin)
        if m.any():
            v = leq(t[m], L[m])
            puntaje = puntaje_calidad(v, u)
            out.append({
                "desde": round(float(inicio), 1),
                "hasta": round(float(min(fin, t[-1])), 1),
                "leq": round(v, 1),
                "max": round(float(L[m].max()), 1),
                "calidad": clasificar(v, u),
                "puntaje": puntaje,
            })
        inicio = fin
    return out


def puntaje_calidad(v: float | None, u: dict) -> int:
    """Escala 0-100: 100 si Leq <= idóneo, 0 si Leq >= límite + 10 dB, lineal
    en medio. Es una escala propia del proyecto (SUPUESTO)."""
    if v is None:
        return 0
    lo, hi = u["idoneo"], u["limite"] + 10
    return int(round(100 * float(np.clip((hi - v) / (hi - lo), 0, 1))))


def analizar(t, L, modo: str = "estudio", periodo_s: float = 10.0,
             intervalo_s: float = 60.0) -> dict:
    u = UMBRALES[modo]
    t = np.asarray(t, float)
    L = np.asarray(L, float)
    if len(t) == 0:
        return {"modo": modo, "n": 0}

    Ls = suavizar(L, 3)
    dLdt = derivada(t, Ls)

    leq_total = leq(t, L)
    vent = t >= t[-1] - u["ventana_alerta"]
    leq_movil = leq(t[vent], L[vent])
    duracion = float(t[-1] - t[0]) if len(t) > 1 else 0.0

    eventos = picos(t, Ls, dLdt, L_real=L)
    eventos_altos = [p for p in eventos if p["db"] > u["evento_max"]]
    horas = max(duracion / 3600.0, 1 / 60)           # mínimo 1 min para no dividir por ~0
    eventos_por_hora = len(eventos_altos) / horas if duracion >= 600 else None

    alertas = []
    if leq_movil is not None and leq_movil > u["limite"]:
        alertas.append(
            f"El nivel equivalente de los últimos {u['ventana_alerta'] // 60} min "
            f"es {leq_movil:.1f} dB, supera el límite de {u['limite']:.0f} dB."
        )
    if leq_total is not None and leq_total > u["limite"] and duracion >= u["ventana_alerta"]:
        alertas.append(
            f"El Leq de toda la sesión ({leq_total:.1f} dB) supera el límite "
            f"recomendado de {u['limite']:.0f} dB."
        )
    if eventos_por_hora is not None and eventos_por_hora > u["eventos_permitidos_por_hora"]:
        alertas.append(
            f"Se registran {eventos_por_hora:.0f} picos por hora sobre "
            f"{u['evento_max']:.0f} dB (máx. recomendado: {u['eventos_permitidos_por_hora']})."
        )

    estado = clasificar(leq_movil, u)
    if alertas:
        mensaje = ("Alerta: el ruido puede estar afectando tu descanso."
                   if modo == "sueno" else
                   "Alerta: el ruido supera lo recomendado para estudiar.")
    elif estado == "buena":
        mensaje = ("El ambiente es idóneo y sano para dormir."
                   if modo == "sueno" else
                   "El ambiente es idóneo y sano para estudiar.")
    else:
        mensaje = ("El ambiente es aceptable, pero está por encima del nivel ideal "
                   f"de {u['idoneo']:.0f} dB.")

    return {
        "modo": modo,
        "umbrales": u,
        "n": int(len(t)),
        "duracion_s": round(duracion, 1),
        "leq_total": None if leq_total is None else round(leq_total, 1),
        "leq_movil": None if leq_movil is None else round(leq_movil, 1),
        "l_max": round(float(L.max()), 1),
        "l_min": round(float(L.min()), 1),
        "exceso_db_s": round(dosis_exceso(t, L, u["limite"]), 1),
        "estado": estado,
        "puntaje": puntaje_calidad(leq_movil, u),
        "mensaje": mensaje,
        "alertas": alertas,
        "derivada": [round(float(x), 3) for x in dLdt],
        "picos": eventos,
        "tasas": tasas_por_periodo(t, Ls, dLdt, periodo_s),
        "intervalos": calidad_por_intervalos(t, L, intervalo_s, u),
    }
