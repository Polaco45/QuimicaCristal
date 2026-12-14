# -*- coding: utf-8 -*-
"""
v1.107 — Oferta semanal que se arma sola (Joaco, 14/12/2026: "las ofertas semanales no se
están enviando, ¿se estipulan solas?").

Antes había que cargar y marcar a mano una oferta cada semana y, el lunes, salía a TODOS
los mayoristas (~600). Desde el 21/10 el envío estaba apagado. Ahora:

  1. Viernes: se elige una promo de la ROTACIÓN (ofertas modelo, archivadas, con sus
     productos y precios). Entra la que deja el margen mínimo con el costo de hoy, tiene
     stock y no se usó en las últimas 3 semanas. Primero las que no se probaron; después,
     la que más ganancia dejó por contacto.
  2. Se le propone a Joaco (canal interno + WhatsApp) con margen, destinatarios y texto.
     "OK OFERTA" la aprueba; "NO OFERTA" la descarta y propone otra. Sin respuesta, NO sale
     (salvo que esté prendido weekly_offer_auto_approve).
  3. Lunes desde las 14 h: sale en tandas chicas a quienes tiene sentido escribirles
     (compradores, cotizados y calificados que escribieron hace poco), respetando el tope
     por contacto.
  4. Al viernes siguiente se mide: pedidos y ganancia de los que la recibieron.
"""
import logging
import re
from datetime import datetime, timedelta

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

REPEAT_DAYS = 21        # una misma promo no se repite antes de 3 semanas
MIN_COMBOS_STOCK = 5    # de lo que no fabricamos, stock para al menos 5 combos
RESULT_DAYS = 7         # pedidos de los que la recibieron, en los 7 días siguientes
OPEN_QUOTE_DAYS = 7     # con cotización reciente ya tiene su propio seguimiento
QUALIFIED_INBOUND_DAYS = 60
RECENT_ORDER_DAYS = 10  # recién compró: no se le ofrece nada
MIN_OVERDUE = 1000      # con deuda vencida, primero la cobranza
IGNORED_OFFERS = 2      # ofertas semanales seguidas sin contestar: se lo deja descansar
BATCH = 20
SEND_FROM, SEND_TO = 14, 18
# Orden de envío: primero los que más chances tienen de comprar.
TARGET_STAGES = ['active', 'new_customer', 'at_risk', 'dormant', 'quoted_no_order',
                 'qualified_no_quote']


def _money(value):
    return '$' + f"{value or 0:,.0f}".replace(',', '.')


class CristalAgentOfferLine(models.Model):
    _name = 'cristal.agent.offer.line'
    _description = "Cristal Agent — Producto y precio de una oferta"

    offer_id = fields.Many2one('cristal.agent.offer', required=True, ondelete='cascade')
    product_id = fields.Many2one('product.product', string="Producto", required=True)
    qty = fields.Float(string="Cantidad", default=1.0, required=True)
    price_unit = fields.Float(string="Precio de la promo (por unidad)", required=True)


