# -*- coding: utf-8 -*-
"""v1.108 — El WhatsApp de empresas trabaja solo: cambia el pedido en curso, confirma lo que
pasa el control y le deja a una persona únicamente lo que no puede hacer él.
Reglas y control en services/client_auto.py."""
import logging
from datetime import timedelta

from odoo import api, fields, models, _

from ..services import client_auto as ca
from ..services import client_consult as cc
from ..services import purchase_consult as pc

_logger = logging.getLogger(__name__)

OVERDUE_DAYS = 30       # deuda vencida hace más de esto: el pedido no se confirma solo
ORDER_FACTOR = 3.0      # total del pedido contra su habitual
WAIT_HUMAN_MINUTES = 15  # si una persona venía hablando en el chat, se le da este tiempo
HUMAN_ACTIVE_HOURS = 3   # v1.109.8 — si una persona escribió hace menos de esto, el chat es suyo


class CristalAgentClientDraftAuto(models.Model):
    _inherit = 'cristal.agent.client.draft'

    needs_answer = fields.Boolean("Falta que conteste el cliente", default=False)
    client_ok = fields.Boolean("El cliente dio el visto bueno", default=False)
    person_todo = fields.Char("Para resolver por una persona")
    confirm_checked = fields.Boolean("Confirmación ya revisada", default=False)
    models_used = fields.Char("Modelos usados")
    review_log = fields.Text("Qué encontró el control")

    def add_model(self, model):
        self.ensure_one()
        self.models_used = ', '.join(t for t in [self.models_used, model] if t)[:250]

    # ───────────────────────── pedido en curso ─────────────────────────
    @api.model
    def _order_editable(self, order):
        if order.state in ('draft', 'sent'):
            return True
        if order.state != 'sale' or getattr(order, 'locked', False):
            return False
        lines = order.order_line.filtered(lambda l: not l.display_type)
        return not any(l.qty_delivered or l.qty_invoiced for l in lines)

    def _open_orders(self):
        """Lo que este chat (o esta cuenta) tiene en curso y todavía se puede cambiar, del más
        nuevo al más viejo."""
        self.ensure_one()
        SO = self.env['sale.order'].sudo()
        now, orders = fields.Datetime.now(), SO
        if self.channel_id:
            prior = self.sudo().search([
                ('channel_id', '=', self.channel_id.id), ('id', '!=', self.id),
                ('create_date', '>=', now - timedelta(days=4))], order='id desc', limit=12)
            orders |= prior.mapped('order_id') | prior.mapped('extra_order_ids')
        if self.client_id:
            orders |= SO.search(self._order_scope() + [
                ('state', 'in', ('draft', 'sent')),
                ('create_date', '>=', now - timedelta(days=10))], order='id desc', limit=4)
        return orders.filtered(self._order_editable).sorted('id', reverse=True)[:5]

    def _change_open_order(self, verdict, products):
        """Aplica el cambio que pidió el cliente sobre la cotización o el pedido en curso.
        True si quedó aplicado; False si no hay sobre qué (va como pedido aparte)."""
        self.ensure_one()
        orders = self._open_orders()
        name = str(verdict.get('cotizacion') or '').strip().upper()
        order = orders.filtered(lambda o: o.name.upper() == name)[:1] if name else orders[:1]
        changes, unknown = ca.change_items(verdict, products)
        if not order and len(orders) == 1:
            order = orders
        if not order:
            if any(action != 'sumar' for _p, _q, action in changes):
                # Cambiar o sacar algo de un pedido que ya salió no lo puede hacer el sistema.
                self.person_todo = (f"pide cambiar un pedido que ya salió o no se puede tocar"
                                    f"{' (' + name + ')' if name else ''}: "
                                    f"{(self.incoming_text or '')[:120]}")[:250]
                self.draft_text = ca.HOLD_TEXT
                return True
            return False
        if not changes and not unknown:
            return False
        cmds, log = [], []
        confirmed = order.state == 'sale'
        for product, qty, action in changes:
            lines = order.order_line.filtered(
                lambda l: not l.display_type and l.product_id == product)
            have = sum(lines.mapped('product_uom_qty'))
            if action == 'sacar':
                for line in lines:
                    cmds.append((1, line.id, {'product_uom_qty': 0}) if confirmed
                                else (2, line.id))
                if lines:
                    log.append(f"saqué {product.display_name[:50]}")
                continue
            final = have + qty if action == 'sumar' else qty
            if lines:
                cmds.append((1, lines[0].id, {'product_uom_qty': final}))
                for line in lines[1:]:
                    cmds.append((1, line.id, {'product_uom_qty': 0}) if confirmed
                                else (2, line.id))
            else:
                swaps = []
                product, final = self._swap_out_of_stock([(product, final)], swaps)[0]
                cmds.append((0, 0, {'product_id': product.id, 'product_uom_qty': final}))
            log.append(f"{product.display_name[:50]}: {have:g} → {final:g}")
        prices = {l.id: l.price_unit for l in order.order_line}
        if cmds:
            before = order.picking_ids
            order.with_context(from_cristal_agent=True).write({'order_line': cmds})
            # Un precio ya pasado al cliente no cambia porque cambie la cantidad.
            for line in order.order_line:
                if line.id in prices and not line.display_type \
                        and abs(line.price_unit - prices[line.id]) > 0.01:
                    line.price_unit = prices[line.id]
            self._refresh_shipping(order)
            self._cancel_if_empty(order, log)
            self._explain_pickings(order, order.picking_ids - before, log)
            order.message_post(
                body=_("Cambio pedido por el cliente en el WhatsApp de empresas (%(d)s): %(c)s",
                       d=self.name, c='; '.join(log)), subtype_xmlid='mail.mt_note')
        self.order_id = order.id
        self.unmatched_text = '\n'.join(unknown) or False
        self.note = (f"cambié {order.name}: {'; '.join(log)}; total "
                     f"{cc._money(order.amount_total)}. " + (self.note or ''))[:250]
        return True

    def _explain_pickings(self, order, new, log):
        """v1.108.3 — Casona (15/12/2026): cambiar un pedido ya preparado deja, además del
        paquete, una preparación por lo nuevo y una vuelta al depósito por lo que sacó. Es el
        circuito normal de Odoo (lo nuevo se suma al mismo paquete al validarlo), pero en el
        depósito tienen que saber qué es cada cosa: se lo explica en el pedido."""
        try:
            new = new.filtered(lambda p: p.state not in ('done', 'cancel'))
            if not new:
                return
            stock = int(self.env['ir.config_parameter'].sudo().get_param(
                'cristal_agent.client_draft_stock_location_id') or 8)
            rows = []
            for p in new:
                what = ', '.join(f"{m.product_uom_qty:g} {m.product_id.display_name[:40]}"
                                 for m in p.move_ids if m.state != 'cancel')
                if p.location_dest_id.id == stock:
                    rows.append(f"{p.name}: VUELVE al depósito (lo sacó del pedido): {what}")
                elif p.location_id.id == stock:
                    rows.append(f"{p.name}: preparar y sumar al MISMO paquete: {what}")
                else:
                    rows.append(f"{p.name}: {what}")
            if rows:
                order.message_post(body=_("Cambio con el pedido ya preparado — %(r)s",
                                          r=' | '.join(rows)), subtype_xmlid='mail.mt_note')
                log.append('ver nota de depósito')
        except Exception:  # noqa: BLE001 — la nota es ayuda, no frena el cambio
            _logger.exception("Borradores de empresas: no pude explicar las preparaciones")

    def _cancel_if_empty(self, order, log):
        """v1.108.1 — El cliente sacó todo («cancelá el pedido», «al final no»): el pedido
        se cancela, salvo que ya se haya despachado algo (eso lo ve una persona)."""
        left = order.order_line.filtered(
            lambda l: not l.display_type and not l.is_delivery and l.product_uom_qty > 0)
        if left or order.state == 'cancel':
            return
        if order.picking_ids.filtered(lambda p: p.state == 'done' and
                                      p.picking_type_code == 'outgoing'):
            self.person_todo = (f"{order.name}: el cliente lo cancela y ya salió mercadería")[:250]
            return
        order.with_context(disable_cancel_warning=True, from_cristal_agent=True)._action_cancel()
        log.append("pedido cancelado (sacó todo)")

    def _first_order(self, config, matched, sections, unknown, partner=None):
        """Primera compra de una cuenta: no hay pedido anterior que copiar, así que los datos
        salen de su ficha. Queda sin confirmar (lo frena _confirm_block)."""
        self.ensure_one()
        partner = partner or self.partner_id
        rows = list(matched)
        lines = [(0, 0, {'product_id': p.id, 'product_uom_qty': q}) for p, q in matched]
        for title, some in sections:
            lines.append((0, 0, {'display_type': 'line_section', 'name': title[:60]}))
            lines += [(0, 0, {'product_id': p.id, 'product_uom_qty': q}) for p, q in some]
            rows += some
        if not partner or not rows:
            return False
        SO = self.env['sale.order'].sudo()
        owner = cc.owner_user(config)
        ref = SO.search([('state', '=', 'sale'), ('user_id', '=', owner.id)],
                        order='id desc', limit=1)
        SO = SO.with_company(ref.company_id or self.env.company)
        order = SO.with_context(from_cristal_agent=True, mail_create_nosubscribe=True).create({
            'partner_id': partner.id, 'user_id': owner.id,
            'origin': f"WhatsApp empresas {self.name}", 'order_line': lines})
        ICP = self.env['ir.config_parameter'].sudo()
        ship = self.env['product.product'].sudo().search(
            [('default_code', '=', 'Delivery_007')], limit=1)
        if ship:
            free = float(ICP.get_param('cristal_agent.client_draft_free_shipping_from') or 65000)
            price = 0.0 if (order.amount_total >= free
                            or partner.commercial_partner_id.agent_free_shipping_always) else 6500.0
            order.write({'order_line': [(0, 0, {
                'product_id': ship.id, 'product_uom_qty': 1, 'price_unit': price,
                'sequence': 999})]})
        order.message_post(
            body=_("Primera compra, armada desde el WhatsApp de empresas (%(d)s). El cliente "
                   "escribió: %(t)s", d=self.name, t=self.incoming_text or ''),
            subtype_xmlid='mail.mt_note')
        self.order_id = order.id
        self.note = ("primera compra de la cuenta: datos tomados de su ficha. "
                     + (self.note or ''))[:250]
        return True

    # ───────────────────────── autonomía ─────────────────────────
    def _apply_auto_fields(self, config, verdict):
        """Guarda lo que el modelo dijo sobre cómo sigue la charla."""
        self.ensure_one()
        if not ca.is_auto(config):
            return
        self.write({
            'needs_answer': bool(verdict.get('espera_respuesta')),
            'client_ok': bool(verdict.get('cliente_confirma')),
            'person_todo': (str(verdict.get('para_persona') or '').strip())[:250] or False})

    def _link_confirmed(self, verdict):
        """«Dale, está bien»: el visto bueno es para el pedido en curso."""
        self.ensure_one()
        if not self.client_ok or self.order_id:
            return
        orders = self._open_orders().filtered(lambda o: o.state in ('draft', 'sent'))
        name = str(verdict.get('cotizacion') or '').strip().upper()
        order = orders.filtered(lambda o: o.name.upper() == name)[:1] or \
            (orders if len(orders) == 1 else orders.browse())
        if order:
            self.order_id = order.id

    def _human_wrote_since(self, config, since):
        """True si una persona (no el bot ni el cliente) escribió en este chat desde «since»."""
        self.ensure_one()
        if not self.channel_id:
            return False
        bot = config.bot_partner_id.id or 2
        msgs = self.env['mail.message'].sudo().search([
            ('model', '=', 'discuss.channel'), ('res_id', '=', self.channel_id.id),
            ('message_type', '=', 'whatsapp_message'),
            ('author_id', 'not in', [bot, self.channel_id.whatsapp_partner_id.id or 0]),
            ('date', '>=', since)])
        return bool(msgs.filtered(lambda m: m.author_id.user_ids
                                  and not cc.is_auto_reply(self.env, pc.plain(m.body))))

    def _human_is_on_it(self, config):
        """Una persona venía hablando en este chat. 'cerrar' si ya contestó, 'esperar' si hay
        que darle unos minutos, '' si el cliente quedó sin respuesta y lo atiende el sistema."""
        self.ensure_one()
        if self._answered_after_inbound(config):
            return 'cerrar'
        # v1.109.8 — Joaco venía hablando él con el cliente (Guille, 28/12): aunque tarde en
        # contestar, el agente no se mete en la charla ni contesta lo que no escuchó.
        if self._human_wrote_since(config, fields.Datetime.now() - timedelta(hours=HUMAN_ACTIVE_HOURS)):
            return 'cerrar'
        limit = fields.Datetime.now() - timedelta(minutes=WAIT_HUMAN_MINUTES)
        return 'esperar' if (self.last_inbound_at or limit) > limit else ''

    def _auto_block(self, config, verdict, ask=''):
        if not ca.is_auto(config):
            return super()._auto_block(config, verdict, ask)
        self.ensure_one()
        if self.direction != 'in' or not self.draft_text:
            return "no es una respuesta a un cliente"
        # v1.109.8 — Lo que no alcanza espera a Joaco también en modo autónomo.
        if self.kind == 'pedido':
            short = self._short_stock()
            if short:
                return "falta stock: " + short
        return ''

    def _confirm_block(self, config, order):
        if not ca.is_auto(config):
            return super()._confirm_block(config, order)
        self.ensure_one()
        if not config.client_draft_confirm_enabled:
            return "la confirmación automática está apagada"
        if order.state not in ('draft', 'sent'):
            return f"la cotización está en estado {order.state}"
        short = self._short_stock()
        if short:
            return "falta stock: " + short + " (lo decidís vos)"
        if not order.order_line.filtered(
                lambda l: not l.display_type and l.product_id.type != 'service'
                and l.product_uom_qty > 0):
            return "la cotización quedó sin productos"
        if self.needs_answer or self.unmatched_text:
            return "falta que el cliente conteste una pregunta"
        if self.suggested_text and not self.client_ok \
                and not self.env.context.get('cristal_confirm_sweep'):
            return "se le ofreció un opcional: si no contesta en una hora se confirma igual"
        if '?' in (self.draft_text or '') and not self.client_ok \
                and not self.env.context.get('cristal_confirm_sweep'):
            return "se le hizo una consulta: si no contesta en una hora se confirma igual"
        company = order.partner_id.commercial_partner_id
        SO = self.env['sale.order'].sudo()
        past = SO.search([('partner_id', 'child_of', company.id), ('id', '!=', order.id),
                          ('state', 'in', ('sale', 'done'))], order='date_order desc', limit=12)
        if not past:
            return "es la primera compra de la cuenta"
        if not self.client_ok:
            site = past.filtered(lambda o: o.partner_shipping_id == order.partner_shipping_id)
            base = site if len(site) >= 2 else past
            usual = sum(base.mapped('amount_total')) / len(base)
            if usual and order.amount_total > usual * ORDER_FACTOR:
                return (f"el total ({cc._money(order.amount_total)}) es más de {ORDER_FACTOR:g} "
                        f"veces su pedido habitual ({cc._money(usual)})")
            for line in order.order_line.filtered(
                    lambda l: not l.display_type and l.product_id.type != 'service'):
                old = self.env['sale.order.line'].sudo().search([
                    ('order_id', 'in', SO.search([
                        ('partner_id', 'child_of', company.id), ('id', '!=', order.id),
                        ('state', 'in', ('sale', 'done'))], limit=200).ids),
                    ('product_id', '=', line.product_id.id)], limit=60)
                top = max(old.mapped('product_uom_qty') or [0])
                if top and line.product_uom_qty > max(top * 2, top + 3):
                    return (f"cantidad inusual de {line.product_id.display_name[:40]}: pide "
                            f"{line.product_uom_qty:g} y lo máximo que llevó fue {top:g}")
        if config.client_draft_confirm_block_overdue:
            limit = fields.Date.context_today(self) - timedelta(days=OVERDUE_DAYS)
            st = cc.account_statement(self.env, company)
            late = min(sum(i[2] for i in st['items'] if i[2] > 0 and i[3] and i[3] < limit),
                       max(st['balance'], 0))
            if late > 1:
                return f"debe {cc._money(late)} vencido hace más de {OVERDUE_DAYS} días"
        return ''

    def _quote_link_text(self):
        """El enlace no se repite cuando el cliente solo dijo «dale» a lo que ya recibió."""
        self.ensure_one()
        if self.client_ok and self.order_id and self.channel_id and self.sudo().search_count([
                ('channel_id', '=', self.channel_id.id), ('id', '!=', self.id),
                ('state', '=', 'sent'), ('order_id', '=', self.order_id.id)], limit=1):
            return ''
        return super()._quote_link_text()

    @api.model
    def _sweep_confirm(self, config):
        """Los pedidos con un opcional ofrecido que el cliente no contestó en una hora se
        confirman como los pidió."""
        now, done = fields.Datetime.now(), 0
        test = pc._test(self.env)
        domain = [
            ('state', '=', 'sent'), ('auto_sent', '=', True), ('direction', '=', 'in'),
            ('confirm_checked', '=', False), ('needs_answer', '=', False),
            ('order_id', '!=', False), ('resolved_at', '<=', now - timedelta(minutes=60)),
            ('resolved_at', '>=', now - timedelta(days=2))]
        if test is not None:
            domain.append(('channel_id', 'in', test.get('channels') or [0]))
        for draft in self.sudo().search(domain, order='id', limit=30):
            if draft.channel_id and self.sudo().search_count([
                    ('channel_id', '=', draft.channel_id.id), ('id', '>', draft.id),
                    ('state', 'in', ('collecting', 'pending', 'correcting'))], limit=1):
                continue
            try:
                with self.env.cr.savepoint():
                    if draft.with_context(cristal_confirm_sweep=True)._auto_confirm(config):
                        done += 1
                    draft.confirm_checked = True
                if test is None:
                    self.env.cr.commit()
            except Exception:  # noqa: BLE001
                if test is not None:
                    raise
                _logger.exception("Empresas: no pude confirmar el pedido de %s", draft.name)
                draft.write({'confirm_checked': True,
                             'confirm_block': "falló la confirmación automática"})
        return done

    @api.model
    def cron_maintenance(self):
        config = self.env['cristal.agent.config'].sudo().get_active()
        if cc.is_enabled(config) and ca.is_auto(config):
            for job in (self._sweep_confirm, self._daily_digest, self._check_budget):
                try:
                    job(config)
                    self.env.cr.commit()
                except Exception:  # noqa: BLE001
                    self.env.cr.rollback()
                    _logger.exception("Empresas: falló una tarea de mantenimiento")
        return super().cron_maintenance()

    @api.model
    def _check_budget(self, config):
        return ca.budget_alert(self.env, config)

    @api.model
    def _daily_digest(self, config):
        """Un solo mensaje por día a Joaco, al cierre (20:00; sábados 13:00)."""
        import pytz
        from ..services.helpers import now_ar
        now = now_ar(self.env)
        today = now.date()
        close = 13 if now.weekday() == 5 else 20
        if now.weekday() == 6 or now.hour < close or config.client_draft_digest_last == today:
            return ''
        since = now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(
            pytz.utc).replace(tzinfo=None)
        text = ca.digest(self.env, config, since)
        config.sudo().write({'client_draft_digest_last': today})
        if text:
            cc.tell_owner(self.env, config, text, urgent=True)
        return text

    # ───────────────────────── autotest ─────────────────────────
    @api.model
    def _selftest_auto(self, env, config, check, box, prod, account, other):
        """Se llama desde run_selftest (todo se revierte al final)."""
        keys = ('client_draft_auto_all', 'client_draft_auto_enabled', 'client_draft_confirm_enabled',
                'client_draft_budget_usd', 'client_draft_confirm_block_overdue')
        was = {k: config[k] for k in keys}
        keep = {k: box.get(k) for k in ('tipo', 'items', 'draft', 'responder', 'seguro', 'extra')}
        channels, n_sent = list(box.get('channels') or []), len(box['sent'])
        config.write({'client_draft_auto_all': True, 'client_draft_auto_enabled': True,
                      'client_draft_confirm_enabled': True, 'client_draft_budget_usd': 0,
                      'client_draft_confirm_block_overdue': True})
        Draft = env['cristal.agent.client.draft']
        firm = env['res.partner'].create({'name': 'Solo Zzauto Autotest', 'is_company': True,
                                          'email': 'autotest@autotest.invalid'})
        for days in (40, 20):
            old = env['sale.order'].create({
                'partner_id': firm.id,
                'order_line': [(0, 0, {'product_id': prod.id, 'product_uom_qty': 4}),
                               (0, 0, {'product_id': other.id, 'product_uom_qty': 1})]})
            old.write({'state': 'sale',
                       'date_order': fields.Datetime.now() - timedelta(days=days)})
            old.order_line.qty_delivered = 4
        chan = env['discuss.channel'].create({
            'name': 'Autotest solo', 'channel_type': 'whatsapp', 'wa_account_id': account.id,
            'whatsapp_number': '5493580000071', 'whatsapp_partner_id': firm.id})
        box['channels'] = channels + [chan.id]

        def says(text, reply, kind='pedido', items=(), **extra):
            box.update(tipo=kind, draft=reply, items=list(items), responder=True, extra=extra)
            draft = Draft.create({
                'channel_id': chan.id, 'wa_account_id': account.id, 'partner_id': firm.id,
                'mobile_number': '+5493580000071', 'incoming_text': text,
                'last_inbound_at': fields.Datetime.now()})
            draft._prepare(config)
            return draft

        def item(qty, product=prod, action=None, text='detergente'):
            out = {'texto': f"{qty} {text}", 'cantidad': qty, 'product_id': product.id}
            return dict(out, accion=action) if action else out

        box['owner'] = []
        d1 = says('necesito 6 detergentes', 'Perfecto, ya lo paso. ¿Son 5 o 6?', items=[item(6)],
                  espera_respuesta=True)
        order = d1.order_id
        check("solo: un pedido sale sin OK y, si falta una respuesta, no se confirma",
              d1.state == 'sent' and d1.auto_sent and order.state == 'draft' and d1.needs_answer,
              (d1.state, d1.auto_block, order.state, d1.confirm_block))
        check("solo: no molesta a Joaco por un pedido común", not box['owner'], box['owner'])
        check("solo: lo que está en curso se ve renglón por renglón",
              f"[{prod.id}] 6 x" in ca.open_orders_text(env, Draft.create({
                  'channel_id': chan.id, 'wa_account_id': account.id, 'partner_id': firm.id,
                  'state': 'no_reply'}))[0])
        env['sale.order.option'].create({
            'order_id': order.id, 'product_id': other.id, 'name': other.name, 'quantity': 3,
            'uom_id': other.uom_id.id, 'price_unit': 10})
        seen_text, seen = ca.open_orders_text(env, Draft.create({
            'channel_id': chan.id, 'wa_account_id': account.id, 'partner_id': firm.id,
            'state': 'no_reply'}))
        check("solo: lo que se le ofreció queda a la vista para cuando dice que sí",
              f"OFRECIDO, todavía no lo aceptó: [{other.id}] 3 x" in seen_text and other in seen,
              seen_text)
        d2 = says('son 4, perdón', 'Perfecto, quedan 4.', items=[item(4, action='dejar_en')],
                  suma_al_anterior=True, cotizacion=order.name)
        line = order.order_line.filtered(lambda l: l.product_id == prod)
        check("solo: «son 4, perdón» corrige la cantidad, no suma (S08007)",
              d2.order_id == order and line.product_uom_qty == 4, line.mapped('product_uom_qty'))
        check("solo: con la respuesta del cliente el pedido queda confirmado",
              order.state == 'sale', (order.state, d2.confirm_block))
        d3 = says('agregame 1 cosa', 'Listo, sumado.', items=[item(1, other, 'sumar')],
                  suma_al_anterior=True, cotizacion=order.name)
        check("solo: suma a un pedido confirmado que todavía no salió",
              d3.order_id == order and other in order.order_line.mapped('product_id'),
              order.order_line.mapped('product_id.name'))
        d4 = says('sacame esa cosa', 'Listo, la saqué.', items=[item(0, other, 'sacar')],
                  suma_al_anterior=True, cotizacion=order.name)
        check("solo: saca un producto del pedido", d4.order_id == order and not sum(
            order.order_line.filtered(lambda l: l.product_id == other).mapped('product_uom_qty')))
        line.qty_delivered = 4
        d5 = says('mejor dejame 2', 'Listo, quedan 2.', items=[item(2, action='dejar_en')],
                  suma_al_anterior=True, cotizacion=order.name)
        check("solo: cambiar algo que ya salió pasa a una persona y no se le miente al cliente",
              bool(d5.person_todo) and line.product_uom_qty == 4
              and ca.HOLD_TEXT in (d5.sent_text or '') and any('para resolver' in o for o in box['owner']),
              (d5.person_todo, d5.sent_text, box['owner'][-1:]))
        box['owner'] = []
        # Opcional ofrecido: espera una hora y se confirma igual.
        d6 = says('mandame 4 detergentes', 'Ya lo paso. ¿Te sumo una cosa?', items=[item(4)])
        d6.order_id.action_draft() if d6.order_id.state == 'cancel' else None
        d6.draft_text = 'Ya lo paso.'
        check("solo: con una consulta que no traba espera una hora",
              d6.order_id.state == 'draft' and 'consulta' in (d6.confirm_block or ''), d6.confirm_block)
        d6._auto_confirm(config)
        check("solo: un pedido habitual se confirma en el momento", d6.order_id.state == 'sale',
              (d6.order_id.state, d6.confirm_block))
        d7 = says('otro pedido: 5 detergentes', 'Ya lo paso. ¿Te sumo una cosa?', items=[item(5)],
                  espera_respuesta=True)
        d7.write({'needs_answer': False, 'suggested_text': '1 x cosa', 'confirm_checked': False})
        check("solo: con un opcional ofrecido espera la respuesta",
              'opcional' in d7._confirm_block(config, d7.order_id),
              d7._confirm_block(config, d7.order_id))
        d7.resolved_at = fields.Datetime.now() - timedelta(minutes=90)
        Draft._sweep_confirm(config)
        check("solo: si no contesta el opcional en una hora, se confirma igual",
              d7.order_id.state == 'sale', (d7.order_id.state, d7.confirm_block))
        d8 = says('60 detergentes', 'Ya lo paso.', items=[item(60)])
        check("solo: una cantidad fuera de lo habitual no se confirma sola",
              d8.order_id.state == 'draft' and bool(d8.confirm_block), d8.confirm_block)
        d9 = says('sí, son 60', 'Perfecto, confirmado.', kind='otro', cliente_confirma=True,
                  cotizacion=d8.order_id.name)
        check("solo: si el cliente lo reafirma, se confirma",
              d9.order_id == d8.order_id and d8.order_id.state == 'sale',
              (d9.order_id.name, d8.order_id.state, d9.confirm_block))
        # Control previo, sin modelo.
        probe = Draft.create({
            'channel_id': chan.id, 'wa_account_id': account.id, 'partner_id': firm.id,
            'incoming_text': 'son 20 perdón', 'last_inbound_at': fields.Datetime.now()})

        def codes(verdict, products, context='Detergente $ 1.500'):
            base = {'tipo': 'pedido', 'responder': True, 'borrador': 'Ya lo paso.'}
            return {c for c, _t in ca.check_verdict(
                env, config, probe, dict(base, **verdict), products, context)}

        lana = env['product.product'].create({'name': 'Esponja Zzrara Autotest', 'list_price': 10})
        det2 = env['product.product'].create({'name': 'Detergente Zzotro 30 cm', 'list_price': 10})
        check("control: un producto que nunca llevó, habiendo otro en su historial, se revisa",
              'historial' in codes({'items': [item(2, det2)]}, [prod, det2, lana]))
        check("control: si nombra otro producto que existe, no se lo cambia por el del historial",
              'literal' in codes({'items': [item(2, text='esponja zzrara')]}, [prod, lana])
              and 'literal' not in codes({'items': [item(2, text='esponja zzrara')],
                                          'espera_respuesta': True}, [prod, lana]),
              codes({'items': [item(2, text='esponja zzrara')]}, [prod, lana]))
        check("control: lo de siempre pasa limpio",
              not codes({'items': [item(4)]}, [prod]), codes({'items': [item(4)]}, [prod]))
        check("control: una cantidad rara se revisa",
              'cantidad' in codes({'items': [item(200)]}, [prod]),
              codes({'items': [item(200)]}, [prod]))
        check("control: un renglón sin producto y sin preguntar se revisa",
              'sin_id' in codes({'items': [{'texto': 'algo', 'cantidad': 1, 'product_id': None}]},
                                [prod]))
        check("control: un precio inventado no sale",
              'precio' in codes({'borrador': 'Sale $ 9.999.'}, []))
        check("control: un precio de la lista (o su múltiplo) sale",
              'precio' not in codes({'borrador': 'Sale $ 1.500, los tres $ 4.500.'}, []))
        check("control: un descuento prometido no sale",
              'descuento' in codes({'borrador': 'Te hago un 10% de descuento.'}, [])
              and 'descuento' not in codes({'borrador': 'No manejamos descuentos.'}, []))
        check("control: un día de entrega prometido no sale",
              'entrega' in codes({'borrador': 'Te lo llevo mañana.'}, [])
              and 'entrega' not in codes({'borrador': 'Mañana abrimos a las 8.'}, []))
        check("control: una cuenta con pedidos no se deriva",
              'derivar' in codes({'tipo': 'derivar'}, []))
        # Cuenta nueva: se arma con los datos de su ficha y no se confirma sola.
        fresh = env['res.partner'].create({'name': 'Nueva Zzauto Autotest', 'is_company': True,
                                           'email': 'autotest@autotest.invalid'})
        d_new = Draft.create({'wa_account_id': account.id, 'partner_id': fresh.id, 'kind': 'pedido',
                              'mobile_number': '+5493580000072', 'incoming_text': '2 detergentes',
                              'last_inbound_at': fields.Datetime.now()})
        d_new._build_order(config, {'items': [item(2)]}, [prod])
        d_pick = Draft.create({'channel_id': chan.id, 'wa_account_id': account.id,
                               'partner_id': firm.id, 'state': 'no_reply'})
        d_pick._build_order(config, {'items': [item(2)], 'entrega': 'retiro'}, [prod])
        picked = d_pick.order_id
        check("solo: si dice que lo retira, el pedido queda «Retira en planta» y sin envío",
              picked and picked.cristal_delivery_mode == 'retiro' and not picked.order_line.filtered(
                  lambda l: l.product_id.default_code == 'Delivery_007'),
              picked and (picked.cristal_delivery_mode, picked.order_line.mapped('name')))
        check("solo: una cuenta sin pedidos también queda con su cotización",
              bool(d_new.order_id) and 'primera compra' in d_new._confirm_block(config, d_new.order_id),
              d_new.note)
        # Gasto: cerca del tope no usa el más caro; en el tope, el básico.
        config.write({'client_draft_budget_usd': ca.month_spend(env) + 1000})
        check("gasto: con saldo, la revisión usa el modelo más capaz",
              ca.pick_model(env, config, 'revision') == (
                  config.client_draft_model_top or config.anthropic_model_complex))
        d_new.cost_usd = 5.0
        config.client_draft_budget_usd = ca.month_spend(env)
        check("gasto: llegado al tope, todo va con el básico",
              ca.pick_model(env, config, 'pedido') == config.anthropic_model)
        config.client_draft_budget_alert = False
        check("gasto: avisa una sola vez al llegar al tope",
              bool(ca.budget_alert(env, config)) and not ca.budget_alert(env, config))
        text = ca.digest(env, config, fields.Datetime.now() - timedelta(hours=1))
        check("resumen del día: dice cuánto contestó y qué confirmó",
              'contesté' in text and 'confirmé' in text, text)
        config.write(was)
        box['channels'] = channels
        box['owner'] = []
        del box['sent'][n_sent:]
        for key, value in keep.items():
            if value is None:
                box.pop(key, None)
            else:
                box[key] = value
