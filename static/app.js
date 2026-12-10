/* Proyecto Aurora - captura del micrófono en el navegador y visualización.
 *
 * 1. getUserMedia + Web Audio API (AnalyserNode) leen el micrófono.
 * 2. Cada 100 ms se calcula el RMS de la señal -> dBFS -> dB aprox (+ calibración).
 * 3. Cada segundo se promedian energéticamente esas lecturas (1 muestra/s).
 * 4. Cada 2 s las muestras nuevas se envían a Python (/api/sesion/<id>/muestras),
 *    que devuelve el análisis: derivadas, picos, tasas, Leq (integral), calidad.
 */
(() => {
  const $ = (id) => document.getElementById(id);

  // Pide JSON al servidor. Si llega HTML (página de error 404/500 del hosting)
  // lanza un error claro en vez de "Unexpected token '<'".
  async function pedirJSON(url, cuerpo) {
    const op = cuerpo === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(cuerpo),
    };
    let r;
    try { r = await fetch(url, op); }
    catch (e) { throw new Error("sin conexión con el servidor (" + e.message + ")"); }
    const tipo = r.headers.get("content-type") || "";
    if (!tipo.includes("application/json")) {
      const e = new Error(`el servidor respondió ${r.status}${r.statusText ? " " + r.statusText : ""} con una página en lugar de datos`);
      e.status = r.status;
      throw e;
    }
    const datos = await r.json();
    if (!r.ok) {
      const e = new Error(datos.error || `error ${r.status} del servidor`);
      e.status = r.status;
      throw e;
    }
    return datos;
  }
  const COLORES = { buena: "#1f9d63", regular: "#d99a06", mala: "#d6443b", "sin datos": "#8891aa" };
  const TXT_CAL = { buena: "Buena", regular: "Regular", mala: "Mala", "sin datos": "--" };

  let modo = "estudio";
  let umbrales = null;
  let sesion = null;
  let audio = null;          // {ctx, stream, analyser, buf}
  let timerLectura = null, timerEnvio = null;
  let t0 = 0;
  let lecturasSegundo = [];  // dB de las lecturas de 100 ms del segundo actual
  let segundoActual = 0;
  let pendientes = [];       // [[t, dB]] aún no enviados
  let wakeLock = null;
  let ultimaNotificacion = 0;
  let enviando = false;
  let crudo = [];            // [{x, y}] serie medida (1 muestra/s), sin suavizar
  let derivadaCruda = [];    // [{x, y}] dL/dt devuelta por Python

  const fmtT = (s) => {
    s = Math.max(0, Math.round(s));
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
    return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(x).padStart(2, "0");
  };
  const num = (v, d = 1) => (v === null || v === undefined ? "--" : Number(v).toFixed(d));

  // ------------------------------------------------------------- suavizado
  /* Media móvil centrada de n puntos (n impar). Solo afecta a cómo se DIBUJA la
     curva: los cálculos (derivadas, Leq) se hacen en Python con los datos reales. */
  function suavizarSerie(serie, n) {
    if (n <= 1 || serie.length < 3) return serie.slice();
    const k = Math.floor(n / 2), out = new Array(serie.length);
    let suma = 0, ini = 0, fin = -1;
    for (let i = 0; i < serie.length; i++) {
      const a = Math.max(0, i - k), b = Math.min(serie.length - 1, i + k);
      while (fin < b) suma += serie[++fin].y;
      while (ini < a) suma -= serie[ini++].y;
      out[i] = { x: serie[i].x, y: suma / (fin - ini + 1) };
    }
    return out;
  }
  const nSuav = () => Number($("cfg-suavizado").value || 1);

  // ------------------------------------------------------------- gráficas
  // Zoom y desplazamiento (chartjs-plugin-zoom): rueda / pellizco / arrastre.
  const opcionesZoom = (modoZoom = "x") => ({
    pan: { enabled: true, mode: modoZoom },
    zoom: {
      wheel: { enabled: true, speed: 0.12 },
      pinch: { enabled: true },
      drag: { enabled: true, modifierKey: "shift", backgroundColor: "rgba(91,91,214,.15)" },
      mode: modoZoom,
    },
    limits: { x: { minRange: 5 } },
  });
  const ejeTiempo = { type: "linear", ticks: { callback: (v) => fmtT(v), maxTicksLimit: 8 }, title: { display: true, text: "tiempo" } };
  Chart.defaults.font.family = "system-ui, sans-serif";

  const gDb = new Chart($("g-db"), {
    type: "line",
    data: { datasets: [
      { label: "dB (suavizado)", data: [], borderColor: "#5b5bd6", backgroundColor: "rgba(91,91,214,.14)", fill: true,
        pointRadius: 0, pointHoverRadius: 4, borderWidth: 2.5, cubicInterpolationMode: "monotone", borderCapStyle: "round", borderJoinStyle: "round" },
      { label: "Picos", type: "scatter", data: [], pointRadius: 5, pointHoverRadius: 7, pointBackgroundColor: "#d6443b", pointBorderColor: "#fff" },
      { label: "Idóneo", data: [], borderColor: "#1f9d63", borderDash: [6, 4], pointRadius: 0, borderWidth: 1.5 },
      { label: "Límite", data: [], borderColor: "#d6443b", borderDash: [6, 4], pointRadius: 0, borderWidth: 1.5 },
      { label: "dB medido", data: [], borderColor: "rgba(91,91,214,.35)", pointRadius: 0, borderWidth: 1, cubicInterpolationMode: "monotone", hidden: false },
    ] },
    options: {
      animation: false, parsing: false, normalized: true, maintainAspectRatio: false,
      interaction: { mode: "nearest", intersect: false },
      scales: { x: ejeTiempo, y: { suggestedMin: 20, suggestedMax: 80, title: { display: true, text: "dB (aprox.)" } } },
      plugins: {
        decimation: { enabled: true, algorithm: "lttb", samples: 600 },
        tooltip: { callbacks: { title: (it) => fmtT(it[0].parsed.x), label: (it) => `${it.dataset.label}: ${it.parsed.y.toFixed(1)} dB` } },
        zoom: opcionesZoom("x"),
      },
    },
  });

  const gDer = new Chart($("g-der"), {
    type: "line",
    data: { datasets: [{ label: "dL/dt", data: [], borderColor: "#d99a06", backgroundColor: "rgba(217,154,6,.12)", fill: "origin",
      pointRadius: 0, borderWidth: 2, cubicInterpolationMode: "monotone" }] },
    options: {
      animation: false, parsing: false, maintainAspectRatio: false,
      scales: { x: ejeTiempo, y: { title: { display: true, text: "dB/s" } } },
      plugins: { legend: { display: false }, decimation: { enabled: true, algorithm: "lttb", samples: 400 },
        tooltip: { callbacks: { title: (it) => fmtT(it[0].parsed.x), label: (it) => `${it.parsed.y.toFixed(2)} dB/s` } },
        zoom: opcionesZoom("x") },
    },
  });

  const gCal = new Chart($("g-cal"), {
    type: "bar",
    data: { labels: [], datasets: [{ label: "Calidad (0-100)", data: [], backgroundColor: [], minBarLength: 4 }] },
    options: {
      animation: false, maintainAspectRatio: false,
      datasets: { bar: { borderRadius: 6 } },
      scales: { y: { min: 0, max: 100, title: { display: true, text: "puntaje" } } },
      plugins: { legend: { display: false }, zoom: { ...opcionesZoom("x"), limits: {} },
        tooltip: { callbacks: { afterLabel: (it) => {
          const i = gCal.$intervalos?.[it.dataIndex];
          return i ? `Leq ${i.leq} dB · máx ${i.max} dB · ${TXT_CAL[i.calidad]}` : "";
        } } } },
    },
  });

  const GRAFICAS = { gDb, gDer, gCal };
  document.querySelectorAll("[data-reset]").forEach((b) =>
    b.addEventListener("click", () => GRAFICAS[b.dataset.reset].resetZoom()));

  function redibujar() {
    const n = nSuav();
    gDb.data.datasets[0].data = suavizarSerie(crudo, n);
    gDb.data.datasets[4].data = n > 1 ? crudo : [];
    gDer.data.datasets[0].data = suavizarSerie(derivadaCruda, n);
    gDb.update("none");
    gDer.update("none");
  }
  $("cfg-suavizado").addEventListener("change", () => {
    try { localStorage.setItem("aurora-suavizado", $("cfg-suavizado").value); } catch {}
    redibujar();
  });
  try { const v = localStorage.getItem("aurora-suavizado"); if (v) $("cfg-suavizado").value = v; } catch {}

  function lineasUmbral(xMax) {
    if (!umbrales) return;
    const x1 = Math.max(xMax, 10);
    gDb.data.datasets[2].data = [{ x: 0, y: umbrales.idoneo }, { x: x1, y: umbrales.idoneo }];
    gDb.data.datasets[3].data = [{ x: 0, y: umbrales.limite }, { x: x1, y: umbrales.limite }];
  }

  // ------------------------------------------------------------- 3 pantallas
  let pantallaActual = 0;
  function mostrarPantalla(i) {
    i = Math.max(0, Math.min(2, i));
    if (i === pantallaActual) return;
    const dir = i > pantallaActual ? "desde-derecha" : "desde-izquierda";
    document.querySelectorAll(".pantalla").forEach((p) => {
      const activa = Number(p.dataset.pantalla) === i;
      p.classList.remove("activa", "desde-derecha", "desde-izquierda");
      if (activa) { void p.offsetWidth; p.classList.add("activa", dir); }
    });
    document.querySelectorAll(".pestana").forEach((b) => {
      const activa = Number(b.dataset.pantalla) === i;
      b.classList.toggle("activa", activa);
      b.setAttribute("aria-selected", activa);
    });
    document.querySelector(".indicador").style.transform = `translateX(${i * 100}%)`;
    if (i === 2) $("punto-resumen").hidden = true;
    pantallaActual = i;
    window.scrollTo({ top: 0, behavior: "smooth" });
    try { history.replaceState(null, "", location.pathname + location.search + "#p" + (i + 1)); } catch {}
  }
  document.querySelectorAll(".pestana").forEach((b) => b.addEventListener("click", () => mostrarPantalla(Number(b.dataset.pantalla))));
  // flechas del teclado
  document.addEventListener("keydown", (e) => {
    if (/INPUT|SELECT|TEXTAREA/.test(document.activeElement?.tagName)) return;
    if (e.key === "ArrowRight") mostrarPantalla(pantallaActual + 1);
    if (e.key === "ArrowLeft") mostrarPantalla(pantallaActual - 1);
  });
  // deslizar con el dedo (fuera de las gráficas, que usan el gesto para desplazarse)
  let toque = null;
  document.querySelector(".pantallas").addEventListener("touchstart", (e) => {
    toque = e.target.closest("canvas, .tabla, input, select") ? null : { x: e.touches[0].clientX, y: e.touches[0].clientY };
  }, { passive: true });
  document.querySelector(".pantallas").addEventListener("touchend", (e) => {
    if (!toque) return;
    const dx = e.changedTouches[0].clientX - toque.x, dy = e.changedTouches[0].clientY - toque.y;
    if (Math.abs(dx) > 70 && Math.abs(dx) > 2 * Math.abs(dy)) mostrarPantalla(pantallaActual + (dx < 0 ? 1 : -1));
    toque = null;
  }, { passive: true });

  // ------------------------------------------------------------- referencias
  function pintarReferencias(u, fuentes) {
    const claves = [...new Set(u.referencias.map((r) => r.fuente))];
    const num = (k) => claves.indexOf(k) + 1;
    $("t-refs").innerHTML = u.referencias.map((r) =>
      `<tr><td>${r.valor}</td><td>${r.uso}</td><td>${r.detalle}</td><td><a href="#fuente-${num(r.fuente)}">[${num(r.fuente)}]</a></td></tr>`).join("");
    $("l-fuentes").innerHTML = claves.map((k, i) =>
      `<li id="fuente-${i + 1}">${fuentes[k].cita} <a href="${fuentes[k].url}" target="_blank" rel="noopener">${fuentes[k].url}</a></li>`).join("");
    $("titulo-refs").textContent = `Parámetros que usa la medición · ${u.nombre}`;
  }

  // ------------------------------------------------------------- modo
  async function cargarModo(m) {
    modo = m;
    document.querySelectorAll(".modo").forEach((b) => b.classList.toggle("activo", b.dataset.modo === m));
    document.body.classList.toggle("sueno", m === "sueno");
    const todos = await pedirJSON("/api/umbrales");
    umbrales = todos[m];
    pintarReferencias(umbrales, todos._fuentes);
    $("umbral-texto").textContent = `idóneo ≤ ${umbrales.idoneo} dB · límite ${umbrales.limite} dB`;
    $("titulo-calidad").textContent = m === "sueno" ? "Calidad del sueño por intervalo" : "Calidad del entorno de estudio por intervalo";
    $("k-vent").textContent = `(${umbrales.ventana_alerta / 60} min)`;
    $("cfg-intervalo").value = m === "sueno" ? 300 : 30;
    try { history.replaceState(null, "", "/medir?modo=" + m); } catch {}
    lineasUmbral(gDb.scales.x?.max || 60);
    gDb.update();
  }
  document.querySelectorAll(".modo").forEach((b) => b.addEventListener("click", () => !audio && cargarModo(b.dataset.modo)));

  // ------------------------------------------------------------- audio
  async function iniciar() {
    if (!navigator.mediaDevices?.getUserMedia) {
      estado("mala", "Este navegador no permite usar el micrófono aquí. Abre la app en http://localhost o por HTTPS.");
      return;
    }
    let stream;
    try {
      // Se desactivan los filtros del navegador para medir el ruido real.
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
      });
    } catch (e) {
      estado("mala", "No se pudo acceder al micrófono: " + e.message);
      return;
    }
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const src = ctx.createMediaStreamSource(stream);
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 2048;
    src.connect(analyser);
    // se guarda `src` para que el navegador no lo libere (si no, el audio se corta)
    audio = { ctx, stream, src, analyser, buf: new Float32Array(analyser.fftSize) };
    if (ctx.state === "suspended") { try { await ctx.resume(); } catch {} }
    if (ctx.state !== "running") {
      // Algunos navegadores exigen un toque del usuario para activar el audio.
      const activar = () => { ctx.resume(); estado("neutro", "Midiendo… el análisis aparece en unos segundos."); };
      document.addEventListener("pointerdown", activar, { once: true });
      setTimeout(() => ctx.state !== "running" && estado("regular", "Toca en cualquier parte de la pantalla para activar el micrófono."), 50);
    }

    try {
      sesion = (await pedirJSON("/api/sesion", { modo })).id;
    } catch (e) {
      // sin servidor se puede seguir midiendo; el id se usa al reenviar la serie
      sesion = "local" + Date.now().toString(36);
      estado("regular", "No se pudo crear la sesión en el servidor: " + e.message);
    }
    $("pie-sesion").textContent = "sesión " + sesion;
    $("btn-csv").classList.remove("deshabilitado");

    // reinicia gráficas y el resumen anterior
    gDb.data.datasets.forEach((d) => (d.data = []));
    gDer.data.datasets[0].data = [];
    crudo = []; derivadaCruda = [];
    Object.values(GRAFICAS).forEach((g) => g.resetZoom());
    $("resumen").hidden = true;
    $("resumen-vacio").hidden = false;
    $("punto-resumen").hidden = true;
    mostrarPantalla(0);
    lineasUmbral(60);
    t0 = performance.now();
    segundoActual = 0; lecturasSegundo = []; pendientes = [];

    timerLectura = setInterval(leer, 100);
    timerEnvio = setInterval(enviar, 2000);
    $("btn-iniciar").disabled = true;
    $("btn-detener").disabled = false;
    document.querySelectorAll(".modo").forEach((b) => (b.disabled = true));
    estado("neutro", "Midiendo… el análisis aparece en unos segundos.");
    $("alertas").innerHTML = "";

    if ("Notification" in window && Notification.permission === "default") Notification.requestPermission();
    try { wakeLock = await navigator.wakeLock?.request("screen"); } catch { /* opcional */ }
  }

  async function detener() {
    clearInterval(timerLectura); clearInterval(timerEnvio);
    audio?.stream.getTracks().forEach((t) => t.stop());
    audio?.ctx.close();
    audio = null;
    wakeLock?.release?.(); wakeLock = null;
    $("btn-detener").disabled = true;
    $("db-actual").textContent = "--";
    $("barra-nivel").style.width = "0";
    estado("neutro", "Analizando la sesión…");

    // envía lo pendiente y pide el análisis final con recomendaciones
    while (enviando) await new Promise((r) => setTimeout(r, 100));
    await enviar();
    try {
      // se envía la serie completa: en Vercel la instancia que responde puede
      // no tener la sesión en memoria
      const fin = await pedirJSON(`/api/sesion/${sesion}/finalizar`, {
        modo, todas: serieCompleta(), periodo_s: +$("cfg-periodo").value, intervalo_s: +$("cfg-intervalo").value,
      });
      if (fin.analisis?.n) mostrar(fin.analisis);
      mostrarResumen(fin.resumen);
      setTimeout(() => mostrarPantalla(2), 350);   // lleva al usuario a la pantalla 3
    } catch (e) {
      estado("mala", "No se pudo obtener el resumen final: " + e.message);
    }
    $("btn-iniciar").disabled = false;
    document.querySelectorAll(".modo").forEach((b) => (b.disabled = false));
  }

  const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  function mostrarResumen(r) {
    if (!r) return;
    const m = r.metricas || {};
    $("r-veredicto").className = "veredicto " + r.veredicto;
    $("r-veredicto").textContent = r.titulo;
    $("r-texto").textContent = r.texto;
    const items = [
      ["Duración", m.duracion], ["Leq (integral)", m.leq != null ? m.leq + " dB" : null],
      ["Ruido de fondo (L90)", m.l90_fondo != null ? m.l90_fondo + " dB" : null],
      ["Ruido de eventos (L10)", m.l10_eventos != null ? m.l10_eventos + " dB" : null],
      ["Tiempo idóneo", m.pct_idoneo != null ? m.pct_idoneo + " %" : null],
      ["Sobre el límite", m.pct_sobre_limite != null ? m.pct_sobre_limite + " %" : null],
      ["Picos altos", m.picos_altos], ["Peor intervalo", m.peor_intervalo],
    ].filter(([, v]) => v !== null && v !== undefined);
    $("r-metricas").innerHTML = items.map(([k, v]) => `<div><span>${k}</span><strong>${esc(v)}</strong></div>`).join("");
    $("r-recs").innerHTML = (r.recomendaciones || []).map((x) =>
      `<li class="${x.prioridad}"><span class="prio">prioridad ${x.prioridad}</span><b>${esc(x.titulo)}</b><p>${esc(x.detalle)}</p></li>`).join("");
    $("resumen").hidden = false;
    $("resumen-vacio").hidden = true;
    if (pantallaActual !== 2) $("punto-resumen").hidden = false;
    estado(r.veredicto === "sin datos" ? "neutro" : r.veredicto, r.titulo);
  }

  function leer() {
    if (!audio) return;
    audio.analyser.getFloatTimeDomainData(audio.buf);
    let suma = 0;
    for (const v of audio.buf) suma += v * v;
    const rms = Math.sqrt(suma / audio.buf.length);
    const dbfs = 20 * Math.log10(Math.max(rms, 1e-8));          // 0 dBFS = escala completa
    const db = Math.max(0, dbfs + Number($("cfg-offset").value || 0));
    audio.ultimoDbfs = dbfs;

    $("db-actual").textContent = db.toFixed(0);
    const pct = Math.min(100, (db / 100) * 100);
    $("barra-nivel").style.width = pct + "%";
    $("barra-nivel").style.background = db <= umbrales.idoneo ? COLORES.buena : db <= umbrales.limite ? COLORES.regular : COLORES.mala;

    const t = (performance.now() - t0) / 1000;
    const seg = Math.floor(t);
    if (seg !== segundoActual && lecturasSegundo.length) {
      // promedio ENERGÉTICO del segundo (no aritmético): 10·log10(mean(10^(L/10)))
      const e = lecturasSegundo.reduce((a, L) => a + 10 ** (L / 10), 0) / lecturasSegundo.length;
      const L = 10 * Math.log10(e);
      const muestra = [segundoActual + 1, +L.toFixed(2)];
      pendientes.push(muestra);
      crudo.push({ x: muestra[0], y: muestra[1] });
      lineasUmbral(muestra[0]);
      redibujar();
      lecturasSegundo = [];
      segundoActual = seg;
    }
    lecturasSegundo.push(db);
  }

  // ------------------------------------------------------------- servidor
  async function enviar() {
    if (!sesion || enviando || !pendientes.length) return;
    enviando = true;
    const lote = pendientes.splice(0);
    const cuerpo = { modo, muestras: lote, periodo_s: +$("cfg-periodo").value, intervalo_s: +$("cfg-intervalo").value };
    try {
      let a;
      try {
        a = await pedirJSON(`/api/sesion/${sesion}/muestras`, cuerpo);
      } catch (e) {
        if (e.status !== 404) throw e;
        // esta instancia del servidor no conoce la sesión: se reenvía la serie completa
        a = await pedirJSON(`/api/sesion/${sesion}/muestras`, { ...cuerpo, todas: serieCompleta() });
      }
      mostrar(a);
    } catch (e) {
      pendientes.unshift(...lote);   // reintenta en el próximo envío
    } finally { enviando = false; }
  }

  const serieCompleta = () => crudo.map((p) => [p.x, p.y]);

  // CSV generado en el navegador (no depende de la memoria del servidor)
  $("btn-csv").addEventListener("click", (ev) => {
    ev.preventDefault();
    if (!crudo.length) return;
    const texto = "t_segundos,db_aprox\n" + crudo.map((p) => `${p.x},${p.y}`).join("\n") + "\n";
    const url = URL.createObjectURL(new Blob([texto], { type: "text/csv" }));
    const a = document.createElement("a");
    a.href = url; a.download = `aurora_${sesion || "sesion"}.csv`;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });

  function mostrar(a) {
    if (!a.n) return;
    // derivada (alineada con las muestras del servidor: una por segundo)
    derivadaCruda = a.derivada.map((d, i) => ({ x: crudo[i]?.x ?? i + 1, y: d }));
    gDb.data.datasets[1].data = a.picos.map((p) => ({ x: p.t, y: p.db }));
    redibujar();

    $("k-leq").textContent = num(a.leq_total) + " dB";
    $("k-leqm").textContent = num(a.leq_movil) + " dB";
    $("k-max").textContent = num(a.l_max) + " dB";
    $("k-picos").textContent = a.picos.length;
    $("k-min").textContent = num(a.l_min) + " dB";
    $("k-dur").textContent = fmtT(a.duracion_s);
    $("k-exceso").textContent = num(a.exceso_db_s, 0) + " dB·s";
    $("k-calidad").textContent = `${TXT_CAL[a.estado]} (${a.puntaje})`;
    $("k-calidad").style.color = COLORES[a.estado];

    estado(a.alertas.length ? "mala" : a.estado, a.mensaje);
    $("alertas").innerHTML = a.alertas.map((t) => `<li>⚠ ${t}</li>`).join("");
    if (a.alertas.length) notificar(a.alertas[0]);

    // calidad por intervalos
    gCal.$intervalos = a.intervalos;
    gCal.data.labels = a.intervalos.map((i) => `${fmtT(i.desde)}–${fmtT(i.hasta)}`);
    gCal.data.datasets[0].data = a.intervalos.map((i) => i.puntaje);
    gCal.data.datasets[0].backgroundColor = a.intervalos.map((i) => COLORES[i.calidad]);
    gCal.update("none");

    $("t-picos").innerHTML = a.picos.length
      ? a.picos.slice(-50).reverse().map((p) => `<tr><td>${fmtT(p.t)}</td><td>${p.db} dB</td><td>+${p.prominencia} dB</td><td>${p.subida_max} dB/s</td></tr>`).join("")
      : `<tr><td colspan="4" class="vacio">Sin picos todavía</td></tr>`;
    $("t-tasas").innerHTML = a.tasas.length
      ? a.tasas.slice(-50).reverse().map((p) => `<tr><td>${fmtT(p.desde)}–${fmtT(p.hasta)}</td><td>${p.tasa_media > 0 ? "+" : ""}${p.tasa_media} dB/s</td><td>${p.subida_max}</td><td>${p.bajada_max}</td></tr>`).join("")
      : `<tr><td colspan="4" class="vacio">Sin datos</td></tr>`;
  }

  function estado(clase, texto) {
    $("estado").className = "estado " + clase;
    $("estado").textContent = texto;
  }

  function notificar(texto) {
    const ahora = Date.now();
    if (ahora - ultimaNotificacion < 5 * 60 * 1000) return;   // máx. una cada 5 min
    ultimaNotificacion = ahora;
    if ("Notification" in window && Notification.permission === "granted") {
      new Notification("Proyecto Aurora", { body: texto });
    }
  }

  // ------------------------------------------------------------- calibración
  $("btn-calibrar").addEventListener("click", () => {
    const ref = Number($("cfg-ref").value);
    if (!audio || !isFinite(ref) || !$("cfg-ref").value) {
      estado("regular", "Para calibrar, inicia la medición y escribe el valor que marca el sonómetro de referencia.");
      return;
    }
    $("cfg-offset").value = Math.round(ref - audio.ultimoDbfs);
    try { localStorage.setItem("aurora-offset", $("cfg-offset").value); } catch {}
  });
  $("cfg-offset").addEventListener("change", () => { try { localStorage.setItem("aurora-offset", $("cfg-offset").value); } catch {} });
  try { const o = localStorage.getItem("aurora-offset"); if (o) $("cfg-offset").value = o; } catch {}

  $("btn-iniciar").addEventListener("click", iniciar);
  $("btn-detener").addEventListener("click", detener);
  // Si se llegó desde «Comenzar a escuchar» en el inicio (?escuchar=1), se empieza solo.
  const autoEscuchar = new URLSearchParams(location.search).get("escuchar") === "1";
  cargarModo(document.body.dataset.modo === "sueno" ? "sueno" : "estudio").then(() => {
    if (autoEscuchar) setTimeout(iniciar, 500);   // tras la animación de entrada
  });
})();
