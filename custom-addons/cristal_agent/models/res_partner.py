# -*- coding: utf-8 -*-
"""
Extensión de res.partner con los campos que el agente necesita
para llevar registro del cliente como un empleado lo haría.
"""
import logging
from datetime import datetime, timedelta
from odoo import models, fields, api

_logger = logging.getLogger(__name__)


class ResPartner(models.Model):
    _inherit = 'res.partner'

    # ─────────── Cierre de recepciones (5/12/2026) ───────────
    # Cómo llega la mercadería del proveedor: decide si se carga el flete de Cuarto de
    # Milla al cerrar la recepción (criterio fletes_cuarto_de_milla). Vacío = se deduce
    # por la ciudad y, si no se puede, va al parte (models/agent_cierre_recepciones.py).
    qc_flete = fields.Selection([
        ('cuarto_de_milla', 'Lo trae Cuarto de Milla'),
        ('sin_flete', 'Sin flete (Río Cuarto o lo trae el proveedor)'),
        ('retira', 'Lo retira Sergio'),
    ], string="Flete", copy=False,
        help="Cómo llega la mercadería de este proveedor. Con «Lo trae Cuarto de Milla», al "
             "confirmarse su factura se carga el flete (4 %, o 2,5 % en materias primas y "
             "cuñetes de cloro) sobre el neto, como costo en destino de la recepción.")
    qc_compra_con_lista = fields.Boolean(
        string="Trabaja con lista de precios", copy=False,
        help="Si está marcado, el precio de proveedor sale de su lista: una factura que "
             "difiere más de 1 % no cambia la ficha y va al parte para revisar.")

    # ─────────── Referencia a la memoria del agente (v1.9.5) ───────────
    # Computed con search, NO almacenado. Hace que `partner.agent_memory_id.client_type`
    # funcione en domains de Odoo (necesario para filtrar runs/actions por tipo).
    agent_memory_id = fields.Many2one(
        'cristal.agent.memory',
        string="Memoria del agente",
        compute='_compute_agent_memory_id',
        search='_search_agent_memory_id',
        help="Memoria de Cristal Agent vinculada a este partner.",
    )

    def _compute_agent_memory_id(self):
        Memory = self.env['cristal.agent.memory'].sudo()
        memories = Memory.search([('partner_id', 'in', self.ids)])
        mapping = {m.partner_id.id: m for m in memories}
        for p in self:
            p.agent_memory_id = mapping.get(p.id, False)

    def _search_agent_memory_id(self, operator, value):
        # Permite domains tipo [('agent_memory_id.client_type', '=', 'mayorista')]
        Memory = self.env['cristal.agent.memory'].sudo()
        memories = Memory.search([])
        return [('id', 'in', memories.mapped('partner_id').ids)]

    # ─────────── Lo que sabe el bot del cliente (texto libre acumulativo) ───────────
    agent_observations = fields.Text(
        string="Observaciones del agente",
        help="El agente escribe acá lo que va aprendiendo del cliente: "
             "preferencias, patrones de compra, episodios destacados, etc. "
             "Se actualiza automáticamente.",
    )

    # ─────────── Segmentación geográfica (v1.11.0) ───────────
    # El bot captura SIEMPRE de qué ciudad/zona es el cliente durante la
    # calificación. La ciudad va al campo nativo `city`; acá guardamos la zona
    # de reparto normalizada para poder segmentar y planificar expansión.
    agent_zone = fields.Selection([
        ('rio_cuarto', 'Río Cuarto'),
        ('las_higueras', 'Las Higueras'),
        ('ruta_camion', 'Ruta del camión'),
        ('fuera_zona', 'Fuera de zona (expansión futura)'),
        ('other', 'Otra (sin clasificar)'),
        ('unknown', 'No relevada'),
    ], string="Zona de reparto", default='unknown', index=True, tracking=True,
        help="Zona del cliente para segmentar reparto. 'Fuera de zona' = lead "
             "para cuando expandamos. Se completa durante la calificación.")

    # ─────────── Ruta del camión mayorista (v1.32) ───────────
    # Circuito de la ruta del camión. Se resuelve de la etiqueta de
    # circuito ya cargada (35/32/50/51) o, si no tiene, de la ciudad normalizada.
    # Se puede fijar a mano. Al setearlo se AGREGA la etiqueta del circuito (nunca
    # se quitan otras etiquetas).
    truck_circuit_id = fields.Many2one(
        'cristal.agent.circuit', string="Circuito de ruta (camión)",
        index=True, tracking=True,
        help="Circuito de la ruta del camión mayorista. Vacío = Río Cuarto o fuera de circuito.")

    # ─────────── Sistema de niveles (Fase 4 de la estrategia mayorista) ───────────
    agent_level = fields.Selection([
        ('none', 'Sin nivel asignado'),
        ('bronce', 'BRONCE'),
        ('plata', 'PLATA'),
        ('oro', 'ORO'),
    ], string="Nivel mayorista", default='none', tracking=True)

    agent_level_computed_at = fields.Datetime(
        string="Nivel calculado el",
        help="Última vez que el cron mensual recalculó el nivel.",
    )

    agent_monthly_volume_avg = fields.Float(
        string="Volumen mensual promedio (últimos 3 meses)",
        digits='Product Price',
        help="Calculado automáticamente cada mes basándose en account.move (facturas).",
    )

    agent_grace_period_until = fields.Date(
        string="Mes de gracia hasta",
        help="Si bajó de nivel, mantiene beneficios hasta esta fecha. Default: 1 mes desde la bajada.",
    )

    # ─────────── Estrategia comercial (en qué fase está este cliente) ───────────
    agent_strategy_phase = fields.Selection([
        ('not_qualified', 'No calificado'),
        ('disqualified_to_crilimp', 'Derivado a CRILIMP'),
        ('phase_1_qualifying', 'Fase 1 — Calificando'),
        ('phase_1_qualified', 'Fase 1 — Calificado, esperando muestra'),
        ('phase_2_post_sample', 'Fase 2 — Post-muestra (días 0-15)'),
        ('phase_3_first_purchase_done', 'Fase 3 — 1ra compra hecha'),
        ('phase_3_onboarding', 'Fase 3 — Onboarding (días 0-25)'),
        ('phase_4_active_customer', 'Fase 4 — Cliente activo (con nivel)'),
        ('phase_5_loyalty', 'Fase 5 — En programa de fidelización'),
        ('churning', 'En riesgo de churn'),
        ('lost', 'Perdido (>45 días sin compra)'),
        ('reactivated', 'Recuperado'),
    ], string="Fase comercial actual", default='not_qualified', tracking=True)

    agent_phase_started_at = fields.Datetime(
        string="Fase iniciada el",
    )

    # ─────────── No contactar (v1.42) ───────────
    # Joaco (27/10/2026): "los que dijeron que no venden insumos o que no les
    # interesa que les sigas escribiendo, sacalos del flujo de venta". No reciben
    # cadencias, seguimientos, envíos de los lunes ni avisos de la ruta. Si ESCRIBEN
    # ellos, Claudio los atiende normal (y puede desmarcarlos si vuelven a comprar).
    agent_opt_out = fields.Boolean(
        string="No contactar (no quiere propuestas)", tracking=True, copy=False,
        help="Pidió no recibir más mensajes, no le interesa o no vende limpieza. "
             "Sale de todos los envíos y seguimientos automáticos.")
    agent_opt_out_reason = fields.Char(string="Motivo de no contactar", copy=False)
    agent_opt_out_date = fields.Datetime(string="Desde", copy=False)
    # v1.43 — último recordatorio de recompra agendado (no repetir antes de su intervalo).
    agent_reorder_reminder_date = fields.Date(string="Último aviso de recompra", copy=False)

    OPT_OUT_TAG = 'No contactar'

    def set_agent_opt_out(self, reason, active=True):
        """Marca/desmarca 'No contactar' + etiqueta (para filtrar envíos manuales)."""
        Tag = self.env['res.partner.category'].sudo()
        tag = Tag.search([('name', '=', self.OPT_OUT_TAG)], limit=1)
        if not tag and active:
            tag = Tag.create({'name': self.OPT_OUT_TAG})
        for p in self.sudo():
            vals = {'agent_opt_out': active,
                    'agent_opt_out_reason': (reason or '')[:250] if active else False,
                    'agent_opt_out_date': fields.Datetime.now() if active else False}
            if tag:
                vals['category_id'] = [(4 if active else 3, tag.id)]
            p.write(vals)
            p.append_agent_observation(
                ("⛔ NO CONTACTAR: " if active else "✅ Vuelve al flujo de venta: ")
                + (reason or ''))
        return True

    # ─────────── Última actividad detectada por el agente ───────────
    agent_last_inbound_at = fields.Datetime(
        string="Último mensaje recibido",
    )
    agent_last_outbound_at = fields.Datetime(
        string="Último mensaje enviado",
    )
    agent_last_purchase_at = fields.Datetime(
        string="Última compra",
        compute='_compute_last_purchase',
    )
    agent_days_since_last_purchase = fields.Integer(
        string="Días desde última compra",
        compute='_compute_days_since_last_purchase',
    )

    # ─────────── Detección de churn ───────────
    agent_churn_score = fields.Float(
        string="Churn score (0-100)",
        default=0.0,
        help="Cuánto más alto, más probable que el cliente deje de comprar. "
             "Calculado por cron diario.",
    )
    agent_churn_signals = fields.Text(
        string="Señales de churn detectadas",
        help="JSON con las señales que el bot detectó.",
    )

    # ─────────── Programa de referidos ───────────
    agent_referred_by_id = fields.Many2one(
        'res.partner',
        string="Cliente que lo refirió",
    )
    agent_referrals_count = fields.Integer(
        string="Referidos hechos",
        compute='_compute_referrals_count',
    )

    # ─────────── Computeds ───────────
    @api.depends_context('uid')
    def _compute_last_purchase(self):
        SaleOrder = self.env['sale.order'].sudo()
        for partner in self:
            sale = SaleOrder.search([
                ('partner_id', '=', partner.id),
                ('state', 'in', ['sale', 'done']),
            ], order='date_order desc', limit=1)
            partner.agent_last_purchase_at = sale.date_order if sale else False

    @api.depends('agent_last_purchase_at')
    def _compute_days_since_last_purchase(self):
        now = fields.Datetime.now()
        for partner in self:
            if partner.agent_last_purchase_at:
                delta = now - partner.agent_last_purchase_at
                partner.agent_days_since_last_purchase = delta.days
            else:
                partner.agent_days_since_last_purchase = -1

    @api.depends_context('uid')
    def _compute_referrals_count(self):
        for partner in self:
            partner.agent_referrals_count = self.search_count([
                ('agent_referred_by_id', '=', partner.id)
            ])

    # ─────────── Sync etiqueta de circuito (v1.32) ───────────
    @api.model_create_multi
    def create(self, vals_list):
        partners = super().create(vals_list)
        partners.filtered('truck_circuit_id')._sync_circuit_tag()
        return partners

    def write(self, vals):
        res = super().write(vals)
        if 'truck_circuit_id' in vals and not self.env.context.get('skip_circuit_tag_sync'):
            self.filtered('truck_circuit_id')._sync_circuit_tag()
        return res

    def _sync_circuit_tag(self):
        """AGREGA la etiqueta del circuito al partner. Nunca quita etiquetas
        (tampoco otras de circuito): la fuente de verdad son las ya cargadas."""
        for partner in self:
            cat = partner.truck_circuit_id.partner_category_id
            if cat and cat not in partner.category_id:
                partner.with_context(skip_circuit_tag_sync=True).write(
                    {'category_id': [(4, cat.id)]})

    # ─────────── Helpers ───────────
    def is_mayorista(self):
        """Devuelve True si tiene la etiqueta Mayorista (id 16)."""
        self.ensure_one()
        return any(t.name == 'Mayorista' for t in self.category_id)

    def is_consumidor_final(self):
        """Devuelve True si tiene la etiqueta Consumidor Final (id 2)."""
        self.ensure_one()
        return any(t.name == 'Consumidor Final' for t in self.category_id)

    def is_empresa(self):
        """Devuelve True si tiene la etiqueta EMPRESA (id 1)."""
        self.ensure_one()
        return any(t.name == 'EMPRESA' for t in self.category_id)

    def append_agent_observation(self, text):
        """Agrega una observación al campo de observaciones."""
        self.ensure_one()
        timestamp = fields.Datetime.now().strftime('%Y-%m-%d %H:%M')
        existing = self.agent_observations or ""
        new_entry = f"[{timestamp}] {text}"
        # Mantenemos solo las últimas ~50 observaciones para no explotar
        lines = (existing.split('\n') if existing else [])[-49:] + [new_entry]
        self.agent_observations = '\n'.join(lines)
        _logger.info("📝 Observación agregada para %s: %s", self.name, text[:80])

    def compute_monthly_volume(self, months=3):
        """
        Calcula el volumen mensual promedio del partner basado en facturas
        de venta confirmadas en los últimos N meses.
        """
        self.ensure_one()
        date_from = fields.Datetime.now() - timedelta(days=30 * months)
        invoices = self.env['account.move'].sudo().search([
            ('partner_id', '=', self.id),
            ('move_type', '=', 'out_invoice'),
            ('state', '=', 'posted'),
            ('invoice_date', '>=', date_from.date()),
        ])
        total = sum(inv.amount_untaxed_signed for inv in invoices)
        avg = total / months if months else 0
        self.agent_monthly_volume_avg = avg
        return avg
