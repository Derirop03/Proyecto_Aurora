"""Pruebas de las funciones matemáticas. Ejecutar:  python -m pytest -q"""
import os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import analisis as a


def test_leq_constante_es_el_mismo_nivel():
    t = np.arange(0, 60)
    assert abs(a.leq(t, np.full(60, 40.0)) - 40.0) < 1e-9


def test_leq_pesa_mas_los_niveles_altos():
    # mitad del tiempo a 30 dB y mitad a 60 dB -> Leq ≈ 57 dB, no 45 (promedio aritmético)
    t = np.arange(0, 200)
    L = np.where(t < 100, 30.0, 60.0)
    assert 56.5 < a.leq(t, L) < 57.5


def test_derivada_de_rampa():
    t = np.arange(0, 20, dtype=float)
    assert np.allclose(a.derivada(t, 30 + 2 * t), 2.0)


def test_detecta_pico():
    t = np.arange(0, 30, dtype=float)
    L = np.full(30, 35.0); L[15] = 60; L[14] = L[16] = 48
    p = a.picos(t, L, a.derivada(t, L))
    assert len(p) == 1 and p[0]["t"] == 15


def test_tasa_media_es_teorema_fundamental():
    t = np.arange(0, 21, dtype=float)
    L = 30 + 0.5 * t
    tasas = a.tasas_por_periodo(t, L, a.derivada(t, L), 10)
    assert all(abs(x["tasa_media"] - 0.5) < 1e-9 for x in tasas)


def test_modo_sueno_silencioso_es_idoneo():
    t = np.arange(0, 400, dtype=float)
    r = a.analizar(t, np.full(400, 25.0), "sueno")
    assert r["alertas"] == [] and "idóneo" in r["mensaje"]


def test_modo_estudio_ruidoso_alerta():
    t = np.arange(0, 120, dtype=float)
    r = a.analizar(t, np.full(120, 65.0), "estudio")
    assert r["alertas"] and r["estado"] == "mala"


# ---------------------------------------------------------------- recomendaciones
import recomendaciones as r


def test_resumen_silencioso_sin_problemas():
    t = np.arange(0, 400, dtype=float)
    L = np.full(400, 25.0)
    res = r.resumen_sesion(t, L, a.analizar(t, L, "sueno"))
    assert res["veredicto"] == "buena"
    assert res["recomendaciones"][0]["titulo"] == "Mantén estas condiciones"


def test_resumen_fondo_alto_recomienda_reducir_fondo():
    t = np.arange(0, 300, dtype=float)
    L = np.full(300, 48.0)
    res = r.resumen_sesion(t, L, a.analizar(t, L, "sueno"))
    assert res["veredicto"] == "mala"
    assert any("fondo" in x["titulo"] for x in res["recomendaciones"])
    assert res["recomendaciones"][0]["prioridad"] == "alta"


def test_resumen_picos_recomienda_controlar_eventos():
    t = np.arange(0, 300, dtype=float)
    L = np.full(300, 30.0)
    for c in range(20, 300, 40):
        L[c] = 70; L[c - 1] = L[c + 1] = 55
    res = r.resumen_sesion(t, L, a.analizar(t, L, "estudio"))
    assert res["metricas"]["picos_altos"] >= 5
    assert any("interrupciones" in x["titulo"] for x in res["recomendaciones"])


def test_resumen_sin_datos():
    assert r.resumen_sesion([], [], {"modo": "estudio"})["veredicto"] == "sin datos"
