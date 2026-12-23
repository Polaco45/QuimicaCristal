# -*- coding: utf-8 -*-
"""
v1.52 — Ciclo de vida del mayorista y "próxima mejor acción" (NBA).

Joaco (02/11/2026): "quiero que mi cliente mayorista sea totalmente autogestionado
por la IA". Primer bloque (fase 0 + fase 1 en seco del plan):

1. `res.partner.agent_lifecycle`: en qué etapa está cada mayorista, calculado todas
   las noches a partir de DATOS (pedidos, cotizaciones, mensajes), nunca de lo que
   diga el bot. Etapas: lead → calificado sin cotizar → cotizado sin comprar →
   cliente nuevo → activo → en riesgo → dormido → perdido / no contactar.
2. `res.partner.agent_origin_code`: de qué anuncio (o canal) vino el contacto. Se
   captura en el primer mensaje de WhatsApp (código corto tipo "MAY-SUAV" o la frase
   prellenada del anuncio) y se copia al origen del lead en el CRM.
3. `cristal.agent.nba`: una sola próxima acción por cliente y por semana, elegida por
   etapa y días transcurridos, con grupo de control. En modo "en seco" solo registra
   qué haría; en modo "real" agenda la actividad para Claudio (que ya ejecuta
   actividades con ventana, plantilla, horario y "No contactar" resueltos).

Nada de esto manda mensajes por sí mismo.
"""
import hashlib
import logging
import re
from datetime import timedelta
from statistics import median

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

LIFECYCLE = [
    ('lead', 'Lead (sin calificar)'),
    ('qualified_no_quote', 'Calificado sin cotizar'),
    ('quoted_no_order', 'Cotizado sin comprar'),
    ('new_customer', 'Cliente nuevo (1 compra)'),
    ('active', 'Activo'),
    ('at_risk', 'En riesgo'),
    ('dormant', 'Dormido'),
    ('lost', 'Perdido'),
    ('no_contact', 'No contactar'),
]

DEFAULT_CYCLE_DAYS = 30
NEW_CUSTOMER_DAYS = 60
LOST_DAYS = 180
GAP_DAYS = 7              # nunca dos acciones automáticas en 7 días
LIVE_CONVERSATION_DAYS = 3  # si escribió hace menos de 3 días, Claudio ya está hablando
CONVERSION_DAYS = 7

ORIGIN_CODE_RE = re.compile(r'\b([A-Z]{2,5}-[A-Z0-9]{2,8})\b')
# Prefijos válidos de los códigos de anuncio (param cristal_agent.origin_prefixes, separados
# por coma). Evita tomar "COVID-19" o "RE-X" como un anuncio.
DEFAULT_ORIGIN_PREFIXES = 'MAY,RUTA,CF,GAS,INST,PROMO,REF'
ORGANIC_CODE = 'ORGANICO'