class CristalAgentOffer(models.Model):
    _inherit = 'cristal.agent.offer'

    line_ids = fields.One2many(
        'cristal.agent.offer.line', 'offer_id', string="Productos y precios de la promo",
        copy=True, help="Sirve para calcular el margen con el costo de hoy y mirar el stock.")
    promo_total = fields.Float(string="Total de la promo", compute='_compute_promo_margin')
    promo_margin_pct = fields.Float(string="Margen con el costo de hoy (%)",
                                    compute='_compute_promo_margin')

    only_circuit_ids = fields.Many2many(
        'cristal.agent.circuit', 'cristal_agent_offer_only_circuit_rel',
        'offer_id', 'circuit_id', string="Solo para los circuitos",
        help="Claudio solo ve esta oferta con clientes de estos circuitos de la ruta.")
    local_only = fields.Boolean(
        string="Solo Río Cuarto / Las Higueras",
        help="Claudio solo ve esta oferta, y solo se les envía, a clientes de Río Cuarto o "
             "Las Higueras.")

    weekly_rotation = fields.Boolean(
        string="Modelo de la rotación semanal", copy=False,
        help="No es una oferta vigente: es una promo modelo de la que sale la oferta de "
             "cada semana. Va archivada para que Claudio no la ofrezca por su cuenta.")
    broadcast_text_new = fields.Char(
        string="Texto para quien nunca compró",
        help="Opcional. En Río Cuarto el 20 % de primera compra suele convenir más que la "
             "promo: a ellos les llega este texto.")
    weekly_source_id = fields.Many2one(
        'cristal.agent.offer', string="Sale del modelo", copy=False, ondelete='set null')
    weekly_approval = fields.Selection([
        ('pending', 'Espera el OK'),
        ('approved', 'Aprobada'),
        ('rejected', 'Descartada'),
        ('sent', 'Enviada'),
    ], string="Envío semanal", copy=False)
    weekly_partner_ids = fields.Many2many(
        'res.partner', 'cristal_agent_offer_weekly_partner_rel', 'offer_id', 'partner_id',
        string="La recibieron", copy=False)
    weekly_skip_ids = fields.Many2many(
        'res.partner', 'cristal_agent_offer_weekly_skip_rel', 'offer_id', 'partner_id',
        string="No se les pudo mandar", copy=False)
    weekly_sent_date = fields.Date(string="Se envió el", copy=False)
    weekly_failed = fields.Integer(string="No salieron", copy=False)
    weekly_orders = fields.Integer(string="Pedidos en 7 días", copy=False)
    weekly_orders_amount = fields.Float(string="Ventas en 7 días", copy=False)
    weekly_orders_margin = fields.Float(string="Ganancia en 7 días", copy=False)

    # ─────────── Margen y stock ───────────
    @api.depends('line_ids.qty', 'line_ids.price_unit', 'line_ids.product_id')
    def _compute_promo_margin(self):
        for rec in self:
            total = sum(l.qty * l.price_unit for l in rec.line_ids)
            cost = sum(l.qty * l.product_id.standard_price for l in rec.line_ids)
            rec.promo_total = total
            rec.promo_margin_pct = (total - cost) / total * 100.0 if total else 0.0

    def _weekly_problem(self, config):
        """Por qué esta promo modelo no puede salir ahora ('' si puede)."""
        self.ensure_one()
        from ..services.tools.search_products import is_made_to_order
        if not (self.broadcast_text or '').strip():
            return "no tiene texto para el cliente"
        if not self.line_ids:
            return "no tiene productos con precio"
        no_cost = self.line_ids.filtered(lambda l: l.product_id.standard_price <= 0)
        if no_cost:
            return f"{no_cost[0].product_id.display_name} no tiene costo cargado"
        if self.promo_margin_pct < config.weekly_offer_min_margin:
            return (f"deja {self.promo_margin_pct:.0f} % y el mínimo es "
                    f"{config.weekly_offer_min_margin:.0f} %")
        for line in self.line_ids:
            product = line.product_id
            if not product.active or not product.sale_ok:
                return f"{product.display_name} no está a la venta"
            if not is_made_to_order(product) \
                    and product.qty_available < line.qty * MIN_COMBOS_STOCK:
                return f"hay solo {product.qty_available:.0f} de {product.display_name}"
        return ''

    # ─────────── Para quién es cada oferta ───────────
    def _zone_note(self):
        """Para quién es, en palabras (para Claudio)."""
        self.ensure_one()
        if self.only_circuit_ids:
            return "SOLO para clientes de la ruta del camión " + ", ".join(
                self.only_circuit_ids.mapped("name"))
        if self.local_only:
            return "SOLO para clientes de Río Cuarto o Las Higueras"
        if self.excluded_circuit_ids:
            return "NO es para clientes de la ruta del camión " + ", ".join(
                self.excluded_circuit_ids.mapped("name"))
        return ""

    def _applies_to_partner(self, partner):
        """False si la oferta es de otra zona que la del cliente."""
        self.ensure_one()
        if not partner:
            return True
        circuit = partner.truck_circuit_id
        if self.only_circuit_ids and circuit not in self.only_circuit_ids:
            return False
        if circuit and circuit in self.excluded_circuit_ids:
            return False
        if self.local_only:
            from ..services.helpers import first_purchase_discount_status
            return first_purchase_discount_status(self.env, partner)[0] == 'allowed'
        return True

    # ─────────── 1. Elegir y proponer (viernes) ───────────
    @api.model
    def _weekly_config(self):
        config = self.env['cristal.agent.config'].sudo().get_active()
        if not config or not config.enabled or not config.enable_weekly_offer_broadcast:
            return False
        return config

    @api.model
    def _weekly_pick(self, config, monday, exclude=None):
        """(promo modelo elegida o vacío, [motivos de las que no pueden salir])."""
        Offer = self.sudo().with_context(active_test=False)
        ranked, problems = [], []
        for model in Offer.search([('weekly_rotation', '=', True)], order='id'):
            if exclude and model in exclude:
                continue
            problem = model._weekly_problem(config)
            if problem:
                problems.append(f"{model.name}: {problem}")
                continue
            runs = Offer.search([('weekly_source_id', '=', model.id),
                                 ('weekly_sent_date', '!=', False)],
                                order='weekly_sent_date desc')
            if runs and (monday - runs[0].weekly_sent_date).days < REPEAT_DAYS:
                problems.append(f"{model.name}: salió el {runs[0].weekly_sent_date:%d/%m}")
                continue
            contacts = sum(len(r.weekly_partner_ids) for r in runs)
            per_contact = (sum(runs.mapped('weekly_orders_margin')) / contacts) if contacts else 0.0
            # Primero las que nunca se probaron (en el orden cargado), después la que más dejó.
            ranked.append(((1 if contacts else 0, -per_contact, model.id), model))
        ranked.sort(key=lambda x: x[0])
        return (ranked[0][1] if ranked else self.browse()), problems

    @api.model
    def _weekly_propose(self, monday, exclude=None):
        """Crea la oferta de la semana a partir de la rotación y se la propone a Joaco."""
        from ..services.helpers import closed_day_reason
        config = self._weekly_config()
        if not config:
            return self.browse()
        Run = self.env['cristal.agent.run'].sudo()
        closed = closed_day_reason(self.env, monday)
        if closed:
            Run._post_internal(f"📣 El lunes {monday:%d/%m} no se trabaja ({closed}): esa "
                               f"semana no sale la oferta semanal.")
            return self.browse()
        model, problems = self._weekly_pick(config, monday, exclude=exclude)
        if not model:
            Run._post_internal("📣 No hay promo para la oferta semanal del "
                               f"{monday:%d/%m}. " + ' · '.join(problems[:6]))
            return self.browse()
        auto = config.weekly_offer_auto_approve
        offer = model.copy({
            'name': f"Oferta semanal {monday:%d/%m}: {model.name}",
            'weekly_source_id': model.id,
            'weekly_broadcast': True,
            'weekly_approval': 'approved' if auto else 'pending',
            'active': bool(auto),
            'frequency': 'weekly',
            'is_proactive': True,
            'valid_from': monday,
            'valid_until': monday + timedelta(days=5),
            'priority': 20,
        })
        offer._weekly_notify_owner(config, auto)
        return offer

    def _weekly_notify_owner(self, config, auto):
        self.ensure_one()
        Run = self.env['cristal.agent.run'].sudo()
        targets, left_out = Run._weekly_screen(self)
        buyers = targets.filtered(lambda p: p.agent_lifecycle in TARGET_STAGES[:4])
        stock = ', '.join(f"{l.product_id.name} {l.product_id.qty_available:.0f}"
                          for l in self.line_ids)
        last = self.sudo().with_context(active_test=False).search(
            [('weekly_approval', '=', 'sent')], order='weekly_sent_date desc', limit=1)
        text = (f"📣 Oferta para el lunes {self.valid_from:%d/%m}: {self.weekly_source_id.name}.\n"
                f"Deja {self.promo_margin_pct:.0f} % de margen. Stock hoy: {stock}.\n"
                f"Va a {len(targets)} mayoristas ({len(buyers)} ya compraron).\n"
                + (f"Dejo afuera: {left_out}.\n" if left_out else "") +
                f"Texto: {self.broadcast_text}\n")
        if last:
            text += (f"La anterior ({last.weekly_sent_date:%d/%m}) llegó a "
                     f"{len(last.weekly_partner_ids)}: {last.weekly_orders} pedidos y "
                     f"{_money(last.weekly_orders_margin)} de ganancia hasta hoy.\n")
        text += ("Sale sola a las 14 h. Para frenarla: NO OFERTA." if auto else
                 "Respondé OK OFERTA y sale a las 14 h, o NO OFERTA y te propongo otra. "
                 "Si no contestás, no sale.")
        Run._post_internal(text)
        try:
            from ..services.owner_confirm import _send_to_owner
            _send_to_owner(self.env, config, text)
        except Exception:  # noqa: BLE001 — el aviso por WhatsApp no frena la propuesta
            _logger.exception("Oferta semanal: no se pudo avisar a Joaco por WhatsApp")

    @api.model
    def cron_weekly_offer_prepare(self, today=None):
        """Viernes: mide la oferta anterior y propone la del lunes siguiente."""
        from ..services.helpers import now_ar
        today = today or now_ar(self.env).date()
        if today.weekday() != 4 or not self._weekly_config():
            return self.browse()
        self._weekly_measure(today)
        monday = today + timedelta(days=3)
        planned = self.sudo().with_context(active_test=False).search([
            ('weekly_broadcast', '=', True), ('valid_from', '<=', monday),
            ('valid_until', '>=', monday), ('weekly_approval', 'in', ('pending', 'approved'))])
        if planned:
            return self.browse()
        return self._weekly_propose(monday)

    # ─────────── 2. El OK de Joaco ───────────
    @api.model
    def _weekly_current(self):
        from ..services.helpers import now_ar
        today = now_ar(self.env).date()
        return self.sudo().with_context(active_test=False).search([
            ('weekly_approval', 'in', ('pending', 'approved')),
            ('valid_until', '>=', today)], order='valid_from, id desc', limit=1)

    def action_weekly_approve(self):
        for rec in self.sudo().filtered(lambda o: o.weekly_approval in (False, 'pending')):
            rec.write({'weekly_approval': 'approved', 'weekly_broadcast': True, 'active': True})
        return True

    def action_weekly_reject(self):
        """La descarta y propone la siguiente de la rotación (si todavía hay tiempo)."""
        from ..services.helpers import now_ar
        today = now_ar(self.env).date()
        for rec in self.sudo().filtered(lambda o: o.weekly_approval in ('pending', 'approved')):
            rec.write({'weekly_approval': 'rejected', 'active': False})
            if rec.weekly_source_id and rec.valid_from > today:
                rejected = self.sudo().with_context(active_test=False).search([
                    ('weekly_approval', '=', 'rejected'), ('valid_from', '=', rec.valid_from)])
                self._weekly_propose(rec.valid_from, exclude=rejected.mapped('weekly_source_id'))
        return True

    # Respuesta de Joaco por WhatsApp: "OK OFERTA" / "NO OFERTA".
    @api.model
    def handle_owner_weekly_reply(self, text):
        """True si el mensaje era sobre la oferta semanal."""
        from ..services.helpers import now_ar
        from ..services.owner_confirm import _RE_NO, _RE_YES, _send_to_owner
        text = (text or '').strip()
        yes, no = _RE_YES.match(text), _RE_NO.match(text)
        if not re.search(r'\boferta\b', text, re.I) or not (yes or no) \
                or len(text.split()) > 6:
            return False
        offer = self._weekly_current()
        if not offer:
            return False
        config = self.env['cristal.agent.config'].sudo().get_active()
        now = now_ar(self.env)
        if no:
            offer.action_weekly_reject()
            _send_to_owner(self.env, config, "Listo, esa oferta no sale.")
            return True
        if offer.valid_from < now.date() or (offer.valid_from == now.date()
                                             and now.hour >= SEND_TO):
            _send_to_owner(self.env, config, "Ya pasó el horario del envío de esta semana. "
                                             "El viernes te propongo la próxima.")
            return True
        offer.action_weekly_approve()
        _send_to_owner(self.env, config, f"Aprobada. Sale el lunes {offer.valid_from:%d/%m} "
                                         f"desde las 14 h.")
        return True

    # ─────────── 4. Resultado ───────────
    @api.model
    def _weekly_measure(self, today):
        offers = self.sudo().with_context(active_test=False).search([
            ('weekly_sent_date', '!=', False),
            ('weekly_sent_date', '>=', today - timedelta(days=RESULT_DAYS + 14))])
        for offer in offers:
            start = datetime.combine(offer.weekly_sent_date, datetime.min.time())
            orders = self.env['sale.order'].sudo().search([
                ('partner_id', 'in', offer.weekly_partner_ids.ids),
                ('state', 'in', ('sale', 'done')), ('date_order', '>=', start),
                ('date_order', '<', start + timedelta(days=RESULT_DAYS + 1))])
            margin = sum(orders.mapped('margin')) if 'margin' in orders._fields else 0.0
            count, amount = len(orders), sum(orders.mapped('amount_untaxed'))
            if 'pos.order' in self.env:
                tickets = self.env['pos.order'].sudo().search([
                    ('partner_id', 'in', offer.weekly_partner_ids.ids),
                    ('state', 'in', ('paid', 'done', 'invoiced')), ('date_order', '>=', start),
                    ('date_order', '<', start + timedelta(days=RESULT_DAYS + 1))])
                # Los que cobran un pedido ya contado arriba no se cuentan dos veces.
                if 'sale_order_origin_id' in self.env['pos.order.line']._fields:
                    tickets = tickets.filtered(
                        lambda t: not t.lines.mapped('sale_order_origin_id'))
                count += len(tickets)
                amount += sum(t.amount_total - t.amount_tax for t in tickets)
                if 'margin' in tickets._fields:
                    margin += sum(tickets.mapped('margin'))
            offer.write({'weekly_orders': count,
                         'weekly_orders_amount': amount,
                         'weekly_orders_margin': margin})
        return offers


