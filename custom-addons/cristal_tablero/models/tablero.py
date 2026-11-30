"""Motor del tablero de ganancia.

Todo sale de la contabilidad publicada (account.move.line): las ventas de mostrador
también se facturan, así que no hace falta leer el punto de venta aparte.

Para el mes en curso, los rubros marcados "Estimar si falta cargar" suman lo que
todavía no se registró usando el promedio de los últimos 3 meses. Lo estimado se
informa siempre separado de lo cargado.
"""
import calendar
from datetime import date, datetime, time, timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError

PL_TYPES = ('income', 'income_other', 'expense', 'expense_direct_cost', 'expense_depreciation')
INCOME_TYPES = ('income', 'income_other')
INCOME_SECTIONS = ('ventas', 'otros_ingresos')
MESES = ['', 'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto',
         'septiembre', 'octubre', 'noviembre', 'diciembre']
# Peso de cada día de la semana para proyectar ventas (lunes=0): sábado medio día, domingo cerrado.
DAY_WEIGHT = {0: 1.0, 1: 1.0, 2: 1.0, 3: 1.0, 4: 1.0, 5: 0.5, 6: 0.0}
HISTORY_MONTHS = 3


class CristalTablero(models.AbstractModel):
    _name = 'cristal.tablero'
    _description = 'Tablero de ganancia'

    # ------------------------------------------------------------------ utilidades
    @api.model
    def _check_access(self):
        if not self.env.user.has_group('cristal_tablero.group_cristal_tablero'):
            raise AccessError("No tenés permiso para ver el tablero de ganancia.")

    @api.model
    def _parse_month(self, month, today):
        """'2026-11' → date(2026, 11, 1). Sin dato o mes futuro: el mes en curso."""
        current = today.replace(day=1)
        try:
            year, mon = (month or '').split('-')
            start = date(int(year), int(mon), 1)
        except (ValueError, AttributeError):
            return current
        return min(start, current)

    @api.model
    def _weights(self, start, end):
        total = 0.0
        day = start
        while day <= end:
            total += DAY_WEIGHT[day.weekday()]
            day += timedelta(days=1)
        return total

    @api.model
    def _account_map(self, company):
        """account_id → rubro (o clave de respaldo) para las cuentas de resultado."""
        Account = self.env['account.account'].sudo().with_company(company)
        accounts = Account.search([
            ('company_ids', 'in', company.id), ('account_type', 'in', PL_TYPES)])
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
        return mapping, rubros

    # ------------------------------------------------------------------ dato principal
    @api.model
    def get_data(self, month=None, company_id=None):
        self._check_access()
        user = self.env.user
        company = self.env.company
        if company_id:
            wanted = self.env['res.company'].browse(int(company_id)).exists()
            if wanted and wanted in user.company_ids:
                company = wanted

        today = fields.Date.context_today(self)
        start = self._parse_month(month, today)
        end = start + relativedelta(months=1, days=-1)
        is_current = start <= today <= end
        cutoff = today if is_current else end
        days_in_month = calendar.monthrange(start.year, start.month)[1]
        prev_start = start - relativedelta(months=1)
        hist_start = start - relativedelta(months=HISTORY_MONTHS)

        mapping, rubros = self._account_map(company)
        AML = self.env['account.move.line'].sudo()
        base = [('parent_state', '=', 'posted'), ('company_id', '=', company.id)]

        # --- saldos por cuenta y mes (mes pedido + 3 anteriores)
        totals = {}      # clave de rubro → {inicio de mes → saldo contable}
        last_date = {}   # clave de rubro → última fecha cargada en el mes pedido
        accounts_of = {}
        for acc_id, key in mapping.items():
            accounts_of.setdefault(key, []).append(acc_id)
        if mapping:
            rows = AML._read_group(
                base + [('account_id', 'in', list(mapping)),
                        ('date', '>=', hist_start), ('date', '<=', cutoff)],
                ['account_id', 'date:month'], ['balance:sum', 'date:max'])
            for account, month_start, balance, max_date in rows:
                key = mapping.get(account.id)
                if key is None:
                    continue
                if isinstance(month_start, datetime):
                    month_start = month_start.date()
                bucket = totals.setdefault(key, {})
                bucket[month_start] = bucket.get(month_start, 0.0) + (balance or 0.0)
                if month_start == start and max_date:
                    if not last_date.get(key) or max_date > last_date[key]:
                        last_date[key] = max_date

        def build_row(key, name, section, estimate):
            sign = -1.0 if section in INCOME_SECTIONS else 1.0
            bucket = totals.get(key, {})
            amount = sign * bucket.get(start, 0.0)
            prev = sign * bucket.get(prev_start, 0.0)
            missing = 0.0
            average = 0.0
            if estimate and is_current:
                history = [sign * bucket.get(start - relativedelta(months=i), 0.0)
                           for i in range(1, HISTORY_MONTHS + 1)]
                history = [h for h in history if abs(h) > 0.005]
                if len(history) >= 2:
                    average = sum(history) / len(history)
                    gap = average - amount
                    if average > 0 and gap > average * 0.05:
                        missing = gap
            return {
                'key': str(key), 'label': name, 'section': section,
                'amount': amount, 'missing': missing, 'expected': amount + missing,
                'prev': prev, 'average': average, 'estimate': bool(estimate),
                'last_date': fields.Date.to_string(last_date.get(key)) if last_date.get(key) else False,
                'account_ids': accounts_of.get(key, []),
            }

        rubro_rows = [build_row(r.id, r.name, r.section, r.estimate) for r in rubros]
        if totals.get('sin_ingreso'):
            rubro_rows.append(build_row('sin_ingreso', 'Ingresos sin clasificar', 'otros_ingresos', False))
        if totals.get('sin_gasto'):
            rubro_rows.append(build_row('sin_gasto', 'Gastos sin clasificar', 'fijo', False))

        def section_rows(section):
            return [r for r in rubro_rows if r['section'] == section
                    and (abs(r['amount']) > 0.005 or abs(r['missing']) > 0.005 or abs(r['prev']) > 0.005)]

        def total(section, field='expected'):
            return sum(r[field] for r in rubro_rows if r['section'] == section)

        S = {s: total(s) for s in ('ventas', 'costo', 'variable', 'fijo', 'amortizacion',
                                   'financiero', 'impuesto', 'otros_ingresos')}
        P = {s: total(s, 'prev') for s in S}
        M = {s: total(s, 'missing') for s in S}

        def cascade(v):
            bruto = v['ventas'] - v['costo']
            contrib = bruto - v['variable']
            operativo = contrib - v['fijo']
            neto = operativo - v['amortizacion'] - v['financiero'] - v['impuesto'] + v['otros_ingresos']
            return bruto, contrib, operativo, neto

        bruto, contrib, operativo, neto = cascade(S)
        p_bruto, p_contrib, p_operativo, p_neto = cascade(P)
        ventas = S['ventas']
        missing_total = sum(M.values()) - M['ventas'] - M['otros_ingresos']

        def pct(value, base_value=None):
            base_value = ventas if base_value is None else base_value
            return round(100.0 * value / base_value, 1) if base_value else 0.0

        # --- cascada lista para mostrar
        lines = []

        def add_rows(section):
            for r in section_rows(section):
                lines.append(dict(r, kind='row', pct=pct(r['expected'])))

        def add_total(label, value, prev, key, hint=''):
            lines.append({'kind': 'total', 'key': key, 'label': label, 'amount': value,
                          'expected': value, 'missing': 0.0, 'prev': prev, 'pct': pct(value),
                          'hint': hint, 'account_ids': []})

        def add_head(label):
            lines.append({'kind': 'head', 'key': 'h_' + label, 'label': label})

        ventas_rows = section_rows('ventas')
        if len(ventas_rows) > 1:
            add_head('Ventas')
            add_rows('ventas')
        add_total('Ventas netas (sin IVA)', ventas, P['ventas'], 't_ventas')
        if ventas_rows:
            lines[-1]['account_ids'] = [a for r in ventas_rows for a in r['account_ids']]
        add_head('Menos: costo de la mercadería')
        add_rows('costo')
        add_total('Margen bruto', bruto, p_bruto, 't_bruto', 'Ventas menos lo que costó la mercadería')
        add_head('Menos: costos variables')
        add_rows('variable')
        add_total('Margen de contribución', contrib, p_contrib, 't_contrib',
                  'Lo que queda para pagar los gastos fijos')
        add_head('Menos: gastos fijos')
        add_rows('fijo')
        add_total('Resultado operativo', operativo, p_operativo, 't_operativo')
        add_head('Amortizaciones, financieros y otros')
        add_rows('amortizacion')
        add_rows('financiero')
        add_rows('impuesto')
        for r in section_rows('otros_ingresos'):
            lines.append(dict(r, kind='row', pct=pct(r['expected']), plus=True))
        add_total('Ganancia neta del mes', neto, p_neto, 't_neto',
                  'Incluye gastos fijos estimados' if missing_total > 0.005 else '')

        # --- ventas por día (mes pedido y anterior, para comparar al mismo día)
        ventas_accounts = accounts_of_section = [
            a for r in rubro_rows if r['section'] == 'ventas' for a in r['account_ids']]
        by_day = {}
        if accounts_of_section:
            rows = AML._read_group(
                base + [('account_id', 'in', ventas_accounts),
                        ('date', '>=', prev_start), ('date', '<=', cutoff)],
                ['date:day'], ['balance:sum'])
            for day, balance in rows:
                if isinstance(day, datetime):
                    day = day.date()
                by_day[day] = -(balance or 0.0)
        daily = []
        day = start
        while day <= cutoff:
            daily.append({'day': day.day, 'date': fields.Date.to_string(day),
                          'amount': by_day.get(day, 0.0), 'weekday': day.weekday()})
            day += timedelta(days=1)
        max_daily = max([d['amount'] for d in daily] + [0.0])
        for d in daily:
            d['pct'] = round(100.0 * d['amount'] / max_daily, 1) if max_daily > 0 else 0.0
        prev_same_day_end = prev_start + timedelta(days=min(cutoff.day, calendar.monthrange(
            prev_start.year, prev_start.month)[1]) - 1)
        prev_to_date = sum(v for d, v in by_day.items() if prev_start <= d <= prev_same_day_end)
        ventas_hoy = by_day.get(today, 0.0) if is_current else 0.0

        # --- ganancia a hoy, proyección y punto de equilibrio
        fixed_month = S['fijo'] + S['amortizacion']
        frac = (cutoff.day / days_in_month) if is_current else 1.0
        neto_hoy = contrib - fixed_month * frac - S['financiero'] - S['impuesto'] + S['otros_ingresos']
        elapsed = self._weights(start, cutoff)
        whole = self._weights(start, end)
        factor = (whole / elapsed) if (is_current and elapsed > 0) else 1.0
        ventas_proj = ventas * factor
        neto_proj = (contrib * factor - fixed_month - S['financiero'] * factor
                     - S['impuesto'] + S['otros_ingresos'])
        ratio = (contrib / ventas) if ventas > 0 else 0.0
        fixed_all = fixed_month + S['financiero']
        breakeven = (fixed_all / ratio) if ratio > 0 else 0.0
        breakeven_day = False
        if breakeven > 0:
            running = 0.0
            for d in daily:
                running += d['amount']
                if running >= breakeven:
                    breakeven_day = d['day']
                    break

        # --- pedidos confirmados que todavía no se facturaron
        SO = self.env['sale.order'].sudo()
        so_rows = SO._read_group(
            [('company_id', '=', company.id), ('state', '=', 'sale'),
             ('invoice_status', '=', 'to invoice'),
             ('date_order', '>=', datetime.combine(start, time.min)),
             ('date_order', '<=', datetime.combine(cutoff, time.max))],
            [], ['amount_untaxed:sum', '__count'])
        pending_amount, pending_count = (so_rows[0] if so_rows else (0.0, 0))

        # --- dólar
        usd = self.env.ref('base.USD', raise_if_not_found=False)
        usd_rate = 0.0
        if usd and company.currency_id != usd:
            usd_rate = usd.sudo()._convert(1.0, company.currency_id, company, cutoff, round=False)

        estimated = [{'label': r['label'], 'amount': r['amount'], 'missing': r['missing'],
                      'average': r['average']}
                     for r in rubro_rows if r['missing'] > 0.005]
        all_last = [r['last_date'] for r in rubro_rows
                    if r['last_date'] and r['section'] not in ('ventas', 'costo')]

        next_start = start + relativedelta(months=1)
        return {
            'company_id': company.id,
            'company_name': company.name,
            'companies': [{'id': c.id, 'name': c.name} for c in user.company_ids],
            'currency_symbol': company.currency_id.symbol or '$',
            'month': start.strftime('%Y-%m'),
            'month_label': '%s %s' % (MESES[start.month].capitalize(), start.year),
            'prev_month': prev_start.strftime('%Y-%m'),
            'prev_month_label': MESES[prev_start.month].capitalize(),
            'next_month': next_start.strftime('%Y-%m') if next_start <= today else False,
            'is_current': is_current,
            'date_from': fields.Date.to_string(start),
            'date_to': fields.Date.to_string(cutoff),
            'day': cutoff.day,
            'days_in_month': days_in_month,
            'lines': lines,
            'daily': daily,
            'estimated': estimated,
            'last_expense_date': max(all_last) if all_last else False,
            'kpi': {
                'ventas': ventas,
                'ventas_hoy': ventas_hoy,
                'ventas_prev': P['ventas'],
                'ventas_prev_to_date': prev_to_date,
                'ventas_vs_prev_pct': pct(ventas - prev_to_date, prev_to_date) if prev_to_date else 0.0,
                'bruto': bruto, 'bruto_pct': pct(bruto),
                'contrib': contrib, 'contrib_pct': pct(contrib),
                'fijos': fixed_month,
                'neto': neto, 'neto_pct': pct(neto),
                'neto_prev': p_neto,
                'neto_hoy': neto_hoy, 'neto_hoy_pct': pct(neto_hoy),
                'ventas_proj': ventas_proj,
                'neto_proj': neto_proj,
                'missing': missing_total,
                'breakeven': breakeven,
                'breakeven_pct': min(100.0, pct(ventas, breakeven)) if breakeven > 0 else 0.0,
                'breakeven_day': breakeven_day,
                'pending_amount': pending_amount or 0.0,
                'pending_count': pending_count or 0,
                'usd_rate': usd_rate,
                'neto_usd': (neto / usd_rate) if usd_rate else 0.0,
                'neto_hoy_usd': (neto_hoy / usd_rate) if usd_rate else 0.0,
                'ventas_usd': (ventas / usd_rate) if usd_rate else 0.0,
            },
        }