# Catálogo de acciones: código → (etiqueta, canal, instrucción para Claudio).
ACTIONS = {
    'q_lista_pregunta': (
        "Calificado sin cotizar · día 3: lista + pregunta concreta", 'claudio',
        "Este cliente ya dijo de dónde es y qué hace, pero todavía no le armamos ninguna "
        "cotización. Si no tiene la lista, mandásela (generate_pricelist_pdf). Preguntale "
        "UNA cosa concreta: qué producto mueve más y cuántos litros por mes, y ofrecé "
        "cotizarle 2 productos para que vea el precio final con envío."),
    'q_combo': (
        "Calificado sin cotizar · día 10: combo de entrada", 'claudio',
        "Pasaron 10 días desde que lo calificamos y no cotizó nada. Ofrecele UNO de los "
        "COMBOS DE ENTRADA del contexto (el que mejor le quede según lo que sabés de él; si "
        "no sabés, preguntá cuánto quiere invertir) con qué trae, el precio y cuánto ahorra, "
        "y cotizalo con quote_entry_combo si dice que sí."),
    # v1.64 — Conversión, punto 3: los leads sin calificar ya no quedan quietos.
    'l_pregunta_1': (
        "Lead sin calificar · día 3: segunda pregunta", 'claudio',
        "Este contacto nos escribió hace unos días pero todavía no sabemos de dónde es ni "
        "qué hace. En una línea preguntale de qué localidad es y si tiene un comercio o "
        "revende (o si es para su casa), y ofrecé pasarle la lista mayorista."),
    'l_pregunta_2': (
        "Lead sin calificar · día 10: tercera pregunta", 'claudio',
        "Segundo intento con un contacto que no contestó. Una línea: si tiene un negocio le "
        "pasamos la lista mayorista. Si no le interesa, que nos avise y no le escribimos más "
        "(mark_opt_out si dice que no)."),
    # v1.64 — Conversión, punto 4: cierre con plazo real (la cotización se cancela sola
    # al vencer, automatización 66).
    'c_vence': (
        "Cotizado · la cotización vence: cierre con plazo", 'claudio',
        "Su cotización vence en uno o dos días (número y fecha en el motivo; al vencer se "
        "cancela sola). Recordale en una línea que si la confirma antes de esa fecha "
        "mantiene esos precios y ofrecé confirmarla ya: dirección, bidones y forma de pago, "
        "y confirm_order. Mirá la cotización con search_orders; no repitas el total de "
        "memoria."),
    'q_oferta_mes': (
        "Calificado sin cotizar · día 30: oferta vigente", 'claudio',
        "Un mes sin cotizar. Buscá la oferta vigente (search_offers only_proactive=true) y "
        "pasásela en una línea con precio. Si no hay oferta, preguntá si sigue interesado "
        "o si prefiere que no le escribamos más (mark_opt_out si dice que no)."),
    'c_objecion': (
        "Cotizado sin comprar · día 15: objeción", 'claudio',
        "Le mandamos una cotización hace 15 días y no la cerró (ya se le hizo el "
        "seguimiento de los días 1 y 3). Preguntale directo qué lo frenó: precio, cantidad, "
        "entrega o forma de pago, y ofrecé ajustar la cotización (menos litros, retiro en "
        "planta sin mínimo, otro producto). No repitas el total de memoria: mirá la "
        "cotización con search_orders."),
    'c_promo': (
        "Cotizado sin comprar · día 30: promo o envío", 'claudio',
        "Un mes desde la cotización sin compra. Pasale la oferta vigente (search_offers) o "
        "recordale que retirando en planta no hay mínimo. Una línea, sin insistir."),
    'c_ultima': (
        "Cotizado sin comprar · día 60: último mensaje", 'claudio',
        "Dos meses sin respuesta. Último mensaje, cordial: que cuando necesite productos "
        "nos escriba y le armamos la cotización al precio del día. Si no responde, no se "
        "lo vuelve a escribir (lo marca el sistema)."),
    'n_chequeo': (
        "Cliente nuevo · día 3: chequeo post-compra", 'claudio',
        "Hizo su primera compra hace 3 días. Preguntale cómo le fueron los productos y "
        "cómo viene la venta. Guardá lo que diga con update_observation. Si en su contexto "
        "figura un CUPÓN vigente, contáselo en una línea: por ser su primera compra tiene "
        "ese descuento en el próximo pedido, con la fecha de vencimiento."),
    # v1.70 — Retención (Joaco 12/11/2026): seguimiento del cupón de 2ª compra.
    'k_cupon_2': (
        "Cliente nuevo · día 11: recordatorio del cupón", 'claudio',
        "Tiene un cupón de segunda compra vigente (porcentaje, tope y vencimiento en su "
        "contexto). Preguntale cuál de los productos que llevó le rota mejor y recordale el "
        "cupón con la fecha exacta en que vence. Ofrecé reponer lo que llevó (search_orders) "
        "y sumá UN complemento. Si es de la ruta, pasale la próxima fecha del camión."),
    'k_cupon_3': (
        "Cliente nuevo · día 18: el cupón vence", 'claudio',
        "Su cupón de segunda compra vence en pocos días (fecha en su contexto). Último "
        "aviso, corto: si repone antes de esa fecha lo usa; ofrecé armarle la cotización "
        "ya con lo que llevó la primera vez. Sin presionar."),
    # v1.70 — Recuperación escalonada y adelantada (el 83 % de las recompras pasa antes
    # del día 45): día 30 pregunta, día 40 envío sin cargo, día 55 cupón 10 %.
    'w_motivo': (
        "Sin recompra · día 30: ¿qué pasó?", 'claudio',
        "Hace un mes que no pide. SIN oferta: preguntale en una línea, con interés real, "
        "cómo le fue con los productos y si hubo algo que no le cerró (producto, entrega, "
        "precio, bidones). Guardá el motivo con update_observation. Si fue un problema "
        "nuestro, pedí disculpas y usá derive_delivery_issue."),
    'w_envio': (
        "Sin recompra · día 40: envío sin cargo", 'claudio',
        "Hace 40 días que no pide. Ya tiene cargado ENVÍO SIN CARGO para su próximo pedido "
        "por dos semanas (figura en su contexto; en la ruta del camión se mantiene el "
        "mínimo de compra). Contáselo en una línea y ofrecé reponer lo que llevaba."),
    'w_cupon': (
        "Sin recompra · día 55: cupón 10 % por única vez", 'claudio',
        "Casi dos meses sin pedir. Ya tiene cargado un cupón del 10 % por única vez (tope y "
        "vencimiento en su contexto). Contáselo en una línea, con la fecha, y ofrecé armarle "
        "la cotización con lo que llevaba. Si dice que no vende más, mark_opt_out."),
    'n_producto_top': (
        "Cliente nuevo · día 10: producto que más rota", 'claudio',
        "Preguntale cuál de los productos que llevó le está rotando mejor; guardalo con "
        "update_observation (sirve para la reposición). Si menciona uno que no llevó, "
        "cotizáselo."),
    'n_segunda_compra': (
        "Cliente nuevo · día 20: segunda compra", 'claudio',
        "Compró una vez hace 20 días. Ofrecé reponer lo que llevó (search_orders te da el "
        "pedido) y sumá UN complemento (suggest_products). Si es de la ruta, pasale la "
        "próxima fecha del camión (get_route_info)."),
    'n_reposicion': (
        "Cliente nuevo · día 45 sin recompra: reposición", 'claudio',
        "45 días desde su única compra. Preguntale si ya se le terminó y ofrecé reponer "
        "lo mismo con la oferta vigente si aplica."),
    'a_reposicion': (
        "Activo · le toca reponer", 'claudio',
        "Cliente que compra seguido y ya pasó su intervalo habitual. Ofrecé reponer sus "
        "productos habituales (search_orders) y sumá UN complemento con suggest_products. "
        "Corto, como quien avisa."),
    'r_reactivacion_1': (
        "En riesgo · reactivación 1: te extrañamos", 'claudio',
        "Lleva más de 1,5 ciclos sin comprar. Mensaje corto: que no lo vimos hace un tiempo, "
        "preguntá si cambió algo (proveedor, precio, rubro) y ofrecé cotizar al precio de "
        "hoy. Guardá el motivo con update_observation."),
    'r_reactivacion_2': (
        "En riesgo · reactivación 2: motivo concreto", 'claudio',
        "Segundo intento, dos semanas después del primero. Pasale un motivo concreto para "
        "volver: la oferta vigente (search_offers) o el producto que más llevaba a precio de "
        "hoy. Si dice que no vende más, mark_opt_out."),
    'd_reactivacion_3': (
        "Dormido · reactivación 3: último aviso", 'claudio',
        "Más de 3 ciclos sin comprar. Último mensaje: que la puerta queda abierta y que "
        "cuando quiera le cotizamos al precio del día. Sin oferta agresiva, sin insistir."),
    'd_visita': (
        "Dormido · llamada", 'visit',
        "Cliente dormido de Río Cuarto / Las Higueras con ticket alto, sin respuesta al cupón: "
        "conviene una llamada en vez de otro mensaje."),
    # v1.57 — acciones transversales (no dependen de la etapa)
    'a_ruta_proxima': (
        "Ruta · saltó una pasada: próxima salida", 'claudio',
        "Cliente de la ruta del camión que NO pidió en la última pasada. El camión vuelve en "
        "pocos días: avisale la fecha exacta (get_route_info) y ofrecé reponer lo que llevó "
        "la vez anterior (search_orders), con el cierre de preventa. Una línea, tono de "
        "aviso, sin presionar."),
    'a_encuesta': (
        "Activo · encuesta post-compra (plantilla)", 'template',
        "Se manda sola la plantilla de satisfacción con botones; la respuesta la registra "
        "el sistema y Claudio la sigue en la charla."),
    'o_ritual': (
        "Oro · ritual mensual", 'claudio',
        "Cliente nivel ORO, primera semana del mes. Mensaje de reconocimiento, corto y "
        "concreto: gracias por el mes, le recordás su beneficio (descuento ORO aplicado "
        "solo en cada cotización) y preguntás si necesita algo para arrancar el mes. "
        "Si le toca reponer, ofrecelo (search_orders). Nada de oferta genérica."),
    # v1.62 — campaña quincenal de referidos (punto 14 de captación)
    'f_referidos': (
        "Activo · pedir referidos", 'claudio',
        "Cliente activo que compró hace poco. Pedile en dos líneas, cálido y sin presión, si "
        "conoce otro negocio que venda productos de limpieza (almacén, kiosco, lavadero, "
        "revendedor) y que le pase nuestro WhatsApp. Contale el beneficio real: cuando ese "
        "negocio haga su primera compra, los dos tienen el descuento por referido (lo ves en "
        "la configuración, hoy 5 %) en el próximo pedido. Si te nombra a alguien o te pasa un "
        "contacto, agradecé y anotalo con update_observation."),
}
ACTION_SELECTION = [(k, v[0]) for k, v in ACTIONS.items()]
# Orden de prioridad cuando hay más candidatos que cupo diario: primero la plata parada
# y fresca (cotizaciones recientes), último lo que lleva meses frío.
RETENTION_PREFIXES = ('n_', 'k_', 'w_', 'a_reposicion', 'r_', 'd_')
# v1.70 — beneficios de retención (Joaco: "de arranque" a todos, sin grupo de control).
NO_HOLDOUT_PREFIXES = ('k_', 'w_')
# Acciones que entregan un beneficio nuevo (envío sin cargo, cupón, crédito por referido).
# Con los descuentos automáticos apagados no se planifican (Sergio 23/12/2026).
BENEFIT_ACTION_PREFIXES = ('w_envio', 'w_cupon', 'f_referidos')
COUPON_2ND = (10.0, 8000.0, 21)       # %, tope $, días de vigencia
WINBACK_DAYS = (30, 40, 55)           # pregunta · envío sin cargo · cupón 10 %
WINBACK_PERK_DAYS = 14
# v1.71 — Pruebas A/B de mensajes: dos formas de decir lo mismo; mitad y mitad por cliente
# (id par = A, impar = B). Se mide la compra a 7 días; el informe semanal las compara.
ACTION_VARIANTS = {
    'c_vence': {
        'A': "Cerrá recordando el plazo: confirmando antes del vencimiento mantiene el precio.",
        'B': "Cerrá con una pregunta concreta de sí o no: «¿Se lo confirmo así y se lo "
             "mandamos?» (sin hablar del vencimiento más que la fecha).",
    },
    'q_combo': {
        'A': "Preguntá primero cuánto quiere invertir y recién después ofrecé el combo.",
        'B': "Ofrecé directamente el Combo Arranque con qué trae, el precio y el ahorro.",
    },
    'k_cupon_2': {
        'A': "Abrí preguntando qué producto le rota mejor y después recordá el cupón.",
        'B': "Abrí con el cupón y la fecha en que vence, y ofrecé reponer lo mismo.",
    },
}
PRIORITY = ['a_ruta_proxima', 'c_vence', 'c_objecion', 'c_promo', 'o_ritual', 'n_chequeo',
            'k_cupon_3', 'k_cupon_2', 'w_envio', 'w_cupon', 'w_motivo',
            'n_producto_top', 'n_segunda_compra', 'a_reposicion', 'n_reposicion',
            'q_lista_pregunta', 'q_combo', 'l_pregunta_1', 'l_pregunta_2', 'r_reactivacion_1', 'r_reactivacion_2', 'c_ultima',
            'q_oferta_mes', 'a_encuesta', 'f_referidos', 'd_reactivacion_3', 'd_visita']
