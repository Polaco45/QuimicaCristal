# -*- coding: utf-8 -*-
"""
Tool: create_sale_order

Crea/actualiza UNA cotización (sale.order draft) por cliente.

Reglas de negocio (v1.21):
- COTIZACIÓN ÚNICA: si el cliente ya tiene un borrador abierto (colgado de su
  oportunidad), NO se crea otro: se agregan/mergean las líneas en ESE. Nunca
  varios presupuestos para el mismo cliente.
- MÍNIMO A GRANEL: 20 L por producto, SIN excepción. Si piden menos, se rechaza
  esa línea.
- MÍNIMO DE COMPRA: $50.000 (se comunica + upsell). Piso duro: $39.990 — NO se
  puede cotizar/enviar por menos. Entre 39.990 y 50.000 se permite pero se avisa
  para hacer upsell.
- STOCK: los productos de DISTRIBUCIÓN/secos sin stock se marcan (sin_stock) para
  que el bot ofrezca una alternativa / escale. Los de fabricación a granel se
  producen a pedido → siempre disponibles.
"""
import logging

from odoo import fields

from .base import AgentTool
from ..tool_registry import ToolRegistry

_logger = logging.getLogger(__name__)


class _RouteBelowMin(Exception):
    """Pedido de ruta por debajo del mínimo: dispara el rollback del savepoint
    (no se crea nada). args[0] = dict con el detalle para responderle al bot."""


def _fmt_money(value):
    return '${:,.0f}'.format(value or 0).replace(',', '.')


