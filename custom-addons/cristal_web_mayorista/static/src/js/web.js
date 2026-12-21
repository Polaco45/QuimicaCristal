/* Web Cristal Mayorista — JS propio, sin librerías.
   Maneja el carrito (barra de abajo / panel al costado), los botones de agregar y de
   cantidad, la pantalla "Mi pedido" y la de confirmar. */
(function () {
  'use strict';

  var body = document.body;
  var page = body.dataset.page || '';
  var cart = {};
  try { cart = JSON.parse(body.dataset.cart || '{}'); } catch (e) { cart = {}; }
  cart.lines = cart.lines || [];

  // ───────── Utilidades ─────────
  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function money(v) {
    return '$' + Math.round(v || 0).toString().replace(/\B(?=(\d{3})+(?!\d))/g, '.');
  }
  function rpc(url, params) {
    return fetch(url, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ jsonrpc: '2.0', method: 'call', params: params || {} })
    }).then(function (r) { return r.json(); }).then(function (data) {
      if (data.error) {
        var msg = (data.error.data && data.error.data.message) || data.error.message || 'Error';
        throw new Error(msg);
      }
      return data.result;
    });
  }
  var toastTimer;
  function toast(text) {
    var t = $('#toast');
    if (!t) { return; }
    t.textContent = text;
    t.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.classList.remove('show'); }, 2600);
  }
  function fail() { toast('No pudimos guardar el cambio. Probá de nuevo.'); }

  function qtyOf(pid) {
    for (var i = 0; i < cart.lines.length; i++) {
      if (cart.lines[i].product_id === pid) { return cart.lines[i].qty; }
    }
    return 0;
  }
  function offerQty(oid) {
    for (var i = 0; i < cart.lines.length; i++) {
      if (cart.lines[i].offer_id === oid) { return cart.lines[i].qty; }
    }
    return 0;
  }

  // ───────── Barra "Mi pedido" y panel lateral ─────────
  function renderBar() {
    var bar = $('#bar');
    if (bar) {
      bar.hidden = !cart.count;
      var n = cart.count || 0;
      $('#bar-left').textContent = 'Mi pedido · ' + n + (n === 1 ? ' producto' : ' productos');
      $('#bar-right').textContent = (cart.total_txt || '$0') + ' ›';
      var hint = $('#bar-hint');
      if (cart.free_from && cart.total > 0) {
        hint.innerHTML = cart.missing_free > 0
          ? 'Te faltan <b>' + esc(cart.missing_free_txt) + '</b> para el envío gratis en Río Cuarto'
          : '<b>Envío gratis</b> en Río Cuarto y Las Higueras';
      } else { hint.innerHTML = ''; }
    }
    var side = $('#side-box');
    if (side) {
      var h = '<p class="side-title">Mi pedido</p>';
      if (!cart.lines.length) {
        h += '<p class="side-empty">Todavía no agregaste nada.</p>';
      } else {
        cart.lines.forEach(function (l) {
          h += '<div class="side-line"><span>' + esc(l.qty) + ' × ' + esc(l.name) +
            (l.label ? ' (' + esc(l.label) + ')' : '') + '</span><span>' + esc(l.subtotal_txt) + '</span></div>';
        });
        h += '<div class="side-total"><span>Total</span><span>' + esc(cart.total_txt) + '</span></div>';
        if (cart.missing_free > 0) {
          h += '<p class="tnote">Te faltan <b>' + esc(cart.missing_free_txt) + '</b> para el envío gratis en Río Cuarto.</p>';
        }
        h += '<a class="btn btn-primary btn-block" href="/pedido" style="margin-top:12px">Ver mi pedido</a>';
      }
      side.innerHTML = h;
    }
  }
  function setCart(data, pulse) {
    if (!data) { return; }
    cart = data;
    cart.lines = cart.lines || [];
    renderBar();
    renderAdders();
    if (page === 'cart') { renderCart(); }
    if (pulse) {
      var bar = $('#bar');
      if (bar) { bar.classList.remove('pulse'); void bar.offsetWidth; bar.classList.add('pulse'); }
    }
  }
  function setQty(pid, qty, name) {
    var before = qtyOf(pid);
    return rpc('/api/cwm/poner', { product_id: pid, qty: Math.max(0, qty) }).then(function (data) {
      setCart(data, qty > before);
      if (qty > before && name) { toast('Agregado: ' + name); }
      if (qty === 0 && before) { toast('Lo sacamos del pedido'); }
    }).catch(fail);
  }

  // ───────── Botones de agregar en las tarjetas ─────────
  function stepperHtml(q) {
    return '<div class="stepper"><button type="button" data-step="-1" aria-label="Uno menos">−</button>' +
      '<input type="number" inputmode="numeric" min="0" max="999" value="' + q + '" aria-label="Cantidad"/>' +
      '<button type="button" data-step="1" aria-label="Uno más">+</button></div>';
  }
  function renderAdders() {
    $$('.adder').forEach(function (el) {
      var pid = parseInt(el.dataset.pid, 10);
      var q = qtyOf(pid);
      var has = !!el.querySelector('.stepper');
      if (q && !has) { el.innerHTML = stepperHtml(q); }
      else if (!q && has) { el.innerHTML = '<button type="button" class="btn btn-primary btn-add" data-add="1">Agregar</button>'; }
      else if (q && has) { el.querySelector('input').value = q; }
    });
  }
  document.addEventListener('click', function (ev) {
    var add = ev.target.closest('.adder [data-add]');
    if (add) {
      var a = add.closest('.adder');
      setQty(parseInt(a.dataset.pid, 10), 1, a.dataset.name);
      return;
    }
    var step = ev.target.closest('.adder [data-step]');
    if (step) {
      var ad = step.closest('.adder');
      var pid = parseInt(ad.dataset.pid, 10);
      setQty(pid, qtyOf(pid) + parseInt(step.dataset.step, 10), ad.dataset.name);
      return;
    }
    var rep = ev.target.closest('[data-repeat]');
    if (rep) {
      rep.classList.add('is-busy');
      rpc('/api/cwm/repetir', { order_id: parseInt(rep.dataset.repeat, 10) }).then(function (data) {
        if (data.error) { toast(data.error); rep.classList.remove('is-busy'); return; }
        if (data.missing && data.missing.length) {
          sessionStorage.setItem('cwm_missing', JSON.stringify(data.missing));
        }
        location.href = '/pedido';
      }).catch(function () { rep.classList.remove('is-busy'); fail(); });
      return;
    }
    var chip = ev.target.closest('.pick-group .chip');
    if (chip) {
      $$('.chip', chip.closest('.pick-group')).forEach(function (c) {
        c.setAttribute('aria-pressed', c === chip ? 'true' : 'false');
      });
      return;
    }
    var offerAdd = ev.target.closest('[data-offer-add]');
    if (offerAdd) {
      var box = offerAdd.closest('[data-offer]');
      var oid = parseInt(box.dataset.offer, 10);
      var choices = {};
      $$('.pick-group', box).forEach(function (g) {
        var on = $('.chip[aria-pressed="true"]', g);
        if (on) { choices[g.dataset.line] = parseInt(on.dataset.val, 10); }
      });
      offerAdd.classList.add('is-busy');
      rpc('/api/cwm/oferta', { offer_id: oid, qty: offerQty(oid) + 1, choices: choices }).then(function (data) {
        offerAdd.classList.remove('is-busy');
        setCart(data, true);
        toast('Agregado: ' + ($('.offer-title', box) || {}).textContent);
        offerAdd.textContent = 'Agregar otro';
      }).catch(function () { offerAdd.classList.remove('is-busy'); fail(); });
    }
  });
  document.addEventListener('change', function (ev) {
    var inp = ev.target.closest('.adder .stepper input');
    if (inp) {
      var ad = inp.closest('.adder');
      setQty(parseInt(ad.dataset.pid, 10), parseInt(inp.value, 10) || 0, ad.dataset.name);
    }
  });

  // ───────── Producto ─────────
  function initProduct() {
    var wrap = $('#variants');
    var qtyBox = $('#pdp-qty');
    var addBtn = $('#pdp-add');
    if (!wrap) { return; }
    function selected() { return $('.chip[aria-pressed="true"]', wrap) || $('.chip:not([disabled])', wrap); }
    function refresh() {
      var sel = selected();
      if (!sel) { return; }
      $('#pdp-amount').textContent = sel.dataset.price;
      $('#pdp-tier').textContent = sel.dataset.tier || '';
      var have = qtyOf(parseInt(sel.dataset.pid, 10));
      var note = $('#pdp-incart');
      if (note) {
        note.hidden = !have;
        note.innerHTML = have ? 'Ya tenés ' + have + ' en tu pedido. <a href="/pedido">Ver mi pedido</a>' : '';
      }
    }
    wrap.addEventListener('click', function (ev) {
      var chip = ev.target.closest('.chip');
      if (!chip || chip.disabled) { return; }
      $$('.chip', wrap).forEach(function (c) { c.setAttribute('aria-pressed', c === chip ? 'true' : 'false'); });
      refresh();
    });
    if (qtyBox) {
      var input = $('input', qtyBox);
      qtyBox.addEventListener('click', function (ev) {
        var b = ev.target.closest('[data-step]');
        if (!b) { return; }
        input.value = Math.max(1, Math.min(999, (parseInt(input.value, 10) || 1) + parseInt(b.dataset.step, 10)));
      });
    }
    if (addBtn) {
      addBtn.addEventListener('click', function () {
        var sel = selected();
        if (!sel) { toast('Elegí una opción'); return; }
        var pid = parseInt(sel.dataset.pid, 10);
        var n = Math.max(1, parseInt($('input', qtyBox).value, 10) || 1);
        var name = ($('.pdp h1') || {}).textContent;
        addBtn.classList.add('is-busy');
        setQty(pid, qtyOf(pid) + n, name).then(function () {
          addBtn.classList.remove('is-busy');
          $('input', qtyBox).value = 1;
          refresh();
        });
      });
    }
    refresh();
  }

  // ───────── Mi pedido ─────────
  function bidState() {
    try { return JSON.parse(sessionStorage.getItem('cwm_bid') || 'null'); } catch (e) { return null; }
  }
  function bidNuevos() {
    var st = bidState();
    if (!st || st.n !== cart.bidones) { return -1; }
    return st.nuevos;
  }
  function setBid(nuevos) {
    sessionStorage.setItem('cwm_bid', JSON.stringify({ n: cart.bidones, nuevos: nuevos }));
  }
  function renderCart() {
    var root = $('#cart-root');
    var cta = $('#cart-cta');
    if (!root) { return; }
    if (!cart.lines.length) {
      root.innerHTML = '<section class="empty"><p class="empty-title">Tu pedido está vacío.</p>' +
        '<p class="muted">Buscá lo que necesitás o elegí una sección.</p>' +
        '<a class="btn btn-primary btn-block" style="margin-top:14px" href="/">Ver productos</a></section>';
      cta.hidden = true;
      return;
    }
    var h = '';
    var missing = null;
    try { missing = JSON.parse(sessionStorage.getItem('cwm_missing') || 'null'); } catch (e) { missing = null; }
    if (missing && missing.length) {
      h += '<p class="warn">Cargamos tu pedido anterior. Esto ya no lo tenemos: ' + esc(missing.join(', ')) + '.</p>';
      sessionStorage.removeItem('cwm_missing');
    }
    cart.lines.forEach(function (l) {
      h += '<div class="cline" data-key="' + esc(l.key) + '">' +
        '<div class="cline-top"><div class="cline-img"><img src="' + esc(l.img) + '" alt="" loading="lazy"/></div>' +
        '<div><p class="cline-name">' + esc(l.name) + '</p>' +
        (l.label ? '<p class="cline-sub">' + esc(l.label) + '</p>' : '') +
        '<p class="cline-sub">' + esc(l.unit) + ' · ' + esc(l.price_txt) + ' c/u</p>' +
        (l.available === false ? '<p class="cline-sub" style="color:#B3261E">Sin stock ahora: puede que no lo podamos mandar.</p>' : '') +
        '</div></div>' +
        '<div class="cline-bottom">' + stepperHtml(l.qty) +
        '<span class="cline-total">' + esc(l.subtotal_txt) + '</span></div>' +
        '<button type="button" class="cline-del" data-del="1">Quitar</button></div>';
    });
    if (cart.free_from) {
      var pct = Math.min(100, Math.round((cart.total / cart.free_from) * 100));
      var ok = cart.missing_free <= 0;
      h += '<section class="freebar' + (ok ? ' freebar-ok' : '') + '">' +
        '<p class="freebar-txt">' + (ok ? '¡Tenés envío gratis en Río Cuarto y Las Higueras!'
          : 'Te faltan ' + esc(cart.missing_free_txt) + ' para el envío gratis') + '</p>' +
        '<div class="freebar-track"><div class="freebar-fill" style="width:' + pct + '%"></div></div>' +
        '<p class="freebar-note">' + (ok ? 'Vale para Río Cuarto y Las Higueras.'
          : 'En Río Cuarto y Las Higueras, desde ' + esc(cart.free_from_txt) + ' el envío es gratis. Si no, sale ' + esc(cart.ship_txt) + '.') + '</p></section>';
    }
    if (cart.bidones > 0) {
      var nv = bidNuevos();
      var n = cart.bidones;
      h += '<section class="qbox" id="bid"><p class="qbox-title">¿Tenés bidones vacíos para devolver?</p>' +
        '<p>Tu pedido lleva ' + n + (n === 1 ? ' bidón' : ' bidones') + ' de 20 L. Los vacíos con tapa se canjean sin cargo; cada bidón nuevo tiene un costo.</p>' +
        '<div class="seg">' +
        '<button type="button" data-bid="all" aria-pressed="' + (nv === 0) + '">' + (n === 1 ? 'Sí, lo tengo' : 'Sí, los ' + n) + '</button>' +
        (n > 1 ? '<button type="button" data-bid="some" aria-pressed="' + (nv > 0 && nv < n) + '">Algunos</button>' : '') +
        '<button type="button" data-bid="none" aria-pressed="' + (nv === n) + '">No tengo</button></div>' +
        (nv > 0 && nv < n ? '<div class="bid-count"><span>¿Cuántos vacíos tenés?</span>' +
          '<div class="stepper" id="bid-step"><button type="button" data-bstep="-1" aria-label="Uno menos">−</button>' +
          '<input type="number" readonly="readonly" value="' + (n - nv) + '"/>' +
          '<button type="button" data-bstep="1" aria-label="Uno más">+</button></div></div>' : '') +
        '</section>';
    }
    h += '<section class="totals"><div class="trow"><span>Productos</span><span>' + esc(cart.total_txt) + '</span></div>' +
      '<p class="tnote">El envío y el total final los ves en el paso siguiente. Si retirás en el local no pagás envío.</p></section>';
    root.innerHTML = h;
    cta.hidden = false;
  }
  function initCart() {
    var root = $('#cart-root');
    root.addEventListener('click', function (ev) {
      var line = ev.target.closest('.cline');
      var bid = ev.target.closest('[data-bid]');
      var bstep = ev.target.closest('[data-bstep]');
      if (bid) {
        var n = cart.bidones;
        if (bid.dataset.bid === 'all') { setBid(0); }
        else if (bid.dataset.bid === 'none') { setBid(n); }
        else { setBid(Math.max(1, Math.floor(n / 2))); }
        renderCart();
        return;
      }
      if (bstep) {
        var nv = bidNuevos();
        var have = (cart.bidones - nv) + parseInt(bstep.dataset.bstep, 10);
        have = Math.max(1, Math.min(cart.bidones - 1, have));
        setBid(cart.bidones - have);
        renderCart();
        return;
      }
      if (!line) { return; }
      var l = cart.lines.filter(function (x) { return x.key === line.dataset.key; })[0];
      if (!l) { return; }
      var q = l.qty;
      var st = ev.target.closest('[data-step]');
      if (st) { q += parseInt(st.dataset.step, 10); }
      else if (ev.target.closest('[data-del]')) { q = 0; }
      else { return; }
      updateLine(l, q);
    });
    root.addEventListener('change', function (ev) {
      var inp = ev.target.closest('.cline .stepper input');
      if (!inp) { return; }
      var key = inp.closest('.cline').dataset.key;
      var l = cart.lines.filter(function (x) { return x.key === key; })[0];
      if (l) { updateLine(l, parseInt(inp.value, 10) || 0); }
    });
    renderCart();
  }
  function updateLine(l, q) {
    q = Math.max(0, q);
    if (l.offer_id) {
      return rpc('/api/cwm/oferta', { offer_id: l.offer_id, qty: q }).then(function (d) { setCart(d); }).catch(fail);
    }
    return setQty(l.product_id, q);
  }

  // ───────── Confirmar ─────────
  function initConfirm() {
    var form = $('#confirm');
    var mode = 'envio';
    var pay = null;
    var cityTimer;
    var lastPreview = null;
    var verified = form.dataset.verified === '1';
    function f(name) { return form.elements[name]; }
    function setMode(m) {
      mode = m;
      $$('#mode .option').forEach(function (b) { b.setAttribute('aria-pressed', b.dataset.mode === m ? 'true' : 'false'); });
      $('#envio-fields').hidden = m !== 'envio';
      preview();
    }
    function setErr(name, msg) {
      var p = $('[data-err="' + name + '"]', form);
      if (p) { p.textContent = msg || ''; }
      var inp = f(name);
      if (inp && inp.classList) { inp.classList.toggle('is-err', !!msg); }
    }
    function clearErrs() { $$('.field-err', form).forEach(function (p) { p.textContent = ''; }); $$('.is-err', form).forEach(function (i) { i.classList.remove('is-err'); }); }

    $('#mode').addEventListener('click', function (ev) {
      var b = ev.target.closest('.option');
      if (b && !b.disabled) { setMode(b.dataset.mode); }
    });
    $('#pay').addEventListener('click', function (ev) {
      var b = ev.target.closest('[data-pay]');
      if (!b) { return; }
      pay = b.dataset.pay;
      $$('#pay [data-pay]').forEach(function (x) { x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); });
      $('#pay-transf').hidden = pay !== 'transferencia';
      $('#pay-cash').hidden = pay !== 'efectivo';
      setErr('payment', '');
    });
    f('phone').addEventListener('change', function () {
      var v = f('phone').value;
      if ((v.replace(/\D/g, '')).length < 10) { return; }
      rpc('/api/cwm/celular', { phone: v }).then(function (r) {
        $('#phone-ok').hidden = !(r && r.known);
        if (r && r.known) { setErr('phone', ''); preview(); }
      }).catch(function () {});
    });
    function checkCity() {
      var city = f('city').value.trim();
      var box = $('#city-info');
      if (!city) { box.hidden = true; return; }
      rpc('/api/cwm/entrega', { city: city }).then(function (r) {
        if (!r || r.kind === 'empty') { box.hidden = true; return; }
        if (r.kind === 'maybe') {
          box.hidden = false;
          box.innerHTML = '¿Quisiste decir <b>' + esc(r.candidate) + '</b>? <button type="button" class="btn btn-outline" style="margin-top:8px;min-height:48px" data-city="' + esc(r.candidate) + '">Sí, ' + esc(r.candidate) + '</button>';
          return;
        }
        box.hidden = false;
        box.textContent = r.text || '';
        $('#mode-envio-line').textContent = r.envio ? r.text : 'A tu localidad no llegamos con envío.';
        var envBtn = $('#mode [data-mode="envio"]');
        if (!r.envio) {
          envBtn.disabled = true;
          if (mode === 'envio') { setMode('retiro'); toast('Para tu localidad, el pedido se retira en el local'); }
        } else { envBtn.disabled = false; preview(); }
      }).catch(function () {});
    }
    f('city').addEventListener('input', function () { clearTimeout(cityTimer); cityTimer = setTimeout(checkCity, 900); });
    f('city').addEventListener('change', function () { clearTimeout(cityTimer); checkCity(); });
    $('#city-info').addEventListener('click', function (ev) {
      var b = ev.target.closest('[data-city]');
      if (b) { f('city').value = b.dataset.city; checkCity(); }
    });

    var seq = 0;
    function preview() {
      var my = ++seq;
      var sum = $('#summary');
      sum.innerHTML = '<p class="muted">Calculando el total…</p>';
      rpc('/api/cwm/calcular', {
        city: mode === 'envio' ? (f('city').value.trim() || null) : null,
        delivery_mode: mode, bidones_nuevos: bidNuevosConfirm()
      }).then(function (s) {
        if (my !== seq) { return; }
        lastPreview = s;
        renderSummary(s);
      }).catch(function () { if (my === seq) { sum.innerHTML = '<p class="alert">No pudimos calcular el total. Probá de nuevo.</p>'; } });
    }
    function bidNuevosConfirm() {
      var st = bidState();
      return st ? st.nuevos : -1;
    }
    function renderSummary(s) {
      var sum = $('#summary');
      var h = '';
      (s.warnings || []).forEach(function (w) { h += '<p class="warn">' + esc(w) + '</p>'; });
      if (s.blocked && !(s.lines || []).length) {
        h += '<p class="alert">' + esc(s.blocked) + '</p>';
        sum.innerHTML = h;
        $('#place').disabled = true;
        return;
      }
      h += '<div class="totals">';
      (s.lines || []).forEach(function (l) {
        h += '<div class="trow"><span>' + esc(l.qty) + ' × ' + esc(l.name) + '</span><span>' + esc(l.txt) + '</span></div>';
      });
      (s.extras || []).forEach(function (x) {
        h += '<div class="trow"><span>' + esc(x.name) + '</span><span>' + esc(x.txt) + '</span></div>';
      });
      h += '<div class="trow trow-total"><span>Total</span><span>' + esc(s.total_txt) + '</span></div>';
      if (s.discount_txt) { h += '<p class="tnote">' + esc(s.discount_txt) + '</p>'; }
      if (s.delivery && s.delivery.text) { h += '<p class="tnote">' + esc(s.delivery.text) + '</p>'; }
      if (s.missing_free_txt) { h += '<p class="tnote">Sumando ' + esc(s.missing_free_txt) + ' más en productos, el envío es gratis.</p>'; }
      if (s.bidones_needed && bidNuevosConfirm() < 0) {
        h += '<p class="tnote">Va en ' + s.bidones_needed + ' bidón(es) de 20 L con recambio: entregá los vacíos con tapa. Cada bidón nuevo sale ' + esc(s.bidon_price_txt) + '.</p>';
      }
      h += '</div>';
      if (s.blocked) {
        h += '<p class="alert">' + esc(s.blocked) +
          (mode === 'envio' ? '<br/><button type="button" class="btn btn-outline" data-to-pickup="1">Mejor lo retiro en el local</button>' : '') +
          '</p>';
      }
      sum.innerHTML = h;
      $('#place').textContent = 'Hacer el pedido · ' + (s.total_txt || '');
      $('#place').disabled = !!s.blocked;
    }
    $('#summary').addEventListener('click', function (ev) {
      if (ev.target.closest('[data-to-pickup]')) { setMode('retiro'); }
    });
    form.addEventListener('submit', function (ev) {
      ev.preventDefault();
      clearErrs();
      var msg = $('#place-msg');
      msg.hidden = true;
      var bad = false;
      if (!verified && f('phone').value.replace(/\D/g, '').length < 10) { setErr('phone', 'Escribí tu celular con característica (ej: 358 412 3456).'); bad = true; }
      if (!pay) { setErr('payment', 'Elegí cómo pagás.'); bad = true; }
      if (bad) { var e = $('.field-err:not(:empty)', form); if (e) { e.scrollIntoView({ block: 'center', behavior: 'smooth' }); } return; }
      var btn = $('#place');
      btn.classList.add('is-busy');
      btn.textContent = 'Enviando el pedido…';
      rpc('/api/cwm/hacer', {
        phone: f('phone').value, name: f('name').value, email: f('email').value,
        street: f('street').value, city: f('city').value, delivery_mode: mode, payment: pay,
        note: f('note').value, bidones_nuevos: bidNuevosConfirm()
      }).then(function (r) {
        if (r.ok && r.redirect) { sessionStorage.removeItem('cwm_bid'); location.href = r.redirect; return; }
        btn.classList.remove('is-busy');
        btn.textContent = 'Hacer el pedido' + (lastPreview && lastPreview.total_txt ? ' · ' + lastPreview.total_txt : '');
        if (r.errors) {
          Object.keys(r.errors).forEach(function (k) { setErr(k, r.errors[k]); });
          var first = $('.field-err:not(:empty)', form);
          if (first) { first.scrollIntoView({ block: 'center', behavior: 'smooth' }); }
        }
        if (r.message) {
          msg.hidden = false;
          msg.textContent = r.message;
          if (r.only_pickup) { setMode('retiro'); }
          msg.scrollIntoView({ block: 'center', behavior: 'smooth' });
        }
      }).catch(function () {
        btn.classList.remove('is-busy');
        btn.textContent = 'Hacer el pedido';
        msg.hidden = false;
        msg.textContent = 'No pudimos enviar el pedido. Revisá tu conexión y probá de nuevo, o escribinos por WhatsApp.';
      });
    });
    if (f('city').value.trim()) { checkCity(); }
    preview();
  }

  // ───────── Arranque ─────────
  renderBar();
  renderAdders();
  if (page === 'product') { initProduct(); }
  if (page === 'cart') { initCart(); }
  if (page === 'confirm') { initConfirm(); }
})();