# v1.57 — encuesta post-compra: plantilla aprobada por Meta con botones.
SURVEY_TEMPLATE = 'cristal_satisfaccion'
SURVEY_DAYS = (7, 14)          # ventana después del pedido en la que se manda
SURVEY_EVERY_DAYS = 90         # no más de una encuesta cada 90 días por cliente
SURVEY_ANSWER_DAYS = 14        # una respuesta corta dentro de estos días cuenta como respuesta
SURVEY_ANSWERS = [
    ('bien', 'Bien'), ('regular', 'Regular'), ('mal', 'Mal'),
]
# Solo una respuesta casi exacta (botón o 1-3 palabras); un saludo o un pedido NO cuenta.
_SURVEY_PATTERNS = (
    ('mal', re.compile(
        r"^\W*(?:muy\s+)?(?:mal|malo|mala|pésimo|pesimo|horrible|no me gust[oó]|no sirvi[oó])"
        r"(?:\s*,?\s*gracias)?\W*$|^[\s😞👎]+$")),
    ('regular', re.compile(
        r"^\W*(?:regular|más o menos|mas o menos|ahí nomás|ahi nomas|meh)"
        r"(?:\s*,?\s*gracias)?\W*$|^[\s😐]+$")),
    ('bien', re.compile(
        r"^\W*(?:muy\s+|todo\s+|re\s+)?(?:bien|excelente|genial|bárbaro|barbaro|perfecto|joya|"
        r"buenísimo|buenisimo)(?:\s*,?\s*gracias)?\W*$|^[\s😀👍😊🙂]+$")),
)
ROUTE_NUDGE_DAYS = 4           # se avisa cuando faltan ≤ 4 días para la próxima salida
# Estados que cuentan como "se lo tocó" (en seco solo es un registro).
TOUCH_STATES = ('holdout', 'planned', 'done')


def _first_name(partner):
    name = (partner.name or '').strip()
    if ',' in name:
        name = name.split(',', 1)[1].strip()
    return (name.split() or [''])[0]


class ResPartnerLifecycle(models.Model):
    _inherit = 'res.partner'

    agent_lifecycle = fields.Selection(
        LIFECYCLE, string="Etapa (ciclo de vida)", index=True, copy=False,
        help="Calculada todas las noches a partir de pedidos, cotizaciones y mensajes. "
             "No la cambia el bot ni se edita a mano.")
    agent_lifecycle_date = fields.Date(string="En esta etapa desde", copy=False)
    agent_lifecycle_reason = fields.Char(string="Por qué está en esta etapa", copy=False)
    agent_lifecycle_computed_at = fields.Datetime(string="Etapa calculada el", copy=False)
    # v1.57 — encuesta post-compra (plantilla con botones)
    agent_survey_answer = fields.Selection(
        SURVEY_ANSWERS, string="Última encuesta", copy=False,
        help="Respuesta a la encuesta post-compra que manda el motor de ciclo de vida.")
    agent_survey_answer_date = fields.Date(string="Encuesta respondida el", copy=False)
    agent_survey_answer_text = fields.Char(string="Respuesta textual", copy=False)

    def agent_capture_survey(self, text, when=None):
        """Si hay una encuesta mandada hace poco y el mensaje es una respuesta corta,
        la registra. Devuelve la respuesta ('bien'/'regular'/'mal') o None."""
        self.ensure_one()
        if 'cristal.agent.nba' not in self.env:
            return None
        body = (text or '').strip()
        if not body or len(body) > 80:
            return None
        today = (when or fields.Datetime.now()).date()
        since = today - timedelta(days=SURVEY_ANSWER_DAYS)
        sent = self.env['cristal.agent.nba'].sudo().search([
            ('partner_id', '=', self.id), ('action_code', '=', 'a_encuesta'),
            ('state', 'in', ('done', 'planned')), ('date', '>=', since)],
            order='date desc', limit=1)
        sent_date = sent.date if sent else None
        if not sent_date:
            # v1.70 — hasta el 12/11 no se registró NINGUNA respuesta (0 en toda la base):
            # si la acción no quedó en "hecha", igual vale la plantilla que salió por WhatsApp.
            digits = re.sub(r'\D', '', self.mobile or self.phone or '')[-8:]
            if len(digits) == 8:
                wa = self.env['whatsapp.message'].sudo().search([
                    ('mobile_number', 'ilike', digits), ('message_type', '=', 'outbound'),
                    ('wa_template_id.template_name', '=', SURVEY_TEMPLATE),
                    ('create_date', '>=', fields.Datetime.to_datetime(since))],
                    order='create_date desc', limit=1)
                sent_date = wa.create_date.date() if wa else None
        if not sent_date or (self.agent_survey_answer_date
                             and self.agent_survey_answer_date >= sent_date):
            return None
        low = body.lower()
        answer = next((a for a, rx in _SURVEY_PATTERNS if rx.search(low)), None)
        if not answer:
            return None
        self.sudo().write({'agent_survey_answer': answer, 'agent_survey_answer_date': today,
                           'agent_survey_answer_text': body[:80]})
        label = dict(SURVEY_ANSWERS)[answer]
        try:
            self.append_agent_observation(f"📋 Encuesta post-compra: {label} («{body[:60]}»).")
        except Exception:  # noqa: BLE001
            pass
        # v1.70 — "Mal" o "Regular": aviso a Joaco el mismo día (los reclamos sin atender
        # preceden al abandono: "muy aguado", faltantes, producto equivocado).
        if answer in ('mal', 'regular'):
            try:
                config = self.env['cristal.agent.config'].sudo().get_active()
                if config and config.internal_channel_id:
                    config.internal_channel_id.sudo().with_context(
                        from_cristal_agent=True).message_post(
                        body=(f"⚠️ Encuesta: {self.name} respondió «{label}». Claudio le "
                              f"pregunta qué pasó (producto, entrega o precio); conviene "
                              f"llamarlo hoy."),
                        message_type='comment', subtype_xmlid='mail.mt_comment')
            except Exception:  # noqa: BLE001
                pass
        return answer
    agent_origin_code = fields.Char(
        string="Origen (código del anuncio)", index=True, copy=False,
        help="Código corto del anuncio o canal con el que llegó (ej. MAY-SUAV). "
             "ORGANICO = escribió sin venir de un anuncio conocido.")
    agent_origin_date = fields.Datetime(string="Origen captado el", copy=False)
    agent_origin_text = fields.Char(string="Primer mensaje", copy=False)
    agent_nba_ids = fields.One2many('cristal.agent.nba', 'partner_id',
                                    string="Acciones automáticas")
    agent_nba_count = fields.Integer(compute='_compute_agent_nba_count')
    # v1.56 — Referidos: crédito pendiente (%) que se aplica solo en la próxima cotización.
    agent_referral_credit_pct = fields.Float(
        string="Crédito por referido (%)", copy=False,
        help="Descuento pendiente por recomendar (o por venir recomendado). Lo aplica "
             "create_sale_order y se consume al confirmar el pedido.")
    agent_referral_credit_note = fields.Char(string="Motivo del crédito", copy=False)
    agent_referral_rewarded = fields.Boolean(
        string="Referido ya premiado", copy=False,
        help="Quien lo recomendó ya recibió su crédito por la primera compra de este cliente.")
    agent_referral_rewarded_date = fields.Date(string="Premiado el", copy=False)
    # v1.70 — Retención (Joaco 12/11/2026): cupón con vencimiento y envío sin cargo.
    agent_coupon_pct = fields.Float(string="Cupón (%)", copy=False)
    agent_coupon_cap = fields.Float(string="Tope del cupón ($)", copy=False)
    agent_coupon_expires = fields.Date(string="Cupón vence el", copy=False)
    agent_coupon_note = fields.Char(string="Motivo del cupón", copy=False)
    agent_free_shipping_until = fields.Date(
        string="Envío sin cargo hasta", copy=False,
        help="Beneficio de recuperación: el próximo pedido va con envío sin cargo.")
    # v1.108.1 — Acuerdo fijo de la cuenta (Coop Sur: envío gratis siempre, sin mínimo).
    agent_free_shipping_always = fields.Boolean(
        string="Envío sin cargo siempre (acuerdo)", copy=False,
        help="La cuenta tiene envío gratis en todos los pedidos, sin mínimo. Se marca en la "
             "empresa y vale para todas sus sedes y contactos.")

    @api.model
    def _agent_auto_discounts_off(self):
        """Sergio, 23/12/2026: a mayoristas se les cobra la lista Mayorista y nada más. Sin
        descuento por frecuencia, nivel ni referido, sin cupones nuevos y sin envío sin cargo
        de recuperación; las ofertas por cantidad se lanzan aparte como promociones. Los
        cupones ya entregados valen hasta su vencimiento. Para volver a prenderlos:
        parámetro cristal_agent.descuentos_automaticos = si."""
        value = self.env['ir.config_parameter'].sudo().get_param(
            'cristal_agent.descuentos_automaticos', 'no')
        return (value or 'no').strip().lower() not in ('si', 'sí', '1', 'true')

    def agent_grant_coupon(self, pct, cap, days, note):
        if self._agent_auto_discounts_off():
            _logger.info("Cupón %s%% no entregado (descuentos automáticos apagados): %s",
                         pct, note)
            return
        for p in self.sudo():
            expires = fields.Date.context_today(p) + timedelta(days=days)
            p.write({'agent_coupon_pct': pct, 'agent_coupon_cap': cap,
                     'agent_coupon_expires': expires, 'agent_coupon_note': note})
            try:
                tope = f"{cap:,.0f}".replace(',', '.')
                p.append_agent_observation(
                    f"🎟️ Cupón {pct:g}% (tope ${tope}) hasta el {expires:%d/%m}: {note}.")
            except Exception:  # noqa: BLE001
                pass

    def agent_active_coupon(self, today=None):
        """(pct, tope) del cupón vigente, o (0, 0)."""
        self.ensure_one()
        p = self.sudo()
        today = today or fields.Date.context_today(p)
        if p.agent_coupon_pct and p.agent_coupon_expires and p.agent_coupon_expires >= today:
            return p.agent_coupon_pct, p.agent_coupon_cap or 0.0
        return 0.0, 0.0

    def agent_frequency_discount(self, today=None):
        """v1.70 — Descuento por frecuencia: 3 % desde el 3er pedido en 60 días y 5 %
        desde el 5º; se pierde si pasan 45 días sin comprar. Devuelve (pct, motivo)."""
        self.ensure_one()
        if self._agent_auto_discounts_off():
            return 0.0, None
        today = today or fields.Date.context_today(self)
        dates = self._agent_purchase_dates(today - timedelta(days=60))
        if not dates or (today - max(dates)).days > 45:
            return 0.0, None
        n = len(dates)
        if n >= 4:
            return 5.0, f"cliente frecuente ({n} pedidos en 60 días)"
        if n >= 2:
            return 3.0, f"cliente frecuente ({n} pedidos en 60 días)"
        return 0.0, None

    def _agent_purchase_dates(self, since=None):
        """Fechas de compras confirmadas (pedidos + mostrador) de la empresa."""
        self.ensure_one()
        ids = self.env['res.partner'].sudo().search(
            [('id', 'child_of', self.commercial_partner_id.id)]).ids
        dom = [('partner_id', 'in', ids), ('state', 'in', ('sale', 'done'))]
        if since:
            dom.append(('date_order', '>=', fields.Datetime.to_datetime(since)))
        dates = [o.date_order.date() for o in self.env['sale.order'].sudo().search(dom)
                 if o.date_order]
        if 'pos.order' in self.env:
            pdom = [('partner_id', 'in', ids), ('state', 'in', ('paid', 'done', 'invoiced'))]
            if since:
                pdom.append(('date_order', '>=', fields.Datetime.to_datetime(since)))
            dates += [o.date_order.date() for o in self.env['pos.order'].sudo().search(pdom)
                      if o.date_order]
        return dates

    def agent_grant_referral_credit(self, pct, note):
        """Deja (o sube a) `pct` el crédito por referido, con su motivo."""
        if self._agent_auto_discounts_off():
            return
        for p in self.sudo():
            if pct > (p.agent_referral_credit_pct or 0.0):
                p.write({'agent_referral_credit_pct': pct,
                         'agent_referral_credit_note': (note or '')[:250]})
                p.append_agent_observation(f"🎁 Crédito por referido {pct:g}%: {note}")

    def _compute_agent_nba_count(self):
        counts = {p.id: n for p, n in self.env['cristal.agent.nba']._read_group(
            [('partner_id', 'in', self.ids)], ['partner_id'], ['__count'])}
        for p in self:
            p.agent_nba_count = counts.get(p.id, 0)

    # ───────────────────────── Origen / atribución ─────────────────────────
    @api.model
    def _agent_origin_phrases(self):
        """[(código, frase)] de los anuncios. Parámetro cristal_agent.origin_phrases: una
        línea por anuncio, "CODIGO | frase prellenada". Si no está, se usan las frases de
        cristal_minorista.ad_messages (separadas por |) con códigos AD1, AD2…"""
        Param = self.env['ir.config_parameter'].sudo()
        out = []
        raw = Param.get_param('cristal_agent.origin_phrases') or ''
        for line in raw.splitlines():
            if '|' in line:
                code, phrase = line.split('|', 1)
                if code.strip() and phrase.strip():
                    out.append((code.strip().upper()[:20], phrase.strip()))
        if not out:
            phrases = [p.strip() for p in (Param.get_param('cristal_minorista.ad_messages')
                                           or '').split('|') if p.strip()]
            out = [(f"AD{i}", p) for i, p in enumerate(phrases, start=1)]
        return out

    def agent_capture_origin(self, text, first_message=False, when=None):
        """Guarda el origen del contacto a partir de su mensaje. Solo la primera vez.
        Devuelve el código guardado o False."""
        self.ensure_one()
        if self.agent_origin_code:
            return False
        text = (text or '').strip()
        code = False
        prefixes = {p.strip().upper() for p in (self.env['ir.config_parameter'].sudo().get_param(
            'cristal_agent.origin_prefixes') or DEFAULT_ORIGIN_PREFIXES).split(',') if p.strip()}
        for m in ORIGIN_CODE_RE.finditer(text.upper()):
            if m.group(1).split('-', 1)[0] in prefixes:
                code = m.group(1)
                break
        if not code:
            low = text.lower()
            for c, phrase in self._agent_origin_phrases():
                if phrase.lower() in low:
                    code = c
                    break
        if not code and first_message and text:
            code = ORGANIC_CODE
        if not code:
            return False
        self.sudo().write({'agent_origin_code': code,
                           'agent_origin_date': when or fields.Datetime.now(),
                           'agent_origin_text': text[:200]})
        return code

    def agent_origin_utm_source(self):
        """utm.source del código de origen (se crea si no existe) o False."""
        self.ensure_one()
        if not self.agent_origin_code or 'utm.source' not in self.env:
            return False
        Source = self.env['utm.source'].sudo()
        src = Source.search([('name', '=', self.agent_origin_code)], limit=1)
        return src or Source.create({'name': self.agent_origin_code})

    def action_view_agent_nba(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': "Acciones automáticas",
            'res_model': 'cristal.agent.nba', 'view_mode': 'list,form',
            'domain': [('partner_id', '=', self.id)],
            'context': {'default_partner_id': self.id},
        }


