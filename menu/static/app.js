/* SPDX-License-Identifier: GPL-3.0-or-later · Amigo Invidente · Code por Hombrelobo */
// Gestión Menú — pequeños detalles de interfaz (sin dependencias)
(function () {
  // Copiar al portapapeles
  document.querySelectorAll('[data-copiar]').forEach(function (b) {
    b.addEventListener('click', function () {
      var texto = b.dataset.copiar, original = b.textContent;
      function ok() { b.textContent = '¡Copiado!'; setTimeout(function () { b.textContent = original; }, 1600); }
      if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(texto).then(ok, function () { window.prompt('Copia:', texto); });
      else window.prompt('Copia:', texto);
    });
  });

  // Compartir (menú nativo del móvil o WhatsApp)
  document.querySelectorAll('[data-compartir]').forEach(function (b) {
    b.addEventListener('click', function () {
      var url = b.dataset.compartir, texto = b.dataset.texto || '';
      if (navigator.share) { navigator.share({ title: document.title, text: texto, url: url }).catch(function () {}); }
      else window.open('https://wa.me/?text=' + encodeURIComponent(texto + ' ' + url), '_blank');
    });
  });

  // Nombre del archivo de copia elegido
  var copia = document.getElementById('copia');
  if (copia) copia.addEventListener('change', function () {
    var n = document.getElementById('copia-nombre');
    if (n && copia.files[0]) n.textContent = '✓ ' + copia.files[0].name;
  });

  // Cuenta atrás (parte de los segundos que calcula el servidor: no depende del reloj del móvil)
  document.querySelectorAll('.cuenta-atras[data-restante]').forEach(function (c) {
    var fin = Date.now() + parseInt(c.dataset.restante, 10) * 1000;
    function dos(n) { return (n < 10 ? '0' : '') + n; }
    function pintar() {
      var r = Math.max(0, Math.round((fin - Date.now()) / 1000));
      if (r <= 0) {
        c.innerHTML = '<div class="cuenta-titulo fin"></div>';
        c.firstChild.textContent = c.dataset.fin;
        clearInterval(t);
        return;
      }
      var u = { d: Math.floor(r / 86400), h: dos(Math.floor(r % 86400 / 3600)), m: dos(Math.floor(r % 3600 / 60)), s: dos(r % 60) };
      Object.keys(u).forEach(function (k) { var b = c.querySelector('[data-u="' + k + '"]'); if (b) b.textContent = u[k]; });
    }
    var t = setInterval(pintar, 1000);
    if (parseInt(c.dataset.restante, 10) > 0) pintar();
  });

  // Confirmación para acciones peligrosas
  document.querySelectorAll('[data-confirmar]').forEach(function (f) {
    f.addEventListener('submit', function (e) { if (!window.confirm(f.dataset.confirmar)) e.preventDefault(); });
  });

  // «Menú fuera de lista»: el cuadro para explicarlo solo aparece con la casilla marcada
  document.querySelectorAll('[data-fuera]').forEach(function (caja) {
    var casilla = caja.querySelector('input[type=checkbox]');
    function pintar() { caja.classList.toggle('cerrada', !casilla.checked); }
    casilla.addEventListener('change', pintar); pintar();
  });

  // Ajustes: añadir otra fila de contacto para la comanda
  document.querySelectorAll('[data-anadir-contacto]').forEach(function (b) {
    b.addEventListener('click', function () {
      var filas = document.querySelector('[data-filas-contacto]');
      var nueva = filas.lastElementChild.cloneNode(true);
      nueva.querySelectorAll('input').forEach(function (i) { i.value = ''; });
      filas.appendChild(nueva);
      nueva.querySelector('input').focus();
    });
  });

  // Envío por WhatsApp desde el panel: se abre en otra pestaña y la fila se marca al momento
  document.querySelectorAll('form[data-enviado]').forEach(function (f) {
    f.addEventListener('submit', function () {
      var li = f.closest('li'), btn = f.querySelector('button');
      setTimeout(function () {
        if (btn) btn.textContent = '💬 Reenviar';
        if (li) li.classList.add('recien-enviado');
      }, 300);
    });
  });

  // Empezar de cero: el botón solo se activa al escribir la frase exacta
  document.querySelectorAll('input[data-frase]').forEach(function (inp) {
    var btn = inp.form.querySelector('[data-boton-frase]');
    function normal(t) { return t.trim().replace(/\s+/g, ' ').toUpperCase(); }
    function pintar() { btn.disabled = normal(inp.value) !== inp.dataset.frase; }
    inp.addEventListener('input', pintar); pintar();
  });
})();
