# -*- coding: utf-8 -*-
"""Servicio de la web Cristal Mayorista: catálogo, precios, carrito y pedido.

El pedido se arma con las MISMAS piezas que usa Claudio (cristal_agent): lista mayorista,
descuentos por nivel/frecuencia, envío a domicilio en Río Cuarto, reglas del camión de la
ruta, bidones de recambio y la lista de control de confirm_order. Así la web nunca cobra
distinto que el WhatsApp.

Para mostrar el total exacto antes de confirmar, la cotización se arma dentro de un
SAVEPOINT y se deshace (no queda nada creado ni se gasta numeración)."""
import json
import logging
import re
import time
import unicodedata
from datetime import timedelta

from markupsafe import escape

from odoo import api, fields, models
from odoo.addons.cristal_agent.services.tool_registry import ToolRegistry

_logger = logging.getLogger(__name__)

MAYORISTA_PRICELIST = 'Lista Mayorista'
PAYMENTS = {'efectivo': 'Efectivo', 'transferencia': 'Transferencia'}
_RE_X20 = re.compile(r'\s*x\s*20\s*(?:litros?|lts|lt|l)\b\.?\s*', re.I)
_RE_OFFER_PREFIX = re.compile(r'^\s*oferta\s+semanal\s+[\d/]+\s*:\s*', re.I)


def money(value):
    return '$' + '{:,.0f}'.format(value or 0).replace(',', '.')


class _Preview(Exception):
    """Lleva el resumen fuera del savepoint para deshacer la cotización de prueba."""


