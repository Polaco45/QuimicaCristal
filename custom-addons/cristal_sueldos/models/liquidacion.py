# -*- coding: utf-8 -*-
"""
Sueldo del mes de cada persona del equipo.

El primer día hábil de cada mes (cron de las 6:00) arma, por lo trabajado el
mes anterior:
  - factura C por sueldo + cuota de monotributo pagada (Joaquín, Guillermo), o
  - compra X por el sueldo (Adrián, mientras Sergio no diga otra cosa).

Parámetros de sistema (Ajustes → Técnico → Parámetros del sistema):
  qc.sueldos.modo                 prueba (calcula y avisa, no crea comprobantes) | activo
  qc.sueldos.wsfe.modo            apagado (la C queda en borrador para emitir en ARCA a mano)
                                  | homologacion | produccion
  qc.sueldos.wsfe.cert_adjunto_id id del adjunto con el certificado del representante (.crt)
  qc.sueldos.wsfe.clave_adjunto_id id del adjunto con la clave privada (.key)
  qc.sueldos.wsfe.ticket          lo escribe el módulo: último ticket de acceso de ARCA
  qc.sueldos.diario_c_id          diario de la factura C (20, Facturas de proveedores)
  qc.sueldos.diario_x_id          diario de la compra X (31, Compras X)
  qc.sueldos.impuesto_c_id        impuesto del renglón de la C (79, IVA No Corresponde)
  qc.sueldos.cuenta_proveedores   código de la cuenta de proveedores (2.1.1.01.010)
  qc.sueldos.monotributo_claves   palabras que identifican el pago del monotributo
  qc.sueldos.canal                canal de Odoo donde sale el resumen («Administración · Agente»)
  qc.cobranza.feriados            feriados (el mismo parámetro que usa la cobranza)

Qué NO hace (lo hace otra automatización, una sola por función):
  - Descontar las compras del personal: lo hace la acción 1911 de la base (K3 del parte).
    Acá solo se muestran para calcular el neto.
  - Pagar: los pagos los decide y los hace Sergio. Acá solo se propone el neto.
  - Mandar nada fuera de Odoo.
"""
import base64
import logging
from datetime import datetime

import pytz

from odoo import api, fields, models
from odoo.exceptions import UserError

from . import sueldos_reglas as reglas
from . import wsfe_emisor

_logger = logging.getLogger(__name__)

TZ_ARGENTINA = 'America/Argentina/Buenos_Aires'

PARAM_MODO = 'qc.sueldos.modo'
PARAM_WSFE_MODO = 'qc.sueldos.wsfe.modo'
PARAM_WSFE_CERT = 'qc.sueldos.wsfe.cert_adjunto_id'
PARAM_WSFE_CLAVE = 'qc.sueldos.wsfe.clave_adjunto_id'
PARAM_WSFE_TICKET = 'qc.sueldos.wsfe.ticket'
PARAM_DIARIO_C = 'qc.sueldos.diario_c_id'
PARAM_DIARIO_X = 'qc.sueldos.diario_x_id'
PARAM_IMPUESTO_C = 'qc.sueldos.impuesto_c_id'
PARAM_CUENTA_PROV = 'qc.sueldos.cuenta_proveedores'
PARAM_CLAVES_MONO = 'qc.sueldos.monotributo_claves'
PARAM_CANAL = 'qc.sueldos.canal'
PARAM_FERIADOS = 'qc.cobranza.feriados'

POR_DEFECTO = {
    PARAM_DIARIO_C: '20',
    PARAM_DIARIO_X: '31',
    PARAM_IMPUESTO_C: '79',
    PARAM_CUENTA_PROV: '2.1.1.01.010',
    PARAM_CLAVES_MONO: 'monotribut,VEP,ARCA,AFIP',
    PARAM_CANAL: 'Administración · Agente',
}
CUENTA_GASTO_POR_DEFECTO = '5.2.1.01.110'   # Honorarios Comercial


