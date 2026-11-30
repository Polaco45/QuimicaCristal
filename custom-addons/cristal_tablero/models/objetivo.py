from odoo import api, fields, models
from odoo.exceptions import ValidationError


class CristalTableroObjetivo(models.Model):
    """Objetivos del mes: el tablero muestra el avance y avisa si no se llega."""
    _name = 'cristal.tablero.objetivo'
    _description = 'Tablero — Objetivo del mes'
    _order = 'month desc'

    month = fields.Date(string="Mes", required=True, help="Cualquier día del mes; se guarda el día 1.")
    company_id = fields.Many2one('res.company', string="Empresa", required=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    ventas = fields.Monetary(string="Ventas (sin IVA)")
    ganancia = fields.Monetary(string="Ganancia neta")
    margen_bruto_pct = fields.Float(string="Margen bruto (%)", digits=(5, 1))
    pauta_max = fields.Monetary(string="Presupuesto de pauta")
    clientes_nuevos = fields.Integer(string="Clientes nuevos")
    notes = fields.Text(string="Notas")

    _sql_constraints = [
        ('month_company_uniq', 'unique(month, company_id)', 'Ya hay un objetivo para ese mes.'),
    ]

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('month'):
                vals['month'] = fields.Date.to_date(vals['month']).replace(day=1)
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('month'):
            vals['month'] = fields.Date.to_date(vals['month']).replace(day=1)
        return super().write(vals)

    @api.depends('month', 'company_id')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = rec.month.strftime('%m/%Y') if rec.month else 'Objetivo'

    @api.constrains('margen_bruto_pct')
    def _check_pct(self):
        for rec in self:
            if rec.margen_bruto_pct < 0 or rec.margen_bruto_pct > 100:
                raise ValidationError("El margen bruto tiene que estar entre 0 y 100.")
