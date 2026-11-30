"""Informes automáticos del tablero.

- Semanal (lunes): cómo viene el mes, ventas de la semana, alertas y caja.
- Cierre mensual (día 1): estado de resultados completo del mes anterior, canales,
  marketing y evolución, con PDF adjunto.

Se mandan a los usuarios del grupo "Tablero de ganancia" como notificación de Odoo
(llega a la bandeja y, según la preferencia de cada uno, por correo).
"""
import base64
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import api, fields, models



def _money(value, symbol='$'):
    value = value or 0.0
    txt = '{:,.0f}'.format(abs(value)).replace(',', '.')
    return '%s%s %s' % ('-' if value < 0 else '', symbol, txt)


def _pct(value):
    return ('%.1f %%' % (value or 0.0)).replace('.', ',')


STYLE_TABLE = 'width:100%;border-collapse:collapse;font-size:13px;margin:6px 0 14px'
STYLE_TH = 'text-align:left;border-bottom:1px solid #ccc;padding:4px 6px;color:#555;font-weight:600'
STYLE_TD = 'padding:4px 6px;border-bottom:1px solid #eee'
STYLE_NUM = STYLE_TD + ';text-align:right;white-space:nowrap'
STYLE_TOTAL = 'padding:5px 6px;font-weight:700;border-top:1px solid #999;background:#f6f6f6'
STYLE_TOTAL_NUM = STYLE_TOTAL + ';text-align:right;white-space:nowrap'


