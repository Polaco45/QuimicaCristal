# -*- coding: utf-8 -*-
"""v1.80 — Mayoristas en el local: llegan con el pedido hecho (Joaco, 20/11/2026).

"Los pedidos para retirar en el local deben hacerse anticipadamente … Guillermo debe tener un
botón en el POS donde pueda imprimir un listado de precios x 20 lts de los productos más
vendidos y enviar por WhatsApp la lista de precios mayorista con todo el listado de
productos … tenemos que rumbear a que vayan con el pedido listo … muchos consumidores
finales entran y se van por la demora larga de atender a un mayorista."

- `cristal_top_bidones()`: los bidones de 20 L más vendidos con precio por bidón y por litro
  (la hoja que imprime la caja, controlador /cristal/lista-bidones).
- `res.partner.cristal_pos_send_pricelist(phone, name)`: desde la caja le manda al
  mayorista la lista completa por WhatsApp (cuenta Cristal Mayorista) para que arme el
  pedido con Claudio.
- `sale.order.action_cristal_pickup_ready()`: botón "Avisar que está listo" en los pedidos
  para retirar: le avisa al cliente por WhatsApp que ya puede pasar.
"""
import logging
import re
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

PICKUP_ADDRESS = "San Martín 2350, Río Cuarto"
SALES_DAYS = 120


def _ar_mobile(phone):
    """'358 154 123456' / '0358-4123456' / '+54 9 358…' → '+5493584123456' (o '')."""
    d = re.sub(r'\D', '', phone or '').lstrip('0')
    if d.startswith('54'):
        d = d[2:]
    d = d.lstrip('9').lstrip('0') if len(d) > 10 else d
    if len(d) == 9 and d.startswith('15'):
        d = '358' + d[2:]
    m = re.match(r'^(\d{2,4})15(\d{6,8})$', d)
    if len(d) in (11, 12) and m and len(m.group(1) + m.group(2)) == 10:
        d = m.group(1) + m.group(2)
    if len(d) == 7:
        d = '358' + d
    return f"+549{d}" if len(d) == 10 else ''


class ProductProduct(models.Model):
    _inherit = 'product.product'

    @api.model
    def cristal_top_bidones(self, limit=0):
        """Lista para la caja (ticket): SOLO lo que tiene stock. [{name, price, price_l, sold,
        fragrance, kind}]. Bidones de 20 L más vendidos primero (ventas de 120 días, el granel
        cuenta como su bidón) y después las bases. Las fragancias van en UNA línea (Joaco,
        20/11/2026: "los desodorantes no los pongas por fragancia… las bases 1 unidad sin
        fragancia, eso queda sujeto a disponibilidad")."""
        from ..services.tools.search_products import is_bidon20, bidon20_equivalent, is_granel
        Product = self.sudo()
        pricelist = self.env['product.pricelist'].sudo().search(
            [('name', '=', 'Lista Mayorista')], limit=1)
        from ..services.helpers import listas_nuevas, lista_vigente
        if listas_nuevas(self.env) or not pricelist:
            # Listas nuevas (29/12/2026): no hay lista Mayorista; vale el Precio de lista.
            pricelist = lista_vigente(self.env)
        bidones = Product.search([('sale_ok', '=', True), ('name', '=ilike', '% x 20 lts%')])
        bases = Product.search([('sale_ok', '=', True), ('product_tmpl_id.name', '=ilike', 'base %'),
                                ('product_tmpl_id.name', 'ilike', '1+80')])  # Joaco: solo las 1+80
        sold = {p.id: 0.0 for p in bidones}
        since = fields.Datetime.now() - timedelta(days=SALES_DAYS)
        lines = self.env['sale.order.line'].sudo().read_group(
            [('order_id.state', 'in', ('sale', 'done')), ('order_id.date_order', '>=', since),
             '|', ('product_id.name', 'ilike', 'granel'), ('product_id.name', '=ilike', '% x 20 lts%')],
            ['product_id', 'product_uom_qty:sum'], ['product_id'])
        cache = {}
        for row in lines:
            prod = Product.browse(row['product_id'][0])
            qty = row['product_uom_qty'] or 0.0
            if is_bidon20(prod):
                target, n = prod, qty
            elif is_granel(prod):
                if prod.id not in cache:
                    cache[prod.id] = bidon20_equivalent(self.env, prod)
                target, n = cache[prod.id], qty / 20.0
            else:
                continue
            if target and target.id in sold:
                sold[target.id] += n

        groups = {}
        for kind, prods in (('bidon', bidones), ('base', bases)):
            for p in prods:
                ptavs = p.product_template_attribute_value_ids
                frag = ptavs.filtered(lambda v: 'fragan' in (v.attribute_id.name or '').lower())
                other = ptavs - frag
                if any((v.name or '').lower() == 'granel' for v in other):
                    continue
                key = (kind, p.product_tmpl_id.id, tuple(other.ids))
                g = groups.setdefault(key, {'kind': kind, 'tmpl': p.product_tmpl_id,
                                            'extra': ' '.join(other.mapped('name')),
                                            'fragrance': bool(frag), 'stock': 0.0,
                                            'prices': [], 'sold': 0.0})
                g['stock'] += max(p.free_qty, 0.0) if p.is_storable else 1.0
                price = pricelist._get_product_price(p, 1.0) if pricelist else p.list_price
                if price > 1.0 and (p.free_qty > 0 or not p.is_storable):
                    g['prices'].append(price)
                g['sold'] += sold.get(p.id, 0.0)
        out = []
        for g in groups.values():
            if g['stock'] <= 0 or not g['prices']:
                continue
            name = g['tmpl'].name.replace(' x 20 lts', '').strip()
            if g['extra']:
                name = f"{name} {g['extra']}"
            price = min(g['prices'])
            out.append({'name': name, 'price': price,
                        'price_l': price / 20.0 if g['kind'] == 'bidon' else 0.0,
                        'sold': g['sold'], 'kind': g['kind'], 'fragrance': g['fragrance'],
                        'from': len(set(g['prices'])) > 1})
        out.sort(key=lambda r: (r['kind'] != 'bidon', -r['sold'], r['name']))
        return out[:limit] if limit else out


