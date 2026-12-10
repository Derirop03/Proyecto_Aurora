# Proyecto Aurora 🌙📚

Aplicación web (Python + Flask) que mide el ruido del entorno con el micrófono del
dispositivo y evalúa si el ambiente es idóneo para **dormir** o para **estudiar**,
usando **derivadas** (picos y tasas de cambio) e **integrales** (nivel equivalente Leq).

## Cómo ejecutarla

Requisitos: Python 3.10 o superior.

```bash
cd proyecto-aurora
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Abre **http://localhost:5000** (página de inicio). Los botones «Comenzar a escuchar» llevan al medidor con una transición y empiezan a medir solos (permite el micrófono). También puedes entrar directo en `/medir?modo=estudio` o `/medir?modo=sueno`. Al pulsar «Detener», la app pasa a la pantalla de resumen con recomendaciones para reducir el ruido.

**Desde el celular** (misma red Wi‑Fi): los navegadores solo dan acceso al micrófono en
`localhost` o con HTTPS, así que arranca con

```bash
python app.py --https
```

y abre `https://<IP-de-tu-PC>:5000` en el celular. Saldrá un aviso de certificado
(es autofirmado); acéptalo con «Avanzado → Continuar».

Pruebas de las funciones matemáticas: `python -m pytest -q`

**En Vercel** (conectado a GitHub): cada `git push` a la rama principal redespliega la app.
Como Vercel ejecuta Flask en funciones serverless, la memoria del servidor no se comparte
entre peticiones; por eso el navegador guarda la serie completa, la reenvía cuando el
servidor no reconoce la sesión y siempre al pulsar «Detener». El CSV se genera en el navegador.

## Estructura

| Archivo | Qué hace |
|---|---|
| `app.py` | Servidor Flask: página de inicio (`/`), medidor (`/medir`), sesiones en memoria y API. |
| `recomendaciones.py` | Resumen final y recomendaciones para reducir el ruido según el modo y el tipo de ruido medido. |
| `templates/inicio.html` | Página de inicio (problema, modos, cómo funciona, parámetros). |
| `analisis.py` | Todo el cálculo: Leq (integral), derivada, picos, tasas por periodo, calidad por intervalo, alertas. |
| `templates/index.html` | Medidor. |
| `static/transiciones.js` | Transición entre páginas (telón que se expande desde el clic). |
| `static/app.js` | Captura del micrófono (Web Audio API), gráficas con zoom y suavizado. |
| `static/*.min.js`, `chart.umd.js` | Chart.js 4.4.1, chartjs-plugin-zoom 2.0.1 y Hammer.js 2.0.8 incluidos localmente (MIT): la app funciona sin internet. |
| `static/style.css` | Estilos; el modo sueño usa tema oscuro. |
| `tests/test_analisis.py` | Pruebas de las fórmulas. |

### ¿Por qué el micrófono se lee en JavaScript?
Python corre en el servidor y no puede acceder al micrófono de quien abre la página.
El navegador mide el nivel (Web Audio API) y envía **solo un número en dB por segundo**;
el audio nunca se graba ni sale del dispositivo. Python hace todo el análisis.

### API
- `POST /api/sesion` `{"modo": "estudio" | "sueno"}` → `{id}`
- `POST /api/sesion/<id>/muestras` `{"muestras": [[t, dB], ...], "periodo_s": 10, "intervalo_s": 30}` → análisis completo
- `POST /api/sesion/<id>/finalizar` → análisis final + resumen con recomendaciones
- `GET /api/sesion/<id>/csv` → datos de la sesión
- `GET /api/umbrales`

## Matemática aplicada

**Medición.** Cada 100 ms: `dBFS = 20·log10(RMS)`; `dB ≈ dBFS + calibración`.
Cada segundo se hace un promedio *energético* `10·log10(mean(10^(L/10)))`.