class CristalSueldosLiquidacion(models.Model):
    _name = 'cristal.sueldos.liquidacion'
    _description = "Cristal Sueldos — sueldo del mes de una persona"
    _inherit = ['mail.thread']
    _order = 'periodo desc, persona_id'

    name = fields.Char(compute='_compute_name', store=True)
    persona_id = fields.Many2one('cristal.sueldos.persona', required=True, ondelete='restrict')
    partner_id = fields.Many2one(related='persona_id.partner_id', store=True)
    company_id = fields.Many2one(related='persona_id.company_id', store=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    periodo = fields.Date("Mes (primer día)", required=True)
    periodo_hasta = fields.Date("Hasta", required=True)
    modalidad = fields.Selection([('c', "Factura C"), ('x', "Compra X")], required=True)

    sueldo = fields.Monetary()
    monotributo = fields.Monetary("Cuota de monotributo")
    monotributo_origen = fields.Selection(
        [('pagado', "Pagado en el mes"), ('estimado', "Cuota de la ficha"), ('sin_dato', "Sin dato"),
         ('no_aplica', "No aplica")], string="De dónde sale la cuota")
    total = fields.Monetary("Total de la factura")
    a_cuenta = fields.Monetary("Pagado a cuenta",
                               help="Débitos abiertos en la cuenta de la persona: adelantos, transferencias y VEP.")
    compras_impagas = fields.Monetary("Compras impagas en el negocio",
                                      help="Las descuenta la acción 1911; acá se muestran para el neto.")
    neto = fields.Monetary("Neto a pagar")

    state = fields.Selection([
        ('prueba', "Calculada (modo prueba)"),
        ('borrador', "C en borrador: falta emitir en ARCA"),
        ('cargada', "Cargada"),
        ('error', "Error"),
    ], default='prueba', required=True, tracking=True)
    move_id = fields.Many2one('account.move', "Comprobante", readonly=True)
    punto_venta = fields.Integer(readonly=True)
    numero_arca = fields.Integer("Número", readonly=True)
    cae = fields.Char("CAE", readonly=True)
    cae_vto = fields.Date("Vencimiento del CAE", readonly=True)
    qr_url = fields.Char(readonly=True)
    log = fields.Text("Registro", readonly=True)

    _sql_constraints = [
        ('persona_periodo_uniq', 'unique(persona_id, periodo)', "Ya hay una liquidación de esa persona para ese mes."),
    ]

    @api.depends('persona_id.name', 'periodo')
    def _compute_name(self):
        for liq in self:
            liq.name = '%s · %s' % (liq.persona_id.name or '', reglas.nombre_mes(liq.periodo) if liq.periodo else '')

    # ────────────────────── Entrada del cron ──────────────────────
    @api.model
    def _cron_sueldos(self, forzar=False):
        """Punto de entrada del ir.cron (todos los días 6:00). Solo trabaja el primer día hábil del mes."""
        hoy = self._hoy_argentina()
        feriados = reglas.parse_feriados(self._param(PARAM_FERIADOS))
        if not forzar and not reglas.es_dia_de_liquidar(hoy, feriados):
            return {'ok': False, 'motivo': "hoy no es el primer día hábil del mes"}
        try:
            return self._liquidar_mes(hoy)
        except Exception as e:  # noqa: BLE001 — un error acá no tiene que tumbar el cron
            _logger.exception("Sueldos: error inesperado: %s", e)
            self._avisar_canal("Sueldos: error inesperado al liquidar el mes: %s" % e)
            return {'ok': False, 'motivo': str(e)}

    @api.model
    def _liquidar_mes(self, hoy):
        modo = self._modo()
        desde, hasta = reglas.periodo_anterior(hoy)
        personas = self.env['cristal.sueldos.persona'].search([('active', '=', True)])
        hechas = self.browse()
        sesion = None
        try:
            for persona in personas:
                liq = self.search([('persona_id', '=', persona.id), ('periodo', '=', desde)], limit=1)
                if liq and liq.state == 'cargada':
                    hechas |= liq
                    continue
                if not liq:
                    liq = self.create({
                        'persona_id': persona.id, 'periodo': desde, 'periodo_hasta': hasta,
                        'modalidad': persona.modalidad,
                    })
                try:
                    with self.env.cr.savepoint():
                        liq._calcular()
                        if modo == 'activo':
                            if liq.modalidad == 'c' and persona.emite_por_ws and self._wsfe_modo() != 'apagado':
                                sesion = sesion or self._abrir_sesion_wsfe()
                            liq._generar_comprobante(sesion)
                except Exception as e:  # noqa: BLE001 — una persona con error no frena a las demás
                    _logger.exception("Sueldos: error con %s: %s", persona.name, e)
                    liq.write({'state': 'error', 'log': '%s\nError: %s' % (liq.log or '', e)})
                hechas |= liq
        finally:
            if sesion:
                self._guardar_ticket(sesion)
                sesion.__exit__(None, None, None)

        texto = reglas.resumen([{
            'nombre': liq.persona_id.name, 'modalidad': liq.modalidad, 'total': liq.total,
            'neto': liq.neto, 'estado': dict(self._fields['state'].selection).get(liq.state),
        } for liq in hechas])
        titulo = 'Sueldos de %s%s' % (reglas.nombre_mes(desde), ' [PRUEBA: no se creó ningún comprobante]'
                                      if modo != 'activo' else '')
        self._avisar_canal('%s\n%s' % (titulo, texto))
        return {'ok': True, 'modo': modo, 'liquidaciones': hechas.ids}

    # ────────────────────── Cálculo ──────────────────────
    def _calcular(self):
        self.ensure_one()
        persona = self.persona_id
        notas = []
        if self.modalidad == 'c':
            pagado = self._monotributo_pagado()
            cuota, origen = reglas.elegir_monotributo(pagado, persona.cuota_monotributo)
            if origen == 'estimado':
                notas.append("No se encontró el pago del monotributo del mes: se usa la cuota de la ficha.")
            elif origen == 'sin_dato':
                notas.append("Sin pago de monotributo en el mes ni cuota en la ficha: la C va solo por el sueldo.")
        else:
            cuota, origen = 0.0, 'no_aplica'
        total = reglas.total_a_facturar(persona.sueldo, cuota, self.modalidad)
        a_cuenta = self._a_cuenta()
        compras = self._compras_impagas()
        neto = max(round(total - a_cuenta - compras, 2), 0.0)
        x_del_mes = self._x_del_mes()
        if self.modalidad == 'c' and x_del_mes:
            notas.append("Hay una compra X del mismo mes (%s): revertirla con nota de crédito X."
                         % ', '.join(x_del_mes.mapped('name')))
        self.write({
            'sueldo': persona.sueldo, 'monotributo': cuota, 'monotributo_origen': origen,
            'total': total, 'a_cuenta': a_cuenta, 'compras_impagas': compras, 'neto': neto,
            'state': 'prueba' if self.state != 'borrador' else 'borrador',
            'log': '\n'.join(notas) or False,
        })

    def _partner(self):
        return self.persona_id.partner_id.commercial_partner_id

    def _cuenta_proveedores(self):
        codigo = self._param(PARAM_CUENTA_PROV)
        cuenta = self.env['account.account'].search([
            ('code', '=', codigo), ('company_ids', 'in', self.company_id.id)], limit=1)
        if not cuenta:
            raise UserError("No existe la cuenta de proveedores %s." % codigo)
        return cuenta

    def _monotributo_pagado(self):
        """Débitos del mes en la cuenta de proveedores de la persona que son monotributo."""
        claves = [c.strip() for c in self._param(PARAM_CLAVES_MONO).split(',') if c.strip()]
        if not claves:
            return 0.0
        filtro = ['|'] * (2 * len(claves) - 1)
        for clave in claves:
            filtro += [('name', 'ilike', clave), ('move_id.ref', 'ilike', clave)]
        lineas = self.env['account.move.line'].search([
            ('account_id', '=', self._cuenta_proveedores().id),
            ('partner_id', '=', self._partner().id),
            ('parent_state', '=', 'posted'),
            ('date', '>=', self.periodo), ('date', '<=', self.periodo_hasta),
            ('debit', '>', 0),
        ] + filtro)
        return round(sum(lineas.mapped('debit')), 2)

    def _a_cuenta(self):
        lineas = self.env['account.move.line'].search([
            ('account_id', '=', self._cuenta_proveedores().id),
            ('partner_id', '=', self._partner().id),
            ('parent_state', '=', 'posted'),
            ('reconciled', '=', False),
            ('debit', '>', 0),
        ])
        return round(sum(lineas.mapped('amount_residual')), 2)

    def _compras_impagas(self):
        facturas = self.env['account.move'].search([
            ('move_type', '=', 'out_invoice'), ('state', '=', 'posted'),
            ('partner_id', 'child_of', self._partner().id),
            ('payment_state', 'in', ('not_paid', 'partial')),
        ])
        return round(sum(facturas.mapped('amount_residual')), 2)

    def _x_del_mes(self):
        return self.env['account.move'].search([
            ('move_type', '=', 'in_invoice'), ('state', '=', 'posted'),
            ('journal_id', '=', int(self._param(PARAM_DIARIO_X))),
            ('partner_id', '=', self._partner().id),
            ('invoice_date', '>=', self.periodo), ('invoice_date', '<=', self.periodo_hasta),
            ('payment_state', '!=', 'reversed'),
        ])

    # ────────────────────── Comprobante ──────────────────────
    def _generar_comprobante(self, sesion=None):
        """Solo en modo activo. Crea la X o la C del mes."""
        self.ensure_one()
        if self.move_id and self.move_id.state == 'posted':
            self.state = 'cargada'
            return
        persona = self.persona_id
        cuenta_gasto = persona.account_id or self.env['account.account'].search([
            ('code', '=', CUENTA_GASTO_POR_DEFECTO), ('company_ids', 'in', self.company_id.id)], limit=1)
        concepto = reglas.concepto(persona.concepto, self.periodo, self.modalidad)
        linea = {'name': concepto, 'account_id': cuenta_gasto.id, 'quantity': 1, 'price_unit': self.total}

        if self.modalidad == 'x':
            move = self.env['account.move'].create({
                'move_type': 'in_invoice',
                'journal_id': int(self._param(PARAM_DIARIO_X)),
                'partner_id': persona.partner_id.id,
                'invoice_date': self.periodo_hasta,
                'ref': 'Sueldo %s %s' % (reglas.nombre_mes(self.periodo), persona.name),
                'invoice_line_ids': [(0, 0, dict(linea, tax_ids=[(6, 0, [])]))],
            })
            move.action_post()
            self.write({'move_id': move.id, 'state': 'cargada'})
            return

        impuesto = self.env['account.tax'].browse(int(self._param(PARAM_IMPUESTO_C))).exists()
        valores = {
            'move_type': 'in_invoice',
            'journal_id': int(self._param(PARAM_DIARIO_C)),
            'partner_id': persona.partner_id.id,
            'invoice_date': self.periodo_hasta,
            'l10n_latam_document_type_id': self._tipo_factura_c().id,
            'invoice_line_ids': [(0, 0, dict(linea, tax_ids=[(6, 0, impuesto.ids)]))],
        }
        if not sesion:
            # Sin web service: queda en borrador para emitir en ARCA (Comprobantes en línea).
            if not self.move_id:
                valores['narration'] = ("Falta emitir esta C en ARCA (Comprobantes en línea, representando a %s) "
                                        "y completar número y CAE antes de publicarla." % persona.name)
                self.move_id = self.env['account.move'].create(valores)
            self.state = 'borrador'
            return

        fecha = self.periodo_hasta
        cuit = reglas.solo_digitos(persona.cuit)
        datos = sesion.emitir_factura_c(
            cuit, persona.punto_venta_arca,
            lambda numero: reglas.armar_factura_c(cuit, persona.punto_venta_arca, numero, fecha,
                                                  self.periodo, self.periodo_hasta, self.total))
        vto = datetime.strptime(datos['cae_vto'], '%Y%m%d').date() if datos.get('cae_vto') else False
        self.write({
            'punto_venta': persona.punto_venta_arca, 'numero_arca': datos['numero'],
            'cae': datos['cae'], 'cae_vto': vto,
            'qr_url': reglas.url_qr(cuit, persona.punto_venta_arca, datos['numero'], fecha, self.total, datos['cae']),
        })
        valores.update({
            'l10n_latam_document_number': reglas.numero_documento(persona.punto_venta_arca, datos['numero']),
            'ref': 'CAE %s' % datos['cae'],
        })
        if self.move_id and self.move_id.state == 'draft':
            self.move_id.write({k: v for k, v in valores.items() if k != 'invoice_line_ids'})
            move = self.move_id
        else:
            move = self.env['account.move'].create(valores)
        move.action_post()
        self.write({'move_id': move.id, 'state': 'cargada'})
        self._adjuntar_pdf(move)
        self._imputar_a_cuenta(move)

    def _tipo_factura_c(self):
        tipo = self.env.ref('l10n_ar.dc_c_f', raise_if_not_found=False)
        if not tipo:
            tipo = self.env['l10n_latam.document.type'].search([
                ('code', '=', '11'), ('country_id.code', '=', 'AR')], limit=1)
        if not tipo:
            raise UserError("No se encontró el tipo de documento «Factura C» (código 11).")
        return tipo

    def _adjuntar_pdf(self, move):
        pdf, _tipo = self.env['ir.actions.report']._render_qweb_pdf(
            'cristal_sueldos.action_report_factura_c', self.ids)
        self.env['ir.attachment'].create({
            'name': 'FC %s %s.pdf' % (reglas.numero_documento(self.punto_venta, self.numero_arca), self.persona_id.name),
            'type': 'binary', 'datas': base64.b64encode(pdf),
            'res_model': 'account.move', 'res_id': move.id, 'mimetype': 'application/pdf',
        })

    def _imputar_a_cuenta(self, move):
        """Transferencias y VEP ya pagados a cuenta se imputan a la C (regla del 21/10/2026)."""
        cuenta = self._cuenta_proveedores()
        credito = move.line_ids.filtered(lambda l: l.account_id == cuenta and not l.reconciled)
        debitos = self.env['account.move.line'].search([
            ('account_id', '=', cuenta.id), ('partner_id', '=', self._partner().id),
            ('parent_state', '=', 'posted'), ('reconciled', '=', False), ('debit', '>', 0),
        ], order='date, id')
        if credito and debitos:
            (credito | debitos).reconcile()

    def action_recalcular(self):
        for liq in self.filtered(lambda l: l.state != 'cargada'):
            liq._calcular()

    # ────────────────────── Web service ──────────────────────
    @api.model
    def _abrir_sesion_wsfe(self):
        adjuntos = self.env['ir.attachment'].sudo()
        cert = adjuntos.browse(int(self._param(PARAM_WSFE_CERT) or 0)).exists()
        clave = adjuntos.browse(int(self._param(PARAM_WSFE_CLAVE) or 0)).exists()
        if not cert or not clave:
            raise UserError("Faltan el certificado o la clave del web service (qc.sueldos.wsfe.*).")
        sesion = wsfe_emisor.SesionWsfe(
            base64.b64decode(cert.datas), base64.b64decode(clave.datas),
            produccion=self._wsfe_modo() == 'produccion',
            ticket=self._param(PARAM_WSFE_TICKET))
        return sesion.__enter__()

    @api.model
    def _guardar_ticket(self, sesion):
        if sesion.ticket:
            self.env['ir.config_parameter'].sudo().set_param(PARAM_WSFE_TICKET, sesion.ticket)

    # ────────────────────── Utilidades ──────────────────────
    @api.model
    def _param(self, clave):
        valor = self.env['ir.config_parameter'].sudo().get_param(clave)
        return valor if valor not in (None, False, '') else POR_DEFECTO.get(clave, '')

    @api.model
    def _modo(self):
        return 'activo' if (self._param(PARAM_MODO) or '').strip() == 'activo' else 'prueba'

    @api.model
    def _wsfe_modo(self):
        modo = (self._param(PARAM_WSFE_MODO) or '').strip()
        return modo if modo in ('homologacion', 'produccion') else 'apagado'

    @api.model
    def _hoy_argentina(self):
        return datetime.now(pytz.timezone(TZ_ARGENTINA)).date()

    @api.model
    def _avisar_canal(self, texto):
        canal = self.env['discuss.channel'].sudo().search([('name', '=', self._param(PARAM_CANAL))], limit=1)
        if not canal:
            _logger.info("Sueldos (sin canal %s): %s", self._param(PARAM_CANAL), texto)
            return
        canal.message_post(body=texto.replace('\n', '<br/>'), message_type='comment',
                           subtype_xmlid='mail.mt_comment')
