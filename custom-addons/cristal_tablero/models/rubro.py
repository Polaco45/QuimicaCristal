from odoo import fields, models

SECTIONS = [
    ('ventas', 'Ventas'),
    ('costo', 'Costo de mercadería'),
    ('variable', 'Costos variables'),
    ('fijo', 'Gastos fijos'),
    ('amortizacion', 'Amortizaciones'),
    ('financiero', 'Financieros'),
    ('impuesto', 'Impuesto a las ganancias'),
    ('otros_ingresos', 'Otros ingresos'),
]


class CristalTableroRubro(models.Model):
    """Un renglón del estado de resultados: qué cuentas contables suma y en qué
    parte de la cascada va. Se edita desde Tablero → Configuración → Rubros."""
    _name = 'cristal.tablero.rubro'
    _description = 'Tablero — Rubro del estado de resultados'
    _order = 'sequence, id'

    name = fields.Char(string="Rubro", required=True)
    sequence = fields.Integer(string="Orden", default=100)
    section = fields.Selection(SECTIONS, string="Parte de la cascada", required=True, default='fijo')
    code_prefixes = fields.Char(
        string="Códigos de cuenta",
        help="Códigos (o comienzos de código) separados por coma. Ej.: 5.2.1.01.060, 5.4.2. "
             "Si una cuenta coincide con dos rubros, gana el código más largo.")
    account_ids = fields.Many2many(
        'account.account', string="Cuentas puntuales",
        help="Cuentas que van a este rubro sin importar el código.")
    estimate = fields.Boolean(
        string="Estimar si falta cargar",
        help="Gasto que se repite todos los meses (alquiler, honorarios, servicios…). Si en el "
             "mes en curso todavía no se cargó, el tablero suma el promedio de los últimos "
             "3 meses y lo marca como estimado.")
    active = fields.Boolean(default=True)

    def _prefixes(self):
        self.ensure_one()
        return [p.strip() for p in (self.code_prefixes or '').split(',') if p.strip()]