**Derivadas** (`analisis.py`)
- `dL/dt` con diferencias finitas centradas (`numpy.gradient`) sobre la curva suavizada (media móvil de 3 s).
- **Picos**: criterio de la primera derivada, `dL/dt` pasa de **+ a −** (máximo local), con prominencia ≥ 6 dB para ignorar fluctuaciones.
- **Tasa de cambio por periodo** (configurable, 10 s por defecto): tasa media `(L(b) − L(a)) / (b − a)` (que es el promedio de la derivada, por el teorema fundamental del cálculo), y subida/bajada máxima.

**Integrales**
- **Nivel continuo equivalente**: `Leq = 10·log10( (1/T) ∫ 10^(L(t)/10) dt )`, resuelta con la regla del trapecio. Es la magnitud que usan las normas de la OMS.
- **Exceso acumulado**: `∫ max(L(t) − límite, 0) dt` en dB·s, cuánto y por cuánto tiempo se superó el límite.

## Pantallas del medidor

El medidor se divide en 3 pantallas (pestañas arriba; abajo en el celular, donde también se cambia deslizando el dedo o con las flechas del teclado):
1. **En vivo**: nivel actual, alertas, Leq y gráfica de dB vs. tiempo.
2. **Análisis**: derivada, calidad por intervalo, picos y tasas de cambio.
3. **Resumen**: veredicto y recomendaciones al terminar, parámetros con sus fuentes y ajustes.

## Gráficas

- **Zoom**: rueda del ratón o pellizco (celular) para acercar en el tiempo, arrastrar para desplazarse, Shift + arrastrar para acercar a una zona. Botón «Restablecer zoom».
- **Suavizado**: la curva principal es una media móvil centrada (3, 5, 11 o 31 s) con interpolación cúbica monótona; la medición real se ve detrás como una línea tenue. El suavizado **solo afecta al dibujo**: los cálculos usan los datos reales.

## Retroalimentación al finalizar

Al detener la medición, `recomendaciones.py` calcula:
- **L90** (nivel superado el 90 % del tiempo) = ruido de fondo continuo, y **L10** (superado el 10 %) = ruido de eventos.
- % del tiempo en nivel idóneo y sobre el límite, picos altos, derivada máxima y peor intervalo.

Con eso elige recomendaciones (prioridad alta/media/baja): fondo alto → aparatos, ventanas, cortinas, cambiar de lugar o audífonos con cancelación; muchos picos → silenciar el celular, acordar horarios de silencio, tapones; subidas bruscas (derivada ≥ 8 dB/s) → portazos, topes de fieltro; gran diferencia entre intervalos → identificar la hora más ruidosa o estudiar en la franja más silenciosa. Las reglas son heurísticas del proyecto (supuesto).

## Umbrales y fuentes (2005 en adelante)

La app mide **dentro** de la habitación, así que usa valores interiores. Los valores
exteriores (Lnight,outside) de la OMS se muestran en la app solo como contexto.

| Modo | Idóneo | Límite (alerta) | Pico | Ventana del Leq móvil |
|---|---|---|---|---|
| Sueño | ≤ 30 dB | > 35 dB | > 42 dB (máx. 10 por hora) | 5 min |
| Estudio | ≤ 35 dB | > 45 dB | > 60 dB (máx. 30 por hora) | 5 min |

**Sueño.** OMS, *Night Noise Guidelines for Europe* (2009), Tabla 1, umbrales con evidencia suficiente (LAmax,inside):
- 32 dB: inicio de movimientos durante el sueño → por eso el nivel **idóneo es ≤ 30 dB**.
- 35 dB: despertar en el EEG y cambios en la estructura y fragmentación del sueño → **límite 35 dB**: si el nivel continuo lo supera, todo el tiempo se está por encima de ese umbral.
- 42 dB: despertarse durante la noche o demasiado temprano → umbral de **pico**.
- Contexto exterior: guía nocturna Lnight,outside 40 dB; 30 dB = nivel sin efectos observados; 55 dB = objetivo intermedio. La OMS supone 21 dB de aislamiento entre exterior e interior.
- Contexto: OMS, *Environmental Noise Guidelines for the European Region* (2018): Lnight 45 dB tráfico rodado, 44 dB ferrocarril, 40 dB aviones (exteriores).
- Hume, Brink y Basner (2012), *Noise & Health*: 40–55 dB nocturnos fragmentan el sueño y reducen el sueño REM.

