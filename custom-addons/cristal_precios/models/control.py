# -*- coding: utf-8 -*-
"""Pantalla «Control de precios»: un renglón por producto y su historial."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..services import calculo

ESTADOS = [
    (calculo.ESTADO_OK, 'En su margen'),
    (calculo.ESTADO_SOBRE, 'Por encima del margen'),
    (calculo.ESTADO_BAJO, 'Por debajo del piso'),
    (calculo.ESTADO_ESPERA, 'Espera aprobación'),
    (calculo.ESTADO_REVISAR, 'A revisar'),
]

MOTIVOS = [
    ('lista', 'Lista o compra del proveedor'),
    ('dolar', 'Dólar'),
    ('inflacion', 'Inflación'),
    ('piso', 'Costo más margen'),
    ('aprobado', 'Aprobado a mano'),
]


class CristalPreciosControl(models.Model):
    _name = 'cristal.precios.control'
    _description = 'Control de precios por producto'
    _order = 'estado_orden, diferencia_pct'
    _rec_name = 'product_id'

    product_id = fields.Many2one('product.product', 'Producto', required=True,
                                 ondelete='cascade', index=True)
    categ_id = fields.Many2one(related='product_id.categ_id', store=True, string='Categoría')
    currency_id = fields.Many2one('res.currency', default=lambda s: s.env.company.currency_id)
    es_fabricado = fields.Boolean('Fabricado')
    atado_al_dolar = fields.Boolean('Atado al dólar')
    proveedor_id = fields.Many2one('res.partner', 'Proveedor')
    precio_compra = fields.Float('Precio de compra', digits='Product Price',
                                 help='Neto de descuento, en la moneda del proveedor.', aggregator=None)
    moneda_compra_id = fields.Many2one('res.currency', 'Moneda de compra')
    fecha_costo = fields.Datetime('Última lista o compra',
                                  help='Última vez que cambió el precio de compra o entró una compra.')
    costo_reposicion = fields.Monetary('Costo de reposición',
                                       help='Precio de compra más flete, o la fórmula si es fabricado. Sin IVA.', aggregator=None)
    factor = fields.Float('Margen de la categoría', digits=(6, 2),
                          help='Por cuánto se multiplica el costo (2,2 = 120 %).', aggregator=None)
    precio_piso = fields.Monetary('Precio por costo y margen', aggregator=None)
    precio_venta = fields.Monetary('Precio de venta (lista base)', aggregator=None)
    diferencia_pct = fields.Float('Diferencia %', digits=(6, 1),
                                  help='Cuánto está el precio de venta por encima (+) o por debajo (−) del piso.', aggregator=None)
    estado = fields.Selection(ESTADOS, 'Estado', default=calculo.ESTADO_REVISAR, index=True)
    estado_orden = fields.Integer(compute='_compute_estado_orden', store=True)
    motivo_revisar = fields.Char('Qué revisar')
    precio_propuesto = fields.Monetary('Precio propuesto', aggregator=None)
    piso_rechazado = fields.Monetary('Suba rechazada', help='Precio propuesto que se rechazó a mano.', aggregator=None)
    ultimo_cambio = fields.Datetime('Último cambio de precio')
    ultimo_motivo = fields.Selection(MOTIVOS, 'Motivo del último cambio')
    historial_ids = fields.One2many('cristal.precios.historial', 'control_id', 'Historial')
    revisado = fields.Datetime('Revisado por Odoo')

    _sql_constraints = [
        ('producto_unico', 'unique(product_id)', 'Ya hay un renglón de control para ese producto.'),
    ]

    @api.depends('estado')
    def _compute_estado_orden(self):
        orden = {calculo.ESTADO_ESPERA: 0, calculo.ESTADO_BAJO: 1, calculo.ESTADO_REVISAR: 2,
                 calculo.ESTADO_SOBRE: 3, calculo.ESTADO_OK: 4}
        for r in self:
            r.estado_orden = orden.get(r.estado, 9)

    def action_aprobar(self):
        """Aplica una suba de más del tope que estaba esperando aprobación."""
        motor = self.env['cristal.precios']
        for r in self:
            if r.estado != calculo.ESTADO_ESPERA or not r.precio_propuesto:
                raise UserError(_("«%s» no tiene una suba esperando aprobación.") % r.product_id.display_name)
            r.piso_rechazado = 0.0
            motor._aplicar_precio(r, r.precio_propuesto, 'aprobado',
                                  detalle=_("Aprobado por %s") % self.env.user.name, forzar=True)
        motor._revisar(self.mapped('product_id'), motivo='piso')
        motor._controlar_derivadas(self)
        return True

    def action_rechazar(self):
        """Deja el precio como está; vuelve a proponerse solo si el costo cambia."""
        for r in self:
            if r.estado != calculo.ESTADO_ESPERA:
                continue
            self.env['cristal.precios.historial'].create({
                'control_id': r.id, 'precio_anterior': r.precio_venta, 'precio_nuevo': r.precio_venta,
                'motivo': 'aprobado', 'aplicado': False,
                'detalle': _("Suba a %s rechazada por %s") % (r.precio_propuesto, self.env.user.name),
            })
            r.write({'estado': calculo.ESTADO_SOBRE if r.diferencia_pct > 0 else calculo.ESTADO_BAJO,
                     'motivo_revisar': _("Suba rechazada el %s") % fields.Date.context_today(r),
                     'piso_rechazado': r.precio_propuesto, 'precio_propuesto': 0.0})
        return True

    def action_recalcular(self):
        self.env['cristal.precios']._revisar(self.mapped('product_id'), motivo='piso')
        return True


class CristalPreciosHistorial(models.Model):
    _name = 'cristal.precios.historial'
    _description = 'Historial de cambios de precio'
    _order = 'create_date desc, id desc'

    control_id = fields.Many2one('cristal.precios.control', 'Producto', required=True,
                                 ondelete='cascade', index=True)
    product_id = fields.Many2one(related='control_id.product_id', store=True)
    currency_id = fields.Many2one(related='control_id.currency_id')
    precio_anterior = fields.Monetary('Precio anterior', aggregator=None)
    precio_nuevo = fields.Monetary('Precio nuevo', aggregator=None)
    variacion_pct = fields.Float('Variación %', compute='_compute_variacion', store=True, digits=(6, 1), aggregator=None)
    motivo = fields.Selection(MOTIVOS, 'Motivo', required=True)
    aplicado = fields.Boolean('Aplicado', help='Sin tildar = modo prueba o rechazado: el precio no cambió.')
    detalle = fields.Char('Detalle')

    @api.depends('precio_anterior', 'precio_nuevo')
    def _compute_variacion(self):
        for r in self:
            r.variacion_pct = ((r.precio_nuevo / r.precio_anterior - 1.0) * 100.0
                               if r.precio_anterior else 0.0)
