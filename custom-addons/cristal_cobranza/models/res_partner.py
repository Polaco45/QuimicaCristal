# -*- coding: utf-8 -*-
"""
Extensión de res.partner para cobranza.

El corazón de la "coherencia" que pidió Joaco vive acá: `cobranza_snapshot()`
separa SIEMPRE las facturas en VENCIDAS vs POR VENCER (en los próximos N días),
calcula el total vencido y los días de mora de la factura más vieja. Tanto el
reporte de estado de cuenta como el motor de cadencia usan este mismo método,
así el PDF y el mensaje nunca se contradicen.
"""
import logging
from datetime import timedelta

from odoo import models, fields, api
from odoo.tools import formatLang

from . import cobranza_guardas as guardas

_logger = logging.getLogger(__name__)

# ── Datos de la BASE que usan las guardas y que no son de este módulo ──
# Se leen de forma segura: si el modelo o el campo no existe (otra base, staging
# viejo), esa guarda no aplica y el resto sigue igual.
# Recibo provisorio de la calle: modelo manual x_cobro_provisorio. Pendiente es
# solo el estado 'enviado' («Por validar»), igual que en las acciones de la base.
PROVISORIO_MODEL = 'x_cobro_provisorio'
PROVISORIO_PENDIENTE = 'enviado'
# «Cobrar ya»: campo manual x_cobrar_ya de account.move (Sergio decidió cobrar).
CAMPO_COBRAR_YA = 'x_cobrar_ya'
# Parámetros de sistema que usan las acciones de la base (mismos nombres).
PARAM_FERIADOS = 'qc.cobranza.feriados'            # AAAA-MM-DD separadas por coma
PARAM_MODO_MINIMO = 'qc.cobranza.minimo.modo'      # 'activo' | otra cosa = prueba
PARAM_MODO_CONTADO = 'qc.contado.avisos.modo'
PARAM_MODO_PROVISORIO = 'qc.provisorio.excluye.modo'
# Cliente que nunca recibe el aviso del día del vencimiento (la base excluye el
# partner 3; es el mismo id que cristal_agent usa como SERGIO_PARTNER_ID).
PARTNER_SIN_AVISO_VENCIMIENTO = 3
# Plazos que no reciben el aviso del día del vencimiento: «Fin de mes» (6) y
# «5 días después del fin de mes» (7) tienen el resumen del día 1. Ids de la base.
PLAZOS_SIN_AVISO_VENCIMIENTO = (6, 7)

# Niveles de la cadencia = días de mora (de la factura más vencida) a los que
# se dispara cada paso. El orden importa: se escala de a un paso por vez.
COBRANZA_STAGES = [0, 5, 10, 15, 20]

STAGE_SELECTION = [
    ('0', 'Día 0 — Recordatorio (vencimiento)'),
    ('5', 'Día 5 — Seguimiento'),
    ('10', 'Día 10 — Ultimátum'),
    ('15', 'Día 15 — Llamada'),
    ('20', 'Día 20 — Visita'),
]