@ToolRegistry.register
class CreateSaleOrder(AgentTool):
    name = "create_sale_order"

    # Reglas de negocio
    GRANEL_MIN_L = 20          # mínimo a granel por producto, SIN excepción
    COMPRA_MIN = 50000.0       # compra mínima oficial (comunicar + upsell)
    COMPRA_PISO = 39990.0      # piso duro: NO cotizar/enviar por menos
    CF_PRICELIST = 'L.C 1'     # precio público (consumidor final)
    CF_FREE_SHIPPING = 65000.0  # respaldo; el monto real sale del método de consumidor final
    CF_CARRIER_ID = 14          # "Envío a Domicilio" de la web: $6.500, gratis desde $65.000

    description = (
        "Crea o ACTUALIZA la ÚNICA cotización (sale.order draft) del cliente. "
        "Si el cliente ya tiene un borrador abierto, agrega/mergea las líneas ahí "
        "(NUNCA crees varios presupuestos para el mismo cliente: mandá TODOS los "
        "productos en una sola llamada o se van sumando al mismo borrador). "
        "Pasale partner_id y lines: {product_id|product_name, qty}. "
        "LÍQUIDOS (desde el 20/11/2026): ya NO se vende a granel; se vende el producto "
        "'x 20 lts' y la qty es la CANTIDAD DE BIDONES (60 L = qty 3). Si pasás un "
        "producto a granel, la tool lo cambia por su bidón. "
        "Reglas que la tool valida sola: con ENVÍO el piso de compra $39.990 (Río Cuarto) o el mínimo de "
        "la ruta. Si el cliente RETIRA en la planta pasá delivery_mode='retiro': NO hay "
        "compra mínima ni flete. "
        "YA NO HAY 20% OFF de primera compra (dado de baja el 16/12/2026): no pases "
        "discount_percent salvo una promo puntual que cargue Joaco. "
        "PROMOS CON PRECIO CERRADO (ej: campaña 'Ariel y Skip a $600 el litro'): pasá "
        "price_unit en la línea (el precio final por unidad; en los x 20 lts es por BIDÓN = precio por litro × 20) y NO pases "
        "discount_percent — esos precios NO se acumulan con el 20% de primera compra. "
        "BIDONES: los bidones de 20 L van con recambio (se canjean por vacíos con "
        "tapa: al recibir el envío o al retirar); si el cliente no tiene vacíos para el "
        "recambio, pasá bidones_nuevos=<cuántos le faltan> y la tool cobra el bidón "
        "correcto (NUNCA agregues bidones como línea de producto). Leé SIEMPRE "
        "'bidones_note' y decíselo al cliente. "
        "Fijate el campo 'upsell' y 'sin_stock' de la respuesta: si vienen, "
        "comunicáselos al cliente (upsell para llegar a $50.000, alternativa si "
        "algo está sin stock)."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "partner_id": {"type": "integer", "description": "ID del partner cliente."},
            "lines": {
                "type": "array",
                "description": "TODAS las líneas de la cotización de una: "
                               "{product_id (int) o product_name (str)} + qty (number).",
                "items": {
                    "type": "object",
                    "properties": {
                        "product_id": {"type": "integer"},
                        "product_name": {"type": "string"},
                        "qty": {"type": "number"},
                        "unidad": {
                            "type": "string", "enum": ["bidones", "litros"],
                            "description": "Solo productos x 20 lts: 'bidones' (default) o "
                                           "'litros' si la qty que pasás son litros."},
                        "choices": {
                            "type": "string",
                            "description": "(Solo combos para la casa) Aromas/colores que eligió el "
                                           "cliente, ej: \"Limón, Celeste\". La tool arma el combo "
                                           "con sus productos; lo que no elija va con lo que hay "
                                           "en stock.",
                        },
                        "price_unit": {
                            "type": "number",
                            "description": "(Opcional) Precio por unidad FIJO para esta línea "
                                           "(promos con precio cerrado, ej: $600/litro). Si lo "
                                           "pasás, se usa ese precio y a esa línea NO se le "
                                           "aplica discount_percent (no acumulable).",
                        },
                    },
                },
            },
            "pricelist_name": {"type": "string", "description": "Default: 'Lista Mayorista'."},
            "forma_pago": {
                "type": "string",
                "enum": ["efectivo", "transferencia", "otro"],
                "description": "Cómo va a pagar el cliente. Sobre el precio de lista: "
                               "efectivo 10% menos, transferencia 5% menos, tarjeta, cuenta "
                               "corriente u otro medio sin descuento. Pasalo SIEMPRE que el "
                               "cliente lo haya dicho; si no lo dijo, preguntale antes de "
                               "cotizar. El descuento lo aplica el sistema: NO lo pases en "
                               "discount_percent.",
            },
            "consumidor_final": {
                "type": "boolean",
                "description": "true = compra para su casa (no revende): precio público "
                               "(L.C 1), sin compra mínima, envío solo en Río Cuarto / Las "
                               "Higueras ($6.500, gratis desde $65.000) o retiro en el local. "
                               "Sin 20% de primera compra.",
            },
            "note": {"type": "string", "description": "(Opcional) Nota interna."},
            "discount_percent": {
                "type": "number",
                "description": "Descuento % que se aplica a las líneas SIN price_unit fijo. "
                               "El 20% de primera compra YA NO EXISTE. NO lo pases junto con promos de precio "
                               "cerrado (price_unit) — no son acumulables.",
            },
            "delivery_mode": {
                "type": "string",
                "enum": ["envio", "retiro"],
                "description": "'retiro' = el cliente lo busca en la planta (San Martín 2350): "
                               "SIN compra mínima, sin flete ni salida del camión. 'envio' "
                               "(default) = reparto en Río Cuarto o camión de la ruta: aplica "
                               "el mínimo. Si no sabés, preguntale si lo retira o se lo "
                               "enviamos.",
            },
            "bidones_nuevos": {
                "type": "integer",
                "description": "Cuántos bidones de 20 L NUEVOS hay que cobrarle porque no "
                               "tiene vacíos con tapa para canjear (0 = tiene todos). Pasalo "
                               "cuando el cliente te lo dijo; la tool agrega el cargo sola "
                               "al precio correcto. Si todavía no lo sabés, no lo pases "
                               "(y preguntale: ver bidones_note).",
            },
        },
        "required": ["partner_id", "lines"],
    }

    # ───────────────────────── Helpers de negocio ─────────────────────────
    def _es_granel(self, product):
        """True si el producto se vende a granel (por litro)."""
        from .search_products import is_granel   # v1.53.1: mira también la variante
        return is_granel(product)

    def _stock_alternatives(self, env, product, qty, limit=3):
        """v1.36: productos del MISMO tipo (categoría) con stock suficiente (o granel,
        que se fabrica a pedido), priorizando el catálogo mayorista."""
        Product = env['product.product'].sudo()
        cands = Product.search([
            ('categ_id', '=', product.categ_id.id), ('sale_ok', '=', True),
            ('id', '!=', product.id), ('active', '=', True),
        ], limit=40)
        out = []
        for p in cands.sorted(lambda p: (not p.product_tmpl_id.is_mayorista_catalog, p.name)):
            disp = self._disponibilidad(p)
            if disp is None or disp >= qty:
                out.append({"product_id": p.id, "name": p.display_name})
            if len(out) >= limit:
                break
        return out

    def _no_stock_note(self, no_stock_lines):
        if not no_stock_lines:
            return None
        parts = []
        for ln in no_stock_lines:
            alts = ', '.join(a['name'] for a in ln['alternativas']) or 'ninguna con stock'
            repone = (f", vuelve a entrar aprox. el {ln['repone']}" if ln.get('repone')
                      else ", sin fecha de reposición cargada")
            parts.append(f"{ln['product']} (pidió {ln['qty_pedida']:g}, hay "
                         f"{ln['disponible']:g}{repone}) → alternativas: {alts}")
        return ("⚠️ NO cargué estas líneas por FALTA DE STOCK: " + '; '.join(parts) + ". "
                "Decile al cliente que ese producto no está disponible y ofrecé UNA "
                "alternativa de la lista (con su precio de search_products). Si tiene fecha "
                "de reposición, decísela (\"vuelve a entrar alrededor del X\") y ofrecé "
                "dejárselo anotado: si acepta, agendá con schedule_activity para ese día "
                "volver a escribirle y cotizárselo. Sin fecha ni alternativa, avisale que no "
                "lo tenemos ahora. NO lo cotices igual ni lo escales por esto.")

    def _restock_date(self, env, product):
        """v1.65 — Fecha aproximada de reposición: la próxima entrada pendiente de una
        compra (stock.move entrante), en formato dd/mm. None si no hay."""
        try:
            move = env['stock.move'].sudo().search([
                ('product_id', '=', product.id),
                ('state', 'not in', ('done', 'cancel', 'draft')),
                ('picking_code', '=', 'incoming')], order='date', limit=1)
        except Exception:  # noqa: BLE001 — sin inventario o campo distinto: sin fecha
            return None
        if not move or not move.date:
            return None
        from ..helpers import to_ar
        return f"{to_ar(env, move.date):%d/%m}"

    def _disponibilidad(self, product):
        """Stock disponible para productos de DISTRIBUCIÓN/secos.
        Devuelve None si es fabricación a granel o no trackea stock (siempre disp.)."""
        from .search_products import is_made_to_order
        if product.type == 'combo':
            return None  # v1.60: el combo no tiene stock propio; se mira el de cada producto
        if self._es_granel(product) or is_made_to_order(product):
            return None  # fabricación a pedido (granel, bases, fraccionado) → siempre disponible
        # Solo productos almacenables (goods con stock) trackean disponibilidad.
        # En Odoo 17/18 esto es is_storable (el tipo 'product' ya no existe).
        if not getattr(product, 'is_storable', False):
            return None
        try:
            return product.qty_available or 0.0
        except Exception:
            return None

    def _expand_combos(self, order, combo_plan):
        """v1.60 — Arma cada combo de la cotización con sus productos (líneas con
        combo_item_id colgadas de la línea del combo). Si ya estaban, se rearman: el
        cliente puede haber cambiado aroma/color o cantidad."""
        for parent in order.order_line.filtered(
                lambda l: l.product_id.id in combo_plan and not l.combo_item_id):
            plan = combo_plan[parent.product_id.id]
            order.order_line.filtered(lambda l: l.linked_line_id == parent and l.combo_item_id).unlink()
            order.write({'order_line': [(0, 0, {
                'product_id': item.product_id.id,
                'product_uom_qty': parent.product_uom_qty,
                'combo_item_id': item.id,
                'linked_line_id': parent.id,
            }) for item in plan['items']]})

    def _resolver_producto(self, env, ln):
        """Resuelve el product.product de una línea (id o nombre fuzzy).

        v1.53: busca también por aroma/tamaño (valores de variante) y, si el nombre no
        alcanza para elegir entre variantes del mismo producto ("Base Limpiador
        Desodorante 1+80" tiene 14: aroma × tamaño), devuelve {'ambiguous': [...]} con
        las opciones en vez de cargar la primera que aparece (caso S06925)."""
        from .search_products import (_word_domain, _norm, variant_label, is_made_to_order,
                                      query_tokens, variant_score, distinct_tokens)
        Product = env['product.product'].sudo()
        if ln.get('product_id'):
            product = Product.browse(int(ln['product_id']))
            return product if product.exists() else None
        name = (ln.get('product_name') or '').strip()
        words = query_tokens(name)
        if not words:
            return None

        def search(extra, ws, limit=20):
            domain = list(extra) + [('sale_ok', '=', True)]
            for w in ws:
                domain += _word_domain(w)
            return Product.search(domain, limit=limit)

        catalog = [('product_tmpl_id.is_mayorista_catalog', '=', True)]
        cands = search(catalog, words) or search([], words)
        if not cands:
            # Sin las genéricas ("numero", "de", "lts"): "Lampazo numero 7" → "Lampazo 7".
            distinct = distinct_tokens(words)
            if distinct and len(distinct) < len(words):
                cands = search(catalog, distinct) or search([], distinct)
        if not cands:
            # Fallback interpretativo: la palabra más significativa sola ("perfume
            # textil" no matchea "Perfume p/ropa" con todas, pero sí con "perfume").
            key = max(words, key=len)
            cands = search(catalog, [key]) or search([], [key]) \
                or Product.search([('name', 'ilike', name), ('sale_ok', '=', True)], limit=20)
        if not cands:
            return None
        if len(cands) == 1:
            return cands
        # Productos distintos: me quedo con el template ganador (catálogo mayorista y a
        # pedido primero, como search_products) y recién ahí miro sus variantes.
        if len(cands.mapped('product_tmpl_id')) > 1:
            best = cands.sorted(lambda p: (not p.product_tmpl_id.is_mayorista_catalog,
                                           not is_made_to_order(p), p.name or ''))[0]
            cands = cands.filtered(lambda p: p.product_tmpl_id == best.product_tmpl_id)
            if len(cands) == 1:
                return cands
        # Varias variantes del MISMO producto: ¿las palabras definen una sola? Se puntúa
        # por tokens del nombre (incluidos los de 1 carácter: "1 lt" vs "5 lts") que aparecen
        # en la etiqueta de la variante; gana la única con el máximo.
        if any(variant_label(p) for p in cands):
            toks = [t for t in (_norm(w) for w in query_tokens(name)) if t]

            def score(p):
                return variant_score(p, toks)
            best_score = max(score(p) for p in cands)
            narrowed = cands.filtered(lambda p: score(p) == best_score) if best_score else cands
            if len(narrowed) == 1:
                return narrowed
            return {'ambiguous': [{'product_id': p.id, 'name': p.display_name}
                                  for p in narrowed[:10]]}
        return cands[:1]

    # ───────────────────────── Ruta del camión (v1.32) ─────────────────────────
    def _route_context(self, env, config, partner):
        """Clasifica al partner para la ruta. El circuito del partner (etiqueta o
        manual) manda sobre la ciudad."""
        info = env['cristal.agent.circuit'].sudo().classify_city(partner.city)
        circuit = partner.truck_circuit_id or (
            info['circuit'] if info['kind'] == 'circuit' else False)
        canonical = info.get('canonical') or partner.city
        if circuit:
            return {'kind': 'circuit', 'circuit': circuit, 'canonical': canonical,
                    'departure': circuit.get_next_departure()}
        if info['kind'] == 'rio_cuarto':
            return {'kind': 'rio_cuarto', 'canonical': canonical}
        if info['kind'] == 'maybe':
            return {'kind': 'maybe', 'canonical': canonical, 'candidate': info['candidate']}
        return {'kind': 'fuera_zona', 'canonical': canonical}

    MAY_CARRIER_ID = 1   # "Envío a Domicilio" mayorista: $6.500, sin cargo desde $65.000

    def _apply_home_delivery(self, env, order, is_cf):
        """Río Cuarto / Las Higueras con envío: deja UNA línea de envío a domicilio con el
        precio del método de entrega (gratis si pasa el monto configurado). Devuelve
        {'price', 'free_from', 'base'} o None si no hay método."""
        if 'carrier_id' not in order._fields:
            return None
        carrier = env['delivery.carrier'].sudo().browse(
            self.CF_CARRIER_ID if is_cf else self.MAY_CARRIER_ID).exists()
        if not carrier:
            _logger.warning("Método de envío %s no existe o está archivado: cotización sin envío",
                            self.CF_CARRIER_ID if is_cf else self.MAY_CARRIER_ID)
            return None
        try:
            with env.cr.savepoint():
                order.order_line.filtered(lambda l: getattr(l, 'is_delivery', False)).unlink()
                rate = carrier.rate_shipment(order) or {}
                price = float(rate.get('price', 0.0)) if rate.get('success') \
                    else float(carrier.fixed_price or 0.0)
                # v1.70 — beneficio de recuperación: envío sin cargo en el próximo pedido.
                until = order.partner_id.sudo().agent_free_shipping_until \
                    if 'agent_free_shipping_until' in order.partner_id._fields else False
                if not is_cf and until and until >= fields.Date.context_today(order):
                    price = 0.0
                order.set_delivery_line(carrier, price)
        except Exception as e:  # noqa: BLE001 — el envío nunca frena la cotización
            _logger.warning("No pude poner la línea de envío en %s: %s", order.name, e)
            return None
        # Misma base que usa Odoo para el envío gratis: total CON IVA sin la línea de envío.
        base = sum(order.order_line.filtered(
            lambda l: not getattr(l, 'is_delivery', False)).mapped('price_total'))
        return {'price': price, 'free_from': float(carrier.amount or 0.0) if carrier.free_over else 0.0,
                'base': base, 'fixed': float(carrier.fixed_price or 0.0)}

    def _freight_product(self, env, config):
        if config.route_freight_product_id:
            return config.route_freight_product_id
        return env['product.product'].sudo().search(
            [('default_code', '=', 'FLETE-ZONA')], limit=1)

    def _bidon_product(self, env, config):
        """Producto que se cobra por cada bidón de 20 L nuevo ([DA0355])."""
        if config and config.bidon_product_id:
            return config.bidon_product_id
        return env['product.product'].sudo().search(
            [('default_code', '=', 'DA0355')], limit=1)

    # ───────────────────────── Bidones (v1.33) ─────────────────────────
    # Reclamo real: clientes que fueron a retirar sin saber que el granel va en
    # bidones de 20 L con recambio y que, si no hay vacíos para canjear, se cobra
    # ("no me dijiste que el bidón sale $3500"). Y cuando Claudio lo cargaba solo,
    # usaba un producto equivocado (bidón c/canilla 25 L a $10.864).
    def _apply_bidones(self, env, config, order, bidones_nuevos):
        """Deja la línea de bidones nuevos = bidones_nuevos, a precio fijo de config.
        bidones_nuevos None = no se sabe todavía (no toca nada)."""
        if bidones_nuevos is None:
            return
        product = self._bidon_product(env, config)
        if not product:
            return
        order.cristal_bidones_answered = True
        qty = max(0, int(bidones_nuevos))
        lines = order.order_line.filtered(lambda l: l.product_id == product)
        if not qty:
            lines.unlink()
            return
        price = config.bidon_price if config else 3500.0
        if lines:
            lines[1:].unlink()
            lines[:1].write({'product_uom_qty': qty, 'price_unit': price, 'discount': 0.0})
        else:
            order.write({'order_line': [(0, 0, {
                'product_id': product.id, 'product_uom_qty': qty,
                'price_unit': price, 'discount': 0.0})]})
        # Última palabra sobre el precio (la lista o el 20% no lo tocan).
        order.order_line.filtered(lambda l: l.product_id == product).write(
            {'price_unit': price, 'discount': 0.0})

    def _bidones_info(self, env, config, order):
        """Cuántos bidones de 20 L lleva el pedido y el texto OBLIGATORIO para el
        cliente. Se incluye en client_summary, así sale en todas las cotizaciones."""
        from .search_products import is_bidon20
        product = self._bidon_product(env, config)
        granel_l = sum(l.product_uom_qty for l in order.order_line
                       if l.product_id != product and self._es_granel(l.product_id)
                       and not is_bidon20(l.product_id))
        # v1.79 — los "x 20 lts" van por bidón: cada unidad es un bidón con recambio.
        bidones_20 = sum(l.product_uom_qty for l in order.order_line
                         if l.product_id != product and is_bidon20(l.product_id))
        needed = (int(round(granel_l / self.GRANEL_MIN_L)) if granel_l else 0) \
            + int(round(bidones_20))
        if not needed:
            return None
        price = config.bidon_price if config else 3500.0
        nuevos = int(sum(order.order_line.filtered(
            lambda l: l.product_id == product).mapped('product_uom_qty')))
        answered = bool(order.cristal_bidones_answered)
        recambio = max(0, needed - nuevos)
        bid = f"{needed} bidón de 20 L" if needed == 1 else f"{needed} bidones de 20 L"
        vacios = "1 bidón vacío con tapa" if needed == 1 else f"{needed} bidones vacíos con tapa"
        # Recambio = CANJE: con envío, los vacíos se entregan al recibir el pedido;
        # si retira, los lleva a la planta. No es "traerlos" siempre.
        if not answered:
            summary = (f"Envases: va en {bid}, con recambio: se canjean por {vacios} "
                       f"(si se lo enviamos, los entrega al recibir el pedido; si retira, "
                       f"los lleva a la planta). Si no tiene vacíos para canjear, cada "
                       f"bidón nuevo sale {_fmt_money(price)}.")
        elif nuevos:
            summary = (f"Envases: {bid}: {nuevos} nuevo(s) a {_fmt_money(price)} c/u (ya "
                       f"incluido en el total)"
                       + (f" y {recambio} de recambio (se canjea(n) por vacíos con tapa)"
                          if recambio else "")
                       + ".")
        else:
            summary = (f"Envases: {bid} de recambio: se canjean por {vacios} (sin cargo).")
        note = "⚠️ BIDONES — OBLIGATORIO decirlo SIEMPRE, antes del total: " + summary
        if not answered:
            note += (f" Todavía no sabés si tiene vacíos para canjear: preguntale si tiene "
                     f"los {vacios} para el recambio (con el mismo trato que venís usando: "
                     f"vos o usted) y volvé a llamar create_sale_order con "
                     f"bidones_nuevos=<cuántos le faltan> (0 si tiene todos).")
        return {'needed': needed, 'nuevos': nuevos, 'answered': answered,
                'price': price, 'summary': summary, 'note': note}

    def _route_tag(self, env, circuit):
        """Etiqueta de orden (crm.tag) del circuito, ej: 'Ruta Sur-Oeste'."""
        Tag = env['crm.tag'].sudo()
        name = f"Ruta {circuit.name}"
        return Tag.search([('name', '=', name)], limit=1) or Tag.create({'name': name})

    def _apply_route(self, env, config, route_ctx, order):
        """Aplica las reglas de la ruta sobre la orden (dentro del savepoint).
        - MÍNIMO: subtotal de PRODUCTOS sin IVA (sin flete ni bidones nuevos).
        - ENVÍO SIN CARGO (v1.37): la misma base (productos sin IVA, sin flete ni
          bidones), contra config.route_free_shipping_from (o el umbral de rescate
          de la salida). Nunca hay flete si la orden tiene
          'Envío sin cargo acordado'. Ver sale.order._cristal_apply_route_freight.
        Devuelve un dict; si 'below_min' viene en True, el llamador hace rollback."""
        circuit = route_ctx['circuit']
        departure = route_ctx.get('departure')
        freight_product = self._freight_product(env, config)

        # Idempotente: en un re-cotizado los umbrales pueden cambiar → se saca el
        # flete anterior y se recalcula.
        if freight_product:
            order.order_line.filtered(lambda l: l.product_id == freight_product).unlink()
        # Para el MÍNIMO, el flete y los bidones nuevos no son "productos".
        non_products = freight_product | self._bidon_product(env, config)
        product_lines = order.order_line.filtered(lambda l: l.product_id not in non_products)
        product_subtotal = sum(product_lines.mapped('price_subtotal'))

        rescate = bool(departure and departure.state == 'rescate')
        free_from = (departure.rescue_free_shipping_from if rescate
                     else config.route_free_shipping_from)
        block = {
            'circuit': circuit.name,
            'town': route_ctx['canonical'],
            'departure_id': departure.id if departure else False,
            'delivery_date': departure.date.isoformat() if departure else None,
            'product_subtotal': product_subtotal,
            'min_order': config.route_min_order,
            'free_shipping_from': free_from,
            'rescate': rescate,
            'lines': [{'product': l.product_id.display_name, 'qty': l.product_uom_qty, 'price_unit': l.price_unit,
                       'subtotal': l.price_subtotal} for l in product_lines],
        }
        if product_subtotal < config.route_min_order:
            block['below_min'] = True
            block['missing'] = config.route_min_order - product_subtotal
            # Los bidones se informan igual (se calcula antes del rollback).
            bid_info = self._bidones_info(env, config, order)
            block['bidones_note'] = bid_info['note'] if bid_info else None
            return block

        # v1.70 — beneficio de recuperación: envío sin cargo también en la ruta (el mínimo
        # de compra de la ruta se mantiene).
        try:
            until = order.partner_id.sudo().agent_free_shipping_until
            if until and until >= fields.Date.context_today(order) \
                    and not order.sudo().route_free_shipping_granted:
                order.sudo().with_context(from_cristal_agent=False).write(
                    {'route_free_shipping_granted': True})
        except Exception as e:  # noqa: BLE001
            _logger.warning("envío sin cargo de recuperación: %s", e)
        freight, shipping_base = order._cristal_apply_route_freight(config, free_from)
        block['freight'] = freight
        block['shipping_base'] = shipping_base
        block['free_shipping_granted'] = bool(order.sudo().route_free_shipping_granted)
        block['missing_for_free_shipping'] = (free_from - shipping_base) if freight else 0.0
        if freight:
            block['promos'] = self._active_promo_names(env)

        vals = {'route_departure_id': departure.id if departure else False,
                'tag_ids': [(4, self._route_tag(env, circuit).id)]}
        if departure:
            vals['commitment_date'] = departure.get_commitment_datetime()
        order.write(vals)
        if rescate and departure.courtesy_product_id:
            block['courtesy_product'] = departure.courtesy_product_id.display_name
        return block

    def _active_promo_names(self, env, limit=4):
        """Promos vigentes (cristal.agent.offer) para sugerir al llegar al umbral de
        envío sin cargo. Solo las que existen: Claudio no inventa promos."""
        from datetime import date
        today = date.today()
        offers = env['cristal.agent.offer'].sudo().search([
            ('active', '=', True),
            # Las promos de consumidor final no son para mayoristas.
            ('name', 'not ilike', ' CF'), ('name', 'not ilike', 'consumidor final'),
            '|', ('valid_from', '=', False), ('valid_from', '<=', today),
            '|', ('valid_until', '=', False), ('valid_until', '>=', today),
        ], order='priority desc, write_date desc', limit=limit)
        return [o.name for o in offers]

    def _route_below_min_response(self, block, sin_stock, problems):
        return {
            "ok": False,
            "blocked_route_min": True,
            "order_created": False,
            "circuit": block['circuit'],
            "product_subtotal": block['product_subtotal'],
            "min_order": block['min_order'],
            "missing": block['missing'],
            "lines": block['lines'],
            "sin_stock": sin_stock or None,
            "problems": problems or None,
            "bidones_note": block.get('bidones_note'),
            "message_for_bot": (
                f"NO creé la cotización: los productos suman "
                f"{_fmt_money(block['product_subtotal'])} y el pedido mínimo de la "
                f"ruta ({block['circuit']}) es {_fmt_money(block['min_order'])} (sin "
                f"contar flete). Faltan {_fmt_money(block['missing'])}. NO pierdas la venta: "
                f"sugerí productos complementarios para completar el mínimo y volvé a "
                f"llamar create_sale_order con la lista completa. Si el cliente prefiere "
                f"RETIRAR en la planta de Río Cuarto, ahí NO hay mínimo ni flete: volvé a "
                f"llamar con delivery_mode='retiro'."),
        }

    def _route_result_fields(self, block):
        out = {
            "route": True,
            "circuit": block['circuit'],
            "town": block['town'],
            "delivery_date": block.get('delivery_date'),
            "product_subtotal": block['product_subtotal'],
            "freight": block['freight'],
            "free_shipping_from": block['free_shipping_from'],
            "missing_for_free_shipping": block['missing_for_free_shipping'] or None,
            "free_shipping_granted": block.get('free_shipping_granted') or None,
            "rescate": block['rescate'],
            "courtesy_product": block.get('courtesy_product'),
        }
        if block['freight']:
            missing = _fmt_money(block['missing_for_free_shipping'])
            freight_txt = (f"flete {_fmt_money(block['freight'])} (le faltan {missing} para "
                           f"que el envío sea sin cargo)")
            promos = block.get('promos') or []
            out["free_shipping_upsell"] = (
                f"Decile cuánto le falta ({missing}) para no pagar el flete de "
                f"{_fmt_money(block['freight'])} y sugerí UNA sola opción concreta para "
                f"llegar. Preferí una promo vigente"
                + (": " + " | ".join(promos) if promos else "")
                + ". Si ninguna sirve, un producto que ya lleva (más litros) o un "
                  "complementario. NUNCA inventes una promo que no esté en esta lista o "
                  "en las ofertas vigentes.")
        elif block.get('free_shipping_granted'):
            freight_txt = "envío sin cargo (acordado por Joaquín)"
        else:
            freight_txt = "envío sin cargo"
        out["route_note"] = (
            f"Pedido de ruta ({block['circuit']}): productos "
            f"{_fmt_money(block['product_subtotal'])}, {freight_txt}. "
            + ("Salida en RESCATE: ofrecé el producto de cortesía. "
               if block['rescate'] and block.get('courtesy_product') else "")
            + "La fecha de paso y el cierre de preventa salen de get_route_info: no "
              "prometas otra. Ya escalé el pedido a Joaco.")
        return out

    def _escalate_route_order(self, env, run, partner, order, route_ctx, block):
        departure = route_ctx.get('departure')
        from ..helpers import fmt_day
        dep_txt = fmt_day(departure.date) if departure else 'SIN SALIDA PROGRAMADA'
        freight_txt = _fmt_money(block['freight']) if block['freight'] else 'sin cargo'
        msg = (
            f"🚚 Pedido de ruta {order.name} — {partner.name} ({block['town']}, circuito "
            f"{block['circuit']}). Productos {_fmt_money(block['product_subtotal'])}, "
            f"flete {freight_txt}, entrega {dep_txt}. Queda en borrador para revisar.")
        self._escalate(env, run, partner, msg)

    def _escalate_fuera_zona(self, env, run, partner, order, route_ctx):
        msg = (
            f"📍 {partner.name} es de {route_ctx['canonical']}, FUERA de los circuitos de "
            f"la ruta. Cotización {order.name} en borrador: definí cómo le llega "
            f"(retiro en Río Cuarto o transporte a su cargo).")
        self._escalate(env, run, partner, msg)

    def _escalate(self, env, run, partner, msg):
        tool = ToolRegistry.get('escalate_to_joaco')
        if not tool:
            return
        try:
            tool.execute(env=env, run=run, message=msg, related_partner_id=partner.id)
        except Exception as e:
            _logger.warning("No pude escalar el pedido de ruta a Joaco: %s", e)

    def _mark_fuera_zona(self, env, partner):
        vals = {}
        if partner.agent_zone != 'fuera_zona':
            vals['agent_zone'] = 'fuera_zona'
        fz_tag = env['res.partner.category'].sudo().search(
            [('name', '=', 'Fuera de zona')], limit=1)
        if fz_tag and fz_tag not in partner.category_id:
            vals['category_id'] = [(4, fz_tag.id)]
        if vals:
            partner.write(vals)

    # ─────────────────────────────── Main ───────────────────────────────
    def _execute(self, env, run=None, partner_id=None, lines=None,
                 pricelist_name='Lista Mayorista', note=None,
                 discount_percent=None, bidones_nuevos=None, delivery_mode=None,
                 consumidor_final=False, forma_pago=None, **kwargs):
        if not (partner_id and lines):
            return {"error": "partner_id y lines son obligatorios"}

        partner = env['res.partner'].sudo().browse(int(partner_id))
        if not partner.exists():
            return {"error": f"partner_id={partner_id} no existe"}

        # v1.82.4 — Cupón de evento (consumidor final): no se arman pedidos por acá.
        block = env['cristal.agent.event.contact'].sudo().order_block(partner)
        if block:
            return block

        # v1.45 — CONSUMIDOR FINAL: precio público, sin mínimo ni 20% de primera compra.
        # El envío ($6.500, gratis desde $65.000) lo agrega la regla automática #73.
        is_cf = bool(consumidor_final)
        if is_cf:
            pricelist_name = self.CF_PRICELIST
            discount_percent = None

        # Estructura nueva de listas (Sergio, 29/12/2026): un solo precio de lista para
        # todos; se cotiza con la lista de la ficha (Precio de lista, L1 o L2), sea
        # mayorista, empresa o consumidor final.
        from ..helpers import listas_nuevas, lista_vigente
        if listas_nuevas(env):
            pricelist_name = lista_vigente(env, partner).name

        # v1.38 — RETIRO EN PLANTA: sin compra mínima, sin flete ni salida de ruta
        # (Joaco: "en el local pueden ir a buscar tranquilamente sin mínimo"). Caso
        # real: Valeria di Giovanni quería mandar a buscar 1 bidón de Skip y Claudio
        # se lo negó por el mínimo de $50.000.
        is_pickup = (delivery_mode or '').strip().lower() == 'retiro'

        # v1.109.2 — Joaco (16/12/2026): "puede armar las cotizaciones, el tema es que no
        # puede confirmarlas, pero que no demore ventas". Se cotiza igual; si falta nombre
        # o email se avisa para pedirlo EN EL MISMO mensaje de la cotización.
        identity_missing = []
        if not is_cf:
            from ..partner_identity import identity_problems
            identity_missing = identity_problems(partner)

        # ── RUTA DEL CAMIÓN (v1.32): la localidad es obligatoria para cotizar ──
        # (con retiro en planta no hace falta: no hay envío).
        config = env['cristal.agent.config'].sudo().get_active()
        route_ctx = None
        if config and config.enable_truck_route and is_pickup:
            if (partner.city or '').strip():
                route_ctx = self._route_context(env, config, partner)
        elif config and config.enable_truck_route:
            if not (partner.city or '').strip():
                return {
                    "ok": False,
                    "needs_city": True,
                    "blocked_no_city": True,
                    "message_for_bot": (
                        "NO puedo cotizar sin la LOCALIDAD del cliente. Preguntale de qué "
                        "localidad es su comercio y guardala con update_partner(city=...). "
                        "Después volvé a llamar create_sale_order."),
                }
            route_ctx = self._route_context(env, config, partner)
            if route_ctx['kind'] == 'maybe':
                cand = route_ctx['candidate']
                return {
                    "ok": False,
                    "needs_city_confirmation": True,
                    "candidate_city": cand,
                    "message_for_bot": (
                        f"NO cotizo todavía: la localidad '{partner.city}' no coincide exacto "
                        f"con ninguna, pero se parece a {cand}. Preguntale '¿Se refiere a "
                        f"{cand}?'; si dice que sí, guardala con update_partner(city='{cand}') "
                        f"y volvé a cotizar. NO lo trates como fuera de zona."),
                }

        # v1.74 — circuito pausado (Este y Sur-Este): no hay camión, solo retiro.
        if not is_pickup and route_ctx and route_ctx['kind'] == 'circuit' \
                and route_ctx['circuit'].paused:
            return {
                "ok": False,
                "blocked_paused_route": True,
                "message_for_bot": (
                    f"NO cotizo con envío: el camión a {route_ctx.get('canonical') or partner.city} "
                    f"(circuito {route_ctx['circuit'].name}) está PAUSADO hasta nuevo aviso. "
                    f"Ofrecele retirar en el local (San Martín 2350, Río Cuarto) con "
                    f"comisionista o transporte propio, a los mismos precios mayoristas, sin "
                    f"mínimo ni flete. Si acepta, volvé a llamar create_sale_order con "
                    f"delivery_mode='retiro'. No des fecha de paso ni escales a Joaco."),
            }

        # v1.75 — Joaco (17/11/2026): al mayorista de fuera de nuestras rutas se lo atiende
        # igual que a cualquiera; lo único que cambia es la entrega (retiro en el local o
        # con comisionista). Ya no se escala a Joaco por ser de fuera de zona.
        if not is_pickup and not is_cf and route_ctx and route_ctx['kind'] == 'fuera_zona':
            self._mark_fuera_zona(env, partner)
            return {
                "ok": False,
                "blocked_out_of_route": True,
                "message_for_bot": (
                    f"NO cotizo con envío: {route_ctx.get('canonical') or partner.city} está "
                    f"fuera de nuestras rutas. Atendelo como a cualquier mayorista (lista, "
                    f"precios, combos): lo único que cambia es la entrega. Ofrecele retirar en "
                    f"nuestro local (San Martín 2350, Río Cuarto) o mandar a buscar el pedido "
                    f"con un comisionista o transporte de su confianza, a su cargo; mismos "
                    f"precios mayoristas, sin compra mínima ni flete nuestro. Si acepta, volvé "
                    f"a llamar create_sale_order con delivery_mode='retiro'. No escales a Joaco "
                    f"por esto."),
            }

        if is_cf and not is_pickup and route_ctx and route_ctx['kind'] in ('circuit', 'fuera_zona'):
            return {
                "ok": False,
                "blocked_cf_zone": True,
                "message_for_bot": (
                    f"A consumidor final solo le enviamos en Río Cuarto y Las Higueras "
                    f"({partner.city} no). Ofrecele retirarlo en el local (San Martín 2350, "
                    f"sin mínimo: volvé a cotizar con delivery_mode='retiro') o comprar en "
                    f"quimicacristal.com.ar. No le ofrezcas el camión de la ruta."),
            }

        # ── GUARDRAIL: el 20% es SOLO de PRIMERA compra ──
        # Bug real (caso Ariel, 3ra compra): el bot aplicó el 20% de primera compra
        # a un cliente que YA había comprado. No se puede confiar en que el LLM
        # infiera "primera compra": la tool valida el historial. Si el cliente ya
        # tiene ventas confirmadas y se pasó un descuento tipo primera compra
        # (>=15%), se BLOQUEA y se cotiza a precio de nivel normal.
        prev_purchases = env['sale.order'].sudo().search_count([
            ('partner_id', '=', partner.id),
            ('state', 'in', ['sale', 'done']),
        ])
        first_purchase_blocked = False
        # v1.109.1 — Joaco (16/12/2026): el 20 % de primera compra se dio de baja.
        from ..helpers import first_purchase_20_enabled
        fp_off = False
        if discount_percent and float(discount_percent) >= 15 \
                and not first_purchase_20_enabled(env):
            fp_off = True
            _logger.info("🚫 Descuento de %s%% descartado (sin 20%% de primera compra): %s",
                         discount_percent, partner.name)
            discount_percent = None
        if prev_purchases > 0 and discount_percent and float(discount_percent) >= 15:
            first_purchase_blocked = True
            _logger.info(
                "🚫 20%% de primera compra BLOQUEADO: %s ya tiene %s compra(s) "
                "confirmada(s).", partner.name, prev_purchases)
            discount_percent = None

        # ── v1.36: el 20% de primera compra es SOLO para Río Cuarto / Las Higueras ──
        # Casos reales: S06359 (Coronel Moldes) y S06367 (Vicuña Mackenna) salieron
        # con 20% en cada línea. Ruta del camión y fuera de zona: NUNCA.
        zone_discount_blocked = None
        if discount_percent and float(discount_percent) >= 15:
            from ..helpers import first_purchase_discount_status
            fp_status, fp_reason = first_purchase_discount_status(env, partner)
            if route_ctx and route_ctx['kind'] in ('circuit', 'fuera_zona'):
                fp_status, fp_reason = 'blocked', (
                    f"{route_ctx.get('canonical') or partner.city} no es Río Cuarto")
            # v1.63 — Joaco (10/11/2026): también vale si retira en el local, sea de
            # donde sea (sin envío no hay costo de flete que lo coma).
            if is_pickup:
                fp_status, fp_reason = 'allowed', 'retira en el local'
            if fp_status != 'allowed':
                zone_discount_blocked = fp_reason
                _logger.info("🚫 20%% de primera compra BLOQUEADO por zona: %s (%s)",
                             partner.name, fp_reason)
                discount_percent = None

        Pricelist = env['product.pricelist'].sudo()
        pricelist = Pricelist.search([('name', '=', pricelist_name)], limit=1)
        if is_cf and not pricelist:
            return {"error": f"No encontré la lista '{self.CF_PRICELIST}' de consumidor final. "
                             f"Escalá a Joaco."}
        if not pricelist and pricelist_name != 'Lista Mayorista':
            pricelist = Pricelist.search([('name', '=', 'Lista Mayorista')], limit=1)
        if not pricelist:
            # NUNCA caer a la pricelist del partner: los consumidor final /
            # re-etiquetados tienen L.C 1 y las cotizaciones mayoristas DEBEN ir
            # SIEMPRE con la Lista Mayorista.
            return {"error": "No encontré la 'Lista Mayorista'. Las cotizaciones "
                             "mayoristas DEBEN usar esa lista. Escalá a Joaco."}

        # 1) Resolver líneas + validar mínimo a granel + stock
        resolved = []  # (product, qty, fixed_price)
        fixed_price_pids = set()  # productos con precio de promo cerrado (no 20%)
        # El bidón nuevo tiene precio fijo: ni la lista ni el 20% lo tocan.
        bidon_product = self._bidon_product(env, config)
        if bidon_product:
            fixed_price_pids.add(bidon_product.id)
        problems = []
        sin_stock = []
        no_stock_lines = []  # v1.36: líneas NO cargadas por falta de stock
        bidon_adjustments = []  # granel redondeado a múltiplo de 20 L (bidones)
        combo_plan = {}  # v1.60: {combo product_id: {'items', 'missing', 'chosen'}}
        for i, ln in enumerate(lines):
            qty = float(ln.get('qty', 0))
            if qty <= 0:
                problems.append(f"Línea {i+1}: qty inválida ({qty})")
                continue
            product = self._resolver_producto(env, ln)
            if isinstance(product, dict):
                opts = '; '.join(f"{o['name']} (product_id={o['product_id']})"
                                 for o in product['ambiguous'])
                problems.append(
                    f"Línea {i+1}: '{ln.get('product_name')}' tiene varias variantes (aroma / "
                    f"tamaño) y el nombre no define cuál. NO la cargué. Preguntale al cliente "
                    f"cuál quiere y volvé a llamar con el product_id exacto. Opciones: {opts}")
                continue
            if not product:
                problems.append(
                    f"Línea {i+1}: no encontré el producto "
                    f"(id={ln.get('product_id')}, name={ln.get('product_name')})")
                continue
            # v1.79 — Desde el 20/11/2026 no se vende a granel: un producto a granel (por
            # litro) se cambia por su "x 20 lts" y los litros pasan a bidones (hacia
            # arriba). Si no tiene equivalente, la línea no se carga.
            from .search_products import is_bidon20, bidon20_equivalent, is_granel, BIDON_L
            unidad = (ln.get('unidad') or '').strip().lower()
            eq = bidon20_equivalent(env, product) \
                if is_granel(product) and not is_bidon20(product) else None
            if eq is not None and (eq or not product.sale_ok):
                if not eq:
                    problems.append(
                        f"Línea {i+1}: {product.display_name} ya NO se vende a granel y no "
                        f"tiene presentación en bidón de 20 L. NO la cargué: ofrecé otro "
                        f"producto (search_products) o decí que no lo tenemos en bidón.")
                    continue
                n = int(-(-qty // BIDON_L))
                bidon_adjustments.append(
                    f"{product.display_name}: {qty:g} L → {n} bidón(es) de {eq.display_name} "
                    f"(ya no se vende a granel)")
                product, qty = eq, float(n)
            elif is_bidon20(product):
                # qty = cantidad de BIDONES. Si viene en litros (unidad='litros', o un
                # múltiplo de 20 sin aclarar: "20 L de Ariel"), se pasa a bidones.
                if unidad == 'litros' or (unidad != 'bidones' and qty >= BIDON_L
                                          and qty % BIDON_L == 0):
                    n = int(-(-qty // BIDON_L))
                    bidon_adjustments.append(
                        f"{product.display_name}: {qty:g} → {n} bidón(es) de 20 L (tomé la "
                        f"cantidad como litros; si de verdad son {qty:g} bidones, volvé a "
                        f"llamar con unidad='bidones')")
                    qty = float(n)
                elif qty != int(qty):
                    n = int(-(-qty // 1))
                    bidon_adjustments.append(
                        f"{product.display_name}: {qty:g} → {n} bidón(es) (no hay medio bidón)")
                    qty = float(n)
            # Granel: se vende en BIDONES de 20 L → la cantidad DEBE ser múltiplo
            # de 20 (no existe medio bidón: nada de 10, 30, 50). Si no lo es (o es
            # < 20), la redondeamos HACIA ARRIBA al próximo múltiplo de 20 y avisamos.
            if self._es_granel(product) and not is_bidon20(product):
                mult = self.GRANEL_MIN_L
                adj = int(-(-qty // mult)) * mult  # ceil(qty/mult) * mult
                if adj != qty:
                    bidon_adjustments.append(
                        f"{product.display_name}: {qty:g} L → {adj} L "
                        f"(granel en bidones de {mult} L)")
                    qty = float(adj)
            # Stock (solo distribución/secos). v1.36: si no alcanza el stock, la línea
            # NO se carga (caso real: cotizó Aromatizante Urban Fresh y Base
            # Desodorante 1+80 sin stock y después tuvo que escalar). Se proponen
            # alternativas del mismo tipo que sí hay.
            disp = self._disponibilidad(product)
            if disp is not None and disp < qty:
                sin_stock.append(product.display_name)
                no_stock_lines.append({
                    "product": product.display_name,
                    "qty_pedida": qty,
                    "disponible": max(disp, 0.0),
                    "alternativas": self._stock_alternatives(env, product, qty),
                    "repone": self._restock_date(env, product),
                })
                continue
            # Precio fijo de promo (opcional): esa línea NO lleva el 20% (no acumulable)
            fp = ln.get('price_unit')
            try:
                fixed_price = float(fp) if fp not in (None, '', 0, 0.0) else None
            except (TypeError, ValueError):
                fixed_price = None
            if fixed_price is not None and is_bidon20(product) \
                    and fixed_price * 5 < (pricelist._get_product_price(product, 1.0) or 0.0):
                # v1.79: un precio de promo "por litro" en un bidón de 20 L.
                bidon_adjustments.append(
                    f"{product.display_name}: precio de promo ${fixed_price:,.0f} tomado como "
                    f"por litro → ${fixed_price * BIDON_L:,.0f} el bidón")
                fixed_price *= BIDON_L
            if fixed_price is not None:
                fixed_price_pids.add(product.id)
            # v1.60 — Combo para la casa: se elige un producto por cada parte del combo
            # (lo que pidió el cliente o lo que hay en stock) y se arma como en la caja.
            if product.type == 'combo':
                from ..cf_combos import pick_items
                items, missing, chosen = pick_items(product, qty, ln.get('choices'))
                combo_plan[product.id] = {'items': items, 'missing': missing, 'chosen': chosen}
            resolved.append((product, qty, fixed_price))

        if not resolved:
            return {
                "error": "No hay líneas válidas para cotizar (revisá mínimos y nombres).",
                "problems": problems,
                "sin_stock": sin_stock or None,
                "no_stock_lines": no_stock_lines or None,
                "no_stock_note": self._no_stock_note(no_stock_lines),
            }

        # 2) Oportunidad + cotización ÚNICA (reusar borrador si existe).
        # Todo va dentro de un SAVEPOINT: si es un pedido de ruta que no llega al
        # mínimo, se hace rollback y NO queda nada creado (ni orden ni oportunidad).
        # Así el subtotal sin IVA sale del cálculo real de Odoo, no de una simulación.
        route_block = None
        shipping = None   # v1.55: línea de envío a domicilio (Río Cuarto / Las Higueras)
        auto_discount = None   # v1.56: (porcentaje, motivo) por nivel o referido
        try:
            with env.cr.savepoint():
                Lead = env['crm.lead'].sudo()
                opp = Lead.search([
                    ('partner_id', '=', partner.id),
                    ('type', '=', 'opportunity'),
                    ('active', '=', True),
                    ('stage_id', 'not in', [4, 13]),
                ], limit=1, order='create_date desc')
                if not opp:
                    # v1.72.6: vendedor = bot y equipo = Cristal Mayorista, para
                    # que no caiga en el CRM del usuario que ejecuta (Joaco).
                    _cfg = env['cristal.agent.config'].sudo().get_active()
                    _team = env['crm.team'].sudo().search(
                        [('name', '=', 'Cristal Mayorista')], limit=1)
                    opp = Lead.create({
                        'name': partner.name or 'Cliente mayorista',
                        'partner_id': partner.id,
                        'type': 'opportunity',
                        'agent_managed': True,
                        'user_id': _cfg.bot_user_id.id if _cfg.bot_user_id else 1,
                        'team_id': _team.id if _team else False,
                    })

                SaleOrder = env['sale.order'].sudo()
                order = SaleOrder.search([
                    ('opportunity_id', '=', opp.id),
                    ('state', '=', 'draft'),
                ], order='create_date desc', limit=1)

                if order:
                    # Mergear en el borrador existente (una sola cotización)
                    for product, qty, fixed_price in resolved:
                        # (no confundir con un producto que viene DENTRO de un combo)
                        existing = order.order_line.filtered(
                            lambda l: l.product_id.id == product.id and not l.combo_item_id)
                        if existing:
                            existing[0].product_uom_qty = qty
                            if fixed_price is not None:
                                existing[0].price_unit = fixed_price
                                existing[0].discount = 0.0
                            elif discount_percent:
                                existing[0].discount = float(discount_percent)
                        else:
                            vals_line = {'product_id': product.id, 'product_uom_qty': qty}
                            if fixed_price is not None:
                                vals_line['price_unit'] = fixed_price
                            elif discount_percent:
                                vals_line['discount'] = float(discount_percent)
                            order.write({'order_line': [(0, 0, vals_line)]})
                    reused = True
                else:
                    order_lines = []
                    for product, qty, fixed_price in resolved:
                        vals_line = {'product_id': product.id, 'product_uom_qty': qty}
                        if fixed_price is not None:
                            vals_line['price_unit'] = fixed_price
                        elif discount_percent:
                            vals_line['discount'] = float(discount_percent)
                        order_lines.append((0, 0, vals_line))
                    order = SaleOrder.create({
                        'partner_id': partner.id,
                        'pricelist_id': pricelist.id,
                        'order_line': order_lines,
                        'state': 'draft',
                    })
                    reused = False

                # ── GARANTÍA: Lista Mayorista SIEMPRE ──
                # Odoo pisa el pricelist del pedido con el del partner (pricelist_id se
                # recomputa desde partner_id). Bug real: partners CF re-etiquetados
                # mayorista (ej. Sandra) tenían L.C 1 → la cotización salía con precios
                # de consumidor final. Forzamos la Lista Mayorista, recomputamos el
                # precio de cada línea desde esa lista, y reaplicamos el descuento
                # (cambiar el pricelist lo resetea). Las líneas con precio FIJO de promo
                # se saltean (mantienen su precio cerrado).
                if order.pricelist_id.id != pricelist.id:
                    order.pricelist_id = pricelist.id
                    for line in order.order_line:
                        if line.product_id.id in fixed_price_pids:
                            continue
                        if line.combo_item_id or line.product_id.type == 'combo':
                            continue
                        try:
                            line.price_unit = pricelist._get_product_price(
                                line.product_id, line.product_uom_qty or 1.0)
                        except Exception:
                            pass
                # v1.60 — combos: sus productos se cargan como líneas del combo (el precio
                # del combo se reparte entre ellas, como en la caja y la web). Va después de
                # fijar la lista para que el reparto salga del precio correcto.
                if combo_plan:
                    self._expand_combos(order, combo_plan)
                if discount_percent and order.order_line:
                    # El 20% (u otro %) NO se aplica a las líneas con precio de promo cerrado.
                    order.order_line.filtered(
                        lambda l: l.product_id.id not in fixed_price_pids
                    ).write({'discount': float(discount_percent)})
                elif not is_cf and order.order_line:
                    # v1.56 — Beneficio por nivel (PLATA −5 %, ORO −10 %) o crédito por
                    # referido (5 %): se aplican solos cuando no hay 20 % de primera compra
                    # ni precio de promo cerrado. Joaco (03/11/2026): "avanza con todo esto".
                    pct, why = 0.0, None
                    # Sergio 23/12/2026: al mayorista se le cobra la lista y nada más. Sin
                    # nivel, referido ni frecuencia; solo vale un cupón ya entregado.
                    benefits_off = partner._agent_auto_discounts_off()
                    if benefits_off:
                        pass
                    elif partner.agent_level == 'oro':
                        pct, why = float(config.level_oro_discount or 10.0), 'nivel ORO'
                    elif partner.agent_level == 'plata':
                        pct, why = float(config.level_plata_discount or 5.0), 'nivel PLATA'
                    credit = 0.0 if benefits_off else float(
                        getattr(partner, 'agent_referral_credit_pct', 0.0) or 0.0)
                    if credit > pct:
                        pct, why = credit, 'crédito por referido'
                    # Un 20 % vigente en un borrador reutilizado manda: no se pisa.
                    keeps_first = any((l.discount or 0.0) >= 15.0 for l in order.order_line
                                      if l.product_id.id not in fixed_price_pids)
                    target = order.order_line.filtered(
                        lambda l: l.product_id.id not in fixed_price_pids
                        and not getattr(l, 'is_delivery', False) and (l.discount or 0.0) < 15.0)
                    # v1.70 — Retención (Joaco 12/11/2026): descuento por frecuencia (3 % desde
                    # el 3er pedido en 60 días, 5 % desde el 5º) y cupón con tope y vencimiento
                    # (2ª compra o recuperación). No se acumulan: va el mejor.
                    try:
                        fpct, fwhy = partner.agent_frequency_discount()
                        if fpct > pct:
                            pct, why = fpct, fwhy
                        cpct, ccap = partner.agent_active_coupon()
                        if cpct:
                            base = sum(l.price_unit * l.product_uom_qty for l in target)
                            eff = cpct if not ccap or not base else min(
                                cpct, int(ccap / base * 10000) / 100.0)
                            if eff > pct:
                                vence = partner.sudo().agent_coupon_expires
                                pct, why = eff, (f"cupón {cpct:g}% (tope ${ccap:,.0f}, vence "
                                                 f"el {vence:%d/%m})").replace(',', '.')
                    except Exception as e:  # noqa: BLE001
                        _logger.warning("descuentos de retención: %s", e)
                    if pct > 0 and target and not keeps_first:
                        target.write({'discount': pct})
                        auto_discount = (pct, why)

                # Forzar el precio fijo de promo por si Odoo lo recomputó desde el
                # pricelist al setear product/pricelist (última palabra sobre esas líneas).
                if fixed_price_pids:
                    for product, qty, fixed_price in resolved:
                        if fixed_price is None:
                            continue
                        fp_lines = order.order_line.filtered(
                            lambda l: l.product_id.id == product.id)
                        if fp_lines:
                            fp_lines.write({'price_unit': fixed_price, 'discount': 0.0})

                # Bidones nuevos (si el cliente ya dijo cuántos le faltan).
                self._apply_bidones(env, config, order, bidones_nuevos)

                # Forma de pago: el descuento por efectivo o transferencia lo pone
                # cristal_listas en los renglones (no pisa otro descuento del renglón).
                if forma_pago in ('efectivo', 'transferencia', 'otro') \
                        and 'cristal_forma_pago' in order._fields:
                    order.cristal_forma_pago = forma_pago

                # v1.108.2 — la nota interna va al historial (nota interna), no a la nota
                # de la cotización: esa sale en el PDF que recibe el cliente.
                if note:
                    from markupsafe import escape
                    body = f"📝 Nota interna de Claudio: {note}"
                    already = env['mail.message'].sudo().search_count([
                        ('model', '=', 'sale.order'), ('res_id', '=', order.id),
                        ('body', 'ilike', str(escape(note))[:200])])
                    if not already:
                        order.message_post(body=escape(body), subtype_xmlid='mail.mt_note')
                order.opportunity_id = opp.id

                # ── Retiro en planta: sin flete ni salida de ruta (aunque antes la tuviera) ──
                if is_pickup:
                    order.order_line.filtered(
                        lambda l: l.product_id == self._freight_product(env, config)).unlink()
                    # v1.56: tampoco envío a domicilio (borrador reutilizado que pasó a retiro).
                    order.order_line.filtered(lambda l: getattr(l, 'is_delivery', False)).unlink()
                    order.write({'cristal_delivery_mode': 'retiro',
                                 'route_departure_id': False, 'commitment_date': False})
                    # v1.81 — Joaco (20/11/2026): el método de envío del pedido tiene que decir
                    # "Retirar en el Local" también en los mayoristas (antes se borraba).
                    if 'carrier_id' in order._fields:
                        # La regla #73 no cobra envío con el método "Retirar en el Local".
                        pickup_carrier = env['delivery.carrier'].sudo().search(
                            [('name', 'ilike', 'retirar')], limit=1)
                        if pickup_carrier:
                            order.carrier_id = pickup_carrier
                else:
                    order.cristal_delivery_mode = 'envio'
                    # v1.55 — Río Cuarto / Las Higueras con envío: la línea de envío a
                    # domicilio la pone la cotización sola ($6.500, sin cargo desde el monto
                    # del método). Caso Jorge S06972 (03/11): salió sin envío.
                    # Solo mayorista: el envío de consumidor final lo pone la regla #73.
                    if route_ctx and route_ctx.get('kind') == 'rio_cuarto' and not is_cf:
                        shipping = self._apply_home_delivery(env, order, is_cf)

                # ── Ruta del camión: mínimo, flete, fecha de entrega, salida, etiqueta ──
                if route_ctx and route_ctx['kind'] == 'circuit' and not is_pickup:
                    route_block = self._apply_route(env, config, route_ctx, order)
                    if route_block.get('below_min'):
                        # Rollback del savepoint: no queda orden ni oportunidad creada.
                        raise _RouteBelowMin(route_block)
        except _RouteBelowMin as e:
            env.invalidate_all()
            resp = self._route_below_min_response(e.args[0], sin_stock, problems)
            if zone_discount_blocked:
                resp['zone_discount_blocked'] = True
                resp['zone_discount_note'] = (
                    f"⚠️ El 20% de primera compra NO corresponde: {zone_discount_blocked}. "
                    f"No lo menciones.")
            return resp
        except Exception as e:
            _logger.exception("Error creando/actualizando sale.order: %s", e)
            return {"error": f"No se pudo armar la cotización: {e}"}

        # 3) Fase + reset cadencia + chatter
        try:
            opp.write({'agent_strategy_phase': 'phase_2_quoted', 'agent_managed': True})
            mem = env['cristal.agent.memory'].sudo().search(
                [('partner_id', '=', partner.id)], limit=1)
            if mem:
                mem.last_cadence_step_executed = -1
        except Exception:
            pass
        try:
            note_disc = ' (20% off 1ra compra)' if discount_percent else ''
            opp.message_post(body=(
                "Cotización <b>%s</b> actualizada por Claudio: $%s%s. "
                "Pendiente de confirmación." % (
                    order.name, '{:,.0f}'.format(order.amount_total), note_disc)))
        except Exception:
            pass

        # 4) Mínimo de compra (piso duro + upsell). En RUTA el mínimo ya se validó en
        #    el savepoint (sobre subtotal de productos sin IVA ni flete): no se repite.
        is_route = bool(route_block)
        # El mínimo se mide sobre los PRODUCTOS (sin la línea de envío a domicilio).
        total = sum(order.order_line.filtered(
            lambda l: not getattr(l, 'is_delivery', False)).mapped('price_total'))
        # v1.60 — un combo se informa como UNA línea con su precio total y, debajo, lo que
        # trae (sin el precio repartido de cada producto, que confunde al cliente).
        line_details = []
        for l in order.order_line:
            if l.combo_item_id:
                continue
            d = {'product': l.product_id.display_name, 'qty': l.product_uom_qty,
                 'price_unit': l.price_unit, 'subtotal': l.price_subtotal}
            if l.product_id.type == 'combo':
                kids = order.order_line.filtered(lambda k: k.linked_line_id == l and k.combo_item_id)
                d['subtotal'] = sum(kids.mapped('price_subtotal')) + l.price_subtotal
                d['price_unit'] = d['subtotal'] / (l.product_uom_qty or 1.0)
                d['trae'] = [k.product_id.display_name for k in kids]
            line_details.append(d)
        # Bidones: se informan SIEMPRE, también cuando el pedido queda bajo el mínimo.
        bid_info = self._bidones_info(env, config, order)
        # v1.108.2 — si la cotización todavía tenía el detalle de pago en la nota (PDF), se saca.
        try:
            with env.cr.savepoint():
                order.with_context(cristal_payment_note=True)._cristal_refresh_payment_note()
        except Exception as e:  # noqa: BLE001
            _logger.warning("Detalle de pago en la cotización %s falló: %s", order.name, e)

        pickup_hint = (" Si el cliente RETIRA en la planta, NO hay compra mínima: "
                       "preguntale si lo retira y, si es así, volvé a llamar "
                       "create_sale_order con delivery_mode='retiro'.")
        if not is_route and not is_pickup and not is_cf and total < self.COMPRA_PISO:
            return {
                "ok": False,
                "blocked_min_compra": True,
                "order_id": order.id,
                "total_amount": total,
                "needs_upsell": True,
                "sin_stock": sin_stock or None,
                "no_stock_lines": no_stock_lines or None,
                "no_stock_note": self._no_stock_note(no_stock_lines),
                "problems": problems or None,
                "lines": line_details,
                "bidones_note": bid_info['note'] if bid_info else None,
                "message_for_bot": (
                    f"El total va {_fmt_money(total)}, por debajo del PISO de "
                    f"{_fmt_money(self.COMPRA_PISO)}. NO se puede cotizar ni enviar por "
                    f"menos. Comunicá que la compra mínima es {_fmt_money(self.COMPRA_MIN)} "
                    f"y hacé UPSELL (sumá productos) para llegar. Cuando supere el "
                    f"piso, volvé a llamar create_sale_order con la lista completa."
                    + pickup_hint),
            }

        upsell = None
        if is_cf and not is_pickup:
            products_total = sum(l.price_total for l in order.order_line
                                 if not getattr(l, 'is_delivery', False))
            # El monto y el costo salen del método de envío de consumidor final que usa la
            # regla #73 para la lista L.C 1 (el de la web; el mayorista es otro: $65.000).
            carrier = env['delivery.carrier'].sudo().browse(self.CF_CARRIER_ID).exists()
            free_from = carrier.amount if carrier else self.CF_FREE_SHIPPING
            cost = carrier.fixed_price if carrier else 6500
            if products_total < free_from:
                upsell = (
                    f"Consumidor final: el envío cuesta {_fmt_money(cost)} y es GRATIS desde "
                    f"{_fmt_money(free_from)} (le faltan "
                    f"{_fmt_money(free_from - products_total)}). Ofrecé UNA opción "
                    f"concreta para llegar, empezando por un combo; si no quiere, va con envío.")
        elif not is_route and not is_pickup and total < self.COMPRA_MIN:
            falta = self.COMPRA_MIN - total
            upsell = (
                f"El total va {_fmt_money(total)}. La compra mínima CON ENVÍO es "
                f"{_fmt_money(self.COMPRA_MIN)} (faltan {_fmt_money(falta)}). COMUNICÁ el "
                f"mínimo y hacé UPSELL para llegar a {_fmt_money(self.COMPRA_MIN)}. Si el "
                f"cliente no quiere sumar, se puede enviar igual (supera el piso de "
                f"{_fmt_money(self.COMPRA_PISO)})." + pickup_hint)


        result = {
            "ok": True,
            "order_id": order.id,
            "order_name": order.name,
            "partner": partner.name,
            "pricelist": pricelist.name,
            "total_amount": order.amount_total,
            "currency": order.currency_id.name,
            "opportunity_id": opp.id,
            "reused_draft": reused,
            "lines": line_details,
            "sin_stock": sin_stock or None,
            "no_stock_lines": no_stock_lines or None,
            "no_stock_note": self._no_stock_note(no_stock_lines),
            "upsell": upsell,
            "previous_purchases": prev_purchases,
            "first_purchase_blocked": first_purchase_blocked,
            "zone_discount_blocked": bool(zone_discount_blocked),
            "zone_discount_note": (
                f"⚠️ NO apliqué el 20% de primera compra: {zone_discount_blocked}. El 20% es "
                f"SOLO para clientes de Río Cuarto / Las Higueras o si retira en el local "
                f"(San Martín 2350). Está cotizado a Lista Mayorista. Con envío NO le menciones "
                f"el 20%; si le interesa retirar, recotizá con delivery_mode='retiro' y "
                f"discount_percent=20."
            ) if zone_discount_blocked else None,
            "first_purchase_note": (
                f"⚠️ Este cliente YA compró {prev_purchases} vez/veces: NO corresponde el "
                f"20% de primera compra, lo saqué. Está cotizado a precio de nivel normal. "
                f"NO le digas que le aplicaste el 20% ni menciones 'primera compra'."
            ) if first_purchase_blocked else None,
            "discount_off_note": (
                "⚠️ NO apliqué el descuento: el 20% de primera compra YA NO EXISTE (Joaco, "
                "16/12/2026). Está cotizado a Lista Mayorista. NO le menciones el 20% ni "
                "'primera compra'; si pide descuento, ofrecé las promos vigentes."
            ) if fp_off else None,
            "identity_note": (
                "📇 Cotización armada. Para CONFIRMARLA falta: " + "; ".join(identity_missing)
                + ". Pedíselo en ESTE MISMO mensaje, al final de la cotización y en una sola "
                "línea: \"Para dejarle la ficha completa y confirmarlo, ¿me pasa "
                + " y ".join(w for w, k in (("su nombre y apellido", "NOMBRE"), ("un email", "EMAIL"))
                             if any(k in m for m in identity_missing))
                + "?\". No frenes la venta por esto ni lo repitas en cada mensaje. NO uses el "
                "nombre de perfil de WhatsApp."
            ) if identity_missing else None,
            # Resumen LITERAL del pedido real (para que el bot lo copie TEXTUAL y NO
            # invente productos/total de memoria — caso Silvia: dijo 6 productos y
            # $64.732 cuando el pedido real tenía 4 productos + bidones y $59.400).
            "client_summary": (
                "\n".join(
                    f"• {d['qty']:g} {d['product']} — {_fmt_money(d['subtotal'])}"
                    + ''.join(f"\n   ◦ {t}" for t in d.get('trae', []))
                    for d in line_details)
                + (f"\n{bid_info['summary']}" if bid_info else "")
                + f"\nTOTAL: {_fmt_money(order.amount_total)}"
            ),
            "bidones": {k: bid_info[k] for k in ('needed', 'nuevos', 'answered', 'price')}
            if bid_info else None,
            "bidones_note": bid_info['note'] if bid_info else None,
            "client_summary_note": (
                "⚠️ OBLIGATORIO: detallá al cliente EXACTAMENTE lo que dice `client_summary` "
                "(esos productos, esas cantidades y ese TOTAL), TEXTUAL. PROHIBIDO agregar "
                "productos, cambiar cantidades o recalcular el total de memoria. El total "
                "es SIEMPRE el de esta tool; el detalle fiel es el PDF (adjuntalo siempre)."
            ),
            "bidon_adjustments": bidon_adjustments or None,
            "bidon_note": (
                "Ajusté cantidades (los líquidos se venden por bidón de 20 L, no hay "
                "fracciones ni granel): " + "; ".join(bidon_adjustments)
                + ". Avisale al cliente el ajuste."
            ) if bidon_adjustments else None,
            "problems": problems if problems else None,
            "summary": (
                f"Cotización {order.name} ({'actualizada' if reused else 'nueva'}, draft) "
                f"para {partner.name}. Total: ${order.amount_total:,.2f}. "
                f"{'⚠️ UPSELL: ' + upsell if upsell else ''} "
                f"{'⚠️ SIN STOCK: ' + ', '.join(sin_stock) if sin_stock else ''} "
                f"Pasale order_id={order.id} a generate_quote_pdf."),
        }

        result['delivery_mode'] = 'retiro' if is_pickup else 'envio'
        if combo_plan:
            missing = [m for p in combo_plan.values() for m in p['missing']]
            chosen = [c for p in combo_plan.values() for c in p['chosen']]
            result['combo_note'] = (
                "COMBO armado con sus productos (están en client_summary, debajo del combo). "
                "Contale qué trae y que el precio es el del combo. "
                + (f"Eligió: {', '.join(chosen)}. " if chosen else
                   "Aromas/colores: van los que hay en stock; si quiere otro, volvé a llamar con "
                   "choices en la línea del combo. ")
                + (f"⚠️ Sin stock suficiente: {', '.join(missing)} — avisale y ofrecé otro aroma "
                   f"u otro combo antes de confirmar." if missing else ""))
        if auto_discount:
            pct, why = auto_discount
            result['auto_discount'] = {'percent': pct, 'reason': why}
            result['auto_discount_note'] = (
                f"DESCUENTO AUTOMÁTICO: {pct:g}% por {why}, ya aplicado en la cotización y en el "
                f"total. Decíselo en una línea ('su precio ya lleva el {pct:g}% por {why}'). No "
                f"sumes ningún otro descuento.")
        # v1.55 — Envío a domicilio (Río Cuarto / Las Higueras) y gancho para el envío gratis.
        if shipping:
            falta = shipping['free_from'] - shipping['base'] if shipping['free_from'] else 0.0
            if shipping['price'] > 0:
                result['envio'] = {'precio': shipping['price'], 'gratis_desde': shipping['free_from'],
                                   'falta_para_gratis': round(max(falta, 0.0), 2)}
                result['shipping_note'] = (
                    f"ENVÍO A DOMICILIO: {_fmt_money(shipping['price'])} (ya está en la cotización "
                    f"y en el total). Es SIN CARGO desde {_fmt_money(shipping['free_from'])} en "
                    f"productos: le faltan {_fmt_money(max(falta, 0.0))}. Usalo de gancho para "
                    f"sumar un producto (ver sugerencias).")
            else:
                result['envio'] = {'precio': 0.0, 'gratis_desde': shipping['free_from'], 'falta_para_gratis': 0.0}
                result['shipping_note'] = "ENVÍO A DOMICILIO SIN CARGO (supera el monto): decíselo."
        # v1.55 — Sugerencias de cross-sell ya resueltas (antes dependía de que Claudio
        # llamara suggest_products; con Jorge no lo hizo).
        if order.order_line:
            try:
                sp = ToolRegistry.get('suggest_products')
                sug = sp._execute(env=env, run=run, partner_id=partner.id, order_id=order.id,
                                  limit=3) if sp else {}
                if sug.get('suggestions'):
                    top = sug['suggestions'][:2]
                    result['sugerencias'] = top
                    result['cross_sell_note'] = (
                        "SUBÍ EL TICKET — ofrecé UNA de estas en una línea, con el precio tal "
                        "cual, sin presionar: " + ' | '.join(s['text'] for s in top)
                        + (". Si acepta, sumala a ESTA cotización (create_sale_order con la lista "
                           "completa)."))
            except Exception as e:  # noqa: BLE001
                _logger.warning("suggest_products dentro de create_sale_order falló: %s", e)
        # 5) Ruta del camión: condiciones de envío + escalamiento a Joaco
        if is_cf:
            result['cf_note'] = (
                "CONSUMIDOR FINAL: precio público (L.C 1). Antes de cerrar, ofrecé UNA mejora "
                "en este orden: el combo que incluye lo que lleva → el tamaño más grande → un "
                "complemento.")
        if is_pickup:
            # v1.80 — Joaco (20/11/2026): el mayorista retira SOLO con pedido previo; el
            # pedido se prepara con demora y se le avisa cuando está listo.
            result['route_note'] = (
                "RETIRO EN EL LOCAL (San Martín 2350, Río Cuarto): sin compra mínima y sin "
                "flete. Se retira SOLO con pedido hecho por acá: no se arma en el momento. "
                "Cuando lo confirmes decile que lo preparamos EN EL DÍA, que el depósito le confirma por acá la hora y le avisamos "
                "cuando esté listo para retirar (que no pase antes del aviso), y que traiga "
                "sus bidones vacíos con tapa para el recambio.")
        elif is_route:
            result.update(self._route_result_fields(route_block))
            self._escalate_route_order(env, run, partner, order, route_ctx, route_block)
        elif route_ctx and route_ctx['kind'] == 'rio_cuarto':
            from ..helpers import rc_no_delivery_day
            no_day = rc_no_delivery_day(env)
            result['route_note'] = (
                f"Cliente de Río Cuarto: reparto normal SOLO por la mañana y NO los "
                f"{no_day.upper()} (ese día sale el camión de la ruta). No ofrezcas ENTREGA "
                f"el {no_day}; el RETIRO en planta el {no_day} SÍ se puede, en el horario "
                f"oficial.")
        elif route_ctx and route_ctx['kind'] == 'fuera_zona':
            self._mark_fuera_zona(env, partner)
            self._escalate_fuera_zona(env, run, partner, order, route_ctx)
            result['route_note'] = (
                f"{route_ctx['canonical']} está FUERA de los 4 circuitos de la ruta. NO "
                f"ofrezcas condiciones de envío (ni mínimo de ruta, ni flete, ni fecha): ya "
                f"escalé a Joaco para que defina cómo le llega.")
        return result
