"""Motor del tablero de ganancia.

Fuente principal: la contabilidad publicada (account.move.line). Las ventas de
mostrador también se facturan, así que no hace falta leer el punto de venta aparte.

Encima de la contabilidad se aplican dos ajustes, siempre informados por separado:
- Gastos en vivo (Meta Ads, Anthropic, WhatsApp): se suman en el mes en que se
  gastaron y se descuenta el renglón del resumen de tarjeta que los trae un mes tarde.
- Estimados: en el mes en curso, un gasto fijo que todavía no se cargó suma el
  promedio de los últimos 3 meses.
"""
import calendar
from datetime import date, datetime, time, timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError

PL_TYPES = ('income', 'income_other', 'expense', 'expense_direct_cost', 'expense_depreciation')
EXPENSE_TYPES = ('expense', 'expense_direct_cost', 'expense_depreciation')
INCOME_TYPES = ('income', 'income_other')
INCOME_SECTIONS = ('ventas', 'otros_ingresos')
SECTIONS = ('ventas', 'costo', 'variable', 'fijo', 'amortizacion', 'financiero', 'impuesto', 'otros_ingresos')
MESES = ['', 'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto',
         'septiembre', 'octubre', 'noviembre', 'diciembre']
MESES_CORTOS = ['', 'ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']
# Peso de cada día para proyectar ventas (lunes=0): sábado medio día, domingo cerrado.
DAY_WEIGHT = {0: 1.0, 1: 1.0, 2: 1.0, 3: 1.0, 4: 1.0, 5: 0.5, 6: 0.0}
HISTORY_MONTHS = 3
CHANNELS = [
    ('mayorista', 'Mayorista'),
    ('institucional', 'Institucional'),
    ('mostrador', 'Mostrador (local)'),
    ('web', 'Tienda web'),
    ('publico', 'Compras públicas'),
    ('cf', 'Consumidor final y otros'),
]
CHANNEL_LABEL = dict(CHANNELS)


def _as_date(value):
    if isinstance(value, datetime):
        return value.date()
    return fields.Date.to_date(value) if value else value