class ResPartner(models.Model):
    _inherit = 'res.partner'

    cobranza_exclude = fields.Boolean(
        string="Excluir de cobranza automática",
        default=False,
        help="Si está marcado, el cron de cobranza NUNCA le manda recordatorios "
             "a este cliente (ej: cuentas especiales, convenios, incobrables en "
             "gestión judicial).",
    )
    cobranza_last_stage = fields.Selection(
        STAGE_SELECTION,
        string="Último nivel de cobranza enviado",
        help="Hasta qué paso de la cadencia se le mandó al cliente. Se reinicia "
             "solo cuando el cliente cancela todo lo vencido.",
    )
    cobranza_last_action_date = fields.Date(
        string="Última acción de cobranza",
    )
    cobranza_anchor_due = fields.Date(
        string="Vencimiento ancla de la cadencia",
        help="Vencimiento de la factura MÁS vencida que disparó la cadencia "
             "actual. Mientras esa factura siga impaga, la cadencia avanza sobre "
             "ella (aunque venzan facturas nuevas: no se reinicia ni spamea). "
             "Si esa factura se cancela y queda otra deuda vencida, el ancla "
             "cambia y la cadencia arranca de nuevo desde el día 0.",
    )
    cobranza_action_ids = fields.One2many(
        'cristal.cobranza.action',
        'partner_id',
        string="Acciones de cobranza",
    )
    # ── Dashboard de deuda en tiempo real (pestaña Cobranza de la ficha) ──
    # Todos se calculan juntos en _compute_cobranza_dashboard (un solo snapshot).
    cobranza_currency_id = fields.Many2one(
        'res.currency', string="Moneda (cobranza)",
        compute='_compute_cobranza_dashboard')
    cobranza_total_vencido = fields.Monetary(
        string="Total vencido", currency_field='cobranza_currency_id',
        compute='_compute_cobranza_dashboard')
    cobranza_total_por_vencer = fields.Monetary(
        string="Por vencer (ventana)", currency_field='cobranza_currency_id',
        compute='_compute_cobranza_dashboard')
    cobranza_cant_vencidas = fields.Integer(
        string="Facturas vencidas", compute='_compute_cobranza_dashboard')
    cobranza_cant_por_vencer = fields.Integer(
        string="Facturas por vencer", compute='_compute_cobranza_dashboard')
    cobranza_dias_mora_max = fields.Integer(
        string="Días de mora (máx.)", compute='_compute_cobranza_dashboard')
    cobranza_gravedad = fields.Selection([
        ('critica', 'Crítica'),
        ('alta', 'Alta'),
        ('media', 'Media'),
        ('baja', 'Baja'),
        ('none', 'Sin deuda vencida'),
    ], string="Gravedad", compute='_compute_cobranza_dashboard')
    cobranza_overdue_move_ids = fields.Many2many(
        'account.move', string="Facturas vencidas (detalle)",
        compute='_compute_cobranza_dashboard')
    cobranza_upcoming_move_ids = fields.Many2many(
        'account.move', string="Por vencer (detalle)",
        compute='_compute_cobranza_dashboard')
    cobranza_total_vencido_display = fields.Char(
        string="Total vencido (autocompletar plantillas)",
        compute='_compute_cobranza_dashboard',
        help="Total vencido formateado (ej: '$ 81.336,00'). Autocompleta la "
             "variable {{2}} de las plantillas de cobranza (de tipo Campo), así "
             "el importe sale SIEMPRE del sistema y no de un valor a mano.",
    )

    @staticmethod
    def _cobranza_calc_gravedad(monto, dias):
        """Misma clasificación que el reporte de deudores por gravedad."""
        if monto <= 0:
            return 'none'
        if monto >= 150000 or dias >= 120:
            return 'critica'
        if monto >= 60000 or dias >= 60:
            return 'alta'
        if monto >= 20000 or dias >= 30:
            return 'media'
        return 'baja'

    def _compute_cobranza_dashboard(self):
        AccountMove = self.env['account.move']
        for partner in self:
            partner.cobranza_currency_id = partner._cobranza_currency()
            try:
                snap = partner.cobranza_snapshot()
            except Exception:  # noqa: BLE001 — nunca romper la lectura de la ficha
                snap = None
            if not snap:
                partner.cobranza_total_vencido = 0.0
                partner.cobranza_total_por_vencer = 0.0
                partner.cobranza_cant_vencidas = 0
                partner.cobranza_cant_por_vencer = 0
                partner.cobranza_dias_mora_max = 0
                partner.cobranza_gravedad = 'none'
                partner.cobranza_overdue_move_ids = AccountMove
                partner.cobranza_upcoming_move_ids = AccountMove
                partner.cobranza_total_vencido_display = \
                    partner.cobranza_format_amount(0.0)
                continue
            total_vencido = snap['total_vencido']
            partner.cobranza_total_vencido = total_vencido
            partner.cobranza_total_por_vencer = snap['total_por_vencer']
            partner.cobranza_cant_vencidas = snap['cant_vencidas']
            partner.cobranza_cant_por_vencer = snap['cant_por_vencer']
            partner.cobranza_dias_mora_max = snap['dias_mora_max']
            partner.cobranza_overdue_move_ids = snap['vencidas']
            partner.cobranza_upcoming_move_ids = snap['por_vencer']
            partner.cobranza_gravedad = partner._cobranza_calc_gravedad(
                total_vencido, snap['dias_mora_max'])
            partner.cobranza_total_vencido_display = \
                partner.cobranza_format_amount(total_vencido)

    # ────────────────────── Núcleo ──────────────────────
    def _cobranza_open_moves(self):
        """Facturas/notas de venta publicadas con saldo pendiente del cliente
        (consolidando contactos hijos bajo la entidad comercial)."""
        self.ensure_one()
        return self.env['account.move'].sudo().search([
            ('partner_id', 'child_of', self.commercial_partner_id.id),
            ('move_type', 'in', ('out_invoice', 'out_refund')),
            ('state', '=', 'posted'),
            ('payment_state', 'in', ('not_paid', 'partial')),
            ('amount_residual', '>', 0),
        ], order='invoice_date_due asc, invoice_date asc')

    def _cobranza_overdue_moves(self, today=None):
        """Sólo las vencidas (usado por el reporte para embeber comprobantes)."""
        self.ensure_one()
        today = today or fields.Date.context_today(self)
        moves = self._cobranza_open_moves()
        return moves.filtered(
            lambda m: m.invoice_date_due and m.invoice_date_due < today
        )

    def cobranza_snapshot(self, ventana_dias=5, today=None):
        """Foto de la situación del cliente para la cobranza.

        Devuelve un dict con las facturas separadas en vencidas / por vencer,
        los totales y los días de mora de la más vieja.
        """
        self.ensure_one()
        today = today or fields.Date.context_today(self)
        moves = self._cobranza_open_moves()

        vencidas = moves.filtered(
            lambda m: m.invoice_date_due and m.invoice_date_due < today)
        limite = today + timedelta(days=ventana_dias)
        por_vencer = moves.filtered(
            lambda m: m.invoice_date_due and today <= m.invoice_date_due <= limite)

        # Neteo de notas de crédito: uso el residual CON SIGNO (las facturas
        # suman, las NC restan). Con amount_residual "a secas" (siempre positivo)
        # una NC de venta se contaría como deuda de más. Ej: factura $3.992 + NC
        # $3.200 → real $792, no $7.192.
        total_vencido = sum(vencidas.mapped('amount_residual_signed'))
        total_por_vencer = sum(por_vencer.mapped('amount_residual_signed'))

        # v1.6 — Pagos a cuenta SIN IMPUTAR (Joaco 01/12/2026: "el monto adeudado lo tiene
        # que sacar del estado de cuenta real, no de la factura"). Un recibo que entró y nadie
        # aplicó a una factura deja la factura con saldo aunque la plata esté: Cultural
        # Británica figuraba debiendo $ 81.540 con $ 123.630 pagados. Se descuenta primero de
        # lo vencido (lo más viejo) y después de lo que está por vencer.
        pagos_a_cuenta = self._cobranza_unapplied_credit()
        resto = pagos_a_cuenta
        if resto > 0 and total_vencido > 0:
            aplicado = min(total_vencido, resto)
            total_vencido -= aplicado
            resto -= aplicado
        if resto > 0 and total_por_vencer > 0:
            aplicado = min(total_por_vencer, resto)
            total_por_vencer -= aplicado
            resto -= aplicado
        if pagos_a_cuenta > 0 and total_vencido <= 0:
            # Lo vencido está cubierto por lo que ya pagó: no hay mora ni nada que reclamar.
            vencidas = vencidas.browse()
        if pagos_a_cuenta > 0 and total_por_vencer <= 0:
            por_vencer = por_vencer.browse()

        # La mora y el vencimiento más antiguo se calculan SOLO sobre facturas
        # impagas (una nota de crédito no genera mora).
        vencidas_fact = vencidas.filtered(lambda m: m.move_type == 'out_invoice')
        por_vencer_fact = por_vencer.filtered(lambda m: m.move_type == 'out_invoice')
        if vencidas_fact:
            oldest_due = min(vencidas_fact.mapped('invoice_date_due'))
            dias_mora_max = (today - oldest_due).days
        else:
            oldest_due = False
            dias_mora_max = 0

        return {
            'today': today,
            'ventana_dias': ventana_dias,
            'vencidas': vencidas,
            'por_vencer': por_vencer,
            'total_vencido': total_vencido,
            'total_por_vencer': total_por_vencer,
            'total_adeudado': total_vencido + total_por_vencer,
            'oldest_due': oldest_due,
            'dias_mora_max': dias_mora_max,
            'cant_vencidas': len(vencidas_fact),
            'cant_por_vencer': len(por_vencer_fact),
            'pagos_a_cuenta': pagos_a_cuenta,
            'saldo_a_favor': resto,
        }

    def _cobranza_unapplied_credit(self):
        """Lo que el cliente pagó y todavía no se imputó a ninguna factura: saldos a favor
        abiertos en la cuenta corriente (por cobrar) que no vienen de una factura ni de una
        nota de crédito (esas ya se netean por su saldo). Siempre positivo o cero."""
        self.ensure_one()
        lines = self.env['account.move.line'].sudo().search([
            ('partner_id', 'child_of', self.commercial_partner_id.id),
            ('parent_state', '=', 'posted'),
            ('account_id.account_type', '=', 'asset_receivable'),
            ('reconciled', '=', False),
            ('amount_residual', '<', 0),
            ('move_id.move_type', 'not in', ('out_invoice', 'out_refund')),
        ])
        return max(0.0, -sum(lines.mapped('amount_residual')))

    # ────────────────────── Guardas: cuándo NO se avisa ──────────────────────
    def _cobranza_guardas(self, tipo=guardas.CADENCIA, snap=None, config=None, hoy=None,
                          facturas=None, incluir_dia=True):
        """Motivo por el que a este cliente NO le sale el aviso; '' si le sale.

        Es el ÚNICO lugar donde se deciden las guardas (día no hábil, excluido,
        mínimo, contado sin decisión y recibo provisorio por validar). Lo usan el
        motor (_cobranza_decide_stage) y cualquier acción de la base:

            motivo = partner._cobranza_guardas('vencimiento')
            if motivo:
                continue

        tipo:        'cadencia', 'vencimiento' (aviso del día) o 'resumen' (día 1).
        facturas:    en el resumen, las facturas que entran en ese resumen (si no
                     se pasan, todas las abiertas del cliente).
        incluir_dia: False para no mirar si hoy es día hábil (lo usa el motor: la
                     cadencia de la base corre igual los días no hábiles, sin envíos).
        """
        detalle = self._cobranza_guardas_detalle(
            tipo=tipo, snap=snap, config=config, hoy=hoy, facturas=facturas,
            incluir_dia=incluir_dia)
        return detalle['frena'][1] if detalle['frena'] else ''

    def _cobranza_guardas_detalle(self, tipo=guardas.CADENCIA, snap=None, config=None,
                                  hoy=None, facturas=None, incluir_dia=True):
        """Igual que _cobranza_guardas pero devuelve el detalle:
        {'frena': (código, texto) o None, 'prueba': [(código, texto), ...]}.
        'prueba' trae las guardas que se cumplen pero están en modo prueba (el
        aviso sale igual): sirve para dejarlas anotadas, como hace hoy la base."""
        self.ensure_one()
        partner = self.commercial_partner_id
        hoy = hoy or self._cobranza_hoy()
        if incluir_dia:
            no_habil = self._cobranza_dia_no_habil(hoy)
            if no_habil:
                return {'frena': no_habil, 'prueba': []}
        if config is None:
            config = self.env['cristal.agent.config'].sudo().get_active()
        minimo = (config or self.env['cristal.agent.config']).cobranza_get_min_amount()

        excluido = bool(partner.cobranza_exclude)
        total_vencido = saldo_abierto = 0.0
        retenido = False
        if tipo == guardas.CADENCIA:
            if snap is None:
                snap = partner.cobranza_snapshot(
                    ventana_dias=(config and config.cobranza_ventana_dias) or 5, today=hoy)
            total_vencido = snap['total_vencido']
            retenido = partner._cobranza_contado_retenido(
                partner._cobranza_facturas_abiertas(vencidas_al=hoy))
        elif tipo == guardas.VENCIMIENTO:
            # La base también respeta la exclusión del contacto de la factura y
            # nunca le manda este aviso al partner 3.
            excluido = (excluido or bool(self.cobranza_exclude)
                        or partner.id == PARTNER_SIN_AVISO_VENCIMIENTO)
            saldo_abierto = sum(partner._cobranza_facturas_abiertas().mapped('amount_residual'))
        elif tipo == guardas.RESUMEN:
            if facturas is None:
                facturas = partner._cobranza_facturas_abiertas()
            retenido = partner._cobranza_contado_retenido(facturas)

        return guardas.evaluar_cliente(
            tipo,
            excluido=excluido,
            total_vencido=total_vencido,
            saldo_abierto=saldo_abierto,
            minimo=minimo,
            minimo_activo=self._cobranza_modo_activo(PARAM_MODO_MINIMO),
            es_contado_retenido=retenido,
            contado_activo=self._cobranza_modo_activo(PARAM_MODO_CONTADO),
            provisorios=partner._cobranza_provisorios_pendientes(),
            provisorio_activo=self._cobranza_modo_activo(PARAM_MODO_PROVISORIO),
        )

    @api.model
    def _cobranza_modo_activo(self, parametro):
        """True solo si el parámetro vale exactamente 'activo' (como en la base)."""
        return self.env['ir.config_parameter'].sudo().get_param(parametro) == 'activo'

    @api.model
    def _cobranza_hoy(self):
        """Fecha de hoy en la zona horaria del negocio."""
        from odoo.addons.cristal_agent.services import helpers as agent_helpers
        return agent_helpers.now_ar(self.env).date()

    @api.model
    def _cobranza_feriados(self):
        """Feriados para los avisos, como conjunto de 'AAAA-MM-DD'.

        Fuente: el parámetro qc.cobranza.feriados, el mismo que usan las acciones
        de la base. Solo si ese parámetro está vacío se usa de respaldo el
        calendario de cristal_agent (feriados nacionales del código + «Días
        cerrados» de la configuración), para que un parámetro borrado no haga
        salir avisos en feriados.
        """
        feriados = guardas.parse_feriados(
            self.env['ir.config_parameter'].sudo().get_param(PARAM_FERIADOS))
        if feriados:
            return feriados
        from odoo.addons.cristal_agent.services import helpers as agent_helpers
        respaldo = set(agent_helpers.AR_HOLIDAYS)
        try:
            respaldo |= set(agent_helpers._configured_closed_dates(self.env))
        except Exception:  # noqa: BLE001 — el respaldo nunca tiene que romper
            _logger.exception("Cobranza: no se pudieron leer los días cerrados de la config")
        return respaldo

    @api.model
    def _cobranza_dia_no_habil(self, fecha):
        """(código, texto) si ese día no salen avisos (sábado, domingo o feriado); None si sí."""
        return guardas.motivo_dia(fecha, self._cobranza_feriados())

    def _cobranza_facturas_abiertas(self, vencidas_al=None):
        """Facturas de venta publicadas con saldo del cliente (la misma búsqueda
        que hacen las acciones de la base). Con `vencidas_al`, solo las vencidas
        antes de esa fecha."""
        self.ensure_one()
        dominio = [
            ('commercial_partner_id', '=', self.commercial_partner_id.id),
            ('move_type', '=', 'out_invoice'),
            ('state', '=', 'posted'),
            ('payment_state', 'in', ('not_paid', 'partial')),
            ('amount_residual', '>', 0),
        ]
        if vencidas_al:
            dominio.append(('invoice_date_due', '<', vencidas_al))
        return self.env['account.move'].sudo().search(dominio)

    def _cobranza_provisorios_pendientes(self):
        """Cantidad de recibos provisorios de la calle «Por validar» del cliente."""
        self.ensure_one()
        if PROVISORIO_MODEL not in self.env:
            return 0
        Provisorio = self.env[PROVISORIO_MODEL].sudo()
        if 'x_partner_id' not in Provisorio._fields or 'x_estado' not in Provisorio._fields:
            return 0
        return Provisorio.search_count([
            ('x_partner_id', 'child_of', self.commercial_partner_id.id),
            ('x_estado', '=', PROVISORIO_PENDIENTE),
        ])

    def _cobranza_contado_retenido(self, facturas):
        """True si esas facturas son de CONTADO sin cobrar y Sergio todavía no
        decidió plazo ni «cobrar ya» (ver cobranza_guardas.contado_retenido).
        Si el campo x_cobrar_ya no existe en esta base, la guarda no aplica."""
        self.ensure_one()
        if not facturas or CAMPO_COBRAR_YA not in facturas._fields:
            return False
        return guardas.contado_retenido(
            self.commercial_partner_id.property_payment_term_id.id,
            [(m.invoice_payment_term_id.id, bool(m[CAMPO_COBRAR_YA])) for m in facturas])

    def _cobranza_factura_sin_aviso_vencimiento(self, factura):
        """Motivo por el que una factura no recibe el aviso del día del
        vencimiento ('' si lo recibe). Reglas de la acción de la base: no toma
        facturas sin plazo (vencen el mismo día), ni las de «Fin de mes» y «5
        días después del fin de mes» (tienen el resumen del día 1), ni el resto
        chico de un cobro (pago parcial con saldo de hasta el 5 % del total)."""
        plazo = factura.invoice_payment_term_id
        if not plazo:
            return "la factura no tiene plazo: vence el mismo día"
        if plazo.id in PLAZOS_SIN_AVISO_VENCIMIENTO:
            return "el plazo «%s» tiene el resumen del día 1" % plazo.display_name
        if guardas.es_resto_de_cobro(factura.payment_state, factura.amount_residual,
                                     factura.amount_total):
            return "es el resto de un cobro (hasta el 5 % del total)"
        return ''

    # ────────────────────── Helpers de formato ──────────────────────
    def _cobranza_currency(self):
        self.ensure_one()
        return self.company_id.currency_id or self.env.company.currency_id

    def cobranza_format_amount(self, amount):
        """Formatea un importe en la moneda de la compañía (ej: '$ 81.336,00')."""
        self.ensure_one()
        return formatLang(
            self.env, amount, currency_obj=self._cobranza_currency())

    def _cobranza_billing_contact(self):
        """Contacto al que se le manda el recordatorio: la dirección de
        facturación de la entidad comercial. Si no tiene una definida,
        address_get devuelve la propia entidad comercial."""
        self.ensure_one()
        commercial = self.commercial_partner_id
        addr = commercial.address_get(['invoice'])
        contact = self.browse(addr.get('invoice')) if addr.get('invoice') else commercial
        return contact or commercial

    def cobranza_dias_mora(self, move, today=None):
        """Días de mora de una factura puntual (>=0)."""
        today = today or fields.Date.context_today(self)
        if not move.invoice_date_due:
            return 0
        return max((today - move.invoice_date_due).days, 0)