class ResPartner(models.Model):
    _inherit = 'res.partner'

    @api.model
    def cristal_pos_send_pricelist(self, phone, name=False):
        """Desde la caja: le manda al mayorista la lista de precios completa por WhatsApp
        (cuenta Cristal Mayorista) con el aviso de que el pedido se arma por ahí y se retira
        cuando está listo. Devuelve {'ok', 'message'} para mostrar en la caja."""
        mobile = _ar_mobile(phone)
        if not mobile:
            return {'ok': False, 'message': "El número no es válido: cargalo con característica "
                                            "(ej. 358 4123456)."}
        Partner = self.sudo()
        tail = mobile[-8:]
        partner = Partner.search(['|', ('mobile', 'ilike', tail), ('phone', 'ilike', tail)],
                                 limit=1, order='id desc')
        if not partner:
            vals = {'name': (name or '').strip() or f"Mayorista (caja) {mobile[-10:]}",
                    'mobile': mobile}
            tag = self.env['res.partner.category'].sudo().search(
                [('name', '=ilike', 'mayorista')], limit=1)
            if tag:
                vals['category_id'] = [(4, tag.id)]
            partner = Partner.create(vals)
        elif name and partner.name.startswith('Mayorista (caja)'):
            partner.name = name.strip()

        from ..services.tool_registry import ToolRegistry
        from ..services.helpers import closed_window_template
        pdf = ToolRegistry.get('generate_pricelist_pdf')
        res = pdf.execute(env=self.env, run=None) if pdf else {}
        att = self.env['ir.attachment'].sudo().browse(res.get('attachment_id') or 0).exists()
        if not att:
            return {'ok': False, 'message': "No pude armar la lista de precios. Avisale a Joaco."}
        att.public = True
        base = self.env['ir.config_parameter'].sudo().get_param('web.base.url') or ''
        link = f"{base}/web/content/{att.id}/{att.name}"
        text = (f"Te paso la lista de precios mayorista de Química Cristal: {link} — Elegí "
                f"tranquilo y mandanos tu pedido por acá: lo preparamos en el día y te avisamos cuando "
                f"esté listo para retirar en {PICKUP_ADDRESS} (no se arma en el momento).")

        account = self.env['whatsapp.account'].sudo().search(
            [('name', 'ilike', 'Mayorista')], limit=1)
        env2 = self.env(context=dict(self.env.context, from_cristal_agent=True,
                                     wa_transactional=True, cristal_system_attachments=True))
        from ..services.helpers import customer_wa_channel
        channel = customer_wa_channel(self.env, partner, account=account or None)
        sent = {}
        if channel and channel.wa_account_id and channel.whatsapp_number:
            tool = ToolRegistry.get('send_whatsapp')
            sent = tool.execute(env=env2, run=None, channel_id=channel.id, body=f"<p>{text}</p>",
                                wa_account_id=channel.wa_account_id.id,
                                mobile_number=channel.whatsapp_number,
                                attachment_ids=[att.id]) or {}
        else:
            template = closed_window_template(self.env, account.id if account else False)
            tool = ToolRegistry.get('send_whatsapp_template')
            if template and tool:
                sent = tool.execute(env=env2, run=None, partner_id=partner.id,
                                    template_name=template.template_name, variables=[text],
                                    wa_account_id=template.wa_account_id.id) or {}
            else:
                sent = {'error': 'no hay plantilla aprobada para escribirle'}
        if not sent.get('ok'):
            _logger.warning("Lista mayorista desde la caja a %s no salió: %s", mobile, sent)
            return {'ok': False, 'message': "No se pudo mandar el WhatsApp: "
                                            + str(sent.get('error') or sent.get('message') or '')[:160]}
        partner.message_post(body="📲 Lista de precios mayorista enviada por WhatsApp desde la caja "
                                  "(para que arme el pedido y retire cuando esté listo).",
                             subtype_xmlid='mail.mt_note')
        return {'ok': True, 'message': f"Lista enviada por WhatsApp a {partner.name}. Cuando "
                                       f"conteste, Claudio le arma el pedido."}


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    cristal_pickup_ready_at = fields.Datetime(
        string="Aviso de listo para retirar", copy=False, readonly=True)
    # v1.81 — el depósito dice a qué hora queda listo (services/pickup_staff.py).
    cristal_pickup_staff_asked_at = fields.Datetime(
        string="Se le pidió la hora al depósito", copy=False, readonly=True)
    cristal_pickup_eta = fields.Char(string="Listo para retirar (hora estimada)", copy=False,
                                     readonly=True)
    cristal_pickup_reminded = fields.Boolean(copy=False, readonly=True)
    cristal_pickup_escalated = fields.Boolean(copy=False, readonly=True)

    @api.model
    def cron_pickup_staff(self):
        from ..services.pickup_staff import cron_pickup_staff
        cron_pickup_staff(self.env)

    @api.model
    def cristal_convert_granel_drafts(self, dry_run=False):
        """v1.81.1 — Cotizaciones abiertas (borrador/enviada) con productos a granel → bidón
        de 20 L (Joaco 24/11: "cambialas"). Se respeta el precio por litro cotizado: el
        bidón queda a precio por litro × 20; los litros se pasan a bidones redondeando para
        arriba. Devuelve {pedido: [cambios]}."""
        import math
        from ..services.tools.search_products import is_granel, is_bidon20, bidon20_equivalent
        out, cache = {}, {}
        lines = self.env['sale.order.line'].sudo().search([
            ('order_id.state', 'in', ('draft', 'sent')), ('display_type', '=', False),
            ('product_id.name', 'ilike', 'granel')])
        for line in lines:
            prod = line.product_id
            if not is_granel(prod) or is_bidon20(prod):
                continue
            if prod.id not in cache:
                cache[prod.id] = bidon20_equivalent(self.env, prod)
            bidon = cache[prod.id]
            key = line.order_id.name
            if not bidon:
                out.setdefault(key, []).append(f"SIN BIDÓN: {prod.display_name}")
                continue
            litres = line.product_uom_qty or 0.0
            n = max(1, math.ceil(litres / 20.0 - 1e-9))
            per_litre = line.price_unit or 0.0
            out.setdefault(key, []).append(
                f"{litres:g} L {prod.display_name} → {n} {bidon.display_name} a ${per_litre * 20:,.0f}")
            if dry_run:
                continue
            line.write({'product_id': bidon.id, 'product_uom_qty': n})
            line.write({'price_unit': per_litre * 20})
        if not dry_run:
            for name, changes in out.items():
                order = self.sudo().search([('name', '=', name)], limit=1)
                if order:
                    order.message_post(body="🔁 Granel pasado a bidones de 20 L (mismo precio por "
                                            "litro): " + '; '.join(changes),
                                       subtype_xmlid='mail.mt_note')
        return out

    @api.model
    def cristal_convert_granel_confirmed(self, dry_run=True, exclude=None):
        """v1.81.1 — Pedidos CONFIRMADOS sin entregar con granel → bidón de 20 L (Joaco 24/11:
        "lo confirmado sin entregar que esté a granel hay que pasarlo por 20"). El renglón
        a granel queda en 0 (se ajusta el remito) y se agrega el bidón con el mismo precio
        por litro × 20. Solo renglones sin nada entregado y en múltiplos de 20 L (si no, el
        total cambiaría: se informa y no se toca). Devuelve {pedido: [cambios]}."""
        from ..services.tools.search_products import is_granel, is_bidon20, bidon20_equivalent
        exclude = set(exclude or [])
        out, cache = {}, {}
        Line = self.env['sale.order.line'].sudo()
        lines = Line.search([
            ('order_id.state', '=', 'sale'), ('display_type', '=', False),
            ('product_id.name', 'ilike', 'granel'), ('product_uom_qty', '>', 0),
            ('qty_delivered', '=', 0)])
        for line in lines:
            order = line.order_id
            if order.name in exclude:
                continue
            prod = line.product_id
            if not is_granel(prod) or is_bidon20(prod):
                continue
            if prod.id not in cache:
                cache[prod.id] = bidon20_equivalent(self.env, prod)
            bidon = cache[prod.id]
            litres = line.product_uom_qty
            if not bidon:
                out.setdefault(order.name, []).append(f"SIN BIDÓN: {prod.display_name}")
                continue
            if abs(litres / 20.0 - round(litres / 20.0)) > 1e-6:
                out.setdefault(order.name, []).append(
                    f"NO MÚLTIPLO DE 20: {litres:g} L {prod.display_name} (queda igual)")
                continue
            n = int(round(litres / 20.0))
            price = (line.price_unit or 0.0) * 20
            out.setdefault(order.name, []).append(
                f"{litres:g} L {prod.display_name} → {n} {bidon.display_name} a ${price:,.0f}")
            if dry_run:
                continue
            Line.create({'order_id': order.id, 'product_id': bidon.id, 'product_uom_qty': n,
                         'price_unit': price, 'discount': line.discount,
                         'sequence': line.sequence})
            line.write({'product_uom_qty': 0})
        if not dry_run:
            for name, changes in out.items():
                order = self.sudo().search([('name', '=', name)], limit=1)
                if order:
                    order.message_post(body="🔁 Pedido confirmado: granel pasado a bidones de 20 L "
                                            "(mismo precio por litro, el remito se ajustó): "
                                            + '; '.join(changes),
                                       subtype_xmlid='mail.mt_note')
        return out

    @api.model
    def cristal_pickup_parse_eta(self, text):
        """Para probar: cómo se entiende una respuesta del depósito."""
        from ..services.pickup_staff import parse_eta
        return parse_eta(self.env, text)

    def action_cristal_pickup_ready(self):
        """Botón para quien arma el pedido: avisa al cliente que ya puede pasar a retirar."""
        # v1.81 — por la cuenta Mayorista: chat si hay (o la plantilla de novedad de pedido si
        # la ventana está cerrada) y, si no hay chat, directo por esa plantilla.
        from ..services.pickup_staff import _send
        for order in self:
            if order.state not in ('sale', 'done'):
                raise UserError("Primero confirmá el pedido.")
            partner = order.partner_id
            if not (partner.mobile or partner.phone):
                raise UserError(f"{partner.name} no tiene celular cargado: avisale por teléfono.")
            text = (f"Tu pedido {order.name} ya está listo para retirar en {PICKUP_ADDRESS} "
                    f"(lunes a viernes de 8 a 13 y de 17 a 20, sábados de 9 a 13). Traé los "
                    f"bidones vacíos con tapa para el recambio. ¡Te esperamos!")
            res = _send(self.env, partner, text)
            if not res.get('ok'):
                raise UserError("No se pudo mandar el aviso: "
                                + str(res.get('error') or res.get('message') or '')[:200])
            order.cristal_pickup_ready_at = fields.Datetime.now()
            order.message_post(body="📲 Se le avisó al cliente que el pedido está listo para retirar.",
                               subtype_xmlid='mail.mt_note')
        return {'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'title': "Aviso enviado",
                           'message': "El cliente ya sabe que puede pasar a retirar.",
                           'type': 'success'}}
