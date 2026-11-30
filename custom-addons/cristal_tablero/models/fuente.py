"""Gastos en vivo: Meta Ads, Anthropic y WhatsApp.

Cada fuente trae su gasto diario a `cristal.tablero.gasto`. El tablero usa esos
montos en el mes en que se gastaron (devengado) y, para no contar dos veces,
descuenta del mes los renglones contables del resumen de tarjeta que coinciden
con las palabras clave de la fuente (ese resumen llega un mes tarde).

Las claves se cargan en Tablero → Configuración → Conexiones. Sin clave:
- Meta Ads: no trae nada (queda lo contable).
- Anthropic: no trae nada (queda lo contable); el costo de Claudio se ve igual en
  Marketing porque sale de las corridas del agente.
- WhatsApp: usa el token de las cuentas de WhatsApp de Odoo; si Meta no devuelve
  costos, estima con los mensajes enviados × tarifa por categoría.
"""
import json
import logging
import re
from datetime import date, datetime, time, timedelta

import requests
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

TIMEOUT = 40
ANTHROPIC_URL = 'https://api.anthropic.com/v1/organizations/analytics/cost'
ANTHROPIC_VERSION = '2026-10-21'
ANTHROPIC_BETA = 'analytics-usage-cost-2026-08-24'
GRAPH = 'https://graph.facebook.com'
WA_SENT_STATES = ('sent', 'delivered', 'read', 'replied')
CONVERSATION_ACTIONS = (
    'onsite_conversion.messaging_conversation_started_7d',
    'onsite_conversion.total_messaging_connection',
)


