/* Proyecto Aurora - transición entre páginas.
 *
 * Al pulsar un enlace interno (inicio -> medidor, o volver), un "telón" con los
 * colores de la aurora se expande como un círculo desde el punto del clic,
 * y en la página nueva se retira suavemente. Si el usuario pidió menos
 * movimiento en su sistema (prefers-reduced-motion), se navega sin animación.
 */
(() => {
  const telon = document.querySelector(".telon");
  const menosMovimiento = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const CLAVE = "aurora-transicion";

  // 1) Llegada: si venimos de una transición, el telón empieza cubriendo y se retira.
  let venimos = false;
  try { venimos = sessionStorage.getItem(CLAVE) === "1"; sessionStorage.removeItem(CLAVE); } catch {}
  if (telon && venimos && !menosMovimiento) {
    telon.classList.add("cubre");
    requestAnimationFrame(() => requestAnimationFrame(() => {
      telon.classList.add("retirar");
      document.body.classList.add("aparecer");
      setTimeout(() => telon.classList.remove("cubre", "retirar"), 900);
    }));
  }

  // 2) Salida: enlaces internos con clase .transicion
  document.addEventListener("click", (e) => {
    const a = e.target.closest("a.transicion");
    if (!a || !telon || menosMovimiento) return;
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
    const destino = a.getAttribute("href");
    if (!destino || destino.startsWith("#") || a.target === "_blank") return;
    e.preventDefault();
    const x = e.clientX || window.innerWidth / 2;
    const y = e.clientY || window.innerHeight / 2;
    telon.style.setProperty("--x", x + "px");
    telon.style.setProperty("--y", y + "px");
    telon.querySelector(".telon-texto")?.replaceChildren(
      document.createTextNode(destino.startsWith("/medir") ? "Preparando el medidor…" : "Volviendo al inicio…"));
    telon.classList.add("expandir");
    document.body.classList.add("saliendo");
    try { sessionStorage.setItem(CLAVE, "1"); } catch {}
    setTimeout(() => { window.location.href = destino; }, 650);
  });

  // 3) Al volver con el botón "atrás" (caché del navegador) se quita el telón.
  window.addEventListener("pageshow", (e) => {
    if (e.persisted && telon) {
      telon.classList.remove("expandir", "cubre", "retirar");
      document.body.classList.remove("saliendo");
    }
  });
})();