class CristalTablero(models.AbstractModel):
    _name = 'cristal.tablero'
    _description = 'Tablero de ganancia'

    # ================================================================== utilidades
    @api.model
    def _check_access(self):
        # Los informes automáticos llaman con sudo() desde el cron.
        if self.env.su:
            return
        if not self.env.user.has_group('cristal_tablero.group_cristal_tablero'):
            raise AccessError("No tenés permiso para ver el tablero de ganancia.")

    @api.model
    def _company(self, company_id=None):
        company = self.env.company
        if company_id:
            wanted = self.env['res.company'].browse(int(company_id)).exists()
            if wanted and (self.env.su or wanted in self.env.user.company_ids):
                company = wanted
        return company

    @api.model
    def _period(self, month):
        today = fields.Date.context_today(self)
        current = today.replace(day=1)
        try:
            year, mon = (month or '').split('-')
            start = min(date(int(year), int(mon), 1), current)
        except (ValueError, AttributeError):
            start = current
        end = start + relativedelta(months=1, days=-1)
        is_current = start <= today <= end
        cutoff = today if is_current else end
        return start, end, cutoff, is_current, today

    @api.model
    def _weights(self, start, end):
        total = 0.0
        day = start
        while day <= end:
            total += DAY_WEIGHT[day.weekday()]
            day += timedelta(days=1)
        return total

    @api.model
    def _usd_rate(self, company, day):
        usd = self.env.ref('base.USD', raise_if_not_found=False)
        if not usd or company.currency_id == usd:
            return 0.0
        return usd.sudo()._convert(1.0, company.currency_id, company, day, round=False)

    @api.model
    def _base(self, company):
        return [('parent_state', '=', 'posted'), ('company_id', '=', company.id)]

    @api.model
    def _account_map(self, company):
        """account_id → clave de rubro (id del rubro o 'sin_ingreso'/'sin_gasto')."""
        Account = self.env['account.account'].sudo().with_company(company)
        accounts = Account.search([('company_ids', 'in', company.id), ('account_type', 'in', PL_TYPES)])
        rubros = self.env['cristal.tablero.rubro'].sudo().search([])
        explicit = {}
        prefixes = []
        for rubro in rubros:
            for acc in rubro.account_ids:
                explicit[acc.id] = rubro
            for prefix in rubro._prefixes():
                prefixes.append((prefix, rubro))
        prefixes.sort(key=lambda p: -len(p[0]))
        mapping = {}
        for acc in accounts:
            rubro = explicit.get(acc.id)
            if not rubro:
                code = acc.code or ''
                rubro = next((r for p, r in prefixes if code.startswith(p)), None)
            if rubro:
                mapping[acc.id] = rubro.id
            else:
                mapping[acc.id] = 'sin_ingreso' if acc.account_type in INCOME_TYPES else 'sin_gasto'
        sections = {r.id: r.section for r in rubros}
        sections['sin_ingreso'] = 'otros_ingresos'
        sections['sin_gasto'] = 'fijo'
        return mapping, rubros, sections

    @api.model
    def _accounts_of(self, mapping, sections, section, rubro_ids=None):
        return [a for a, k in mapping.items()
                if sections.get(k) == section and (rubro_ids is None or k in rubro_ids)]

    # ================================================================== contabilidad + en vivo
    @api.model
    def _totals(self, company, mapping, date_from, date_to):
        """Saldo contable por clave de rubro y mes: {key: {inicio de mes: saldo}}."""
        totals, last_date = {}, {}
        if not mapping:
            return totals, last_date
        rows = self.env['account.move.line'].sudo()._read_group(
            self._base(company) + [('account_id', 'in', list(mapping)),
                                   ('date', '>=', date_from), ('date', '<=', date_to)],
            ['account_id', 'date:month'], ['balance:sum', 'date:max'])
        for account, month_start, balance, max_date in rows:
            key = mapping.get(account.id)
            month_start = _as_date(month_start)
            bucket = totals.setdefault(key, {})
            bucket[month_start] = bucket.get(month_start, 0.0) + (balance or 0.0)
            if max_date:
                prev = last_date.setdefault(key, {}).get(month_start)
                if not prev or max_date > prev:
                    last_date[key][month_start] = max_date
        return totals, last_date

    @api.model
    def _live(self, company, mapping, date_from, date_to):
        """Ajustes de las conexiones en vivo por mes y rubro.

        Devuelve {inicio de mes: {clave: {'add', 'remove', 'labels', 'estimated', 'fuente_ids'}}}.
        Un mes cuenta como cubierto por una conexión desde su fecha 'Datos desde'.
        """
        adj = {}
        Fuente = self.env['cristal.tablero.fuente'].sudo()
        fuentes = Fuente.search([('company_id', '=', company.id), ('history_from', '!=', False),
                                 ('state', 'in', ('ok', 'estimated', 'error'))])
        if not fuentes:
            return adj
        AML = self.env['account.move.line'].sudo()
        expense_accounts = [a for a in mapping]
        removed_ids = set()
        for fuente in fuentes:
            first = max(date_from, fuente.history_from)
            if first > date_to:
                continue
            # Meses completos cubiertos (el mes del 'Datos desde' cuenta si arranca el día 1).
            first_month = first.replace(day=1) if first.day == 1 else (first.replace(day=1) + relativedelta(months=1))
            if first_month > date_to:
                continue

            def slot(month, key):
                return adj.setdefault(month, {}).setdefault(key, {
                    'add': 0.0, 'remove': 0.0, 'labels': [], 'estimated': False, 'fuente_ids': []})

            if fuente.code == 'anthropic':
                # Costo real = membresías + lo usado por encima de los créditos que incluye la membresía.
                for month_start, real in self._anthropic_real(company, fuente, first_month, date_to).items():
                    s = slot(month_start, fuente.rubro_id.id)
                    s['add'] += real['amount']
                    if fuente.name not in s['labels']:
                        s['labels'].append(fuente.name)
                    if fuente.id not in s['fuente_ids']:
                        s['fuente_ids'].append(fuente.id)
                rows = []
            else:
                rows = self.env['cristal.tablero.gasto'].sudo()._read_group(
                    [('fuente_id', '=', fuente.id), ('date', '>=', first_month), ('date', '<=', date_to)],
                    ['date:month', 'estimated'], ['amount:sum'])
            for month_start, estimated, amount in rows:
                month_start = _as_date(month_start)
                s = slot(month_start, fuente.rubro_id.id)
                s['add'] += amount or 0.0
                s['estimated'] = s['estimated'] or bool(estimated)
                if fuente.name not in s['labels']:
                    s['labels'].append(fuente.name)
                if fuente.id not in s['fuente_ids']:
                    s['fuente_ids'].append(fuente.id)
            keywords = fuente._keywords()
            if not keywords or not expense_accounts:
                continue
            kw_domain = ['|'] * (len(keywords) - 1) + [('name', 'ilike', k) for k in keywords]
            lines = AML.search(
                self._base(company) + [('account_id', 'in', expense_accounts),
                                       ('account_id.account_type', 'in', EXPENSE_TYPES),
                                       ('date', '>=', first_month), ('date', '<=', date_to)] + kw_domain)
            # Un mismo renglón de la Visa se descuenta una sola vez aunque lo cubran varias
            # conexiones (por ejemplo, dos cuentas de Anthropic).
            for line in lines:
                if line.id in removed_ids:
                    continue
                removed_ids.add(line.id)
                s = slot(line.date.replace(day=1), mapping.get(line.account_id.id))
                s['remove'] += line.balance or 0.0
                if fuente.name not in s['labels']:
                    s['labels'].append(fuente.name)
        return adj

    @api.model
    def _anthropic_real(self, company, fuente, first_month, date_to):
        """Por mes: uso de la API (US$), créditos de la membresía y costo real en pesos.

        costo real (US$) = membresías del mes + max(0, uso − créditos incluidos)
        """
        rows = self.env['cristal.tablero.gasto'].sudo()._read_group(
            [('fuente_id', '=', fuente.id), ('date', '>=', first_month), ('date', '<=', date_to)],
            ['date:month'], ['amount_usd:sum'])
        usage = {_as_date(m): u or 0.0 for m, u in rows}
        out = {}
        month = first_month.replace(day=1)
        while month <= date_to:
            used = usage.get(month, 0.0)
            over = max(0.0, used - (fuente.monthly_credit_usd or 0.0))
            real_usd = (fuente.monthly_fee_usd or 0.0) + over
            end = min(month + relativedelta(months=1, days=-1), date_to)
            rate = self._usd_rate(company, end) or 1.0
            out[month] = {'usage_usd': used, 'over_usd': over, 'real_usd': real_usd,
                          'amount': real_usd * rate}
            month += relativedelta(months=1)
        return out

    @api.model
    def _apply_live(self, totals, adj):
        for month, keys in adj.items():
            for key, info in keys.items():
                bucket = totals.setdefault(key, {})
                bucket[month] = bucket.get(month, 0.0) + info['add'] - info['remove']
        return totals

    @api.model
    def _cascade(self, v):
        bruto = v['ventas'] - v['costo']
        contrib = bruto - v['variable']
        operativo = contrib - v['fijo']
        neto = operativo - v['amortizacion'] - v['financiero'] - v['impuesto'] + v['otros_ingresos']
        return {'bruto': bruto, 'contrib': contrib, 'operativo': operativo, 'neto': neto}

    @api.model
    def _section_values(self, totals, sections, month):
        values = {s: 0.0 for s in SECTIONS}
        for key, bucket in totals.items():
            section = sections.get(key)
            if not section:
                continue
            sign = -1.0 if section in INCOME_SECTIONS else 1.0
            values[section] += sign * bucket.get(month, 0.0)
        return values

    # ================================================================== Resultado
    @api.model
    def get_data(self, month=None, company_id=None):
        self._check_access()
        company = self._company(company_id)
        start, end, cutoff, is_current, today = self._period(month)
        days_in_month = calendar.monthrange(start.year, start.month)[1]
        prev_start = start - relativedelta(months=1)
        hist_start = start - relativedelta(months=HISTORY_MONTHS)

        mapping, rubros, sections = self._account_map(company)
        accounting, last_date = self._totals(company, mapping, hist_start, cutoff)
        adj = self._live(company, mapping, hist_start, cutoff)
        totals = {k: dict(v) for k, v in accounting.items()}
        self._apply_live(totals, adj)
        accounts_of = {}
        for acc_id, key in mapping.items():
            accounts_of.setdefault(key, []).append(acc_id)

        def build_row(key, name, section, estimate):
            sign = -1.0 if section in INCOME_SECTIONS else 1.0
            bucket = totals.get(key, {})
            amount = sign * bucket.get(start, 0.0)
            prev = sign * bucket.get(prev_start, 0.0)
            live = adj.get(start, {}).get(key)
            missing = average = 0.0
            if estimate and is_current and not (live and (live['add'] or live['remove'])):
                history = [sign * bucket.get(start - relativedelta(months=i), 0.0)
                           for i in range(1, HISTORY_MONTHS + 1)]
                history = [h for h in history if abs(h) > 0.005]
                if len(history) >= 2:
                    average = sum(history) / len(history)
                    gap = average - amount
                    if average > 0 and gap > average * 0.05:
                        missing = gap
            hint = ''
            if live:
                parts = []
                if live['add']:
                    parts.append('%s en vivo%s' % (' + '.join(live['labels']),
                                                   ' (estimado)' if live['estimated'] else ''))
                if live['remove']:
                    parts.append('sin el resumen de tarjeta de otro mes')
                hint = ' · '.join(parts)
            last = (last_date.get(key) or {}).get(start)
            return {
                'key': str(key), 'label': name, 'section': section,
                'amount': amount, 'missing': missing, 'expected': amount + missing,
                'prev': prev, 'average': average, 'estimate': bool(estimate),
                'live': bool(live and live['add']), 'live_amount': live['add'] if live else 0.0,
                'live_removed': live['remove'] if live else 0.0,
                'fuente_ids': live['fuente_ids'] if live else [],
                'hint': hint,
                'last_date': fields.Date.to_string(last) if last else False,
                'account_ids': accounts_of.get(key, []),
            }

        rubro_rows = [build_row(r.id, r.name, r.section, r.estimate) for r in rubros]
        for key, label in (('sin_ingreso', 'Ingresos sin clasificar'), ('sin_gasto', 'Gastos sin clasificar')):
            if totals.get(key):
                rubro_rows.append(build_row(key, label, sections[key], False))

        def section_rows(section):
            return [r for r in rubro_rows if r['section'] == section
                    and (abs(r['amount']) > 0.005 or abs(r['missing']) > 0.005 or abs(r['prev']) > 0.005)]

        def total(section, field='expected'):
            return sum(r[field] for r in rubro_rows if r['section'] == section)

        S = {s: total(s) for s in SECTIONS}
        P = {s: total(s, 'prev') for s in SECTIONS}
        M = {s: total(s, 'missing') for s in SECTIONS}
        C, PC = self._cascade(S), self._cascade(P)
        ventas = S['ventas']
        missing_total = sum(M.values()) - M['ventas'] - M['otros_ingresos']

        def pct(value, base_value=None):
            base_value = ventas if base_value is None else base_value
            return round(100.0 * value / base_value, 1) if base_value else 0.0

        lines = []

        def add_rows(section, plus=False):
            for r in section_rows(section):
                lines.append(dict(r, kind='row', pct=pct(r['expected']), plus=plus))

        def add_total(label, value, prev, key, hint='', account_ids=None):
            lines.append({'kind': 'total', 'key': key, 'label': label, 'amount': value, 'expected': value,
                          'missing': 0.0, 'prev': prev, 'pct': pct(value), 'hint': hint,
                          'account_ids': account_ids or [], 'fuente_ids': []})

        def add_head(label):
            lines.append({'kind': 'head', 'key': 'h_' + label, 'label': label})

        ventas_rows = section_rows('ventas')
        if len(ventas_rows) > 1:
            add_head('Ventas')
            add_rows('ventas')
        add_total('Ventas netas (sin IVA)', ventas, P['ventas'], 't_ventas',
                  account_ids=[a for r in ventas_rows for a in r['account_ids']])
        add_head('Menos: costo de la mercadería')
        add_rows('costo')
        add_total('Margen bruto', C['bruto'], PC['bruto'], 't_bruto', 'Ventas menos lo que costó la mercadería')
        add_head('Menos: costos variables')
        add_rows('variable')
        add_total('Margen de contribución', C['contrib'], PC['contrib'], 't_contrib',
                  'Lo que queda para pagar los gastos fijos')
        add_head('Menos: gastos fijos')
        add_rows('fijo')
        add_total('Resultado operativo', C['operativo'], PC['operativo'], 't_operativo')
        add_head('Amortizaciones, financieros y otros')
        add_rows('amortizacion')
        add_rows('financiero')
        add_rows('impuesto')
        add_rows('otros_ingresos', plus=True)
        add_total('Ganancia neta del mes', C['neto'], PC['neto'], 't_neto',
                  'Incluye gastos fijos estimados' if missing_total > 0.005 else '')

        # --- ventas por día (para el gráfico y para comparar al mismo día del mes anterior)
        ventas_accounts = self._accounts_of(mapping, sections, 'ventas')
        by_day = {}
        if ventas_accounts:
            rows = self.env['account.move.line'].sudo()._read_group(
                self._base(company) + [('account_id', 'in', ventas_accounts),
                                       ('date', '>=', prev_start), ('date', '<=', cutoff)],
                ['date:day'], ['balance:sum'])
            for day, balance in rows:
                by_day[_as_date(day)] = -(balance or 0.0)
        daily = []
        day = start
        while day <= cutoff:
            daily.append({'day': day.day, 'date': fields.Date.to_string(day),
                          'amount': by_day.get(day, 0.0), 'weekday': day.weekday()})
            day += timedelta(days=1)
        max_daily = max([d['amount'] for d in daily] + [0.0])
        for d in daily:
            d['pct'] = round(100.0 * d['amount'] / max_daily, 1) if max_daily > 0 else 0.0
        prev_days = calendar.monthrange(prev_start.year, prev_start.month)[1]
        prev_same_day_end = prev_start + timedelta(days=min(cutoff.day, prev_days) - 1)
        prev_to_date = sum(v for d, v in by_day.items() if prev_start <= d <= prev_same_day_end)
        ventas_hoy = by_day.get(today, 0.0) if is_current else 0.0

        # --- ganancia a hoy, proyección y punto de equilibrio
        fixed_month = S['fijo'] + S['amortizacion']
        frac = (cutoff.day / days_in_month) if is_current else 1.0
        neto_hoy = C['contrib'] - fixed_month * frac - S['financiero'] - S['impuesto'] + S['otros_ingresos']
        elapsed = self._weights(start, cutoff)
        whole = self._weights(start, end)
        factor = (whole / elapsed) if (is_current and elapsed > 0) else 1.0
        ventas_proj = ventas * factor
        neto_proj = (C['contrib'] * factor - fixed_month - S['financiero'] * factor
                     - S['impuesto'] + S['otros_ingresos'])
        ratio = (C['contrib'] / ventas) if ventas > 0 else 0.0
        breakeven = ((fixed_month + S['financiero']) / ratio) if ratio > 0 else 0.0
        breakeven_day = False
        if breakeven > 0:
            running = 0.0
            for d in daily:
                running += d['amount']
                if running >= breakeven:
                    breakeven_day = d['day']
                    break

        # --- pedidos confirmados sin facturar
        so_rows = self.env['sale.order'].sudo()._read_group(
            [('company_id', '=', company.id), ('state', '=', 'sale'), ('invoice_status', '=', 'to invoice'),
             ('date_order', '>=', datetime.combine(start, time.min)),
             ('date_order', '<=', datetime.combine(cutoff, time.max))],
            [], ['amount_untaxed:sum', '__count'])
        pending_amount, pending_count = (so_rows[0] if so_rows else (0.0, 0))

        usd_rate = self._usd_rate(company, cutoff)
        estimated = [{'label': r['label'], 'amount': r['amount'], 'missing': r['missing'],
                      'average': r['average']} for r in rubro_rows if r['missing'] > 0.005]
        all_last = [r['last_date'] for r in rubro_rows if r['last_date'] and r['section'] not in ('ventas', 'costo')]

        kpi = {
            'ventas': ventas, 'ventas_hoy': ventas_hoy, 'ventas_prev': P['ventas'],
            'ventas_prev_to_date': prev_to_date,
            'ventas_vs_prev_pct': pct(ventas - prev_to_date, prev_to_date) if prev_to_date else 0.0,
            'bruto': C['bruto'], 'bruto_pct': pct(C['bruto']),
            'bruto_prev_pct': pct(PC['bruto'], P['ventas']),
            'contrib': C['contrib'], 'contrib_pct': pct(C['contrib']),
            'fijos': fixed_month,
            'neto': C['neto'], 'neto_pct': pct(C['neto']), 'neto_prev': PC['neto'],
            'neto_hoy': neto_hoy, 'neto_hoy_pct': pct(neto_hoy),
            'ventas_proj': ventas_proj, 'neto_proj': neto_proj,
            'missing': missing_total,
            'breakeven': breakeven,
            'breakeven_pct': min(100.0, pct(ventas, breakeven)) if breakeven > 0 else 0.0,
            'breakeven_day': breakeven_day,
            'pending_amount': pending_amount or 0.0, 'pending_count': pending_count or 0,
            'usd_rate': usd_rate,
            'neto_usd': (C['neto'] / usd_rate) if usd_rate else 0.0,
            'neto_hoy_usd': (neto_hoy / usd_rate) if usd_rate else 0.0,
            'ventas_usd': (ventas / usd_rate) if usd_rate else 0.0,
        }

        # --- historia de 3 meses para alertas (margen bruto)
        hist_bruto = []
        for i in range(1, HISTORY_MONTHS + 1):
            m = start - relativedelta(months=i)
            v = self._section_values(totals, sections, m)
            if v['ventas'] > 0:
                hist_bruto.append(100.0 * (v['ventas'] - v['costo']) / v['ventas'])
        pauta_row = next((r for r in rubro_rows if r['section'] == 'variable'
                          and self.env.ref('cristal_tablero.rubro_publicidad', raise_if_not_found=False)
                          and r['key'] == str(self.env.ref('cristal_tablero.rubro_publicidad').id)), None)
        pauta = pauta_row['expected'] if pauta_row else 0.0

        objetivo = self.env['cristal.tablero.objetivo'].sudo().search(
            [('company_id', '=', company.id), ('month', '=', start)], limit=1)
        goal = False
        if objetivo:
            base_ventas = ventas_proj if is_current else ventas
            base_neto = neto_proj if is_current else C['neto']
            goal = {
                'id': objetivo.id,
                'ventas': objetivo.ventas, 'ventas_pct': pct(base_ventas, objetivo.ventas) if objetivo.ventas else 0.0,
                'ventas_base': base_ventas,
                'ganancia': objetivo.ganancia, 'ganancia_base': base_neto,
                'margen_bruto_pct': objetivo.margen_bruto_pct,
                'pauta_max': objetivo.pauta_max, 'pauta': pauta,
                'pauta_pct': pct(pauta, objetivo.pauta_max) if objetivo.pauta_max else 0.0,
                'clientes_nuevos': objetivo.clientes_nuevos,
            }

        alerts = self._alerts(company, kpi, hist_bruto, estimated, is_current, cutoff, goal, pauta)
        next_start = start + relativedelta(months=1)
        fuentes = self.env['cristal.tablero.fuente'].sudo().search([('company_id', '=', company.id)])
        return {
            'company_id': company.id, 'company_name': company.name,
            'companies': [{'id': c.id, 'name': c.name} for c in self.env.user.company_ids],
            'currency_symbol': company.currency_id.symbol or '$',
            'month': start.strftime('%Y-%m'),
            'month_label': '%s %s' % (MESES[start.month].capitalize(), start.year),
            'prev_month': prev_start.strftime('%Y-%m'),
            'prev_month_label': MESES[prev_start.month].capitalize(),
            'next_month': next_start.strftime('%Y-%m') if next_start <= today else False,
            'is_current': is_current,
            'date_from': fields.Date.to_string(start), 'date_to': fields.Date.to_string(cutoff),
            'day': cutoff.day, 'days_in_month': days_in_month,
            'lines': lines, 'daily': daily, 'estimated': estimated,
            'last_expense_date': max(all_last) if all_last else False,
            'kpi': kpi, 'goal': goal, 'alerts': alerts,
            'fuentes': [{'id': f.id, 'name': f.name, 'state': f.state,
                         'last_sync': fields.Datetime.to_string(f.last_sync) if f.last_sync else False}
                        for f in fuentes],
        }

    @api.model
    def _alerts(self, company, kpi, hist_bruto, estimated, is_current, cutoff, goal, pauta):
        alerts = []
        money = lambda v: ('-' if v < 0 else '') + '$ ' + '{:,.0f}'.format(abs(v)).replace(',', '.')  # noqa: E731
        if hist_bruto and kpi['ventas'] > 0:
            avg = sum(hist_bruto) / len(hist_bruto)
            if kpi['bruto_pct'] < avg - 3:
                alerts.append({'level': 'danger', 'text': 'El margen bruto está en %.1f %%, %.1f puntos por debajo '
                               'del promedio de los últimos 3 meses (%.1f %%). Revisar precios y costos.'
                               % (kpi['bruto_pct'], avg - kpi['bruto_pct'], avg)})
        if is_current and kpi['neto_proj'] < 0:
            alerts.append({'level': 'danger', 'text': 'Al ritmo actual el mes cierra con pérdida: %s.'
                           % money(kpi['neto_proj'])})
        if is_current and kpi['breakeven'] > 0 and not kpi['breakeven_day'] and kpi['ventas_proj'] < kpi['breakeven']:
            alerts.append({'level': 'warning', 'text': 'Con la venta proyectada (%s) no se llega al punto de '
                           'equilibrio (%s).' % (money(kpi['ventas_proj']), money(kpi['breakeven']))})
        if is_current and estimated and cutoff.day >= 10:
            alerts.append({'level': 'warning', 'text': 'Ya pasó el día 10 y faltan cargar gastos fijos: %s.'
                           % ', '.join(e['label'] for e in estimated)})
        if goal and goal['pauta_max'] and pauta > goal['pauta_max']:
            alerts.append({'level': 'danger', 'text': 'La pauta del mes (%s) ya pasó el presupuesto (%s).'
                           % (money(pauta), money(goal['pauta_max']))})
        elif goal and goal['pauta_max'] and is_current:
            days = calendar.monthrange(cutoff.year, cutoff.month)[1]
            pace = pauta / cutoff.day * days if cutoff.day else 0.0
            if pace > goal['pauta_max'] * 1.05:
                alerts.append({'level': 'warning', 'text': 'Al ritmo de hoy la pauta cierra en %s, arriba del '
                               'presupuesto de %s.' % (money(pace), money(goal['pauta_max']))})
        if goal and goal['ventas'] and is_current and goal['ventas_pct'] < 90:
            alerts.append({'level': 'warning', 'text': 'La venta proyectada llega al %.0f %% del objetivo del mes.'
                           % goal['ventas_pct']})
        for fuente in self.env['cristal.tablero.fuente'].sudo().search(
                [('company_id', '=', company.id), ('state', '=', 'error')]):
            alerts.append({'level': 'info', 'text': 'La conexión %s tiene un error: %s'
                           % (fuente.name, (fuente.last_error or '')[:160])})
        return alerts

    # ================================================================== Canales y clientes
    @api.model
    def _invoice_lines(self, company, mapping, sections, date_from, date_to, groupby):
        """Venta y costo de mercadería de facturas de cliente, agrupados."""
        AML = self.env['account.move.line'].sudo()
        ventas_acc = self._accounts_of(mapping, sections, 'ventas')
        costo_acc = self._accounts_of(mapping, sections, 'costo')
        dom = self._base(company) + [('move_id.move_type', 'in', ('out_invoice', 'out_refund')),
                                     ('date', '>=', date_from), ('date', '<=', date_to)]
        sales = AML._read_group(dom + [('account_id', 'in', ventas_acc)], groupby, ['balance:sum']) if ventas_acc else []
        costs = AML._read_group(dom + [('account_id', 'in', costo_acc)], groupby, ['balance:sum']) if costo_acc else []
        out = {}
        for *keys, balance in sales:
            k = tuple(keys) if len(keys) > 1 else keys[0]
            out.setdefault(k, [0.0, 0.0])[0] += -(balance or 0.0)
        for *keys, balance in costs:
            k = tuple(keys) if len(keys) > 1 else keys[0]
            out.setdefault(k, [0.0, 0.0])[1] += balance or 0.0
        return out

    @api.model
    def _channel_of(self, move, teams):
        partner = move.commercial_partner_id
        if ('pos_order_ids' in move._fields and move.pos_order_ids) or (teams.get('pos') and move.team_id.id == teams['pos']):
            return 'mostrador'
        if (teams.get('web') and move.team_id.id == teams['web']) or \
                ('website_id' in move._fields and move.website_id):
            return 'web'
        if 'inst_is' in partner._fields and partner.inst_is:
            return 'institucional'
        if teams.get('publico') and move.team_id.id == teams['publico']:
            return 'publico'
        if (teams.get('mayorista') and move.team_id.id == teams['mayorista']) or \
                ('cristal_wholesale_buyer' in partner._fields and partner.cristal_wholesale_buyer):
            return 'mayorista'
        return 'cf'

    @api.model
    def _teams(self):
        Team = self.env['crm.team'].sudo().with_context(active_test=False)
        out = {}
        for key, name in (('pos', 'Punto de venta'), ('web', 'Sitio web'),
                          ('mayorista', 'Cristal Mayorista'), ('publico', 'Compras Públicas')):
            team = Team.search([('name', '=', name)], limit=1)
            if team:
                out[key] = team.id
        return out

    @api.model
    def _generic_partner_ids(self):
        return set(self.env['res.partner'].sudo().with_context(active_test=False).search(
            [('name', 'ilike', 'consumidor final')]).ids)

    @api.model
    def _customer_stats(self, company, start, cutoff, by_move):
        """Clientes activos, nuevos, recurrentes y en riesgo del período."""
        generic = self._generic_partner_ids()
        Move = self.env['account.move'].sudo()
        active = {}
        for move, (sale, cost) in by_move.items():
            pid = move.commercial_partner_id.id
            if pid in generic or not pid:
                continue
            a = active.setdefault(pid, [0.0, 0.0])
            a[0] += sale
            a[1] += cost
        base = [('company_id', '=', company.id), ('state', '=', 'posted'), ('move_type', '=', 'out_invoice')]
        first = dict(Move._read_group(base + [('commercial_partner_id', 'in', list(active))],
                                      ['commercial_partner_id'], ['invoice_date:min']))
        first = {p.id: d for p, d in first.items()}
        new_ids = {pid for pid, d in first.items() if d and d >= start}
        prev_from = start - relativedelta(months=HISTORY_MONTHS)
        prev_rows = Move._read_group(base + [('invoice_date', '>=', prev_from), ('invoice_date', '<', start)],
                                     ['commercial_partner_id'], [])
        prev_ids = {p.id for (p,) in prev_rows} - generic
        last_month_rows = Move._read_group(
            base + [('invoice_date', '>=', start - relativedelta(months=1)), ('invoice_date', '<', start)],
            ['commercial_partner_id'], [])
        last_month_ids = {p.id for (p,) in last_month_rows} - generic
        last_buy = {p.id: d for p, d in Move._read_group(
            base + [('commercial_partner_id', 'in', list(prev_ids))], ['commercial_partner_id'],
            ['invoice_date:max'])}
        lost_ids = {pid for pid in prev_ids
                    if pid not in active and last_buy.get(pid) and last_buy[pid] < cutoff - timedelta(days=60)}
        retained = len(last_month_ids & set(active))
        return {
            'active': active, 'new_ids': new_ids, 'lost_ids': lost_ids,
            'retention_pct': round(100.0 * retained / len(last_month_ids), 1) if last_month_ids else 0.0,
            'last_month_count': len(last_month_ids),
        }

    @api.model
    def get_canales(self, month=None, company_id=None):
        self._check_access()
        company = self._company(company_id)
        start, end, cutoff, is_current, today = self._period(month)
        prev_start = start - relativedelta(months=1)
        prev_end = start - timedelta(days=1)
        mapping, rubros, sections = self._account_map(company)
        teams = self._teams()

        by_move = self._invoice_lines(company, mapping, sections, start, cutoff, ['move_id'])
        prev_move = self._invoice_lines(company, mapping, sections, prev_start, prev_end, ['move_id'])

        def per_channel(data):
            out = {}
            for move, (sale, cost) in data.items():
                ch = self._channel_of(move, teams)
                c = out.setdefault(ch, {'ventas': 0.0, 'costo': 0.0, 'facturas': 0, 'clientes': set()})
                c['ventas'] += sale
                c['costo'] += cost
                if move.move_type == 'out_invoice':
                    c['facturas'] += 1
                c['clientes'].add(move.commercial_partner_id.id)
            return out

        cur, prev = per_channel(by_move), per_channel(prev_move)
        total_sales = sum(c['ventas'] for c in cur.values()) or 0.0
        generic = self._generic_partner_ids()
        channels = []
        for code, label in CHANNELS:
            c = cur.get(code)
            p = prev.get(code)
            if not c and not p:
                continue
            c = c or {'ventas': 0.0, 'costo': 0.0, 'facturas': 0, 'clientes': set()}
            margen = c['ventas'] - c['costo']
            channels.append({
                'code': code, 'label': label, 'ventas': c['ventas'], 'costo': c['costo'], 'margen': margen,
                'margen_pct': round(100.0 * margen / c['ventas'], 1) if c['ventas'] else 0.0,
                'share': round(100.0 * c['ventas'] / total_sales, 1) if total_sales else 0.0,
                'facturas': c['facturas'],
                'clientes': len(c['clientes'] - generic),
                'ticket': c['ventas'] / c['facturas'] if c['facturas'] else 0.0,
                'prev_ventas': p['ventas'] if p else 0.0,
            })

        stats = self._customer_stats(company, start, cutoff, by_move)
        active = stats['active']
        new_sales = sum(active[p][0] for p in stats['new_ids'] if p in active)

        # Valor de un cliente: margen bruto de 12 meses por cliente activo en ese período.
        year_from = start - relativedelta(months=11)
        year = self._invoice_lines(company, mapping, sections, year_from, cutoff, ['partner_id'])
        year_clients = {p.id: v for p, v in year.items() if p.id not in generic}
        year_margin = sum(v[0] - v[1] for v in year_clients.values())
        ltv = year_margin / len(year_clients) if year_clients else 0.0

        Partner = self.env['res.partner'].sudo()
        top = sorted(active.items(), key=lambda kv: -kv[1][0])[:12]
        top_clients = []
        for pid, (sale, cost) in top:
            partner = Partner.browse(pid)
            top_clients.append({'id': pid, 'name': partner.display_name, 'ventas': sale,
                                'margen': sale - cost,
                                'margen_pct': round(100.0 * (sale - cost) / sale, 1) if sale else 0.0,
                                'nuevo': pid in stats['new_ids']})

        products = self._invoice_lines(company, mapping, sections, start, cutoff, ['product_id'])
        top_products = []
        for product, (sale, cost) in sorted(products.items(), key=lambda kv: -kv[1][0])[:15]:
            if not product:
                continue
            top_products.append({'id': product.id, 'name': product.display_name, 'ventas': sale,
                                 'margen': sale - cost,
                                 'margen_pct': round(100.0 * (sale - cost) / sale, 1) if sale else 0.0})
        low_margin = sorted([p for p in (
            {'id': prod.id, 'name': prod.display_name, 'ventas': s, 'margen': s - c,
             'margen_pct': round(100.0 * (s - c) / s, 1) if s else 0.0}
            for prod, (s, c) in products.items() if prod and s > 0) if p['ventas'] >= 20000],
            key=lambda p: p['margen_pct'])[:10]

        n_active = len(active)
        clientes = {
            'activos': n_active,
            'nuevos': len(stats['new_ids']),
            'recurrentes': n_active - len(stats['new_ids']),
            'en_riesgo': len(stats['lost_ids']),
            'retencion_pct': stats['retention_pct'],
            'mes_anterior': stats['last_month_count'],
            'ventas_nuevos': new_sales,
            'ticket_cliente': (sum(v[0] for v in active.values()) / n_active) if n_active else 0.0,
            'ltv': ltv,
            'clientes_12m': len(year_clients),
        }
        lost = Partner.browse(sorted(stats['lost_ids'])[:200])
        last_buy = {}
        if lost:
            for p, d, amount in self.env['account.move'].sudo()._read_group(
                    [('company_id', '=', company.id), ('state', '=', 'posted'), ('move_type', '=', 'out_invoice'),
                     ('commercial_partner_id', 'in', lost.ids)],
                    ['commercial_partner_id'], ['invoice_date:max', 'amount_untaxed_signed:sum']):
                last_buy[p.id] = (d, amount)
        en_riesgo = sorted([{'id': p.id, 'name': p.display_name,
                             'ultima': fields.Date.to_string(last_buy.get(p.id, (False, 0))[0]) if last_buy.get(p.id) else False,
                             'historico': last_buy.get(p.id, (False, 0.0))[1]} for p in lost],
                           key=lambda r: -(r['historico'] or 0.0))[:15]
        return {'channels': channels, 'clientes': clientes, 'top_clients': top_clients,
                'top_products': top_products, 'low_margin': low_margin, 'en_riesgo': en_riesgo,
                'total_ventas': total_sales}

    # ================================================================== Marketing
    @api.model
    def get_marketing(self, month=None, company_id=None):
        self._check_access()
        company = self._company(company_id)
        start, end, cutoff, is_current, today = self._period(month)
        mapping, rubros, sections = self._account_map(company)
        Gasto = self.env['cristal.tablero.gasto'].sudo()
        Fuente = self.env['cristal.tablero.fuente'].sudo()
        usd_rate = self._usd_rate(company, cutoff)

        def fuente(code):
            return Fuente.search([('company_id', '=', company.id), ('code', '=', code)], limit=1)

        def covered(f):
            return bool(f and f.history_from and f.history_from <= start)

        meta = fuente('meta_ads')
        campaigns, pauta, conversaciones, clicks = [], 0.0, 0, 0
        pauta_origen = 'contable'
        if covered(meta):
            pauta_origen = 'vivo'
            rows = Gasto._read_group([('fuente_id', '=', meta.id), ('date', '>=', start), ('date', '<=', cutoff)],
                                     ['detail'], ['amount:sum', 'amount_usd:sum', 'volume:sum', 'clicks:sum'])
            for detail, amount, amount_usd, volume, clk in sorted(rows, key=lambda r: -(r[1] or 0)):
                pauta += amount or 0.0
                conversaciones += volume or 0
                clicks += clk or 0
                campaigns.append({'name': detail or 'Sin nombre', 'gasto': amount or 0.0,
                                  'gasto_usd': amount_usd or 0.0, 'conversaciones': volume or 0,
                                  'clics': clk or 0,
                                  'costo_conv': (amount / volume) if volume else 0.0})
        else:
            rubro = self.env.ref('cristal_tablero.rubro_publicidad', raise_if_not_found=False)
            accs = [a for a, k in mapping.items() if rubro and k == rubro.id]
            if accs:
                rows = self.env['account.move.line'].sudo()._read_group(
                    self._base(company) + [('account_id', 'in', accs), ('date', '>=', start), ('date', '<=', cutoff)],
                    [], ['balance:sum'])
                pauta = rows[0][0] or 0.0 if rows else 0.0

        by_move = self._invoice_lines(company, mapping, sections, start, cutoff, ['move_id'])
        stats = self._customer_stats(company, start, cutoff, by_move)
        ventas = sum(v[0] for v in by_move.values())
        margen = sum(v[0] - v[1] for v in by_move.values())
        nuevos = len(stats['new_ids'])
        ventas_nuevos = sum(stats['active'][p][0] for p in stats['new_ids'] if p in stats['active'])
        margen_nuevos = sum(stats['active'][p][0] - stats['active'][p][1]
                            for p in stats['new_ids'] if p in stats['active'])
        n_active = len(stats['active'])
        margen_por_cliente = (margen / n_active) if n_active else 0.0
        cac = (pauta / nuevos) if nuevos else 0.0

        # --- inteligencia artificial
        ia = {'claudio_usd': 0.0, 'claudio_runs': 0, 'anthropic_usd': 0.0, 'anthropic_vivo': False}
        if 'cristal.agent.run' in self.env:
            rows = self.env['cristal.agent.run'].sudo()._read_group(
                [('create_date', '>=', datetime.combine(start, time.min)),
                 ('create_date', '<=', datetime.combine(cutoff, time.max))], [], ['cost_usd:sum', '__count'])
            if rows:
                ia['claudio_usd'], ia['claudio_runs'] = rows[0][0] or 0.0, rows[0][1] or 0
        # Puede haber varias cuentas de Anthropic conectadas (por ejemplo, la de Joaco y la de Sergio).
        anths = Fuente.search([('company_id', '=', company.id), ('code', '=', 'anthropic')])
        anth = anths[:1]
        ia['anthropic_cuentas'] = []
        for acc in anths.filtered(covered):
            rows = Gasto._read_group([('fuente_id', '=', acc.id), ('date', '>=', start), ('date', '<=', cutoff)],
                                     [], ['amount_usd:sum'])
            used = rows[0][0] or 0.0 if rows else 0.0
            real = self._anthropic_real(company, acc, start, cutoff).get(start, {})
            ia['anthropic_vivo'] = True
            ia['anthropic_usd'] += used
            ia['anthropic_real_usd'] = ia.get('anthropic_real_usd', 0.0) + real.get('real_usd', 0.0)
            ia['anthropic_over_usd'] = ia.get('anthropic_over_usd', 0.0) + real.get('over_usd', 0.0)
            ia['anthropic_fee_usd'] = ia.get('anthropic_fee_usd', 0.0) + (acc.monthly_fee_usd or 0.0)
            ia['anthropic_credit_usd'] = ia.get('anthropic_credit_usd', 0.0) + (acc.monthly_credit_usd or 0.0)
            ia['anthropic_cuentas'].append({'name': acc.name, 'uso': used, 'real': real.get('real_usd', 0.0)})
        pedidos = self.env['sale.order'].sudo().search_count(
            [('company_id', '=', company.id), ('state', '=', 'sale'),
             ('date_order', '>=', datetime.combine(start, time.min)),
             ('date_order', '<=', datetime.combine(cutoff, time.max))])
        ia_usd = ia.get('anthropic_real_usd', 0.0) if ia['anthropic_vivo'] else ia['claudio_usd']
        ia['pedidos'] = pedidos
        ia['por_pedido_usd'] = (ia_usd / pedidos) if pedidos else 0.0
        ia['por_respuesta_usd'] = (ia['claudio_usd'] / ia['claudio_runs']) if ia['claudio_runs'] else 0.0

        # --- WhatsApp
        wa = fuente('whatsapp')
        whatsapp = {'total': 0.0, 'total_usd': 0.0, 'mensajes': 0, 'estimado': False, 'detalle': []}
        if wa:
            rows = Gasto._read_group([('fuente_id', '=', wa.id), ('date', '>=', start), ('date', '<=', cutoff)],
                                     ['detail', 'estimated'], ['amount:sum', 'amount_usd:sum', 'volume:sum'])
            for detail, est, amount, amount_usd, volume in sorted(rows, key=lambda r: -(r[2] or 0)):
                whatsapp['total'] += amount or 0.0
                whatsapp['total_usd'] += amount_usd or 0.0
                whatsapp['mensajes'] += volume or 0
                whatsapp['estimado'] = whatsapp['estimado'] or bool(est)
                whatsapp['detalle'].append({'name': detail, 'gasto': amount or 0.0, 'mensajes': volume or 0})

        costo_adq = pauta + whatsapp['total']
        return {
            'pauta': pauta, 'pauta_origen': pauta_origen, 'pauta_usd': (pauta / usd_rate) if usd_rate else 0.0,
            'campaigns': campaigns, 'conversaciones': conversaciones, 'clics': clicks,
            'costo_conversacion': (pauta / conversaciones) if conversaciones else 0.0,
            'nuevos': nuevos, 'cac': cac, 'cac_total': (costo_adq / nuevos) if nuevos else 0.0,
            'ventas_nuevos': ventas_nuevos, 'margen_nuevos': margen_nuevos,
            'roas_nuevos': (ventas_nuevos / pauta) if pauta else 0.0,
            'mer': (ventas / pauta) if pauta else 0.0,
            'pauta_pct_ventas': round(100.0 * pauta / ventas, 1) if ventas else 0.0,
            'payback_meses': (cac / margen_por_cliente) if margen_por_cliente > 0 and cac else 0.0,
            'conversion_pct': round(100.0 * nuevos / conversaciones, 1) if conversaciones else 0.0,
            'ia': ia, 'whatsapp': whatsapp, 'usd_rate': usd_rate,
            'meta_state': meta.state if meta else 'off',
            'anthropic_state': anth.state if anth else 'off',
        }

    # ================================================================== Caja y stock
    @api.model
    def get_caja(self, company_id=None):
        self._check_access()
        company = self._company(company_id)
        today = fields.Date.context_today(self)
        AML = self.env['account.move.line'].sudo()
        journals = self.env['account.journal'].sudo().search(
            [('company_id', '=', company.id), ('type', 'in', ('bank', 'cash')), ('default_account_id', '!=', False)])
        balances = dict(AML._read_group(
            self._base(company) + [('account_id', 'in', journals.mapped('default_account_id').ids)],
            ['account_id'], ['balance:sum']))
        balances = {a.id: b for a, b in balances.items()}
        cajas, seen = [], set()
        groups = {'disponible': 0.0, 'cheques': 0.0, 'rechazados': 0.0}
        for j in journals:
            acc = j.default_account_id.id
            if acc in seen:
                continue
            seen.add(acc)
            amount = balances.get(acc, 0.0)
            name = (j.name or '').lower()
            kind = 'rechazados' if 'rechaz' in name else ('cheques' if 'cheque' in name else 'disponible')
            groups[kind] += amount
            if abs(amount) > 0.5:
                cajas.append({'name': j.name, 'amount': amount, 'kind': kind, 'account_id': acc})
        cajas.sort(key=lambda c: -c['amount'])

        def aging(account_type, buckets):
            base = self._base(company) + [('account_id.account_type', '=', account_type),
                                          ('reconciled', '=', False), ('amount_residual', '!=', 0)]
            out = []
            for label, extra in buckets:
                rows = AML._read_group(base + extra, [], ['amount_residual:sum', '__count'])
                amount, count = rows[0] if rows else (0.0, 0)
                out.append({'label': label, 'amount': amount or 0.0, 'count': count or 0})
            top = AML._read_group(base, ['partner_id'], ['amount_residual:sum', 'date_maturity:min'],
                                  order='amount_residual:sum %s' % ('desc' if account_type == 'asset_receivable' else 'asc'),
                                  limit=12)
            return out, [{'id': p.id, 'name': p.display_name or 'Sin contacto', 'amount': a,
                          'vence': fields.Date.to_string(d) if d else False,
                          'dias': (today - d).days if d and d < today else 0} for p, a, d in top]

        d = lambda n: today - timedelta(days=n)  # noqa: E731
        cobrar, deudores = aging('asset_receivable', [
            ('Sin vencer', ['|', ('date_maturity', '>=', today), ('date_maturity', '=', False)]),
            ('Vencido 1 a 30 días', [('date_maturity', '<', today), ('date_maturity', '>=', d(30))]),
            ('31 a 60 días', [('date_maturity', '<', d(30)), ('date_maturity', '>=', d(60))]),
            ('61 a 90 días', [('date_maturity', '<', d(60)), ('date_maturity', '>=', d(90))]),
            ('Más de 90 días', [('date_maturity', '<', d(90))]),
        ])
        f = lambda n: today + timedelta(days=n)  # noqa: E731
        pagar, acreedores = aging('liability_payable', [
            ('Vencido', [('date_maturity', '<', today)]),
            ('Próximos 7 días', [('date_maturity', '>=', today), ('date_maturity', '<=', f(7))]),
            ('8 a 30 días', [('date_maturity', '>', f(7)), ('date_maturity', '<=', f(30))]),
            ('Más de 30 días', ['|', ('date_maturity', '>', f(30)), ('date_maturity', '=', False)]),
        ])
        for row in pagar:
            row['amount'] = -row['amount']
        for row in acreedores:
            row['amount'] = -row['amount']
        total_cobrar = sum(r['amount'] for r in cobrar)
        total_pagar = sum(r['amount'] for r in pagar)

        # --- gastos mensuales promedio (3 meses cerrados) para "meses de aire"
        mapping, rubros, sections = self._account_map(company)
        first = today.replace(day=1) - relativedelta(months=HISTORY_MONTHS)
        last = today.replace(day=1) - timedelta(days=1)
        totals, _last = self._totals(company, mapping, first, last)
        self._apply_live(totals, self._live(company, mapping, first, last))
        months = [first + relativedelta(months=i) for i in range(HISTORY_MONTHS)]
        fixed = [sum(self._section_values(totals, sections, m)[s] for s in ('fijo', 'financiero')) for m in months]
        gasto_fijo = sum(fixed) / len(fixed) if fixed else 0.0
        liquidez = groups['disponible'] + groups['cheques']

        # --- stock
        stock = self._stock(company, mapping, sections, today)
        capital = liquidez + total_cobrar + stock['valor'] - total_pagar
        return {
            'cajas': cajas, 'disponible': groups['disponible'], 'cheques': groups['cheques'],
            'rechazados': groups['rechazados'], 'liquidez': liquidez,
            'cobrar': cobrar, 'deudores': deudores, 'total_cobrar': total_cobrar,
            'pagar': pagar, 'acreedores': acreedores, 'total_pagar': total_pagar,
            'gasto_fijo_mensual': gasto_fijo,
            'meses_aire': (liquidez / gasto_fijo) if gasto_fijo > 0 else 0.0,
            'capital_trabajo': capital, 'stock': stock,
            'vencido_90': sum(r['amount'] for r in cobrar[3:]),
        }

    @api.model
    def _stock(self, company, mapping, sections, today):
        SVL = self.env['stock.valuation.layer'].sudo()
        by_product = {p.id: v for p, v in SVL._read_group([('company_id', '=', company.id)],
                                                          ['product_id'], ['value:sum']) if p}
        valor = sum(v for v in by_product.values() if v > 0)
        cmv_rubro = self.env.ref('cristal_tablero.rubro_cmv', raise_if_not_found=False)
        cmv_acc = [a for a, k in mapping.items() if cmv_rubro and k == cmv_rubro.id]
        cmv_30 = 0.0
        if cmv_acc:
            rows = self.env['account.move.line'].sudo()._read_group(
                self._base(company) + [('account_id', 'in', cmv_acc), ('date', '>', today - timedelta(days=30)),
                                       ('date', '<=', today)], [], ['balance:sum'])
            cmv_30 = rows[0][0] or 0.0 if rows else 0.0
        sold = self._invoice_lines(company, mapping, sections, today - timedelta(days=60), today, ['product_id'])
        sold = {p.id: v for p, v in sold.items() if p and v[0] > 0}
        # "Sin movimiento" = ninguna salida de stock en 90 días (venta, consumo de fábrica o traslado):
        # así las materias primas que se usan en producción no aparecen como paradas.
        moved = self.env['stock.move'].sudo()._read_group(
            [('company_id', '=', company.id), ('state', '=', 'done'),
             ('location_id.usage', '=', 'internal'),
             ('date', '>=', datetime.combine(today - timedelta(days=90), time.min))],
            ['product_id'], [])
        sold_90 = {p.id for (p,) in moved if p}
        Quant = self.env['stock.quant'].sudo()
        qty = {p.id: q for p, q in Quant._read_group(
            [('company_id', '=', company.id), ('location_id.usage', '=', 'internal'),
             ('product_id', 'in', list(sold))], ['product_id'], ['quantity:sum'])}
        Product = self.env['product.product'].sudo()
        quiebres = []
        for pid, (sale, cost) in sold.items():
            product = Product.browse(pid)
            storable = product.is_storable if 'is_storable' in product._fields else product.type == 'product'
            if storable and qty.get(pid, 0.0) <= 0:
                quiebres.append({'id': pid, 'name': product.display_name, 'ventas_60': sale,
                                 'stock': qty.get(pid, 0.0)})
        quiebres.sort(key=lambda r: -r['ventas_60'])
        quietos = [(pid, v) for pid, v in by_product.items() if v > 0 and pid not in sold_90]
        quietos.sort(key=lambda kv: -kv[1])
        return {
            'valor': valor,
            'cmv_30': cmv_30,
            'cobertura_dias': (valor / (cmv_30 / 30.0)) if cmv_30 > 0 else 0.0,
            'quiebres': quiebres[:15], 'quiebres_count': len(quiebres),
            'quietos_valor': sum(v for _p, v in quietos), 'quietos_count': len(quietos),
            'quietos': [{'id': pid, 'name': Product.browse(pid).display_name, 'valor': v} for pid, v in quietos[:10]],
        }

    # ================================================================== Evolución
    @api.model
    def get_evolucion(self, company_id=None, months=13):
        self._check_access()
        company = self._company(company_id)
        today = fields.Date.context_today(self)
        first = today.replace(day=1) - relativedelta(months=int(months) - 1)
        mapping, rubros, sections = self._account_map(company)
        totals, _last = self._totals(company, mapping, first, today)
        self._apply_live(totals, self._live(company, mapping, first, today))
        rows = []
        for i in range(int(months)):
            m = first + relativedelta(months=i)
            v = self._section_values(totals, sections, m)
            c = self._cascade(v)
            end = min(m + relativedelta(months=1, days=-1), today)
            rate = self._usd_rate(company, end)
            ventas = v['ventas']
            rows.append({
                'month': m.strftime('%Y-%m'), 'label': '%s %s' % (MESES_CORTOS[m.month], str(m.year)[2:]),
                'ventas': ventas, 'bruto': c['bruto'], 'contrib': c['contrib'], 'operativo': c['operativo'],
                'neto': c['neto'], 'variable': v['variable'], 'fijo': v['fijo'],
                'bruto_pct': round(100.0 * c['bruto'] / ventas, 1) if ventas else 0.0,
                'neto_pct': round(100.0 * c['neto'] / ventas, 1) if ventas else 0.0,
                'ventas_usd': ventas / rate if rate else 0.0, 'neto_usd': c['neto'] / rate if rate else 0.0,
                'parcial': m == today.replace(day=1),
            })
        # El mes en curso se muestra igual que en "Resultado": con los fijos que faltan cargar estimados.
        if rows and rows[-1]['parcial']:
            cur = self.get_data(month=rows[-1]['month'], company_id=company.id)
            k = cur['kpi']
            fijo = sum(l['expected'] for l in cur['lines'] if l['kind'] == 'row' and l['section'] == 'fijo')
            rate = k['usd_rate']
            rows[-1].update({
                'neto': k['neto'], 'contrib': k['contrib'], 'bruto': k['bruto'], 'fijo': fijo,
                'neto_pct': k['neto_pct'], 'bruto_pct': k['bruto_pct'],
                'neto_usd': k['neto'] / rate if rate else 0.0,
                'estimado': k['missing'] > 0.005,
            })
        max_v = max([abs(r['ventas']) for r in rows] + [abs(r['neto']) for r in rows] + [1.0])
        for r in rows:
            r['h_ventas'] = round(100.0 * max(r['ventas'], 0) / max_v, 1)
            r['h_neto'] = round(100.0 * abs(r['neto']) / max_v, 1)
        closed = [r for r in rows if not r['parcial']][-12:]
        totals_12 = {
            'ventas': sum(r['ventas'] for r in closed), 'neto': sum(r['neto'] for r in closed),
            'bruto': sum(r['bruto'] for r in closed),
        }
        totals_12['bruto_pct'] = round(100.0 * totals_12['bruto'] / totals_12['ventas'], 1) if totals_12['ventas'] else 0.0
        totals_12['neto_pct'] = round(100.0 * totals_12['neto'] / totals_12['ventas'], 1) if totals_12['ventas'] else 0.0
        return {'rows': rows, 'totals': totals_12, 'meses_cerrados': len(closed)}