class CristalWebShop(models.AbstractModel):
    _name = 'cristal.web.shop'
    _description = 'Web Cristal Mayorista (servicio)'

    _top_cache = {}

    # ───────────────────────── Configuración ─────────────────────────
    @api.model
    def _param(self, key, default=''):
        return self.env['ir.config_parameter'].sudo().get_param(
            'cristal_web_mayorista.' + key, default)

    @api.model
    def _website(self):
        try:
            wid = int(self._param('website_id', '16'))
        except ValueError:
            wid = 16
        return self.env['website'].sudo().browse(wid).exists() or self.env['website'].sudo().search([], limit=1)

    @api.model
    def _company(self):
        return self._website().company_id or self.env.company

    @api.model
    def whatsapp_number(self):
        return re.sub(r'\D', '', self._param('whatsapp', '5493586091684'))

    @api.model
    def _pricelist(self):
        if 'cristal.listas' in self.env and self.env['cristal.listas'].sudo().activo():
            return self.env['cristal.listas'].sudo().lista()
        return self.env['product.pricelist'].sudo().search(
            [('name', '=', MAYORISTA_PRICELIST)], limit=1)

    @api.model
    def _config(self):
        return self.env['cristal.agent.config'].sudo().get_active()

    @api.model
    def _tool(self, name):
        return ToolRegistry.get(name)

    @api.model
    def _excluded_categ_ids(self):
        ids = [int(x) for x in re.findall(r'\d+', self._param('exclude_categ_ids', '48'))]
        if not ids:
            return []
        return self.env['product.category'].sudo().search([('id', 'child_of', ids)]).ids

    @api.model
    def _catalog_domain(self):
        dom = [('is_mayorista_catalog', '=', True), ('sale_ok', '=', True),
               ('active', '=', True)]
        excl = self._excluded_categ_ids()
        if excl:
            dom.append(('categ_id', 'not in', excl))
        return dom

    # ───────────────────────── Productos ─────────────────────────
    @api.model
    def clean_name(self, name):
        name = re.sub(r'^\s*\[[^\]]*\]\s*', '', name or '')
        name = _RE_X20.sub(' ', name).strip()
        name = re.sub(r'\s{2,}', ' ', name)
        return name

    @api.model
    def is_bidon20(self, product):
        from odoo.addons.cristal_agent.services.tools.search_products import is_bidon20
        return is_bidon20(product)

    @api.model
    def unit_label(self, product):
        return "Bidón de 20 L" if self.is_bidon20(product) else "Por unidad"

    @api.model
    def variant_label(self, product):
        vals = product.product_template_variant_value_ids
        return ', '.join(vals.mapped('name')) if vals else ''

    @api.model
    def price(self, product, qty=1.0):
        """Precio final por unidad (Lista Mayorista, con impuestos si los hubiera)."""
        pricelist = self._pricelist()
        if not pricelist:
            return 0.0
        company = self._company()
        product = product.with_company(company)
        base = pricelist.with_company(company)._get_product_price(product, qty or 1.0) or 0.0
        taxes = product.taxes_id.filtered(lambda t: t.company_id == company)
        if taxes:
            try:
                return taxes.compute_all(base, product=product)['total_included']
            except Exception:  # noqa: BLE001
                return base
        return base

    @api.model
    def tier(self, product):
        """(cantidad, precio) del primer escalón más barato, o None."""
        p1 = self.price(product, 1)
        for q in (3, 6, 12):
            pq = self.price(product, q)
            if pq and p1 and pq < p1 - 0.5:
                return q, pq
        return None

    @api.model
    def available(self, product):
        tool = self._tool('create_sale_order')
        try:
            disp = tool._disponibilidad(product) if tool else None
        except Exception:  # noqa: BLE001
            disp = None
        if disp is None:
            return True
        try:
            return (product.free_qty or 0.0) > 0
        except Exception:  # noqa: BLE001
            return disp > 0

    @api.model
    def _variants(self, tmpl):
        return tmpl.product_variant_ids.filtered(lambda p: p.active and p.sale_ok)

    @api.model
    def card(self, tmpl):
        variants = self._variants(tmpl)
        if not variants:
            return None
        prices = [(self.price(v), v) for v in variants]
        prices = [x for x in prices if x[0] > 0]
        if not prices:
            return None
        price, cheapest = min(prices, key=lambda x: x[0])
        avail = [v for v in variants if self.available(v)]
        tier = self.tier(cheapest) if len(variants) == 1 else None
        return {
            'id': tmpl.id,
            'name': self.clean_name(tmpl.name),
            'img': f'/cwm/img/{tmpl.id}',
            'price': price,
            'price_txt': money(price),
            'from': len({round(p) for p, _v in prices}) > 1,
            'unit': self.unit_label(cheapest),
            'variants': len(variants),
            'variant_id': cheapest.id if len(variants) == 1 else False,
            'available': bool(avail),
            'tier': {'qty': tier[0], 'price': tier[1], 'txt': money(tier[1])} if tier else None,
            # Sin stock: se muestra igual y se ofrece la alternativa que sí hay.
            'alt': self._alt_dict(tmpl) if not avail else None,
        }

    @api.model
    def _alt_dict(self, tmpl):
        alt = self.alternatives(tmpl, 1)[:1]
        return {'id': alt.id, 'name': self.clean_name(alt.name)} if alt else None

    @api.model
    def _kind_key(self, tmpl):
        txt = unicodedata.normalize('NFKD', self.clean_name(tmpl.name).lower())
        txt = re.sub(r'[^a-z0-9 ]', ' ', txt.encode('ascii', 'ignore').decode())
        words = txt.split()
        return words[0] if words else ''

    @api.model
    def alternatives(self, tmpl, limit=3):
        """Productos parecidos CON stock para ofrecer cuando algo no hay: mismo tipo
        (primera palabra del nombre, ej. "Suavizante") y mismo formato (granel o no);
        si no aparece ninguno, la misma categoría. Lo más vendido primero."""
        pool = self.env['product.template'].sudo().search(
            self._catalog_domain() + [('id', '!=', tmpl.id)])
        bulk, key = self.is_bulk(tmpl), self._kind_key(tmpl)
        same = pool.filtered(lambda t: self.is_bulk(t) == bulk)
        groups = [same.filtered(lambda t: self._kind_key(t) == key),
                  same.filtered(lambda t: t.categ_id == tmpl.categ_id)]
        out = self.env['product.template']
        for group in groups:
            for t in self.by_rank(group):
                if len(out) >= limit:
                    return out
                variants = self._variants(t)
                if any(self.available(v) and self.price(v) > 0 for v in variants):
                    out |= t
            if out:
                return out
        return out

    @api.model
    def cards(self, templates):
        out = []
        for tmpl in templates:
            try:
                c = self.card(tmpl)
            except Exception:  # noqa: BLE001 — un producto roto no rompe la página
                _logger.exception("Web mayorista: no pude armar la tarjeta de %s", tmpl.id)
                c = None
            if c:
                out.append(c)
        return out

    @api.model
    def detail(self, tmpl):
        card = self.card(tmpl)
        if not card:
            return None
        variants = []
        for v in self._variants(tmpl):
            pr = self.price(v)
            if pr <= 0:
                continue
            tier = self.tier(v)
            variants.append({
                'id': v.id, 'label': self.variant_label(v) or card['name'],
                'price': pr, 'price_txt': money(pr), 'available': self.available(v),
                'tier': {'qty': tier[0], 'price': tier[1], 'txt': money(tier[1])} if tier else None,
            })
        variants.sort(key=lambda v: (not v['available'], v['label']))
        card['variant_list'] = variants
        desc = (tmpl.description_sale or '').strip()
        card['description'] = desc
        card['is_bidon20'] = self.is_bidon20(tmpl.product_variant_ids[:1])
        config = self._config()
        card['bidon_price'] = money(config.bidon_price if config else 3500)
        card['alts'] = self.cards(self.alternatives(tmpl, 3)) if not card['available'] else []
        return card

    @api.model
    def search_templates(self, query, limit=40):
        from odoo.addons.cristal_agent.services.tools.search_products import (
            _word_domain, query_tokens)
        words = query_tokens(query or '')
        if not words:
            return self.env['product.template']
        Product = self.env['product.product'].sudo()
        tdom = [('product_tmpl_id.' + d[0], d[1], d[2]) if isinstance(d, tuple) else d
                for d in self._catalog_domain()]
        domain = list(tdom)
        for w in words:
            domain += _word_domain(w)
        prods = Product.search(domain, limit=200)
        if not prods and len(words) > 1:
            key = max(words, key=len)
            prods = Product.search(tdom + _word_domain(key), limit=200)
        if not prods:
            fixed = self._fix_words(words, tdom)
            if fixed and fixed != words:
                domain = list(tdom)
                for w in fixed:
                    domain += _word_domain(w)
                prods = Product.search(domain, limit=200)
        tmpls = prods.mapped('product_tmpl_id')
        return tmpls.sorted(lambda t: (-(t.mayorista_priority or 0), t.name or ''))[:limit]

    @api.model
    def _fix_words(self, words, tdom):
        """Corrige errores de tipeo con las palabras de los nombres del catálogo."""
        import difflib
        from odoo.addons.cristal_agent.services.tools.search_products import _norm
        names = self.env['product.product'].sudo().search(tdom).mapped('product_tmpl_id.name')
        vocab = sorted({_norm(w) for n in names for w in (n or '').split() if len(_norm(w)) > 2})
        out = []
        for w in [_norm(x) for x in words]:
            if w in vocab or len(w) < 4:
                out.append(w)
                continue
            near = difflib.get_close_matches(w, vocab, n=1, cutoff=0.75)
            out.append(near[0] if near else w)
        return out

    @api.model
    def rank(self):
        """{template_id: $ vendido a mayoristas en 90 días} (cache de 1 hora)."""
        key = self.env.cr.dbname
        hit = self._top_cache.get(key)
        if hit and hit[0] > time.time():
            return hit[1]
        since = fields.Datetime.now() - timedelta(days=90)
        Line = self.env['sale.order.line'].sudo()
        groups = Line._read_group(
            [('order_id.state', 'in', ('sale', 'done')),
             ('order_id.date_order', '>=', since),
             (('order_id.partner_id.commercial_partner_id.category_id.name', '=', 'Mayorista')
              if ('cristal.listas' in self.env and self.env['cristal.listas'].sudo().activo())
              else ('order_id.pricelist_id.name', '=', MAYORISTA_PRICELIST)),
             ('product_id.product_tmpl_id.is_mayorista_catalog', '=', True)],
            ['product_id'], ['price_subtotal:sum'])
        per_tmpl = {}
        for product, amount in groups:
            tid = product.product_tmpl_id.id
            per_tmpl[tid] = per_tmpl.get(tid, 0) + (amount or 0)
        self._top_cache[key] = (time.time() + 3600, per_tmpl)
        return per_tmpl

    @api.model
    def is_bulk(self, template):
        """Granel: los bidones de 20 L (el foco de la web)."""
        return bool(_RE_X20.search(template.name or ''))

    @api.model
    def by_rank(self, templates):
        """Granel primero; dentro de cada grupo, lo que más se vende."""
        r = self.rank()
        return templates.sorted(
            lambda t: (0 if self.is_bulk(t) else 1, -r.get(t.id, 0), t.name or ''))

    @api.model
    def top_templates(self, limit=8, bulk=None):
        """Lo más pedido por los mayoristas en los últimos 90 días (bulk: True solo granel,
        False sin granel, None todo)."""
        tmpls = self.env['product.template'].sudo().search(self._catalog_domain())
        if bulk is not None:
            tmpls = tmpls.filtered(lambda t: self.is_bulk(t) == bulk)
        return self.by_rank(tmpls)[:limit]

    # ───────────────────────── Ofertas ─────────────────────────
    @api.model
    def _active_offers(self):
        today = fields.Date.context_today(self)
        return self.env['cristal.agent.offer'].sudo().search([
            ('active', '=', True), ('valid_from', '<=', today), ('valid_until', '>=', today),
            ('line_ids', '!=', False)], order='priority desc, id desc')

    @api.model
    def offer_title(self, offer):
        title = _RE_OFFER_PREFIX.sub('', offer.name or '')
        title = re.sub(r'\s+a\s+\$[\d.]+\s*$', '', title)
        return title[:90]

    @api.model
    def _first_word(self, product):
        from odoo.addons.cristal_agent.services.tools.search_products import _norm
        words = _norm(product.name or '').split()
        return words[0] if words else ''

    @api.model
    def offer_dict(self, offer):
        lines = []
        extra = offer.product_ids
        for line in offer.line_ids:
            alts = (line.product_id | extra.filtered(
                lambda p: self._first_word(p) == self._first_word(line.product_id)))
            alts = alts.filtered(lambda p: p.active and p.sale_ok)
            lines.append({
                'id': line.id, 'qty': line.qty or 1.0,
                # Precio 0 en la línea = "precio de Lista Mayorista del día".
                'price': line.price_unit if line.price_unit > 0
                else self.price(line.product_id, line.qty or 1.0),
                'name': self.clean_name(line.product_id.product_tmpl_id.name),
                'default': line.product_id.id,
                'options': [{'id': p.id, 'label': self.clean_name(p.display_name),
                             'available': self.available(p)} for p in alts],
            })
        total = sum((l['price'] or 0) * (l['qty'] or 1) for l in lines)
        first = offer.line_ids[:1].product_id.product_tmpl_id
        return {
            'id': offer.id,
            'title': self.offer_title(offer),
            'text': (offer.broadcast_text or offer.description or '')[:240],
            'total': total, 'total_txt': money(total),
            'local_only': bool(offer.local_only),
            'until': offer.valid_until.strftime('%d/%m') if offer.valid_until else '',
            'lines': lines,
            'img': f'/cwm/img/{first.id}' if first else '',
        }

    @api.model
    def offers(self):
        out = []
        for offer in self._active_offers():
            try:
                out.append(self.offer_dict(offer))
            except Exception:  # noqa: BLE001
                _logger.exception("Web mayorista: oferta %s rota", offer.id)
        return out

    @api.model
    def weekly_offer(self):
        Offer = self.env['cristal.agent.offer'].sudo()
        offer = Offer.browse()
        try:
            offer = Offer.get_weekly_broadcast_offer() or Offer.browse()
        except Exception:  # noqa: BLE001
            offer = Offer.browse()
        if not offer or not offer.line_ids:
            offer = self._active_offers()[:1]
        return self.offer_dict(offer) if offer else None

    # ───────────────────────── Carrito ─────────────────────────
    @api.model
    def cart_get(self, token, create=False):
        Cart = self.env['cristal.web.carrito'].sudo()
        cart = Cart.search([('token', '=', token), ('state', '=', 'open')], limit=1) \
            if token else Cart.browse()
        if not cart and create:
            cart = Cart.create({})
        return cart

    @api.model
    def cart_set(self, cart, product_id, qty):
        product = self.env['product.product'].sudo().browse(int(product_id)).exists()
        if not product or not product.sale_ok or not product.product_tmpl_id.is_mayorista_catalog:
            return False
        qty = max(0, min(int(qty or 0), 999))
        line = cart.line_ids.filtered(lambda l: l.product_id == product and not l.offer_id)
        if not qty:
            line.unlink()
            return True
        price = self.price(product, qty)
        if line:
            line[:1].write({'qty': qty, 'price_unit': price})
            line[1:].unlink()
        else:
            cart.write({'line_ids': [(0, 0, {'product_id': product.id, 'qty': qty,
                                             'price_unit': price})]})
        return True

    @api.model
    def cart_offer(self, cart, offer_id, qty, choices=None):
        offer = self._active_offers().filtered(lambda o: o.id == int(offer_id))
        if not offer:
            return False
        qty = max(0, min(int(qty or 0), 99))
        data = self.offer_dict(offer)
        line = cart.line_ids.filtered(lambda l: l.offer_id == offer)
        if not choices and line:
            choices = {str(k): v for k, v in line[:1].offer_choices().items()}
        valid = {}
        for ln in data['lines']:
            opts = {o['id'] for o in ln['options']}
            pick = int((choices or {}).get(str(ln['id'])) or (choices or {}).get(ln['id']) or 0)
            valid[str(ln['id'])] = pick if pick in opts else ln['default']
        if not qty:
            line.unlink()
            return True
        vals = {'qty': qty, 'price_unit': data['total'], 'choices': json.dumps(valid)}
        if line:
            line[:1].write(vals)
            line[1:].unlink()
        else:
            cart.write({'line_ids': [(0, 0, dict(vals, offer_id=offer.id))]})
        return True

    @api.model
    def cart_repeat(self, cart, order):
        """Carga en el carrito lo que llevó en `order` (a precio de hoy)."""
        config = self._config()
        tool = self._tool('create_sale_order')
        skip = self.env['product.product']
        if tool and config:
            skip |= tool._freight_product(self.env, config) or skip
            skip |= tool._bidon_product(self.env, config) or skip
        added, missing = 0, []
        for line in order.order_line:
            p = line.product_id
            if not p or line.display_type or getattr(line, 'is_delivery', False) \
                    or line.combo_item_id or p in skip or p.type == 'service':
                continue
            if not (p.active and p.sale_ok and p.product_tmpl_id.is_mayorista_catalog) \
                    or self.price(p) <= 0:
                missing.append(self.clean_name(p.display_name))
                continue
            current = cart.line_ids.filtered(lambda l: l.product_id == p and not l.offer_id)
            qty = int(round(line.product_uom_qty)) + int(current[:1].qty if current else 0)
            self.cart_set(cart, p.id, qty)
            added += 1
        return added, missing

    @api.model
    def _free_shipping(self):
        tool = self._tool('create_sale_order')
        carrier = self.env['delivery.carrier'].sudo().browse(
            tool.MAY_CARRIER_ID if tool else 1).exists()
        if not carrier:
            return 65000.0, 6500.0
        return (float(carrier.amount or 0.0) if carrier.free_over else 0.0,
                float(carrier.fixed_price or 0.0))

    @api.model
    def cart_json(self, cart):
        lines = []
        for l in cart.line_ids:
            if l.offer_id:
                if not self._active_offers().filtered(lambda o: o.id == l.offer_id.id):
                    continue
                d = self.offer_dict(l.offer_id)
                ch = l.offer_choices()
                items = []
                for ln in d['lines']:
                    pid = ch.get(ln['id'], ln['default'])
                    opt = next((o for o in ln['options'] if o['id'] == pid), None)
                    items.append(opt['label'] if opt else ln['name'])
                lines.append({'key': f"o{l.offer_id.id}", 'offer_id': l.offer_id.id,
                              'name': d['title'], 'label': ' + '.join(items),
                              'img': d['img'], 'qty': int(l.qty), 'price': d['total'],
                              'price_txt': d['total_txt'],
                              'subtotal': d['total'] * l.qty,
                              'subtotal_txt': money(d['total'] * l.qty),
                              'unit': 'Combo', 'local_only': d['local_only']})
                continue
            p = l.product_id
            if not p:
                continue
            price = self.price(p, l.qty)
            lines.append({'key': f"p{p.id}", 'product_id': p.id,
                          'name': self.clean_name(p.product_tmpl_id.name),
                          'label': self.variant_label(p),
                          'img': f'/cwm/img/{p.product_tmpl_id.id}', 'qty': int(l.qty),
                          'price': price, 'price_txt': money(price),
                          'subtotal': price * l.qty, 'subtotal_txt': money(price * l.qty),
                          'unit': self.unit_label(p), 'bidon': self.is_bidon20(p),
                          'available': self.available(p)})
        total = sum(x['subtotal'] for x in lines)
        free_from, ship = self._free_shipping()
        bidones = sum(x['qty'] for x in lines if x.get('bidon'))
        for x in lines:
            if x.get('offer_id'):
                off = self.env['cristal.agent.offer'].sudo().browse(x['offer_id'])
                bidones += x['qty'] * sum(int(ol.qty or 1) for ol in off.line_ids
                                          if self.is_bidon20(ol.product_id))
        return {
            'lines': lines, 'count': int(sum(x['qty'] for x in lines)),
            'total': total, 'total_txt': money(total),
            'free_from': free_from, 'free_from_txt': money(free_from),
            'missing_free': max(free_from - total, 0.0),
            'missing_free_txt': money(max(free_from - total, 0.0)),
            'ship_txt': money(ship), 'bidones': bidones,
            'bidon_price_txt': money(self._config().bidon_price if self._config() else 3500),
        }

    # ───────────────────────── Entrega ─────────────────────────
    @api.model
    def towns(self):
        from odoo.addons.cristal_agent.models.agent_circuit import RIO_CUARTO_TOWNS
        names = set(RIO_CUARTO_TOWNS.values())
        towns = self.env['cristal.agent.circuit.town'].sudo().search(
            [('circuit_id.active', '=', True), ('circuit_id.paused', '=', False)])
        names |= set(towns.mapped('name'))
        return sorted(n for n in names if n)

    @api.model
    def delivery_info(self, city):
        """Qué entrega le corresponde a una localidad (para la pantalla de confirmar)."""
        city = (city or '').strip()
        if not city:
            return {'kind': 'empty'}
        config = self._config()
        info = self.env['cristal.agent.circuit'].sudo().classify_city(city)
        kind = info.get('kind')
        free_from, ship = self._free_shipping()
        if kind == 'rio_cuarto':
            return {'kind': 'rio_cuarto', 'city': info.get('canonical') or city,
                    'text': f"Envío a domicilio {money(ship)}. Gratis desde {money(free_from)}.",
                    'envio': True}
        if kind == 'maybe':
            return {'kind': 'maybe', 'city': city, 'candidate': info.get('candidate')}
        if kind == 'circuit':
            circuit = info['circuit']
            if circuit.paused or not (config and config.enable_truck_route):
                return {'kind': 'no_envio', 'city': info.get('canonical') or city,
                        'text': "Por ahora el camión no va a tu zona: lo retirás en el "
                                "local o lo mandás a buscar."}
            dep = circuit.get_next_departure()
            date_txt = ''
            if dep and dep.date:
                from odoo.addons.cristal_agent.services.helpers import fmt_day
                try:
                    date_txt = fmt_day(dep.date)
                except Exception:  # noqa: BLE001
                    date_txt = dep.date.strftime('%d/%m')
            minimo = config.route_min_order if config else 0.0
            return {'kind': 'circuit', 'city': info.get('canonical') or city,
                    'circuit': circuit.name, 'date': date_txt,
                    'text': (f"Te lo lleva el camión de la ruta {circuit.name}"
                             + (f" el {date_txt}" if date_txt else '')
                             + (f". Compra mínima {money(minimo)} (sin contar el envío)."
                                if minimo else '.')),
                    'envio': True}
        return {'kind': 'no_envio', 'city': city,
                'text': "Tu localidad está fuera de nuestras rutas: lo retirás en el local "
                        "(San Martín 2350, Río Cuarto) o lo mandás a buscar con un "
                        "comisionista. Mismos precios, sin mínimo."}

    # ───────────────────────── Armado del pedido ─────────────────────────
    @api.model
    def _cart_order_lines(self, cart, partner):
        """[(product, qty, fixed_price|None, label)] + avisos."""
        out, warnings = [], []
        is_local = None
        for l in cart.line_ids:
            if l.offer_id:
                offer = self._active_offers().filtered(lambda o: o.id == l.offer_id.id)
                if not offer:
                    warnings.append("Una oferta del pedido ya no está vigente y la saqué.")
                    continue
                if offer.local_only:
                    if is_local is None:
                        kind = self.env['cristal.agent.circuit'].sudo().classify_city(
                            partner.city).get('kind') if partner.city else 'empty'
                        is_local = kind == 'rio_cuarto'
                    if not is_local:
                        warnings.append(f"La oferta «{self.offer_title(offer)}» es solo para "
                                        f"Río Cuarto y Las Higueras: va a precio de lista.")
                ch = l.offer_choices()
                for ol in offer.line_ids:
                    pid = ch.get(ol.id) or ol.product_id.id
                    product = self.env['product.product'].sudo().browse(pid).exists() \
                        or ol.product_id
                    fixed = ol.price_unit if (ol.price_unit > 0 and (
                        not offer.local_only or is_local)) else None
                    out.append((product, (ol.qty or 1.0) * l.qty, fixed))
                continue
            if l.product_id and l.qty > 0:
                out.append((l.product_id, l.qty, None))
        # Mismo producto y mismo precio → un solo renglón.
        merged = {}
        for product, qty, fixed in out:
            key = (product.id, fixed)
            merged[key] = (product, merged.get(key, (None, 0.0, None))[1] + qty, fixed)
        return list(merged.values()), warnings

    @api.model
    def _apply_partner_discount(self, order, partner, config, fixed_ids):
        """Beneficio por nivel / frecuencia / referido / cupón: el mismo cálculo que
        create_sale_order (v1.56 y v1.70). Devuelve (porcentaje, motivo) o None."""
        pct, why = 0.0, None
        if partner.agent_level == 'oro':
            pct, why = float(config.level_oro_discount or 10.0), 'nivel ORO'
        elif partner.agent_level == 'plata':
            pct, why = float(config.level_plata_discount or 5.0), 'nivel PLATA'
        credit = float(getattr(partner, 'agent_referral_credit_pct', 0.0) or 0.0)
        if credit > pct:
            pct, why = credit, 'crédito por referido'
        target = order.order_line.filtered(
            lambda l: l.product_id.id not in fixed_ids
            and not getattr(l, 'is_delivery', False) and not l.combo_item_id)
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
                    pct, why = eff, f"cupón {cpct:g}%"
        except Exception as e:  # noqa: BLE001
            _logger.warning("Web mayorista: descuentos de retención: %s", e)
        if pct > 0 and target:
            target.write({'discount': pct})
            return pct, why
        return None

    @api.model
    def _build(self, cart, partner, delivery_mode, bidones_nuevos, name=None):
        """Arma la cotización (draft). Devuelve (order, info). info['blocked'] = motivo si
        no se puede (mínimo, zona); en ese caso el llamador deshace."""
        config = self._config()
        tool = self._tool('create_sale_order')
        pricelist = self._pricelist()
        company = self._company()
        if not (config and tool and pricelist):
            return None, {'blocked': "La tienda no está disponible en este momento. "
                                     "Escribinos por WhatsApp."}
        lines, warnings = self._cart_order_lines(cart, partner)
        info = {'warnings': warnings, 'blocked': None, 'delivery': None}
        if not lines:
            info['blocked'] = "Tu pedido está vacío."
            return None, info
        is_pickup = delivery_mode == 'retiro'
        route_ctx = None
        if not is_pickup:
            if not (partner.city or '').strip():
                info['blocked'] = "Decinos tu localidad para calcular el envío."
                return None, info
            route_ctx = tool._route_context(self.env, config, partner)
            kind = route_ctx['kind']
            if kind == 'maybe':
                info['blocked'] = (f"No encontramos la localidad «{partner.city}». "
                                   f"¿Es {route_ctx['candidate']}?")
                info['candidate'] = route_ctx['candidate']
                return None, info
            if kind == 'fuera_zona' or (kind == 'circuit' and (
                    route_ctx['circuit'].paused or not config.enable_truck_route)):
                info['blocked'] = ("A tu localidad no llegamos con envío: elegí «Retiro en el "
                                   "local» (podés mandarlo a buscar con un comisionista).")
                info['only_pickup'] = True
                return None, info

        # Stock: lo que no hay no se carga (como Claudio) y se avisa.
        ok_lines = []
        for product, qty, fixed in lines:
            disp = tool._disponibilidad(product)
            if disp is not None and (product.free_qty or 0.0) < qty:
                have = max(int(product.free_qty or 0), 0)
                warnings.append(f"De {self.clean_name(product.display_name)} hay {have} "
                                f"disponible(s): " + ("lo saqué del pedido." if not have else
                                                      f"cargué {have}."))
                if have:
                    ok_lines.append((product, float(have), fixed))
                continue
            ok_lines.append((product, qty, fixed))
        if not ok_lines:
            info['blocked'] = "No hay stock de lo que elegiste. Probá con otro producto."
            return None, info

        fixed_ids = {p.id for p, _q, f in ok_lines if f is not None}
        bidon_product = tool._bidon_product(self.env, config)
        if bidon_product:
            fixed_ids.add(bidon_product.id)
        team = self.env['crm.team'].sudo().search([('name', '=', 'Cristal Mayorista')], limit=1)
        vals = {
            'partner_id': partner.id,
            'pricelist_id': pricelist.id,
            'company_id': company.id,
            'origin': 'Web Cristal Mayorista',
            'cwm_web_order': True,
            'order_line': [(0, 0, dict({'product_id': p.id, 'product_uom_qty': q},
                                       **({'price_unit': f} if f is not None else {})))
                           for p, q, f in ok_lines],
        }
        if name:
            vals['name'] = name
        if team:
            vals['team_id'] = team.id
        if config.bot_user_id:
            vals['user_id'] = config.bot_user_id.id
        SaleOrder = self.env['sale.order'].sudo().with_company(company).with_context(
            tracking_disable=True, mail_create_nolog=True, mail_notrack=True,
            from_cristal_agent=True)
        order = SaleOrder.create(vals)
        if order.pricelist_id != pricelist:
            order.pricelist_id = pricelist.id
        for line in order.order_line:
            if line.product_id.id in fixed_ids:
                continue
            try:
                line.price_unit = pricelist._get_product_price(
                    line.product_id, line.product_uom_qty or 1.0)
            except Exception:  # noqa: BLE001
                pass
        info['discount'] = self._apply_partner_discount(order, partner, config, fixed_ids)
        for p, q, f in ok_lines:
            if f is None:
                continue
            order.order_line.filtered(
                lambda l: l.product_id == p and abs(l.product_uom_qty - q) < 0.001).write(
                {'price_unit': f, 'discount': 0.0})
        if bidones_nuevos is not None and bidones_nuevos >= 0:
            tool._apply_bidones(self.env, config, order, bidones_nuevos)

        shipping = None
        if is_pickup:
            order.write({'cristal_delivery_mode': 'retiro', 'route_departure_id': False,
                         'commitment_date': False})
            pickup_carrier = self.env['delivery.carrier'].sudo().search(
                [('name', 'ilike', 'retirar')], limit=1)
            if pickup_carrier and 'carrier_id' in order._fields:
                order.carrier_id = pickup_carrier
            info['delivery'] = {'kind': 'retiro',
                                'text': "Retirás en San Martín 2350, Río Cuarto. Te avisamos "
                                        "por WhatsApp cuando está listo."}
        else:
            order.cristal_delivery_mode = 'envio'
            if route_ctx['kind'] == 'rio_cuarto':
                products_total = sum(order.order_line.mapped('price_total'))
                if products_total < tool.COMPRA_PISO:
                    info['blocked'] = (f"Para enviarte el pedido, la compra mínima es "
                                       f"{money(tool.COMPRA_PISO)} (te faltan "
                                       f"{money(tool.COMPRA_PISO - products_total)}). Si lo "
                                       f"retirás en el local no hay mínimo.")
                    info['missing'] = tool.COMPRA_PISO - products_total
                    return order, info
                shipping = tool._apply_home_delivery(self.env, order, False)
                info['delivery'] = {'kind': 'rio_cuarto',
                                    'text': "Te lo llevamos a domicilio. El reparto es por "
                                            "la mañana; te avisamos el día por WhatsApp."}
            elif route_ctx['kind'] == 'circuit':
                block = tool._apply_route(self.env, config, route_ctx, order)
                if block.get('below_min'):
                    info['blocked'] = (f"El camión de la ruta lleva pedidos desde "
                                       f"{money(block['min_order'])} en productos (te faltan "
                                       f"{money(block['missing'])}).")
                    info['missing'] = block['missing']
                    return order, info
                date_txt = ''
                if block.get('delivery_date'):
                    d = fields.Date.from_string(block['delivery_date'])
                    try:
                        from odoo.addons.cristal_agent.services.helpers import fmt_day
                        date_txt = fmt_day(d)
                    except Exception:  # noqa: BLE001
                        date_txt = d.strftime('%d/%m')
                info['delivery'] = {'kind': 'circuit', 'date': date_txt,
                                    'text': f"Te lo lleva el camión de la ruta {block['circuit']}"
                                            + (f" el {date_txt}." if date_txt else ".")}
                info['route'] = block
        info['shipping'] = shipping
        return order, info

    @api.model
    def _summary(self, order, info):
        config = self._config()
        tool = self._tool('create_sale_order')
        bidon = tool._bidon_product(self.env, config) if tool else self.env['product.product']
        freight = tool._freight_product(self.env, config) if tool else self.env['product.product']
        lines, extras = [], []
        for l in order.order_line:
            if l.display_type or l.combo_item_id:
                continue
            if getattr(l, 'is_delivery', False) or l.product_id == freight:
                extras.append({'name': 'Envío', 'amount': l.price_total,
                               'txt': money(l.price_total) if l.price_total else 'Gratis'})
                continue
            if l.product_id == bidon:
                extras.append({'name': f"{int(l.product_uom_qty)} bidón(es) nuevo(s)",
                               'amount': l.price_total, 'txt': money(l.price_total)})
                continue
            lines.append({'name': self.clean_name(l.product_id.display_name),
                          'qty': int(l.product_uom_qty) if l.product_uom_qty == int(l.product_uom_qty)
                          else l.product_uom_qty,
                          'subtotal': l.price_total, 'txt': money(l.price_total),
                          'discount': l.discount})
        bid = tool._bidones_info(self.env, config, order) if tool else None
        products = sum(x['subtotal'] for x in lines)
        shipping = info.get('shipping')
        out = {
            'lines': lines, 'extras': extras,
            'products_txt': money(products),
            'total': order.amount_total, 'total_txt': money(order.amount_total),
            'warnings': info.get('warnings') or [],
            'blocked': info.get('blocked'), 'only_pickup': info.get('only_pickup', False),
            'candidate': info.get('candidate'), 'delivery': info.get('delivery'),
            'bidones_needed': bid['needed'] if bid else 0,
            'bidon_price_txt': money(config.bidon_price if config else 3500),
        }
        if info.get('discount'):
            pct, why = info['discount']
            out['discount_txt'] = f"Tu precio ya lleva {pct:g} % de descuento por {why}."
        if shipping and shipping.get('free_from'):
            falta = shipping['free_from'] - shipping['base']
            out['missing_free_txt'] = money(falta) if falta > 0 else ''
        return out

    @api.model
    def preview(self, cart, partner, city=None, street=None, delivery_mode='envio',
                bidones_nuevos=None):
        """Total EXACTO del pedido (cotización armada en un savepoint y deshecha)."""
        summary = None
        try:
            with self.env.cr.savepoint():
                p = partner
                if not p:
                    p = self.env['res.partner'].sudo().with_context(
                        tracking_disable=True).create({'name': 'Vista previa web', 'email': 'vista-previa@cristalmayorista.com.ar'})
                if city is not None and (city or '').strip() != (p.city or ''):
                    p.with_context(tracking_disable=True).write({'city': (city or '').strip()})
                order, info = self._build(cart, p, delivery_mode, bidones_nuevos,
                                          name='WEB-VISTA')
                if order:
                    order.invalidate_recordset()
                    summary = self._summary(order, info)
                else:
                    summary = {'blocked': info.get('blocked'), 'lines': [], 'extras': [],
                               'warnings': info.get('warnings') or [],
                               'only_pickup': info.get('only_pickup', False),
                               'candidate': info.get('candidate')}
                raise _Preview()
        except _Preview:
            pass
        except Exception as e:  # noqa: BLE001
            _logger.exception("Web mayorista: vista previa falló")
            summary = {'blocked': "No pudimos calcular el total. Probá de nuevo o "
                                  "escribinos por WhatsApp.", 'lines': [], 'extras': [],
                       'warnings': [], 'error': str(e)[:200]}
        self.env.invalidate_all()
        return summary

    # ───────────────────────── Hacer el pedido ─────────────────────────
    @api.model
    def _create_partner(self, name, digits, email, street, city):
        """Alta de un mayorista nuevo desde la web: etiqueta Mayorista, Lista Mayorista
        y equipo Cristal Mayorista (si el campo existe), como lo carga Claudio."""
        Partner = self.env['res.partner'].sudo()
        vals = {'name': name, 'is_company': False}
        tag = self.env['res.partner.category'].sudo().search([('name', '=', 'Mayorista')], limit=1)
        if tag:
            vals['category_id'] = [(4, tag.id)]
        pricelist = self._pricelist()
        if pricelist:
            vals['property_product_pricelist'] = pricelist.id
        if 'team_id' in Partner._fields:
            team = self.env['crm.team'].sudo().search([('name', '=', 'Cristal Mayorista')], limit=1)
            if team:
                vals['team_id'] = team.id
        if 'agent_strategy_phase' in Partner._fields:
            vals['agent_strategy_phase'] = 'phase_1_qualifying'
        if digits:
            vals['mobile'] = '+549' + digits
        if email:
            vals['email'] = email
        if street:
            vals['street'] = street
        if city:
            vals['city'] = city
        try:
            with self.env.cr.savepoint():
                partner = Partner.create(vals)
        except Exception:  # noqa: BLE001
            _logger.exception("Web mayorista: no se pudo crear el cliente")
            return Partner
        if 'cristal.agent.memory' in self.env:
            try:
                with self.env.cr.savepoint():
                    self.env['cristal.agent.memory'].sudo().get_or_create(partner)
            except Exception:  # noqa: BLE001
                _logger.exception("Web mayorista: memoria del cliente")
        return partner

    @api.model
    def _resolve_partner(self, partner, level, form):
        """Cliente del pedido: el de la sesión, el del celular o uno nuevo. Completa la
        ficha sin pisar datos buenos si la sesión no está verificada."""
        from odoo.addons.cristal_agent.services.partner_identity import (
            name_problem, valid_email)
        from .web_auth import phone_digits
        Auth = self.env['cristal.web.auth']
        digits = phone_digits(form.get('phone'))
        name = re.sub(r'\s+', ' ', (form.get('name') or '').strip())[:80]
        email = (form.get('email') or '').strip()[:120]
        street = (form.get('street') or '').strip()[:160]
        city = (form.get('city') or '').strip()[:80]
        created = False
        if not partner and digits:
            partner = Auth.partner_from_phone(digits)
            level = 'phone' if partner else None
        if not partner:
            partner = self._create_partner(name or f"Web {digits}", digits, email,
                                           street, city)
            if not partner:
                raise ValueError("No pudimos registrar tus datos. Escribinos por WhatsApp.")
            created, level = True, 'link'
        vals = {}
        verified = level == 'link'
        if name and not name_problem(name) and (verified or name_problem(partner.name)) \
                and name != partner.name \
                and not (partner.commercial_partner_id.is_company and partner.is_company):
            vals['name'] = name
        if email and valid_email(email) and (verified or not valid_email(partner.email)):
            vals['email'] = email
        if digits and not (phone_digits(partner.mobile) or phone_digits(partner.phone)):
            vals['mobile'] = '+549' + digits
        shipping = partner
        if form.get('delivery_mode') != 'retiro' and (street or city):
            if verified or not (partner.street or '').strip():
                if street:
                    vals['street'] = street
                if city:
                    vals['city'] = city
            elif (street and street.lower() != (partner.street or '').lower()) or \
                    (city and city.lower() != (partner.city or '').lower()):
                # Sesión sin verificar con otra dirección: va como dirección de entrega.
                shipping = self.env['res.partner'].sudo().create({
                    'type': 'delivery', 'parent_id': partner.id, 'name': name or partner.name,
                    'street': street, 'city': city or partner.city})
        if vals:
            partner.with_context(from_cristal_agent=True).write(vals)
        return partner, level, shipping, created

    @api.model
    def place(self, cart, partner, level, form):
        from odoo.addons.cristal_agent.services.partner_identity import (
            name_problem, valid_email)
        from .web_auth import phone_digits
        errors = {}
        if not phone_digits(form.get('phone')) and not partner:
            errors['phone'] = "Escribí tu celular con característica (ej: 358 412 3456)."
        name = (form.get('name') or '').strip()
        if not partner or level != 'link' or name:
            if not name or name_problem(name):
                if not (partner and level == 'link' and not name_problem(partner.name)):
                    errors['name'] = "Escribí tu nombre y apellido."
        email = (form.get('email') or '').strip()
        if email and not valid_email(email):
            errors['email'] = "Ese email no parece correcto."
        if not email and not (partner and level == 'link' and valid_email(partner.email)):
            errors['email'] = "Escribí tu email: ahí te mandamos la factura."
        mode = 'retiro' if form.get('delivery_mode') == 'retiro' else 'envio'
        if mode == 'envio':
            if not (form.get('street') or '').strip() and not (
                    partner and level == 'link' and partner.street):
                errors['street'] = "Escribí la dirección de entrega."
            if not (form.get('city') or '').strip() and not (
                    partner and level == 'link' and partner.city):
                errors['city'] = "Escribí tu localidad."
        payment = form.get('payment') if form.get('payment') in PAYMENTS else None
        if not payment:
            errors['payment'] = "Elegí cómo pagás."
        if errors:
            return {'ok': False, 'errors': errors}

        try:
            partner, level, shipping, created = self._resolve_partner(partner, level, form)
        except ValueError as e:
            return {'ok': False, 'message': str(e)}
        bidones = form.get('bidones_nuevos')
        try:
            bidones = int(bidones) if bidones not in (None, '', -1, '-1') else None
        except (TypeError, ValueError):
            bidones = None
        try:
            with self.env.cr.savepoint():
                order, info = self._build(cart, partner, mode, bidones)
                if not order or info.get('blocked'):
                    raise _Preview(info)
        except _Preview as e:
            info = e.args[0]
            self.env.invalidate_all()
            return {'ok': False, 'message': info.get('blocked'),
                    'only_pickup': info.get('only_pickup', False),
                    'partner_id': partner.id, 'level': level}
        if shipping != partner:
            order.partner_shipping_id = shipping.id

        # Oportunidad del cliente (la abierta, o una nueva del bot y del equipo mayorista).
        config = self._config()
        Lead = self.env['crm.lead'].sudo()
        opp = Lead.search([('partner_id', '=', partner.id), ('type', '=', 'opportunity'),
                           ('active', '=', True), ('stage_id', 'not in', [4, 13])],
                          limit=1, order='create_date desc')
        if not opp:
            team = self.env['crm.team'].sudo().search([('name', '=', 'Cristal Mayorista')], limit=1)
            opp = Lead.create({'name': partner.name or 'Cliente web', 'partner_id': partner.id,
                               'type': 'opportunity', 'agent_managed': True,
                               'user_id': config.bot_user_id.id if config.bot_user_id else 1,
                               'team_id': team.id if team else False})
        order.opportunity_id = opp.id
        order.with_context(cristal_payment_note=True).write({'cristal_payment': payment})
        note = (form.get('note') or '').strip()[:500]
        body = ("🌐 <b>Pedido hecho por el cliente en la web Cristal Mayorista.</b><br/>"
                f"Pago: {PAYMENTS[payment]} · "
                f"{'Retira en el local' if mode == 'retiro' else 'Envío'}"
                + (f"<br/>Nota del cliente: {escape(note)}" if note else '')
                + (f"<br/>⚠️ {'<br/>⚠️ '.join(escape(w) for w in info['warnings'])}"
                   if info.get('warnings') else ''))
        order.with_context(from_cristal_agent=True).message_post(
            body=body, subtype_xmlid='mail.mt_note')
        try:
            with self.env.cr.savepoint():
                order.with_context(cristal_payment_note=True)._cristal_refresh_payment_note()
        except Exception as e:  # noqa: BLE001
            _logger.warning("Web mayorista: detalle de pago de %s: %s", order.name, e)

        confirmed, problems = False, []
        tool = self._tool('confirm_order')
        try:
            res = tool._execute(self.env, partner_id=partner.id, order_id=order.id,
                                payment=payment) if tool else {}
        except Exception as e:  # noqa: BLE001
            _logger.exception("Web mayorista: confirmar %s falló", order.name)
            res = {'problems': [str(e)[:120]]}
        confirmed = bool(res.get('ok'))
        problems = res.get('problems') or ([] if confirmed else ['no se pudo confirmar solo'])
        if not confirmed:
            order.with_context(from_cristal_agent=True).message_post(
                body="🌐 Pedido web SIN confirmar todavía: " + escape('; '.join(problems))
                     + ". Hay que resolverlo con el cliente.",
                subtype_xmlid='mail.mt_note')
            try:
                if config.internal_channel_id:
                    config.internal_channel_id.sudo().with_context(
                        from_cristal_agent=True).message_post(
                        body=(f"🌐 Pedido web {order.name} de {partner.name} quedó SIN "
                              f"confirmar: {'; '.join(problems)}. Total {money(order.amount_total)}."),
                        message_type='comment', subtype_xmlid='mail.mt_comment')
            except Exception:  # noqa: BLE001
                _logger.exception("Web mayorista: aviso interno de %s", order.name)
        else:
            try:
                if config.internal_channel_id:
                    config.internal_channel_id.sudo().with_context(
                        from_cristal_agent=True).message_post(
                        body=f"🌐 El pedido {order.name} entró por la web nueva.",
                        message_type='comment', subtype_xmlid='mail.mt_comment')
            except Exception:  # noqa: BLE001
                pass
        cart.write({'state': 'done', 'order_id': order.id, 'partner_id': partner.id})
        self._notify_client(order, partner, confirmed, payment, mode)
        order._portal_ensure_token()
        return {'ok': True, 'order_id': order.id, 'token': order.access_token,
                'confirmed': confirmed, 'partner_id': partner.id, 'level': level}

    @api.model
    def _notify_client(self, order, partner, confirmed, payment, mode):
        """Aviso al WhatsApp del cliente con la plantilla de utilidad "Novedad de pedido"."""
        if self._param('aviso_whatsapp', '1') in ('0', 'false', 'False', ''):
            return
        try:
            from odoo.addons.cristal_agent.services.helpers import ORDER_UPDATE_TEMPLATE_NAMES
            Template = self.env['whatsapp.template'].sudo()
            template = Template.search([('template_name', 'in', list(ORDER_UPDATE_TEMPLATE_NAMES)),
                                        ('status', '=', 'approved')], limit=1)
            tool = self._tool('send_whatsapp_template')
            if not (template and tool):
                return
            if confirmed:
                txt = (f"Lo recibimos por la web y ya está confirmado. Total {money(order.amount_total)}, "
                       f"pago en {PAYMENTS[payment].lower()}. "
                       + ("Te avisamos por acá cuando esté listo para retirar."
                          if mode == 'retiro' else "Te avisamos por acá el día de entrega."))
            else:
                txt = (f"Lo recibimos por la web (total {money(order.amount_total)}). En un rato "
                       f"te escribimos por acá para terminar de confirmarlo.")
            free_vars = template.variable_ids.filtered(
                lambda v: v.field_type == 'free_text' and v.line_type == 'body')
            values = {1: (partner.name or '').split(' ')[0], 2: order.name, 3: txt}
            ordered = sorted(free_vars, key=lambda v: int(''.join(
                c for c in (v.name or '0') if c.isdigit()) or 0))
            variables = [str(values.get(int(''.join(c for c in (v.name or '0') if c.isdigit()) or 0), ''))
                         for v in ordered]
            env = self.env(context=dict(self.env.context, wa_transactional=True))
            res = tool.execute(env=env, run=None, partner_id=partner.id,
                               template_name=template.template_name, variables=variables)
            if res and res.get('error'):
                _logger.warning("Web mayorista: aviso WhatsApp de %s: %s", order.name, res['error'])
        except Exception:  # noqa: BLE001 — el aviso nunca frena el pedido
            _logger.exception("Web mayorista: no pude avisar por WhatsApp %s", order.name)

    # ───────────────────────── Mis pedidos ─────────────────────────
    @api.model
    def orders_of(self, partner, limit=10):
        if not partner:
            return self.env['sale.order']
        return self.env['sale.order'].sudo().search([
            ('partner_id', 'child_of', partner.commercial_partner_id.id),
            ('state', 'in', ('sale', 'done'))], order='date_order desc', limit=limit)

    @api.model
    def order_dict(self, order):
        config = self._config()
        tool = self._tool('create_sale_order')
        skip = self.env['product.product']
        if tool and config:
            skip |= tool._freight_product(self.env, config) or skip
            skip |= tool._bidon_product(self.env, config) or skip
        items = []
        for l in order.order_line:
            if l.display_type or l.combo_item_id or getattr(l, 'is_delivery', False) \
                    or l.product_id in skip:
                continue
            q = l.product_uom_qty
            items.append(f"{q:g} {self.clean_name(l.product_id.display_name)}")
        state = "Entregado"
        pickings = order.picking_ids.filtered(lambda p: p.state != 'cancel')
        if pickings and any(p.state != 'done' for p in pickings):
            state = "En preparación"
        if order.cristal_delivery_mode == 'retiro' and state == "Entregado":
            state = "Retirado"
        return {'id': order.id, 'name': order.name,
                'date': order.date_order.strftime('%d/%m/%Y') if order.date_order else '',
                'total_txt': money(order.amount_total), 'items': items, 'state': state}