class CristalTableroFuente(models.Model):
    _name = 'cristal.tablero.fuente'
    _description = 'Tablero — Conexión de gastos en vivo'
    _order = 'sequence, id'

    name = fields.Char(string="Conexión", required=True)
    code = fields.Selection([
        ('meta_ads', 'Meta Ads'),
        ('anthropic', 'Anthropic'),
        ('whatsapp', 'WhatsApp Business'),
    ], string="Tipo", required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', string="Empresa", required=True,
                                 default=lambda self: self.env.company)
    rubro_id = fields.Many2one('cristal.tablero.rubro', string="Rubro del tablero", required=True,
                               help="Renglón del estado de resultados donde se suma este gasto.")
    token = fields.Char(string="Clave / token", groups='cristal_tablero.group_cristal_tablero',
                        help="Meta Ads: token con permiso ads_read. Anthropic: clave de "
                             "administrador (sk-ant-admin…). WhatsApp: vacío = usa el token "
                             "de las cuentas de WhatsApp de Odoo.")
    account_ref = fields.Char(string="Cuenta",
                              help="Meta Ads: número de la cuenta publicitaria (sin 'act_').")
    api_version = fields.Char(string="Versión de la API de Meta", default='v23.0')
    keywords = fields.Char(
        string="Palabras en la contabilidad",
        help="Separadas por coma. Los renglones de gasto cuya etiqueta contenga alguna de "
             "estas palabras se descuentan en los meses cubiertos por la conexión, porque "
             "el gasto real ya viene de la conexión (evita contarlo dos veces).")
    currency = fields.Selection([('USD', 'Dólares'), ('ARS', 'Pesos')], string="Moneda de la fuente",
                                default='USD',
                                help="Meta Ads la detecta sola. WhatsApp: moneda de la cuenta de pagos.")
    history_from = fields.Date(string="Datos desde", readonly=True,
                               help="Primer día con datos traídos. Desde este mes el tablero usa "
                                    "el gasto en vivo en lugar del resumen de tarjeta.")
    last_sync = fields.Datetime(string="Última actualización", readonly=True)
    state = fields.Selection([
        ('off', 'Sin conectar'),
        ('ok', 'Conectada'),
        ('estimated', 'Estimando'),
        ('error', 'Con error'),
    ], string="Estado", default='off', readonly=True)
    last_error = fields.Text(string="Último error", readonly=True)
    # Tarifas estimadas de WhatsApp (US$ por mensaje entregado, Argentina).
    wa_price_marketing = fields.Float(string="US$ por mensaje de marketing", digits=(10, 4), default=0.0618)
    wa_price_utility = fields.Float(string="US$ por mensaje de utilidad", digits=(10, 4), default=0.026)
    wa_price_authentication = fields.Float(string="US$ por mensaje de autenticación", digits=(10, 4),
                                           default=0.036)
    # Anthropic: el uso de la API no es lo que se paga. Se paga la membresía, que incluye créditos.
    monthly_fee_usd = fields.Float(
        string="Membresías por mes (US$)", digits=(10, 2),
        help="Lo que se paga por mes de membresías de Claude (todas las cuentas). Se suma siempre.")
    monthly_credit_usd = fields.Float(
        string="Créditos incluidos por mes (US$)", digits=(10, 2),
        help="Créditos de API que trae la membresía de la cuenta conectada. Solo el uso por "
             "encima de este monto es un gasto extra.")
    gasto_ids = fields.One2many('cristal.tablero.gasto', 'fuente_id', string="Gastos")
    month_amount = fields.Monetary(string="Gasto del mes", compute='_compute_month_amount',
                                   currency_field='company_currency_id')
    company_currency_id = fields.Many2one(related='company_id.currency_id')

    def _compute_month_amount(self):
        start = fields.Date.context_today(self).replace(day=1)
        for rec in self:
            rows = self.env['cristal.tablero.gasto']._read_group(
                [('fuente_id', '=', rec.id), ('date', '>=', start)], [], ['amount:sum'])
            rec.month_amount = rows[0][0] if rows else 0.0

    # ------------------------------------------------------------------ utilidades
    def _keywords(self):
        self.ensure_one()
        return [k.strip() for k in (self.keywords or '').split(',') if k.strip()]

    def _to_company(self, amount, currency_code, day):
        """Devuelve (monto en moneda de la empresa, monto en USD)."""
        company = self.company_id
        usd = self.env.ref('base.USD')
        cur = self.env['res.currency'].search([('name', '=', currency_code)], limit=1) or usd
        local = cur._convert(amount, company.currency_id, company, day, round=False)
        in_usd = cur._convert(amount, usd, company, day, round=False)
        return local, in_usd

    def _replace_rows(self, date_from, date_to, rows):
        """Reemplaza los gastos de la fuente entre dos fechas por `rows`."""
        self.ensure_one()
        Gasto = self.env['cristal.tablero.gasto'].sudo()
        Gasto.search([('fuente_id', '=', self.id), ('date', '>=', date_from),
                      ('date', '<=', date_to)]).unlink()
        if rows:
            Gasto.create(rows)

    def _mark(self, state, error=False, date_from=None):
        vals = {'state': state, 'last_sync': fields.Datetime.now(), 'last_error': error or False}
        if date_from and state in ('ok', 'estimated') and (not self.history_from or date_from < self.history_from):
            vals['history_from'] = date_from
        self.sudo().write(vals)

    @staticmethod
    def _month_ranges(date_from, date_to):
        start = date_from.replace(day=1)
        while start <= date_to:
            end = min(start + relativedelta(months=1, days=-1), date_to)
            yield max(start, date_from), end
            start += relativedelta(months=1)

    # ------------------------------------------------------------------ acciones
    def action_sync(self):
        today = fields.Date.context_today(self)
        # Siempre se repasa también el mes anterior: las fuentes corrigen datos con atraso.
        date_from = today.replace(day=1) - relativedelta(months=1)
        for rec in self:
            rec._sync(date_from, today)
        return True

    def action_backfill(self):
        """Trae los últimos 12 meses (Anthropic: desde enero de 2026, como permite su API)."""
        today = fields.Date.context_today(self)
        for rec in self:
            date_from = today.replace(day=1) - relativedelta(months=11)
            if rec.code == 'anthropic':
                date_from = max(date_from, date(2026, 1, 1), today - timedelta(days=364))
            rec._sync(date_from, today)
        return True

    def action_open_gastos(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Gastos de %s", self.name),
            'res_model': 'cristal.tablero.gasto',
            'view_mode': 'list,pivot,graph',
            'domain': [('fuente_id', '=', self.id)],
        }

    def _sync(self, date_from, date_to):
        self.ensure_one()
        method = getattr(self, '_sync_%s' % self.code)
        try:
            with self.env.cr.savepoint():
                method(date_from, date_to)
        except Exception as exc:  # noqa: BLE001 — se informa en la pantalla de conexiones
            msg = self._clean(str(exc))
            _logger.warning("Tablero: falló la conexión %s: %s", self.name, msg)
            self._mark('error', error=msg[:2000])

    def _clean(self, text):
        """Saca claves y tokens de un texto de error antes de guardarlo o mostrarlo."""
        text = re.sub(r'(access_token=)[^&\s\'"]+', r'\1***', text or '')
        secrets = [self.token] + self.env['whatsapp.account'].sudo().search([]).mapped('token')
        for secret in secrets:
            if secret and len(secret) > 8:
                text = text.replace(secret, '***')
        return text

    @api.model
    def _cron_sync(self):
        for rec in self.search([('active', '=', True)]):
            rec.action_sync()

    # ------------------------------------------------------------------ Meta Ads
    def _graph_get(self, url, params):
        resp = requests.get(url, params=params, timeout=TIMEOUT)
        try:
            payload = resp.json()
        except ValueError:
            payload = {}
        if resp.status_code >= 400 or 'error' in payload:
            msg = (payload.get('error') or {}).get('message') or resp.text[:500]
            raise UserError(_("Meta respondió %(code)s: %(msg)s", code=resp.status_code, msg=msg))
        return payload

    def _sync_meta_ads(self, date_from, date_to):
        if not self.token or not self.account_ref:
            self._mark('off', error=_("Falta el token de Meta Ads o el número de cuenta publicitaria."))
            return
        version = self.api_version or 'v23.0'
        act = 'act_%s' % self.account_ref.strip().replace('act_', '')
        info = self._graph_get('%s/%s/%s' % (GRAPH, version, act),
                               {'fields': 'currency,name', 'access_token': self.token})
        currency = info.get('currency') or 'USD'
        if currency in ('USD', 'ARS') and currency != self.currency:
            self.sudo().currency = currency
        rows = []
        for start, end in self._month_ranges(date_from, date_to):
            url = '%s/%s/%s/insights' % (GRAPH, version, act)
            params = {
                'access_token': self.token,
                'level': 'campaign',
                'fields': 'campaign_id,campaign_name,spend,actions,impressions,clicks',
                'time_range': json.dumps({'since': str(start), 'until': str(end)}),
                'time_increment': 1,
                'limit': 500,
            }
            while url:
                payload = self._graph_get(url, params)
                for item in payload.get('data', []):
                    spend = float(item.get('spend') or 0.0)
                    if not spend:
                        continue
                    day = fields.Date.to_date(item.get('date_start'))
                    conv = 0
                    for action in item.get('actions') or []:
                        if action.get('action_type') in CONVERSATION_ACTIONS:
                            conv = max(conv, int(float(action.get('value') or 0)))
                    local, usd = self._to_company(spend, currency, day)
                    rows.append({
                        'fuente_id': self.id, 'company_id': self.company_id.id, 'date': day,
                        'amount': local, 'amount_usd': usd, 'amount_source': spend,
                        'detail': item.get('campaign_name') or '', 'ref': item.get('campaign_id') or '',
                        'volume': conv, 'clicks': int(item.get('clicks') or 0),
                        'impressions': int(item.get('impressions') or 0),
                    })
                url = (payload.get('paging') or {}).get('next')
                params = None
        self._replace_rows(date_from, date_to, rows)
        self._mark('ok', date_from=date_from)

    # ------------------------------------------------------------------ Anthropic
    def _sync_anthropic(self, date_from, date_to):
        if not self.token:
            self._mark('off', error=_("Falta la clave de administrador de Anthropic."))
            return
        date_from = max(date_from, date(2026, 1, 1))
        headers = {
            'x-api-key': self.token,
            'anthropic-version': ANTHROPIC_VERSION,
            'anthropic-beta': ANTHROPIC_BETA,
        }
        rows = []
        for start, end in self._month_ranges(date_from, date_to):
            params = {
                'starting_at': '%sT00:00:00Z' % start,
                'ending_at': '%sT00:00:00Z' % (end + timedelta(days=1)),
                'time_bucket_width': '1d',
                'group_by[]': 'model',
                'limit': 1000,
            }
            while True:
                resp = requests.get(ANTHROPIC_URL, headers=headers, params=params, timeout=TIMEOUT)
                if resp.status_code >= 400:
                    raise UserError(_("Anthropic respondió %(code)s: %(msg)s",
                                      code=resp.status_code, msg=resp.text[:500]))
                payload = resp.json()
                for item in payload.get('data', []):
                    cents = float(((item.get('cost') or {}).get('amount')) or 0.0)
                    if not cents:
                        continue
                    usd_amount = cents / 100.0
                    day = fields.Date.to_date((item.get('starting_at') or '')[:10])
                    local, usd = self._to_company(usd_amount, 'USD', day)
                    rows.append({
                        'fuente_id': self.id, 'company_id': self.company_id.id, 'date': day,
                        'amount': local, 'amount_usd': usd, 'amount_source': usd_amount,
                        'detail': ((item.get('group') or {}).get('model')) or 'Anthropic',
                    })
                if not payload.get('has_more') or not payload.get('next_page'):
                    break
                params = dict(params, page=payload['next_page'])
        self._replace_rows(date_from, date_to, rows)
        self._mark('ok', date_from=date_from)

    # ------------------------------------------------------------------ WhatsApp
    def _wa_accounts(self):
        Account = self.env['whatsapp.account'].sudo()
        by_waba = {}
        for acc in Account.search([]):
            if acc.account_uid and (acc.token or self.token) and acc.account_uid not in by_waba:
                by_waba[acc.account_uid] = acc
        return by_waba

    def _wa_estimate(self, accounts, date_from, date_to):
        """Mensajes de plantilla enviados × tarifa por categoría."""
        prices = {'marketing': self.wa_price_marketing, 'utility': self.wa_price_utility,
                  'authentication': self.wa_price_authentication}
        Message = self.env['whatsapp.message'].sudo()
        groups = Message._read_group(
            [('message_type', '=', 'outbound'), ('wa_template_id', '!=', False),
             ('state', 'in', WA_SENT_STATES), ('wa_account_id', 'in', accounts.ids),
             ('create_date', '>=', datetime.combine(date_from, time.min)),
             ('create_date', '<=', datetime.combine(date_to, time.max))],
            ['create_date:day', 'wa_template_id'], ['__count'])
        totals = {}
        for day, template, count in groups:
            day = day.date() if isinstance(day, datetime) else fields.Date.to_date(day)
            category = template.template_type or 'marketing'
            key = (day, category)
            totals[key] = totals.get(key, 0) + count
        rows = []
        for (day, category), count in totals.items():
            usd_amount = count * prices.get(category, self.wa_price_marketing)
            local, usd = self._to_company(usd_amount, 'USD', day)
            rows.append({
                'fuente_id': self.id, 'company_id': self.company_id.id, 'date': day,
                'amount': local, 'amount_usd': usd, 'amount_source': usd_amount,
                'detail': category.capitalize(), 'volume': count, 'estimated': True,
            })
        return rows

    def _sync_whatsapp(self, date_from, date_to):
        by_waba = self._wa_accounts()
        version = self.api_version or 'v23.0'
        rows = []
        failed = self.env['whatsapp.account']
        errors = []
        start_ts = int(datetime.combine(date_from, time.min).timestamp())
        end_ts = int(datetime.combine(date_to + timedelta(days=1), time.min).timestamp())
        for waba, account in by_waba.items():
            token = self.token or account.token
            field = ('pricing_analytics.start(%s).end(%s).granularity(DAILY)'
                     '.dimensions(PRICING_CATEGORY)' % (start_ts, end_ts))
            try:
                payload = self._graph_get('%s/%s/%s' % (GRAPH, version, waba),
                                          {'fields': field, 'access_token': token})
            except Exception as exc:  # noqa: BLE001
                failed |= account
                errors.append('%s: %s' % (account.name, self._clean(str(exc))))
                continue
            points = []
            for block in (payload.get('pricing_analytics') or {}).get('data', []):
                points.extend(block.get('data_points') or [])
            got_cost = any('cost' in p for p in points)
            if points and not got_cost:
                failed |= account
                errors.append('%s: Meta no devuelve costos (se estima)' % account.name)
                continue
            for point in points:
                cost = float(point.get('cost') or 0.0)
                if not cost:
                    continue
                day = datetime.utcfromtimestamp(int(point.get('start'))).date()
                local, usd = self._to_company(cost, self.currency or 'USD', day)
                rows.append({
                    'fuente_id': self.id, 'company_id': self.company_id.id, 'date': day,
                    'amount': local, 'amount_usd': usd, 'amount_source': cost,
                    'detail': '%s · %s' % (account.name, (point.get('pricing_category') or '').capitalize()),
                    'volume': int(point.get('volume') or 0),
                })
        accounts_to_estimate = failed
        if not by_waba:
            accounts_to_estimate = self.env['whatsapp.account'].sudo().search([])
        if accounts_to_estimate:
            rows += self._wa_estimate(accounts_to_estimate, date_from, date_to)
        self._replace_rows(date_from, date_to, rows)
        state = 'estimated' if accounts_to_estimate else 'ok'
        self._mark(state, error='\n'.join(errors) or False, date_from=date_from)


class CristalTableroGasto(models.Model):
    _name = 'cristal.tablero.gasto'
    _description = 'Tablero — Gasto en vivo por día'
    _order = 'date desc, id desc'

    fuente_id = fields.Many2one('cristal.tablero.fuente', string="Conexión", required=True,
                                ondelete='cascade', index=True)
    code = fields.Selection(related='fuente_id.code', store=True)
    company_id = fields.Many2one('res.company', required=True, index=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    date = fields.Date(string="Día", required=True, index=True)
    amount = fields.Monetary(string="Monto", currency_field='currency_id')
    amount_usd = fields.Float(string="Monto US$", digits=(12, 2))
    amount_source = fields.Float(string="Monto en la moneda de la fuente", digits=(12, 2))
    detail = fields.Char(string="Detalle")
    ref = fields.Char(string="Referencia")
    volume = fields.Integer(string="Conversaciones / mensajes")
    clicks = fields.Integer(string="Clics")
    impressions = fields.Integer(string="Impresiones")
    estimated = fields.Boolean(string="Estimado")