**Estudio.**
- *Building Bulletin 93* (Reino Unido, 2015), Tabla 1, LAeq,30min: aulas y seminarios 35 dB (obra nueva) / 40 dB (renovada) → **idóneo ≤ 35 dB**; sala de estudio individual y zona de estudio silencioso de biblioteca 40 dB / 45 dB → **límite 45 dB**; eventos discretos ≤ 60 dB LA1,30min → umbral de **pico**.
- ANSI/ASA S12.60-2010 (R2020): 35 dBA de ruido de fondo (promedio de 1 hora) en espacios de aprendizaje.

Referencias:
1. WHO Regional Office for Europe (2009). *Night Noise Guidelines for Europe*. https://www.who.int/europe/publications/i/item/9789289041737
2. WHO Regional Office for Europe (2018). *Environmental Noise Guidelines for the European Region*. https://www.who.int/europe/publications/i/item/9789289053563
3. Department for Education (2015). *BB93: Acoustic design of schools – performance standards*. https://assets.publishing.service.gov.uk/media/5a8170d3e5274a2e8ab54012/BB93_February_2015.pdf
4. ANSI/ASA S12.60-2010/Part 1 (R2020). https://blog.ansi.org/ansi-asa-s12-60-part-1-2010-r2020-school-acoustics/
5. Hume, K. I., Brink, M. y Basner, M. (2012). Effects of environmental noise on sleep. *Noise & Health*, 14(61), 297-302.

Supuestos del equipo que conviene revisar:
1. Las guías de sueño dan umbrales para **picos** (LAmax); usar 30 y 35 dB también para el nivel **continuo** (Leq) es una interpretación del proyecto. El número de picos permitidos por hora (10 en sueño, 30 en estudio) tampoco viene de las guías.
2. Hay **alerta** si el Leq de la ventana reciente supera el límite, si el Leq de toda la sesión lo supera, o si hay demasiados picos por hora (esto último se evalúa tras 10 min).
3. Si no hay alertas y el Leq reciente ≤ idóneo, se muestra «El ambiente es idóneo y sano para dormir/estudiar». Entre idóneo y límite: «aceptable».
4. **Puntaje de calidad (0–100)** por intervalo: 100 si Leq ≤ idóneo, 0 si Leq ≥ límite + 10 dB, lineal en medio. Es una escala propia.
5. Intervalos de calidad: 30 s en estudio y 5 min en sueño (configurables).
6. Las sesiones viven en memoria del servidor: se pierden al reiniciarlo (se pueden descargar en CSV).

## Limitaciones de la medición

Los dB son **aproximados**. El navegador entrega niveles digitales (dBFS) que dependen
del micrófono, la ganancia y el sistema operativo; la app suma un valor de calibración
(94 por defecto) y no aplica ponderación A, que sí usan las normas. Para mejorar la
exactitud, usa «Calibrar con referencia» con un sonómetro real (o una app de sonómetro
calibrada) en el mismo sitio. La app desactiva la cancelación de eco, la supresión de
ruido y el control automático de ganancia, pero algunos dispositivos los aplican igual.

En el modo sueño, deja la pantalla encendida y el dispositivo conectado al cargador:
si el celular se bloquea, el navegador puede pausar el micrófono (la app pide
`wakeLock` cuando el navegador lo permite).

## Licencia
Código abierto (sugerido: MIT). Chart.js 4.4.1 se distribuye bajo licencia MIT.
