# -*- coding: utf-8 -*-
"""Ficha de sueldo de cada persona del equipo: cómo cobra y cuánto."""
from odoo import api, fields, models
from odoo.exceptions import ValidationError

from . import sueldos_reglas


class CristalSueldosPersona(models.Model):
    _name = 'cristal.sueldos.persona'
    _description = "Cristal Sueldos — persona del equipo"
    _order = 'name'

    name = fields.Char("Nombre", required=True)
    active = fields.Boolean(default=True)
    partner_id = fields.Many2one(
        'res.partner', "Contacto (proveedor)", required=True,
        help="El contacto al que se le carga la factura del mes y los pagos (cuenta 383).")
    cuit = fields.Char(related='partner_id.vat', string="CUIT", readonly=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one(related='company_id.currency_id')

    modalidad = fields.Selection(
        [('c', "Factura C (monotributista)"), ('x', "Compra X")],
        required=True, default='c',
        help="C: factura C por sueldo + cuota de monotributo. X: compra X por el sueldo.")
    sueldo = fields.Monetary("Sueldo de bolsillo", required=True)
    cuota_monotributo = fields.Monetary(
        "Cuota de monotributo (si no se encuentra el pago)",
        help="Se usa solo si en el mes no aparece el débito o VEP de monotributo en la cuenta de la persona.")
    concepto = fields.Char(
        "Concepto de la factura",
        help="Ej.: «Honorarios por servicios comerciales (ventas y marketing)». "
             "Se completa con el mes y «incluye cuota de monotributo».")
    account_id = fields.Many2one(
        'account.account', "Cuenta del gasto",
        help="Por defecto 5.2.1.01.110 Honorarios Comercial.")
    punto_venta_arca = fields.Integer(
        "Punto de venta en ARCA",
        help="Punto de venta de la persona habilitado para web service (factura C electrónica).")
    emite_por_ws = fields.Boolean(
        "Emitir la C por web service",
        help="Prender recién cuando la persona delegó en ARCA el servicio web de facturación "
             "a la CUIT del representante.")
    notas = fields.Text()

    liquidacion_ids = fields.One2many('cristal.sueldos.liquidacion', 'persona_id', "Liquidaciones")

    _sql_constraints = [
        ('partner_uniq', 'unique(partner_id, company_id)', "Ya hay una ficha para ese contacto."),
    ]

    @api.constrains('sueldo')
    def _check_sueldo(self):
        for persona in self:
            if persona.sueldo <= 0:
                raise ValidationError("El sueldo tiene que ser mayor que cero.")

    @api.constrains('modalidad', 'emite_por_ws', 'punto_venta_arca')
    def _check_ws(self):
        for persona in self:
            if persona.emite_por_ws and persona.modalidad != 'c':
                raise ValidationError("Solo la factura C se emite por web service.")
            if persona.emite_por_ws and persona.punto_venta_arca <= 0:
                raise ValidationError("Para emitir por web service hace falta el punto de venta de ARCA.")
            if persona.emite_por_ws and len(sueldos_reglas.solo_digitos(persona.cuit)) != 11:
                raise ValidationError("Para emitir por web service el contacto tiene que tener la CUIT cargada.")