class CristalAgentLifecycle(models.AbstractModel):
    _name = 'cristal.agent.lifecycle'
    _description = "Cristal Agent — Ciclo de vida del mayorista"

    # ───────────────────────── Universo ─────────────────────────
    @api.model
    def mayorista_partners(self):
        """Mayoristas (etiqueta) + contactos con memoria mayorista. Sin internos."""
        Partner = self.env['res.partner'].sudo()
        tag = self.env['res.partner.category'].sudo().search([('name', '=', 'Mayorista')],
                                                             limit=1)
        partners = Partner.search([('category_id', 'in', tag.ids)]) if tag else Partner
        memories = self.env['cristal.agent.memory'].sudo().search(
            [('client_type', '=', 'mayorista'), ('partner_id.active', '=', True)])
        partners |= memories.mapped('partner_id')
        config = self.env['cristal.agent.config'].sudo().get_active()
        if config:
            partners -= config.owner_partner_id | config.bot_partner_id \
                | config.owner_whatsapp_partner_id
        return partners.filtered(lambda p: not p.user_ids)   # usuarios internos afuera

    # ───────────────────────── Datos por partner ─────────────────────────
    @api.model
    def gather(self, partners, today):
        """{partner_id: stats} con todo lo que necesita la clasificación y la NBA."""
        SO = self.env['sale.order'].sudo()
        stats = {p.id: {'orders': 0, 'first_order': None, 'last_order': None,
                        'quotes': 0, 'last_quote': None, 'cycle': None}
                 for p in partners}
        for partner, dmax, dmin, count in SO._read_group(
                [('partner_id', 'in', partners.ids), ('state', 'in', ('sale', 'done'))],
                ['partner_id'], ['date_order:max', 'date_order:min', '__count']):
            s = stats[partner.id]
            s.update(orders=count, last_order=dmax.date() if dmax else None,
                     first_order=dmin.date() if dmin else None)
        # v1.70 — las compras de MOSTRADOR también son compras: antes el motor mandaba
        # "hace 20 días que no comprás" a clientes que habían comprado en el local.
        if 'pos.order' in self.env:
            try:
                for partner, dmax, dmin, count in self.env['pos.order'].sudo()._read_group(
                        [('partner_id', 'in', partners.ids),
                         ('state', 'in', ('paid', 'done', 'invoiced'))],
                        ['partner_id'], ['date_order:max', 'date_order:min', '__count']):
                    s = stats.get(partner.id)
                    if not s or not dmax:
                        continue
                    s['orders'] += count
                    s['last_order'] = max(filter(None, [s['last_order'], dmax.date()]))
                    s['first_order'] = min(filter(None, [s['first_order'], dmin.date()]))
            except Exception as e:  # noqa: BLE001
                _logger.warning("ciclo de vida: no pude leer las compras de mostrador: %s", e)
        for partner, cmax, count in SO._read_group(
                [('partner_id', 'in', partners.ids), ('state', 'in', ('draft', 'sent', 'cancel'))],
                ['partner_id'], ['create_date:max', '__count']):
            s = stats[partner.id]
            s.update(quotes=count, last_quote=cmax.date() if cmax else None)
        # Ciclo de recompra: el de cristal_minorista si está; si no, mediana de gaps.
        config = self.env['cristal.agent.config'].sudo().get_active()
        default_cycle = (config.lifecycle_default_cycle_days if config else 0) or DEFAULT_CYCLE_DAYS
        has_minorista = 'cristal_cycle_days' in partners._fields
        need_median = []
        for p in partners:
            s = stats[p.id]
            cyc = p.cristal_cycle_days if has_minorista else 0
            if cyc and cyc > 0 and s['orders'] >= 2:
                s['cycle'] = max(7, int(cyc))
            elif s['orders'] >= 3:
                need_median.append(p.id)
            else:
                s['cycle'] = default_cycle
        if need_median:
            dates = {}
            for o in SO.search_read([('partner_id', 'in', need_median),
                                     ('state', 'in', ('sale', 'done'))],
                                    ['partner_id', 'date_order'], order='date_order asc'):
                if o['date_order']:
                    dates.setdefault(o['partner_id'][0], []).append(o['date_order'].date())
            for pid in need_median:
                ds = sorted(set(dates.get(pid, [])))
                gaps = [(b - a).days for a, b in zip(ds, ds[1:]) if (b - a).days > 0]
                stats[pid]['cycle'] = max(7, int(median(gaps))) if gaps else default_cycle
        return stats

    @api.model
    def classify(self, partner, s, today):
        """(etapa, motivo) de un partner con sus stats."""
        if partner.agent_opt_out:
            return 'no_contact', partner.agent_opt_out_reason or "pidió no recibir propuestas"
        cycle = s['cycle'] or DEFAULT_CYCLE_DAYS
        if s['orders']:
            d = (today - s['last_order']).days
            if d > LOST_DAYS:
                return 'lost', f"{d} días sin comprar"
            if s['orders'] == 1 and (today - s['first_order']).days <= NEW_CUSTOMER_DAYS:
                return 'new_customer', f"primera compra hace {d} días"
            if d > max(3 * cycle, 90):
                return 'dormant', f"{d} días sin comprar (ciclo {cycle})"
            if d > 1.5 * cycle:
                return 'at_risk', f"{d} días sin comprar (ciclo {cycle})"
            return 'active', f"{s['orders']} pedidos, último hace {d} días (ciclo {cycle})"
        # Nunca compró.
        last_seen = partner.agent_last_inbound_at or partner.create_date
        idle = (today - last_seen.date()).days if last_seen else 0
        if s['quotes']:
            if idle > LOST_DAYS and (today - s['last_quote']).days > LOST_DAYS:
                return 'lost', f"cotizado hace {(today - s['last_quote']).days} días, sin señales"
            return 'quoted_no_order', f"{s['quotes']} cotización(es), última hace " \
                                      f"{(today - s['last_quote']).days} días"
        if idle > LOST_DAYS:
            return 'lost', f"{idle} días sin escribir ni cotizar"
        # Calificado = ya sabemos de dónde es (ciudad cargada) o el bot lo marcó calificado.
        qualified = bool(partner.city) \
            or partner.agent_strategy_phase in ('phase_1_qualified', 'phase_2_post_sample')
        if qualified:
            since = partner.agent_phase_started_at or partner.create_date
            return 'qualified_no_quote', f"calificado hace {(today - since.date()).days} días, sin cotización"
        return 'lead', "sin localidad ni cotización"

    @api.model
    def recompute(self, partners=None, today=None):
        """Recalcula la etapa de todos (o de `partners`). Devuelve ({etapa: cantidad}, stats)."""
        from ..services.helpers import now_ar
        today = today or now_ar(self.env).date()
        partners = partners if partners is not None else self.mayorista_partners()
        stats = self.gather(partners, today)
        counts = {}
        now = fields.Datetime.now()
        for p in partners:
            state, reason = self.classify(p, stats[p.id], today)
            counts[state] = counts.get(state, 0) + 1
            vals = {'agent_lifecycle_computed_at': now}
            if p.agent_lifecycle != state:
                vals.update(agent_lifecycle=state, agent_lifecycle_date=today)
            if (p.agent_lifecycle_reason or '') != reason:
                vals['agent_lifecycle_reason'] = reason[:200]
            p.sudo().with_context(tracking_disable=True).write(vals)
        _logger.info("🧭 Ciclo de vida recalculado: %s", counts)
        return counts, stats

    @api.model
    def cron_lifecycle_daily(self):
        """Diario: etapas + conversiones de acciones previas + próxima mejor acción."""
        config = self.env['cristal.agent.config'].sudo().get_active()
        if not config or (config.lifecycle_mode or 'off') == 'off':
            _logger.info("cron_lifecycle_daily: modo off, salgo")
            return False
        from ..services.helpers import now_ar
        today = now_ar(self.env).date()
        partners = self.mayorista_partners()
        counts, stats = self.recompute(partners, today)
        NBA = self.env['cristal.agent.nba'].sudo()
        NBA.mark_conversions(today)
        planned = NBA.plan(partners, stats, today, config)
        return {'lifecycle': counts, 'planned': len(planned)}