class CristalTableroInforme(models.Model):
    _name = 'cristal.tablero.informe'
    _description = 'Tablero — Informe'
    _inherit = ['mail.thread']
    _order = 'date desc, id desc'

    name = fields.Char(string="Informe", required=True)
    kind = fields.Selection([('semanal', 'Semanal'), ('mensual', 'Cierre mensual')],
                            string="Tipo", required=True)
    date = fields.Date(string="Fecha", required=True, default=fields.Date.context_today)
    month = fields.Date(string="Mes")
    company_id = fields.Many2one('res.company', string="Empresa", required=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    ventas = fields.Monetary(string="Ventas")
    ganancia = fields.Monetary(string="Ganancia neta")
    body_html = fields.Html(string="Contenido", sanitize=False, readonly=True)
    pdf_id = fields.Many2one('ir.attachment', string="PDF", readonly=True)

    # ------------------------------------------------------------------ armado
    @api.model
    def _recipients(self):
        group = self.env.ref('cristal_tablero.group_cristal_tablero', raise_if_not_found=False)
        users = group.sudo().users.filtered(lambda u: u.active and not u.share) if group else self.env['res.users']
        return users.mapped('partner_id')

    @api.model
    def _pl_table(self, data, symbol):
        rows = []
        for line in data['lines']:
            if line['kind'] == 'head':
                rows.append(Markup('<tr><td colspan="4" style="%s;color:#777;font-size:11px;text-transform:uppercase;'
                                   'padding-top:10px">%s</td></tr>') % (STYLE_TD, line['label']))
                continue
            is_total = line['kind'] == 'total'
            td, num = (STYLE_TOTAL, STYLE_TOTAL_NUM) if is_total else (STYLE_TD, STYLE_NUM)
            label = ('+ ' if line.get('plus') else '') + line['label']
            if line.get('missing'):
                label += ' (incluye %s estimado)' % _money(line['missing'], symbol)
            if line.get('hint') and not is_total:
                label += ' · %s' % line['hint']
            rows.append(Markup('<tr><td style="%s">%s</td><td style="%s">%s</td><td style="%s">%s</td>'
                               '<td style="%s;color:#888">%s</td></tr>') % (
                td, label, num, _money(line['expected'], symbol), num, _pct(line['pct']),
                num, _money(line['prev'], symbol)))
        head = Markup('<tr><th style="%s">Concepto</th><th style="%s;text-align:right">Monto</th>'
                      '<th style="%s;text-align:right">%% ventas</th><th style="%s;text-align:right">%s</th></tr>') % (
            STYLE_TH, STYLE_TH, STYLE_TH, STYLE_TH, data['prev_month_label'])
        return Markup('<table style="%s">%s%s</table>') % (STYLE_TABLE, head, Markup('').join(rows))

    @api.model
    def _simple_table(self, headers, rows):
        head = Markup('').join(Markup('<th style="%s%s">%s</th>') % (
            STYLE_TH, ';text-align:right' if i else '', h) for i, h in enumerate(headers))
        body = []
        for row in rows:
            cells = Markup('').join(Markup('<td style="%s">%s</td>') % (STYLE_NUM if i else STYLE_TD, c)
                                    for i, c in enumerate(row))
            body.append(Markup('<tr>%s</tr>') % cells)
        return Markup('<table style="%s"><tr>%s</tr>%s</table>') % (STYLE_TABLE, head, Markup('').join(body))

    @api.model
    def _alerts_html(self, alerts):
        if not alerts:
            return Markup('<p style="color:#2e7d32">Sin alertas.</p>')
        colors = {'danger': '#c62828', 'warning': '#b45309', 'info': '#455a64'}
        items = Markup('').join(Markup('<li style="color:%s;margin-bottom:4px">%s</li>') % (
            colors.get(a['level'], '#333'), a['text']) for a in alerts)
        return Markup('<ul style="padding-left:18px">%s</ul>') % items

    @api.model
    def _build(self, company, kind, ref_date):
        T = self.env['cristal.tablero'].sudo()
        symbol = company.currency_id.symbol or '$'
        if kind == 'mensual':
            month_start = (ref_date.replace(day=1) - relativedelta(months=1))
        else:
            month_start = ref_date.replace(day=1) if ref_date.day > 1 else ref_date.replace(day=1) - relativedelta(months=1)
        month = month_start.strftime('%Y-%m')
        data = T.get_data(month=month, company_id=company.id)
        canales = T.get_canales(month=month, company_id=company.id)
        marketing = T.get_marketing(month=month, company_id=company.id)
        caja = T.get_caja(company_id=company.id)
        k = data['kpi']
        h2 = lambda text: Markup('<h3 style="margin:18px 0 6px;font-size:15px">%s</h3>') % text  # noqa: E731
        parts = []
        title = ('Cierre de %s' % data['month_label']) if kind == 'mensual' else (
            'Resumen semanal · %s al día %s' % (data['month_label'], data['day']))
        parts.append(Markup('<h2 style="margin:0 0 4px;font-size:18px">%s</h2>') % title)
        parts.append(Markup('<p style="color:#666;margin:0 0 12px">%s</p>') % company.name)
        neto_label = 'Ganancia neta' if kind == 'mensual' else 'Ganancia neta a hoy'
        neto_value = k['neto'] if kind == 'mensual' else k['neto_hoy']
        parts.append(self._simple_table(['Indicador', 'Valor'], [
            ['Ventas (sin IVA)', _money(k['ventas'], symbol)],
            ['Margen bruto', '%s · %s' % (_money(k['bruto'], symbol), _pct(k['bruto_pct']))],
            ['Margen de contribución', '%s · %s' % (_money(k['contrib'], symbol), _pct(k['contrib_pct']))],
            [neto_label, '%s · %s' % (_money(neto_value, symbol), _pct(k['neto_pct']))],
            ['En dólares', 'US$ %s' % '{:,.0f}'.format(k['neto_usd'] if kind == 'mensual' else k['neto_hoy_usd']).replace(',', '.')],
            ['Punto de equilibrio', _money(k['breakeven'], symbol)],
        ] + ([['Proyección de cierre', _money(k['neto_proj'], symbol)]] if data['is_current'] else [])))
        if kind == 'semanal':
            week_end = ref_date - timedelta(days=1)
            week_start = week_end - timedelta(days=6)
            prev_week_start = week_start - timedelta(days=7)
            daily_all = {d['date']: d['amount'] for d in data['daily']}
            semana = sum(v for d, v in daily_all.items() if str(week_start) <= d <= str(week_end))
            prev_sem = sum(v for d, v in daily_all.items() if str(prev_week_start) <= d < str(week_start))
            parts.append(Markup('<p>Ventas de la última semana: <b>%s</b>%s</p>') % (
                _money(semana, symbol),
                (' (semana anterior: %s)' % _money(prev_sem, symbol)) if prev_sem else ''))
        parts.append(h2('Alertas'))
        parts.append(self._alerts_html(data['alerts']))
        if kind == 'mensual':
            parts.append(h2('Estado de resultados'))
            parts.append(self._pl_table(data, symbol))
        parts.append(h2('Ventas por canal'))
        parts.append(self._simple_table(['Canal', 'Ventas', 'Margen', 'Margen %', 'Clientes'], [
            [c['label'], _money(c['ventas'], symbol), _money(c['margen'], symbol), _pct(c['margen_pct']),
             str(c['clientes'])] for c in canales['channels']]))
        cl = canales['clientes']
        parts.append(Markup('<p>Clientes activos: <b>%s</b> · nuevos: <b>%s</b> · en riesgo: <b>%s</b> · '
                            'volvieron a comprar del mes anterior: <b>%s</b></p>') % (
            cl['activos'], cl['nuevos'], cl['en_riesgo'], _pct(cl['retencion_pct'])))
        parts.append(h2('Marketing'))
        parts.append(self._simple_table(['Indicador', 'Valor'], [
            ['Pauta%s' % (' (en vivo)' if marketing['pauta_origen'] == 'vivo' else ' (contable)'),
             _money(marketing['pauta'], symbol)],
            ['Conversaciones', str(marketing['conversaciones'])],
            ['Costo por cliente nuevo', _money(marketing['cac'], symbol)],
            ['Ventas por cada peso de pauta', ('%.1f' % marketing['mer']).replace('.', ',')],
            ['WhatsApp%s' % (' (estimado)' if marketing['whatsapp']['estimado'] else ''),
             _money(marketing['whatsapp']['total'], symbol)],
            ['Claudio (IA)', 'US$ %.2f · %s respuestas' % (marketing['ia']['claudio_usd'], marketing['ia']['claudio_runs'])],
        ]))
        parts.append(h2('Caja'))
        parts.append(self._simple_table(['Indicador', 'Valor'], [
            ['Disponible', _money(caja['disponible'], symbol)],
            ['Cheques en cartera', _money(caja['cheques'], symbol)],
            ['A cobrar', _money(caja['total_cobrar'], symbol)],
            ['Vencido más de 60 días', _money(caja['vencido_90'], symbol)],
            ['A pagar', _money(caja['total_pagar'], symbol)],
            ['Meses de gastos fijos cubiertos', ('%.1f' % caja['meses_aire']).replace('.', ',')],
            ['Stock valorizado', _money(caja['stock']['valor'], symbol)],
            ['Productos sin stock que se venden', str(caja['stock']['quiebres_count'])],
        ]))
        if kind == 'mensual':
            evo = T.get_evolucion(company_id=company.id)
            parts.append(h2('Últimos 12 meses'))
            parts.append(self._simple_table(['Mes', 'Ventas', 'Margen bruto %', 'Ganancia neta', 'Neto %'], [
                [r['label'], _money(r['ventas'], symbol), _pct(r['bruto_pct']), _money(r['neto'], symbol),
                 _pct(r['neto_pct'])] for r in evo['rows']]))
        body = Markup('<div style="font-family:Arial,sans-serif;color:#222;max-width:760px">%s</div>') % \
            Markup('').join(parts)
        return {
            'name': title, 'kind': kind, 'date': ref_date, 'month': month_start,
            'company_id': company.id, 'ventas': k['ventas'], 'ganancia': neto_value, 'body_html': body,
        }

    @api.model
    def generate(self, kind, ref_date=None, company=None, notify=True):
        ref_date = fields.Date.to_date(ref_date) if ref_date else fields.Date.context_today(self)
        company = company or self.env.ref('base.main_company')
        vals = self.sudo()._build(company, kind, ref_date)
        informe = self.sudo().create(vals)
        if kind == 'mensual':
            pdf, _type = self.env['ir.actions.report'].sudo()._render_qweb_pdf(
                'cristal_tablero.action_report_informe', res_ids=informe.ids)
            attachment = self.env['ir.attachment'].sudo().create({
                'name': '%s.pdf' % informe.name, 'type': 'binary', 'datas': base64.b64encode(pdf),
                'res_model': informe._name, 'res_id': informe.id, 'mimetype': 'application/pdf',
            })
            informe.pdf_id = attachment
        if notify:
            partners = self._recipients()
            if partners:
                informe.message_notify(
                    partner_ids=partners.ids, subject=informe.name, body=informe.body_html,
                    attachment_ids=informe.pdf_id.ids, email_layout_xmlid='mail.mail_notification_light')
        return informe

    def action_regenerate(self):
        for rec in self:
            vals = rec._build(rec.company_id, rec.kind, rec.date)
            rec.write({k: v for k, v in vals.items() if k in ('name', 'ventas', 'ganancia', 'body_html')})
        return True

    def action_download_pdf(self):
        self.ensure_one()
        return self.env.ref('cristal_tablero.action_report_informe').report_action(self)

    @api.model
    def _cron_weekly(self):
        for company in self._report_companies():
            self.generate('semanal', company=company)

    @api.model
    def _cron_monthly(self):
        for company in self._report_companies():
            self.generate('mensual', company=company)

    @api.model
    def _report_companies(self):
        ids = self.env['ir.config_parameter'].sudo().get_param('cristal_tablero.report_company_ids', '')
        companies = self.env['res.company'].sudo().browse(
            [int(x) for x in ids.split(',') if x.strip().isdigit()]).exists()
        return companies or self.env.ref('base.main_company')