class CristalAgentRunWeekly(models.Model):
    _inherit = 'cristal.agent.run'

    # ─────────── 3. Envío (lunes 14 a 18 h, en tandas) ───────────
    @api.model
    def cron_weekly_offer_broadcast(self):
        """Cada 10 minutos. Solo hace algo los lunes de 14 a 18 h y con una oferta
        APROBADA. Manda de a BATCH contactos para no ocupar el servidor."""
        from ..services.helpers import now_ar
        Offer = self.env['cristal.agent.offer']
        config = Offer._weekly_config()
        now = now_ar(self.env)
        if not config or not config.enable_send_whatsapp_templates or now.weekday() != 0 \
                or not SEND_FROM <= now.hour <= SEND_TO:
            return False
        offer = Offer.get_weekly_broadcast_offer(now.date())
        if not offer or offer.weekly_approval != 'approved':
            return False
        template = config.weekly_offer_template_id
        if not template or template.status != 'approved':
            self._post_internal("📣 La oferta semanal no salió: la plantilla no está "
                                "configurada o Meta no la tiene aprobada.")
            offer.weekly_approval = 'pending'
            return False
        partners = self._weekly_target_partners(offer, limit=BATCH + 1) if now.hour < SEND_TO \
            else self.env['res.partner']
        if partners:
            self._weekly_send_batch(offer, template, partners[:BATCH])
        if len(partners) <= BATCH:
            offer.write({'weekly_approval': 'sent'})
            if not offer.weekly_partner_ids:
                self._post_internal(f"📣 La oferta semanal «{offer.name}» no le salió a nadie: no "
                                    f"había contactos que pudieran recibirla.")
                return True
            offer.increment_communicated()
            self._post_internal(
                f"📣 Oferta semanal enviada: «{offer.name}». Salió a "
                f"{len(offer.weekly_partner_ids)} mayoristas"
                + (f" ({offer.weekly_failed} no salieron)" if offer.weekly_failed else "")
                + ". El viernes te cuento cuánto vendió.")
        return True

    def _weekly_send_batch(self, offer, template, partners):
        from ..services.helpers import now_ar
        from ..services.tools.send_whatsapp_template import SendWhatsappTemplate
        sender = SendWhatsappTemplate()
        env = self.env(context=dict(self.env.context, from_cristal_agent=True))
        buyers = self._weekly_buyer_ids(partners)
        for partner in partners:
            text = offer.broadcast_text
            if offer.broadcast_text_new and partner.id not in buyers:
                text = offer.broadcast_text_new
            ok = False
            try:
                result = sender._execute(
                    env=env, partner_id=partner.id, template_name=template.template_name,
                    variables=[' '.join((text or '').split())],
                    wa_account_id=template.wa_account_id.id or None)
                ok = bool(result and result.get('ok'))
                if not ok:
                    _logger.warning("Oferta semanal: no salió a %s: %s", partner.id,
                                    (result or {}).get('error', '-'))
            except Exception:  # noqa: BLE001
                _logger.exception("Oferta semanal: error con el contacto %s", partner.id)
                if not self.env.context.get("weekly_no_commit"):
                    self.env.cr.rollback()
            if ok:
                offer.write({'weekly_partner_ids': [(4, partner.id)],
                             'weekly_sent_date': now_ar(self.env).date()})
            else:
                # No se reintenta en la próxima tanda.
                offer.write({'weekly_failed': offer.weekly_failed + 1,
                             'weekly_skip_ids': [(4, partner.id)]})
            # Lo enviado queda registrado aunque el cron se corte: no se manda dos veces.
            if not self.env.context.get("weekly_no_commit"):
                self.env.cr.commit()

    @api.model
    def _weekly_buyer_ids(self, partners):
        """Ids de los que ya compraron (para ellos no corre el 20 % de primera compra)."""
        orders = self.env['sale.order'].sudo().search([
            ('partner_id', 'in', partners.ids), ('state', 'in', ('sale', 'done'))])
        ids = set(orders.mapped('partner_id').ids)
        if 'pos.order' in self.env:
            ids |= set(self.env['pos.order'].sudo().search([
                ('partner_id', 'in', partners.ids),
                ('state', 'in', ('paid', 'done', 'invoiced'))]).mapped('partner_id').ids)
        return ids | set(partners.filtered(
            lambda p: p.agent_lifecycle in TARGET_STAGES[:4]).ids)

    @api.model
    def _weekly_target_partners(self, offer, limit=None):
        return self._weekly_screen(offer, limit=limit)[0]

    @api.model
    def _weekly_screen(self, offer, limit=None):
        """De los mayoristas que podrían recibirla, a quiénes vale la pena pagarles el
        mensaje: por etapa, de la zona de la oferta, sin cotización abierta reciente y
        dentro del tope de plantillas por contacto.

        v1.107.1 (Joaco, 14/12: "con criterio tiene que enviar la oferta"): tampoco a quien
        compró hace días, tiene deuda vencida o no contestó las últimas ofertas; y primero a
        los que ya compraron alguno de esos productos.
        Devuelve (contactos, resumen en palabras de los que quedan afuera)."""
        from collections import Counter
        from ..services.client_consult import account_statement
        from ..services.helpers import wa_template_policy
        config = self.env['cristal.agent.config'].sudo().get_active()
        done = offer.weekly_partner_ids | offer.weekly_skip_ids
        room = (config.weekly_offer_max_contacts or 150) - len(offer.weekly_partner_ids)
        if limit:
            room = min(room, limit)
        if room <= 0:
            return self.env['res.partner'], ''
        partners = self._weekly_broadcast_partners(offer).filtered(
            lambda p: p.agent_lifecycle in TARGET_STAGES and p not in done
            and offer._applies_to_partner(p))
        now = fields.Datetime.now()
        quoted = set(self.env['sale.order'].sudo().search([
            ('partner_id', 'in', partners.ids), ('state', 'in', ('draft', 'sent')),
            ('create_date', '>=', now - timedelta(days=OPEN_QUOTE_DAYS)),
        ]).mapped('partner_id').ids)
        inbound = self.env['whatsapp.message'].sudo().search([
            ('message_type', '=', 'inbound'),
            ('create_date', '>=', now - timedelta(days=QUALIFIED_INBOUND_DAYS))])
        wrote = {re.sub(r'\D', '', m.mobile_number or '')[-8:] for m in inbound}
        # Pedidos de la cuenta (empresa y contactos): quién compró hace poco y quién compra
        # los productos de la promo.
        accounts = partners.mapped('commercial_partner_id')
        sold = [('order_id.partner_id.commercial_partner_id', 'in', accounts.ids),
                ('order_id.state', 'in', ('sale', 'done'))]
        Line = self.env['sale.order.line'].sudo()
        just_bought = set(Line.search(sold + [
            ('order_id.date_order', '>=', now - timedelta(days=RECENT_ORDER_DAYS))
        ]).mapped('order_id.partner_id.commercial_partner_id').ids)
        likes = set(Line.search(sold + [
            ('product_id', 'in', offer.line_ids.mapped('product_id').ids)
        ]).mapped('order_id.partner_id.commercial_partner_id').ids)
        # v1.107.2 — las compras de MOSTRADOR también cuentan (el mayorista que retira).
        if 'pos.order.line' in self.env:
            PosLine = self.env['pos.order.line'].sudo()
            sold_pos = [('order_id.partner_id.commercial_partner_id', 'in', accounts.ids),
                        ('order_id.state', 'in', ('paid', 'done', 'invoiced'))]
            just_bought |= set(PosLine.search(sold_pos + [
                ('order_id.date_order', '>=', now - timedelta(days=RECENT_ORDER_DAYS))
            ]).mapped('order_id.partner_id.commercial_partner_id').ids)
            likes |= set(PosLine.search(sold_pos + [
                ('product_id', 'in', offer.line_ids.mapped('product_id').ids)
            ]).mapped('order_id.partner_id.commercial_partner_id').ids)
        tired = self._weekly_tired_ids(partners)
        out = Counter()
        template = config.weekly_offer_template_id
        result = self.env['res.partner']
        for partner in partners.sorted(
                key=lambda p: (p.commercial_partner_id.id not in likes,
                               TARGET_STAGES.index(p.agent_lifecycle), p.id)):
            if len(result) >= room:
                break
            mobile = partner.mobile or partner.phone or ''
            account = partner.commercial_partner_id
            if partner.id in quoted:
                out['con cotización abierta'] += 1
                continue
            if account.id in just_bought:
                out['compraron hace poco'] += 1
                continue
            if partner.id in tired:
                out['no contestan las ofertas'] += 1
                continue
            if partner.agent_lifecycle == 'qualified_no_quote' \
                    and re.sub(r'\D', '', mobile)[-8:] not in wrote:
                out['fríos, no escriben hace meses'] += 1
                continue
            if wa_template_policy(self.env, mobile, offer.broadcast_text or '', template):
                out['ya recibieron otro mensaje'] += 1
                continue
            if account_statement(self.env, account)['overdue'] > MIN_OVERDUE:
                out['con deuda vencida'] += 1
                continue
            result |= partner
        return result, ', '.join(f"{count} {why}" for why, count in out.most_common())

    @api.model
    def _weekly_tired_ids(self, partners):
        """Los que recibieron las últimas ofertas semanales y no escribieron desde entonces.
        Vuelven a entrar solos en cuanto mandan un mensaje."""
        offers = self.env['cristal.agent.offer'].sudo().with_context(active_test=False).search(
            [('weekly_sent_date', '!=', False)], order='weekly_sent_date desc')
        tired = set()
        for partner in partners:
            got = offers.filtered(lambda o: partner in o.weekly_partner_ids)[:IGNORED_OFFERS]
            if len(got) < IGNORED_OFFERS:
                continue
            digits = re.sub(r'\D', '', partner.mobile or partner.phone or '')[-8:]
            if not self.env['whatsapp.message'].sudo().search_count([
                    ('message_type', '=', 'inbound'), ('mobile_number', 'ilike', digits),
                    ('create_date', '>=', datetime.combine(got[-1].weekly_sent_date,
                                                           datetime.min.time()))]):
                tired.add(partner.id)
        return tired


class CristalAgentConfigWeekly(models.Model):
    _inherit = 'cristal.agent.config'

    weekly_offer_auto_approve = fields.Boolean(
        string="Oferta semanal sin pedir OK", default=False,
        help="Apagado: cada viernes se propone la oferta y solo sale con tu OK. Prendido: "
             "sale sola el lunes, y la podés frenar respondiendo NO OFERTA.")
    weekly_offer_max_contacts = fields.Integer(
        string="Oferta semanal: máximo de contactos", default=150,
        help="Cada mensaje se le paga a Meta. Se empieza por los que ya compraron.")
    weekly_offer_min_margin = fields.Float(
        string="Oferta semanal: margen mínimo (%)", default=44.0,
        help="Con el costo de hoy. La que deja menos no entra en la rotación.")