class CristalAgentNBA(models.Model):
    _name = 'cristal.agent.nba'
    _description = "Cristal Agent — Próxima mejor acción"
    _order = 'date desc, id desc'
    _rec_name = 'action_label'

    partner_id = fields.Many2one('res.partner', string="Cliente", required=True, index=True,
                                 ondelete='cascade')
    date = fields.Date(string="Fecha", required=True, index=True, default=fields.Date.today)
    lifecycle = fields.Selection(LIFECYCLE, string="Etapa", index=True)
    action_code = fields.Selection(ACTION_SELECTION, string="Acción", required=True, index=True)
    action_label = fields.Char(string="Acción (texto)")
    channel = fields.Selection([('claudio', 'Claudio (WhatsApp)'), ('visit', 'Visita'),
                                ('template', 'Plantilla WhatsApp (sin Claudio)'),
                                ('none', 'Ninguna')], string="Canal", default='claudio')
    reason = fields.Text(string="Motivo")
    state = fields.Selection([
        ('dry_run', 'En seco (no se hizo)'),
        ('holdout', 'Grupo de control'),
        ('planned', 'Agendada a Claudio'),
        ('done', 'Hecha'),
        ('skipped', 'Descartada'),
    ], string="Estado", required=True, default='dry_run', index=True)
    activity_id = fields.Many2one('mail.activity', string="Actividad")
    converted = fields.Boolean(string="Compró después", index=True,
                               help="Pedido confirmado dentro de los 7 días siguientes.")
    converted_order_id = fields.Many2one('sale.order', string="Pedido")
    converted_amount = fields.Float(string="Monto (sin IVA)", digits=(12, 0))
    variant = fields.Char(string="Variante (prueba A/B)", index=True, copy=False)
    origin_code = fields.Char(related='partner_id.agent_origin_code', store=True,
                              string="Origen")
    zone = fields.Selection(related='partner_id.agent_zone', store=True, string="Zona")

    # ───────────────────────── Elección de la acción ─────────────────────────
    @api.model
    def _candidate(self, partner, s, today, config):
        """(código, motivo) o None para este partner según etapa y días."""
        lc = partner.agent_lifecycle
        last = {}
        for n in self.search([('partner_id', '=', partner.id), ('state', 'in', TOUCH_STATES)]):
            last.setdefault(n.action_code, n.date)   # ordenado desc: la más reciente
        cycle = s['cycle'] or DEFAULT_CYCLE_DAYS

        def once(code, reason):
            return None if code in last else (code, reason)

        # v1.57 — transversales: la ruta manda (fecha fija), después el ritual Oro.
        route = self._route_candidate(partner, s, today, last)
        if route:
            return route
        ritual = self._ritual_candidate(partner, lc, today, last)
        if ritual:
            return ritual
        stage = self._stage_candidate(partner, s, today, config, lc, last, cycle, once)
        if stage:
            return stage
        survey = self._survey_candidate(partner, s, today, lc, last)
        if survey:
            return survey
        return self._referral_candidate(partner, s, today, lc, last)

    @api.model
    def _referral_candidate(self, partner, s, today, lc, last):
        """v1.62 — campaña quincenal de referidos: días 1-5 y 15-19 de cada mes, clientes
        activos o nuevos que compraron en los últimos 60 días, como mucho un pedido cada 60
        días, y nunca a quien respondió Regular o Mal en la encuesta reciente."""
        if lc not in ('new_customer', 'active') or not s.get('last_order'):
            return None
        if not (1 <= today.day <= 5 or 15 <= today.day <= 19):
            return None
        if (today - s['last_order']).days > 60:
            return None
        prev = last.get('f_referidos')
        if prev and (today - prev).days < 60:
            return None
        if getattr(partner, 'agent_survey_answer', False) in ('regular', 'mal'):
            return None
        return ('f_referidos', f"cliente activo, compró el {s['last_order']:%d/%m}")

    @api.model
    def _route_candidate(self, partner, s, today, last):
        """Cliente de la ruta que no pidió en la última pasada y el camión vuelve en
        ≤ ROUTE_NUDGE_DAYS días: un aviso por salida, nunca a quien ya pidió o ya
        recibió el aviso masivo de esa salida."""
        circuit = partner.truck_circuit_id
        if not circuit or not s.get('last_order') \
                or partner.agent_lifecycle not in ('new_customer', 'active', 'at_risk'):
            return None
        nxt = circuit.get_next_departure()
        if not nxt or not (0 <= (nxt.date - today).days <= ROUTE_NUDGE_DAYS):
            return None
        Dep = self.env['cristal.agent.route.departure'].sudo()
        prev = Dep.search([('circuit_id', '=', circuit.id), ('date', '<', nxt.date),
                           ('state', 'in', ('realizada', 'confirmada'))],
                          order='date desc', limit=1)
        if not prev:
            return None
        SO = self.env['sale.order'].sudo()
        if SO.search_count([('partner_id', 'child_of', partner.commercial_partner_id.id),
                            ('state', '!=', 'cancel'),
                            ('route_departure_id', 'in', (prev.id, nxt.id))]):
            return None
        if partner in nxt.aviso_partner_ids or partner in nxt.rescate_partner_ids:
            return None
        done = last.get('a_ruta_proxima')
        if done and done >= prev.date:
            return None
        return ('a_ruta_proxima',
                f"no pidió en la pasada del {prev.date:%d/%m}; el camión vuelve el {nxt.date:%d/%m}")

    @api.model
    def _ritual_candidate(self, partner, lc, today, last):
        if partner.agent_level != 'oro' or lc not in ('new_customer', 'active', 'at_risk') \
                or today.day > 7:
            return None
        prev = last.get('o_ritual')
        if prev and prev >= today.replace(day=1):
            return None
        return ('o_ritual', f"nivel ORO, arranque de {today:%m/%Y}")

    @api.model
    def _survey_template(self):
        return self.env['whatsapp.template'].sudo().search(
            [('template_name', '=', SURVEY_TEMPLATE), ('status', '=', 'approved')], limit=1)

    @api.model
    def _survey_candidate(self, partner, s, today, lc, last):
        """Activo (no nuevo: a ese ya se le pregunta en la charla del día 3), entre 7 y 14
        días después del pedido, como mucho una cada 90 días, solo con plantilla aprobada."""
        if lc != 'active' or not s.get('last_order'):
            return None
        days = (today - s['last_order']).days
        if not (SURVEY_DAYS[0] <= days <= SURVEY_DAYS[1]):
            return None
        prev = last.get('a_encuesta')
        if prev and (today - prev).days < SURVEY_EVERY_DAYS:
            return None
        if not self._survey_template():
            return None
        return ('a_encuesta', f"compró hace {days} días")

    @api.model
    def _expiring_quote(self, partner, today):
        """v1.64 — Cotización abierta del cliente que vence mañana o pasado."""
        return self.env['sale.order'].sudo().search([
            ('partner_id', 'child_of', partner.commercial_partner_id.id),
            ('state', 'in', ('draft', 'sent')),
            ('validity_date', '>=', today + timedelta(days=1)),
            ('validity_date', '<=', today + timedelta(days=2))],
            order='validity_date, amount_untaxed desc', limit=1)

    @api.model
    def _winback_candidate(self, s, today, last):
        """v1.70 — Día 30 pregunta sin oferta, día 40 envío sin cargo, día 55 cupón 10 %.
        Cada paso una sola vez por "ausencia" (desde su última compra)."""
        days = (today - s['last_order']).days
        d1, d2, d3 = WINBACK_DAYS
        if days < d1:
            return None

        def fresh(code):
            return not last.get(code) or last[code] <= s['last_order']
        if days >= d3:
            return ('w_cupon', f"{days} días sin comprar") if fresh('w_cupon') else None
        if days >= d2:
            return ('w_envio', f"{days} días sin comprar") if fresh('w_envio') else None
        return ('w_motivo', f"{days} días sin comprar") if fresh('w_motivo') else None

    def _stage_candidate(self, partner, s, today, config, lc, last, cycle, once):
        if lc == 'lead':
            # v1.64 — punto 3: segunda y tercera pregunta a los 3 y 10 días (solo leads
            # recientes, hasta 60 días; los viejos no se reactivan de golpe).
            days = (today - partner.create_date.date()).days if partner.create_date else 0
            if days > 60:
                return None
            if days >= 10 and 'l_pregunta_1' in last:
                return once('l_pregunta_2', f"lead de hace {days} días, sin localidad")
            if days >= 3:
                return once('l_pregunta_1', f"lead de hace {days} días, sin localidad")
            return None
        if lc == 'quoted_no_order':
            # v1.64 — punto 4: cierre con plazo antes de que la cotización se cancele.
            quote = self._expiring_quote(partner, today)
            prev = last.get('c_vence')
            if quote and (not prev or (today - prev).days >= 10):
                return ('c_vence', f"cotización {quote.name} vence el "
                                   f"{quote.validity_date:%d/%m} "
                                   f"(${quote.amount_untaxed:,.0f} sin IVA)".replace(',', '.'))
        if lc == 'qualified_no_quote':
            since = partner.agent_phase_started_at or partner.create_date
            days = (today - since.date()).days
            if days >= 30:
                offers = self.env['cristal.agent.offer'].sudo().search_for_agent(
                    only_proactive=True, limit=1)
                if offers:
                    return once('q_oferta_mes', f"{days} días calificado, sin cotizar")
                return None
            if days >= 10:
                return once('q_combo', f"{days} días calificado, sin cotizar")
            if days >= 3:
                return once('q_lista_pregunta', f"{days} días calificado, sin cotizar")
        elif lc == 'quoted_no_order':
            days = (today - s['last_quote']).days
            if days >= 60:
                return once('c_ultima', f"{days} días desde la última cotización")
            if days >= 30:
                return once('c_promo', f"{days} días desde la última cotización")
            if days >= 15:
                return once('c_objecion', f"{days} días desde la última cotización")
        # v1.70 — Recuperación escalonada y adelantada para cualquiera que ya compró.
        if lc in ('new_customer', 'active', 'at_risk', 'dormant') and s.get('last_order'):
            wb = self._winback_candidate(s, today, last)
            if wb:
                return wb
        if lc == 'new_customer':
            days = (today - s['first_order']).days
            if partner.agent_active_coupon(today)[0]:
                # Seguimiento del cupón de 2ª compra (días 3, 11 y 18).
                if days >= 18:
                    return once('k_cupon_3', f"cupón vence el {partner.agent_coupon_expires:%d/%m}")
                if days >= 11:
                    return once('k_cupon_2', f"cupón vigente hasta el {partner.agent_coupon_expires:%d/%m}")
                if days >= 3:
                    return once('n_chequeo', f"{days} días desde la primera compra")
                return None
            if days >= 30:
                return None            # de acá en más lo lleva la recuperación
            if days >= 45:
                return once('n_reposicion', f"{days} días desde la primera compra, sin recompra")
            if days >= 20:
                return once('n_segunda_compra', f"{days} días desde la primera compra")
            if days >= 10:
                return once('n_producto_top', f"{days} días desde la primera compra")
            if days >= 3:
                return once('n_chequeo', f"{days} días desde la primera compra")
        elif lc == 'active':
            days = (today - s['last_order']).days
            if days >= cycle:
                prev = last.get('a_reposicion')
                if not prev or (today - prev).days >= cycle:
                    return ('a_reposicion', f"{days} días desde el último pedido (ciclo {cycle})")
        elif lc == 'dormant':
            # v1.70: las reactivaciones viejas (r_*, d_reactivacion_3) las reemplaza la
            # recuperación escalonada; queda la visita después del cupón sin respuesta.
            r3 = last.get('w_cupon') or last.get('d_reactivacion_3')
            if not r3:
                return None
            if 'd_visita' not in last and (today - r3).days >= 14 \
                    and partner.agent_zone in ('rio_cuarto', 'las_higueras'):
                ticket = getattr(partner, 'cristal_avg_ticket', 0.0) or 0.0
                if ticket >= (config.lifecycle_visit_min_ticket or 0.0):
                    return ('d_visita', f"dormido, ticket promedio ${ticket:,.0f}")
        return None

    @api.model
    def _blocked_reason(self, partner, today):
        """Por qué NO se lo toca hoy (None = se puede)."""
        if partner.agent_opt_out:
            return "no contactar"
        if not (partner.mobile or partner.phone):
            return "sin teléfono"
        # v1.69 — teléfono incompleto ("+54"): el motor no le puede escribir y antes Claudio
        # se lo escalaba a Joaco cada vez (47 de 243 pases en 14 días).
        digits = re.sub(r'\D', '', partner.mobile or partner.phone or '')
        if len(digits) < 10:
            return "teléfono incompleto"
        if partner.parent_id and partner.parent_id.is_company and partner.parent_id.agent_lifecycle:
            return "contacto de una empresa que ya se gestiona"
        since = today - timedelta(days=GAP_DAYS)
        if self.search_count([('partner_id', '=', partner.id), ('date', '>', since),
                              ('state', 'in', TOUCH_STATES)]):
            return "ya tuvo una acción esta semana"
        if self.search_count([('partner_id', '=', partner.id), ('date', '=', today)]):
            return "ya se evaluó hoy"
        if partner.agent_last_inbound_at and \
                partner.agent_last_inbound_at.date() > today - timedelta(days=LIVE_CONVERSATION_DAYS):
            return "está conversando con Claudio"
        mem = partner.agent_memory_id
        if mem and mem.is_takeover_active():
            return "intervención humana activa"
        if partner.agent_reorder_reminder_date and partner.agent_reorder_reminder_date > since:
            return "ya tiene recordatorio de recompra"
        Run = self.env['cristal.agent.run'].sudo()
        if Run.search_count([('partner_id', '=', partner.id), ('trigger', '=', 'cron_cadence'),
                             ('create_date', '>', fields.Datetime.to_datetime(since))]):
            return "ya tuvo una cadencia esta semana"
        config = self.env['cristal.agent.config'].sudo().get_active()
        if config and config.bot_user_id and self.env['mail.activity'].sudo().search_count([
                ('user_id', '=', config.bot_user_id.id), ('res_model', '=', 'res.partner'),
                ('res_id', '=', partner.id)]):
            return "Claudio ya tiene una actividad pendiente"
        if 'cristal.cobranza.action' in self.env and self.env['cristal.cobranza.action'].sudo(
        ).search_count([('partner_id', '=', partner.id),
                        ('create_date', '>', fields.Datetime.to_datetime(since))]):
            return "en gestión de cobranza"
        if 'cristal.fid.touch' in self.env and self.env['cristal.fid.touch'].sudo().search_count([
                ('partner_id', '=', partner.id), ('state', '=', 'sent'),
                ('date', '>', fields.Datetime.to_datetime(since))]):
            return "ya recibió un mensaje de fidelización"
        # v1.82 — Consumidor final que entró por un cupón de evento: lo sigue ese circuito
        # (no las preguntas de calificación mayorista).
        if 'cristal.agent.event.contact' in self.env and self.env['cristal.agent.event.contact'] \
                .sudo().search_count([('partner_id', '=', partner.id),
                                      ('state', 'in', ('active', 'purchased'))]):
            return "en el circuito de un cupón de evento"
        return None

    @api.model
    def _in_holdout(self, partner, code, pct):
        h = int(hashlib.md5(f"{partner.id}:{code}".encode()).hexdigest()[:8], 16)
        return h % 100 < (pct or 0)

    @api.model
    def plan(self, partners, stats, today, config, limit=None):
        """Elige y registra la próxima acción de cada partner que lo amerite. Devuelve los
        registros creados. Respeta el cupo diario y el modo (en seco / real)."""
        mode = config.lifecycle_mode or 'dry_run'
        cap = limit if limit is not None else (config.lifecycle_daily_cap or 30)
        cands = []
        benefits_off = self.env['res.partner']._agent_auto_discounts_off()
        for p in partners:
            if p.agent_lifecycle in (False, 'lost', 'no_contact'):
                continue
            c = self._candidate(p, stats[p.id], today, config)
            if not c:
                continue
            # Sergio 23/12/2026: sin acciones que regalan descuento, cupón o envío.
            if benefits_off and c[0].startswith(BENEFIT_ACTION_PREFIXES):
                continue
            if self._blocked_reason(p, today):
                continue
            cands.append((p, c[0], c[1]))
        cands.sort(key=lambda x: PRIORITY.index(x[1]) if x[1] in PRIORITY else 99)
        # v1.70 — la mitad del cupo diario queda reservada para retención: hasta el 12/11
        # no había salido NINGUNA reactivación porque los leads llenaban los 30 lugares.
        reserved = [c for c in cands if c[1].startswith(RETENTION_PREFIXES)][:max(cap // 2, 1)]
        if reserved:
            rest = [c for c in cands if c not in reserved]
            cands = reserved + rest
        # En modo real solo se ejecutan las acciones habilitadas (config); el resto queda
        # en seco. Vacío = todas. Se aceptan códigos o prefijos ("c_" = las de cotizados).
        allowed = [a.strip() for a in (config.lifecycle_live_actions or '').split(',') if a.strip()]

        def live_for(code):
            return mode == 'live' and (not allowed or any(code == a or code.startswith(a)
                                                          for a in allowed))
        created = self.browse()
        n_planned = 0
        for p, code, reason in cands:
            label, channel, instr = ACTIONS[code]
            variant = None
            if code in ACTION_VARIANTS:
                variant = 'A' if p.id % 2 == 0 else 'B'
                instr = f"{instr} {ACTION_VARIANTS[code][variant]}"
            vals = {'partner_id': p.id, 'date': today, 'lifecycle': p.agent_lifecycle,
                    'action_code': code, 'action_label': label, 'channel': channel,
                    'reason': reason, 'state': 'dry_run', 'variant': variant}
            is_live = live_for(code)
            if is_live and n_planned >= cap:
                continue   # hoy no entra en el cupo; se vuelve a evaluar mañana
            if is_live and not code.startswith(NO_HOLDOUT_PREFIXES) \
                    and self._in_holdout(p, code, config.lifecycle_holdout_pct):
                vals['state'] = 'holdout'
            elif is_live:
                vals['state'] = 'planned'
                # v1.70 — el beneficio se carga ANTES de que Claudio lo comunique.
                if code == 'w_envio':
                    p.sudo().agent_free_shipping_until = today + timedelta(days=WINBACK_PERK_DAYS)
                elif code == 'w_cupon':
                    p.agent_grant_coupon(COUPON_2ND[0], COUPON_2ND[1], WINBACK_PERK_DAYS,
                                         "recuperación (10 % por única vez)")
                act = self._schedule(p, code, label, channel, instr, reason, config, today)
                if act is True:                 # plantilla: ya salió, no hay actividad
                    vals['state'] = 'done'
                    n_planned += 1
                elif act:
                    vals['activity_id'] = act.id
                    n_planned += 1
                else:
                    vals['state'] = 'dry_run'   # sin bot o sin responsable de visitas
            created |= self.create(vals)
        from collections import Counter
        _logger.info("🧭 NBA: %s acciones (%s) — modo %s", len(created),
                     dict(Counter(created.mapped('state'))), mode)
        return created

    @api.model
    def _schedule(self, partner, code, label, channel, instr, reason, config, today):
        if channel == 'template':
            return self._send_survey(partner, today)
        if channel == 'visit':
            user = config.lifecycle_visit_user_id
            if not user:
                return False
            return partner.activity_schedule(
                'mail.mail_activity_data_call', date_deadline=today + timedelta(days=1),
                summary=f"Llamar (cliente dormido): {partner.name}", user_id=user.id,
                note=f"{instr} Motivo: {reason}.")
        if not config.bot_user_id:
            return False
        # v1.64 — punto 4: si la cotización que vence es grande, además llama Alejandra.
        if code == 'c_vence' and config.lifecycle_visit_user_id:
            quote = self._expiring_quote(partner, today)
            if quote and quote.amount_untaxed >= (config.lifecycle_visit_min_ticket or 0.0):
                partner.activity_schedule(
                    'mail.mail_activity_data_call', date_deadline=today,
                    summary=f"Llamar: {quote.name} vence el {quote.validity_date:%d/%m}",
                    user_id=config.lifecycle_visit_user_id.id,
                    note=(f"La cotización {quote.name} de {partner.name} "
                          f"(${quote.amount_untaxed:,.0f} sin IVA) vence el "
                          f"{quote.validity_date:%d/%m} y se cancela sola. Claudio le avisa "
                          f"por WhatsApp; llamalo para cerrarla.").replace(',', '.'))
        return partner.activity_schedule(
            'mail.mail_activity_data_todo', date_deadline=today, user_id=config.bot_user_id.id,
            summary=f"[NBA] {label}",
            note=(f"{instr}\n\nMotivo: {reason}. Nombre de pila: {_first_name(partner) or '—'}. "
                  f"Un solo mensaje, corto. Si contesta, seguís la charla normal. "
                  f"Con la ventana de 24 h cerrada, send_whatsapp sale por la plantilla sola."))

    @api.model
    def _send_survey(self, partner, today):
        """Manda la plantilla de satisfacción. {{1}} nombre (campo o texto libre),
        {{2}} fecha del último pedido. True si salió, False si no."""
        template = self._survey_template()
        if not template:
            return False
        last = self.env['sale.order'].sudo().search(
            [('partner_id', '=', partner.id), ('state', 'in', ('sale', 'done'))],
            order='date_order desc', limit=1)
        when = last.date_order.date() if last and last.date_order else today
        values = {1: _first_name(partner) or partner.name, 2: f"{when:%d/%m}"}
        free_vars = template.variable_ids.filtered(
            lambda v: v.field_type == 'free_text' and v.line_type == 'body')
        variables = []
        for var in sorted(free_vars, key=lambda v: int(''.join(
                c for c in (v.name or '0') if c.isdigit()) or 0)):
            n = int(''.join(c for c in (var.name or '0') if c.isdigit()) or 0)
            variables.append(str(values.get(n, '')))
        from ..services.tool_registry import ToolRegistry
        tool = ToolRegistry.get('send_whatsapp_template')
        if not tool:
            return False
        try:
            res = tool.execute(env=self.env, run=None, partner_id=partner.id,
                               template_name=template.template_name, variables=variables)
        except Exception as e:  # noqa: BLE001
            _logger.warning("Encuesta a %s no salió: %s", partner.name, e)
            return False
        if res.get('error') or res.get('not_sent'):
            _logger.info("Encuesta a %s no salió: %s", partner.name, res.get('error'))
            return False
        return True

    # ───────────────────────── Resultado ─────────────────────────
    @api.model
    def mark_conversions(self, today):
        """Cierra las actividades hechas y marca las acciones que terminaron en pedido."""
        since = today - timedelta(days=21)
        open_ = self.search([('date', '>=', since), ('converted', '=', False),
                             ('state', 'in', ('dry_run', 'holdout', 'planned', 'done'))])
        SO = self.env['sale.order'].sudo()
        for n in open_:
            if n.state == 'planned' and n.activity_id and \
                    (not n.activity_id.exists() or not n.activity_id.active):
                n.state = 'done'
            order = SO.search([('partner_id', '=', n.partner_id.id),
                               ('state', 'in', ('sale', 'done')),
                               ('date_order', '>=', fields.Datetime.to_datetime(n.date)
                                - timedelta(hours=12)),   # la fecha es AR, el campo es UTC
                               ('date_order', '<', fields.Datetime.to_datetime(
                                   n.date + timedelta(days=CONVERSION_DAYS + 1)))],
                              order='date_order asc', limit=1)
            if order:
                n.write({'converted': True, 'converted_order_id': order.id,
                         'converted_amount': order.amount_untaxed})
        return True

    @api.model
    def _variant_results(self, days=60):
        """v1.71 — {acción: {'A': [n, compraron], 'B': [n, compraron]}} de las acciones
        ejecutadas en los últimos `days` días que ya tienen 7 días de antigüedad."""
        today = fields.Date.context_today(self)
        recs = self.search([('variant', '!=', False), ('state', 'in', ('planned', 'done')),
                            ('date', '>=', today - timedelta(days=days)),
                            ('date', '<=', today - timedelta(days=CONVERSION_DAYS))])
        out = {}
        for n in recs:
            d = out.setdefault(n.action_label, {'A': [0, 0], 'B': [0, 0]})
            if n.variant in d:
                d[n.variant][0] += 1
                d[n.variant][1] += 1 if n.converted else 0
        return out

    @api.model
    def cron_clean_owner_activities(self):
        """v1.71 — Joaco (12/11/2026): "hay un montón de actividades abiertas a mayoristas…
        asignadas a mí, necesito que me las limpies y que se encargue Claudio". Las
        automatizaciones del CRM le cargan a Joaco "Seguimiento de Propuesta" y "Tratar
        Cliente" también sobre mayoristas que ya lleva Claudio (seguimiento de cotizados y
        recuperación). Cada hora se borran esas, solo en oportunidades de mayoristas."""
        config = self.env['cristal.agent.config'].sudo().get_active()
        owner = config.owner_partner_id.user_ids[:1] if config and config.owner_partner_id else False
        if not owner:
            return 0
        acts = self.env['mail.activity'].sudo().search([
            ('user_id', '=', owner.id), ('res_model', '=', 'crm.lead'),
            '|', ('activity_type_id.name', '=', 'Seguimiento de Propuesta'),
            ('summary', '=', 'Tratar Cliente')])
        leads = self.env['crm.lead'].sudo().browse(acts.mapped('res_id')).exists()
        may = leads.filtered(lambda l: l.agent_managed or (
            l.partner_id and 'Mayorista' in l.partner_id.commercial_partner_id.category_id.mapped('name')
            or l.partner_id and 'Mayorista' in l.partner_id.category_id.mapped('name')))
        todo = acts.filtered(lambda a: a.res_id in may.ids)
        n = len(todo)
        todo.unlink()
        if n:
            _logger.info("🧹 %s actividades de mayoristas sacadas de la lista de Joaco", n)
        return n

    @api.model
    def summary(self, start, end):
        """Números para el informe semanal: por estado, conversión y control."""
        recs = self.search([('date', '>=', start), ('date', '<', end)])
        reached = recs.filtered(lambda n: n.state in ('planned', 'done'))
        dry = recs.filtered(lambda n: n.state == 'dry_run')
        hold = recs.filtered(lambda n: n.state == 'holdout')

        def rate(rs):
            return (100.0 * len(rs.filtered('converted')) / len(rs)) if rs else 0.0
        by_action = {}
        for n in recs:
            by_action.setdefault(n.action_label, [0, 0])
            by_action[n.action_label][0] += 1
            by_action[n.action_label][1] += 1 if n.converted else 0
        return {'total': len(recs), 'reached': len(reached), 'dry': len(dry),
                'holdout': len(hold), 'rate_reached': rate(reached), 'rate_dry': rate(dry),
                'rate_holdout': rate(hold), 'by_action': by_action,
                'by_variant': self._variant_results(),
                'amount': sum(reached.mapped('converted_amount'))}
