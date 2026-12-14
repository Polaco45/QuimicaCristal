# -*- coding: utf-8 -*-
"""
Configuración global del agente Claudio.

Modelo singleton-like (1 sola instancia activa). Guarda la API key de Anthropic,
el modelo de Claude a usar, el system prompt activo, y parámetros operativos.

La configuración se accede desde cualquier parte del código vía:
    config = self.env['cristal.agent.config'].get_active()
"""
import logging
from datetime import timedelta
from odoo import models, fields, api, _
from odoo.exceptions import ValidationError, UserError

_logger = logging.getLogger(__name__)


class CristalAgentConfig(models.Model):
    _name = 'cristal.agent.config'
    _description = "Cristal Agent — Configuración"
    _order = 'active desc, id desc'

    name = fields.Char(
        string="Nombre de configuración",
        required=True,
        default="Configuración principal",
    )
    active = fields.Boolean(string="Activa", default=True)

    # ─────────── API de Anthropic ───────────
    # v1.43 — Las claves se guardan SOLO en ir.config_parameter (que el conector MCP
    # no expone). El campo queda siempre vacío: se usa para cargar una clave nueva.
    anthropic_api_key = fields.Char(
        string="Anthropic API Key",
        groups='base.group_system',
        help="Pegá acá una clave nueva para reemplazarla. Se guarda en los parámetros "
             "del sistema y este campo queda vacío.",
    )
    anthropic_key_status = fields.Char(
        string="Clave de Anthropic", compute='_compute_key_status')
    openai_key_status = fields.Char(
        string="Clave de OpenAI", compute='_compute_key_status')

    def _compute_key_status(self):
        Param = self.env['ir.config_parameter'].sudo()
        for rec in self:
            for field, param in (('anthropic_key_status', 'cristal_agent.anthropic_api_key'),
                                 ('openai_key_status', 'cristal_agent.openai_api_key')):
                value = Param.get_param(param) or ''
                rec[field] = f"Guardada (termina en …{value[-4:]})" if value else "Sin cargar"
    anthropic_api_url = fields.Char(
        string="Anthropic API URL",
        default="https://api.anthropic.com/v1/messages",
        required=True,
    )
    anthropic_model = fields.Char(
        string="Modelo Claude",
        default="claude-sonnet-4-6",
        required=True,
        help="Identificador del modelo. Ej: claude-sonnet-4-6, claude-opus-4-7",
    )
    # v1.10.5 — Modo híbrido OPCIONAL. Si se carga un modelo acá, el agente lo usa
    # SOLO en tareas complejas (comandos de Joaco, cron proactivo). Para el grueso
    # del tráfico (mensajes WhatsApp de calificación) sigue usando anthropic_model
    # (Haiku). Vacío = usa siempre anthropic_model. Default vacío: dejamos todo en
    # Haiku hasta confirmar que aguanta el cierre; si patina, cargá acá un Sonnet.
    anthropic_model_complex = fields.Char(
        string="Modelo Claude (tareas complejas)",
        default="",
        help="Modelo a usar solo en tareas complejas (joaco_command / cron). "
             "Vacío = usar el modelo base para todo. Ej: claude-sonnet-4-6.",
    )
    # v1.42 — Costo: Haiku 5.5 atiende el día a día y el modelo avanzado
    # (anthropic_model_complex) entra solo por reglas fijas (reclamo, foto o PDF,
    # lista larga, institucional, comando de Joaco) o cuando Haiku lo pide.
    daily_budget_usd = fields.Float(
        string="Tope de gasto diario (USD)",
        default=2.0,
        help="Si el gasto del día (hora Argentina) llega a este monto, Claudio sigue "
             "atendiendo pero solo con el modelo base, y avisa una vez en el canal "
             "interno. 0 = sin tope.")
    budget_alert_date = fields.Date(string="Último aviso de tope", copy=False)
    strong_share_percent = fields.Integer(
        string="Grupo de control con el modelo avanzado (%)",
        default=0,
        help="Porcentaje de clientes (fijo por cliente) que siguen con el modelo "
             "avanzado para comparar ventas y errores. 0 = todos con el modelo base.")
    anthropic_version = fields.Char(
        string="Versión API",
        default="2023-06-01",
        required=True,
    )

    # ─────────── Transcripción de audio (v1.13) ───────────
    # La API de Claude no acepta audio: las notas de voz de WhatsApp se
    # transcriben primero con OpenAI (gpt-4o-transcribe) y el TEXTO entra al loop
    # normal. La key se guarda en ir.config_parameter (igual que la de Anthropic).
    enable_audio_transcription = fields.Boolean(
        string="Transcribir notas de voz (audio)",
        default=False,
        help="Si está ON, cuando un cliente manda una nota de voz el bot la "
             "transcribe con OpenAI y la procesa como si fuera texto. Si está "
             "OFF (o falla la transcripción), el bot avisa a Joaco para que "
             "escuche el audio a mano. Requiere cargar la OpenAI API Key.",
    )
    openai_api_key = fields.Char(
        string="OpenAI API Key (transcripción)",
        groups='base.group_system',
        help="API key de OpenAI (platform.openai.com) usada solo para transcribir "
             "audios. Se guarda en los parámetros del sistema y este campo queda vacío.",
    )
    transcription_model = fields.Char(
        string="Modelo de transcripción",
        default="gpt-4o-transcribe",
        help="Modelo de OpenAI para STT. Ej: gpt-4o-transcribe (mejor) o whisper-1.",
    )
    transcription_language = fields.Char(
        string="Idioma de las notas de voz",
        default="es",
        help="Código ISO del idioma esperado (es = español). Mejora precisión. "
             "Vacío = autodetección.",
    )

    # ─────────── Parámetros del loop ───────────
    max_tokens = fields.Integer(
        string="Max tokens por respuesta",
        default=4096,
        required=True,
        help="Tokens máximos que Claude puede devolver en cada turno.",
    )
    max_iterations = fields.Integer(
        string="Max iteraciones de tool_use",
        default=20,
        required=True,
        help="Cantidad máxima de ciclos tool_use → tool_result antes de cortar. Evita loops infinitos.",
    )
    temperature = fields.Float(
        string="Temperatura",
        default=0.7,
        help="0.0 = determinístico, 1.0 = más creativo. Para agente comercial: 0.5-0.8.",
    )
    anthropic_effort = fields.Selection(
        [('low', 'Bajo'), ('medium', 'Medio'), ('high', 'Alto')],
        string="Esfuerzo de razonamiento",
        default='medium',
        help="Solo modelos nuevos (Sonnet 5.5 y familia): cuánto razona antes de "
             "responder. Medio = recomendado para un agente que usa varias "
             "herramientas por respuesta. Más alto = más preciso, más lento y caro. "
             "Los modelos nuevos ignoran la Temperatura.",
    )
    enable_prompt_caching = fields.Boolean(
        string="Activar prompt caching",
        default=True,
        help="Cachea el system prompt para bajar costos en 90% en mensajes seguidos del mismo cliente.",
    )

    # v1.11.0 — Debounce de mensajes entrantes. Cuando un cliente manda varios
    # mensajes seguidos (una ráfaga), el bot espera N segundos de silencio y los
    # procesa TODOS en UN solo run, en vez de disparar un run por mensaje. Esto
    # corta el "manda muchos mensajes" + baja el costo (menos runs) + la
    # respuesta sale más completa y coherente. 0 = desactivado (modo viejo).
    debounce_seconds = fields.Integer(
        string="Debounce de ráfaga (segundos)",
        default=10,
        help="Segundos de silencio que el bot espera antes de responder, para "
             "juntar los mensajes de una ráfaga en una sola respuesta. "
             "10 = buen balance inmediatez/costo. 0 = responde a cada mensaje (caro).",
    )
    human_takeover_hours = fields.Integer(
        string="Horas de takeover por intervención manual",
        default=12,
        help="Cuando un humano responde manualmente en el chat de un cliente, el "
             "bot se calla por estas horas (no se mete mientras vos coordinás la "
             "entrega o lo que sea). Antes era 1h y el bot volvía a interrumpir y "
             "contradecir; 12 = queda afuera el resto del día.",
    )

    # v1.11.0 — Escalado opcional del modelo SOLO para mensajes a clientes.
    # Apagado por default: todo el tráfico corre en anthropic_model (Haiku),
    # costo mínimo. Si las "formas" con Haiku no convencen, prendé esto y cargá
    # un modelo fuerte en anthropic_model_complex (ej. claude-sonnet-4-6): el bot
    # usará ese modelo SOLO para redactar mensajes a clientes mayoristas/
    # institucionales, dejando lo interno y los cron en Haiku.
    escalate_client_msgs_to_strong = fields.Boolean(
        string="Usar modelo fuerte para mensajes a clientes",
        default=False,
        help="Si está ON y hay un modelo cargado en 'Modelo Claude (tareas "
             "complejas)', el bot usa ESE modelo para redactar mensajes a "
             "clientes (mejores formas). Default OFF = todo en Haiku (más barato).",
    )

    # ─────────── System prompt ───────────
    system_prompt = fields.Text(
        string="System prompt activo (mayorista)",
        required=True,
        help="Prompt que define la personalidad, reglas y comportamiento del agente "
             "para flow MAYORISTA. El default se carga desde data/prompts/claudio_v2.md.",
    )
    prompt_version = fields.Char(
        string="Versión del prompt",
        default="claudio_v2",
        required=True,
    )

    # v1.9.0: prompt institucional. Si está vacío, el sistema usa el prompt
    # mayorista con una sección condicional. Si tiene valor, lo usa entero
    # cuando memory.client_type == 'institucional'.
    system_prompt_institutional = fields.Text(
        string="System prompt institucional",
        help="Prompt dedicado para flow INSTITUCIONAL (empresas finales, "
             "Plan Control). Si está vacío, se usa el prompt mayorista. "
             "Default se carga de data/prompts/claudio_institutional_v2.md.",
    )

    # v1.10.0: reporte de muestra (PDF) que el bot adjunta en la propuesta
    # institucional (STEP 3 del flow). El prompt referencia el placeholder
    # {{REPORTE_MUESTRA_ATTACHMENT_ID}}, que prompt_builder reemplaza por este ID.
    institutional_report_attachment_id = fields.Many2one(
        'ir.attachment',
        string="Reporte de muestra (PDF institucional)",
        help="PDF de ejemplo del reporte mensual de consumo que el bot adjunta "
             "en la propuesta institucional. Si está vacío, el bot manda la "
             "propuesta sin adjunto y avisa a Joaco que falta cargarlo. "
             "Se completa solo al subir un PDF en 'institutional_report_pdf'.",
    )

    # v1.10.2 — campo de subida cómodo. Al subir un PDF acá y guardar, se crea
    # un ir.attachment standalone y se setea institutional_report_attachment_id.
    institutional_report_pdf = fields.Binary(
        string="Subir reporte de muestra (PDF)",
        help="Arrastrá acá el PDF de muestra ANONIMIZADO (no uses datos reales "
             "de un cliente). Al guardar, queda como el reporte que adjunta el bot.",
    )
    institutional_report_pdf_filename = fields.Char(
        string="Nombre del archivo del reporte",
    )

    # ─────────── Operativa ───────────
    enabled = fields.Boolean(
        string="Agente habilitado",
        default=True,
        help="Si está apagado, el agente no procesa mensajes entrantes (modo mantenimiento).",
    )
    timezone = fields.Char(
        string="Zona horaria operativa",
        default="America/Argentina/Cordoba",
    )
    work_hours_start = fields.Float(
        string="Claudio puede iniciar mensajes desde",
        default=7.5,
        help="Hora Argentina (7.5 = 7:30). Seguimientos y recordatorios automáticos solo "
             "dentro de esta ventana, todos los días. A quien escribe primero se le "
             "contesta siempre.",
    )
    work_hours_end = fields.Float(
        string="Claudio puede iniciar mensajes hasta",
        default=21.5,
        help="Hora Argentina (21.5 = 21:30).",
    )
    closed_dates = fields.Text(
        string="Días cerrados (además de los feriados nacionales)",
        help="Una fecha por línea: AAAA-MM-DD motivo (o DD/MM/AAAA motivo). Ej: "
             "2027-09-27 Día del Empleado de Comercio. Ese día la planta y el reparto "
             "no operan: Claudio no confirma retiros ni entregas y avisa que se responde "
             "el próximo día hábil. Los feriados nacionales 2026-2027 ya están cargados "
             "en el código.",
    )

    # ─────────── Identidades técnicas (referencias) ───────────
    bot_partner_id = fields.Many2one(
        'res.partner',
        string="Partner del bot (Claudio)",
        help="Partner que se usa como author_id de los mensajes salientes. "
             "Por defecto: OdooBot (partner de sistema, id 2).",
    )
    owner_partner_id = fields.Many2one(
        'res.partner',
        string="Partner del dueño (Joaco)",
        help="Partner al que se escala. Por defecto: id 65374.",
    )
    owner_user_id = fields.Many2one(
        'res.users',
        string="Usuario dueño (Joaco)",
        help="Usuario al que se asignan leads de Empresa. Por defecto: id 18.",
    )
    bot_user_id = fields.Many2one(
        'res.users',
        string="Usuario del bot (Claudio)",
        help="Usuario al que se asignan leads de Mayorista. Por defecto: OdooBot (id 1).",
    )
    internal_channel_id = fields.Many2one(
        'discuss.channel',
        string="Canal interno Joaco↔Claudio",
        help="Canal donde se postean escalaciones (log de respaldo). Por defecto: id 969.",
    )

    # ─────────── Operador por WhatsApp (v1.22) ───────────
    # El canal interno de Odoo se reemplaza por el WhatsApp de Joaco: las
    # urgencias/confirmaciones le llegan a su número, y sus mensajes DESDE ese
    # número se tratan como órdenes del operador (no como cliente).
    owner_whatsapp_number = fields.Char(
        string="WhatsApp del operador (Joaco)",
        default="3585481191",
        help="Número de WhatsApp de Joaco. Los mensajes DESDE este número se "
             "tratan como órdenes del operador (no cliente). Las urgencias y "
             "confirmaciones se le mandan acá.",
    )
    owner_whatsapp_partner_id = fields.Many2one(
        'res.partner',
        string="Partner del operador (Joaco WA)",
        help="Partner que representa el WhatsApp de Joaco (para mandarle "
             "notificaciones con la plantilla). Lo resuelve/crea la migración.",
    )
    notify_owner_via_whatsapp = fields.Boolean(
        string="Notificar a Joaco por WhatsApp",
        default=True,
        help="Si está ON, las escalaciones/urgencias le llegan a Joaco por "
             "WhatsApp (además del canal interno de respaldo).",
    )

    @api.model
    def get_owner_whatsapp_digits(self):
        """Devuelve los dígitos del número del operador (sin +54/9/formato)."""
        config = self.get_active()
        raw = config.owner_whatsapp_number or ''
        digits = ''.join(ch for ch in raw if ch.isdigit())
        # Quedarnos con los últimos 10 (número local sin país ni 9)
        return digits[-10:] if len(digits) >= 10 else digits

    # ─────────── Mapping fase agente → stage CRM ───────────
    # Cuando el agente actualiza agent_strategy_phase de un lead, el módulo
    # mueve automáticamente el stage_id del CRM al correspondiente.
    crm_stage_phase_1_id = fields.Many2one(
        'crm.stage',
        string="Stage CRM para Fase 1 (Calificación)",
        help="Etapa del CRM donde se ubica el lead cuando está en Fase 1.",
    )
    crm_stage_phase_2_sample_id = fields.Many2one(
        'crm.stage',
        string="Stage CRM para Fase 2 - Muestra entregada",
        help="Etapa cuando confirmó muestra (post-Fase 1).",
    )
    crm_stage_phase_2_quoted_id = fields.Many2one(
        'crm.stage',
        string="Stage CRM para Fase 2 - Propuesta enviada",
        help="Etapa cuando le mandaste cotización (sale.order).",
    )
    crm_stage_phase_3_won_id = fields.Many2one(
        'crm.stage',
        string="Stage CRM para Fase 3+ (Ganado)",
        help="Etapa cuando hizo primera compra. Después se mantiene acá.",
    )

    # ═════════════════ FEATURE FLAGS (habilidades del bot) ═════════════════
    # Joaco puede prender/apagar capacidades desde la UI sin tocar código.

    # WhatsApp
    enable_send_whatsapp = fields.Boolean(
        string="Enviar WhatsApp (texto libre)",
        default=True,
        help="Si está OFF, el bot no puede mandar mensajes de WA al cliente. "
             "Va a escalar a Joaco siempre. Útil para parar al bot temporalmente.",
    )
    enable_send_whatsapp_templates = fields.Boolean(
        string="Enviar templates WhatsApp",
        default=True,
        help="Si está OFF, el bot no puede iniciar conversación con templates "
             "cuando la ventana 24hs está cerrada. Solo responde mensajes activos.",
    )

    # CRM
    enable_create_leads = fields.Boolean(
        string="Crear leads en CRM",
        default=True,
        help="Si está OFF, el bot no crea leads nuevos. Solo lee/actualiza existentes.",
    )
    enable_update_leads = fields.Boolean(
        string="Actualizar leads",
        default=True,
    )
    enable_schedule_activities = fields.Boolean(
        string="Agendar y completar actividades CRM",
        default=True,
        help="Si está OFF, no agenda actividades nuevas. El cron proactivo no funciona.",
    )
    enable_escalate_to_joaco = fields.Boolean(
        string="Escalar a Joaco",
        default=True,
        help="Si está OFF, el bot intenta resolver todo solo (no recomendado).",
    )

    # Ventas
    enable_create_sale_orders = fields.Boolean(
        string="Crear cotizaciones (sale.order)",
        default=True,
        help="Si está OFF, el bot no crea cotizaciones — escala a Joaco para que cotice.",
    )
    enable_generate_quote_pdf = fields.Boolean(
        string="Generar PDFs de cotización",
        default=True,
    )
    enable_generate_pricelist_pdf = fields.Boolean(
        string="Generar PDFs de Lista Mayorista",
        default=True,
    )

    # Muestras
    enable_confirm_sample = fields.Boolean(
        string="Confirmar envío de muestras",
        default=True,
        help="Si está OFF, el bot escala a Joaco al coordinar muestras (no las registra).",
    )

    # Proactividad
    enable_proactive_activities = fields.Boolean(
        string="Cron PROACTIVO de actividades",
        default=True,
        help="Si está OFF, el cron cada 2hs no ejecuta nada. El bot pasa a 100% reactivo.",
    )
    enable_phase2_cadences = fields.Boolean(
        string="Cadencias proactivas Fase 2 (post-muestra)",
        default=True,
    )
    enable_phase3_cadences = fields.Boolean(
        string="Cadencias proactivas Fase 3 (post-compra)",
        default=True,
    )
    enable_quoted_cadences = fields.Boolean(
        string="Seguimiento autónomo de cotizaciones (días 1/3/7)",
        default=True,
        help="Si está ON, el bot sigue solo las cotizaciones enviadas sin "
             "respuesta a los días 1, 3 y 7 (máx 3 toques): recuerda total, 20% "
             "off y formas de pago. Con ventana cerrada usa el template "
             "'hola_mayorista_crm' (requiere que Meta lo apruebe).",
    )
    enable_level_recalculation = fields.Boolean(
        string="Recálculo mensual de niveles BRONCE/PLATA/ORO",
        default=False,
        help="Cron mensual que asigna niveles. Default OFF hasta validar reglas.",
    )
    enable_churn_detection = fields.Boolean(
        string="Detección automática de churn",
        default=False,
        help="Cron diario que detecta clientes inactivos. Default OFF.",
    )

    # Aprendizaje y conocimiento
    enable_internal_channel_learning = fields.Boolean(
        string="Aprender desde canal interno con Joaco",
        default=False,
        help="Cuando vos le hablás al bot en el canal interno 969, lo procesa y "
             "puede guardar conocimiento. Default OFF (consume tokens). "
             "Activalo solo cuando vayas a usarlo activamente.",
    )
    enable_apply_offers = fields.Boolean(
        string="Aplicar ofertas vigentes en conversaciones",
        default=True,
        help="Si está OFF, el bot no menciona ofertas proactivamente.",
    )
    enable_qualification = fields.Boolean(
        string="Calificar mayoristas (5 preguntas)",
        default=True,
        help="Si está OFF, el bot no califica — solo atiende consultas y escala.",
    )

    # ═════════════════ RUTA DEL CAMIÓN MAYORISTA ═════════════════
    enable_truck_route = fields.Boolean(
        string="Ruta del camión mayorista",
        default=True,
        help="Si está ON, el bot aplica las reglas de la ruta del camión (localidad "
             "obligatoria, mínimo, flete, fecha de paso). Si está OFF, cotiza como antes.")
    route_min_order = fields.Float(
        string="Pedido mínimo en ruta", default=75000.0,
        help="Mínimo (subtotal de productos SIN IVA ni flete) para tomar un pedido en ruta.")
    route_freight_amount = fields.Float(
        string="Flete en ruta", default=9000.0,
        help="Monto del flete cuando el pedido no llega al umbral de envío gratis.")
    route_free_shipping_from = fields.Float(
        string="Envío gratis desde", default=150000.0,
        help="Desde este monto el envío de la ruta es sin cargo. Base: subtotal sin IVA "
             "de los PRODUCTOS, sin flete ni bidones nuevos (igual que el mínimo). Todo el "
             "módulo (cotizador, get_route_info, prompt) lee este campo.")
    route_freight_product_id = fields.Many2one(
        'product.product', string="Producto de flete",
        help="Producto servicio que se agrega como línea de flete (FLETE-ZONA).")
    route_preventa_cutoff_weekday = fields.Integer(
        string="Cierre preventa — día", default=2,
        help="Día de la semana del cierre de preventa (0=lunes … 6=domingo). Miércoles=2: el día anterior a la salida del jueves (Joaco, 03/11/2026).")
    route_preventa_cutoff_hour = fields.Float(
        string="Cierre preventa — hora", default=18.0,
        help="Hora (formato float, 18.0 = 18:00) del cierre de preventa, hora Córdoba.")
    # ─────────── Bidones de 20 L (v1.33) ───────────
    bidon_product_id = fields.Many2one(
        'product.product', string="Producto bidón nuevo (20 L)",
        help="Producto que se cobra cuando el cliente no tiene bidones vacíos para el "
             "recambio ([DA0355] Bidón Plástico 20 lts).")
    bidon_price = fields.Float(
        string="Precio del bidón nuevo", default=3500.0,
        help="Precio de cada bidón de 20 L nuevo. Si el cliente canjea sus bidones "
             "vacíos con tapa (al recibir el envío o al retirar), no se cobra.")

    rc_no_delivery_weekday = fields.Integer(
        string="Río Cuarto sin reparto — día", default=3,
        help="Día en que NO hay reparto en Río Cuarto (por la ruta del camión). Jueves=3.")

    # ─────────── Broadcast semanal de oferta (lunes 14hs) ───────────
    enable_weekly_offer_broadcast = fields.Boolean(
        string="Broadcast semanal de oferta (lunes 14hs)",
        default=False,
        help="Si está ON, todos los lunes a las 14hs se manda la oferta vigente "
             "a TODOS los Mayoristas (excluyendo Fuera de zona y takeovers activos). "
             "Default OFF — activar solo cuando el template esté aprobado.",
    )
    weekly_offer_template_id = fields.Many2one(
        'whatsapp.template',
        string="Template para broadcast semanal",
        domain="[('status', '=', 'approved')]",
        help="Template aprobado que se manda los lunes. Recomendado: oferta_semanal_general. "
             "Variables esperadas: {{1}}=nombre cliente, {{2}}=descripción oferta vigente.",
    )

    # v1.11.1 — Template que usa la acción "Enviar campaña WhatsApp" (server-side)
    # sobre los leads seleccionados en CRM. Cambialo cada semana por el template
    # de la oferta de turno. La acción manda ESTE template a todos los leads
    # seleccionados (típicamente filtrados por una etiqueta de campaña).
    campaign_template_id = fields.Many2one(
        'whatsapp.template',
        string="Template de campaña (envío manual a seleccionados)",
        domain="[('status', '=', 'approved')]",
        help="Template aprobado que envía la acción 'Enviar campaña WhatsApp' "
             "(menú Acciones en la lista de CRM). Filtrás el segmento por etiqueta, "
             "seleccionás los leads y corrés la acción. Cambialo por el template de "
             "la oferta de cada semana.",
    )

    # ─────────── Combo Emprendedor (v1.12) ───────────
    # Combo fijo prearmado que el bot ofrece a los clientes que están ARRANCANDO.
    # Lo cargás acá (productos + cantidades). El bot lo cotiza con create_sale_order
    # (+ 20% off de primera compra). prompt_builder inyecta este combo al contexto.
    combo_emprendedor_active = fields.Boolean(
        string="Combo Emprendedor activo",
        default=False,
        help="Si está ON, el bot ofrece el Combo Emprendedor a los clientes que "
             "están arrancando (y no saben qué llevar).",
    )
    combo_emprendedor_name = fields.Char(
        string="Nombre del Combo Emprendedor",
        default="Combo Emprendedor",
    )
    combo_emprendedor_pitch = fields.Text(
        string="Pitch del combo",
        help="Cómo lo describe el bot al ofrecerlo (1-3 líneas, vendedor).",
    )
    combo_emprendedor_line_ids = fields.One2many(
        'cristal.agent.combo.line',
        'config_id',
        string="Productos del Combo Emprendedor",
    )

    # ─────────── Filtrado por cuenta WhatsApp ───────────
    restricted_wa_account_ids = fields.Many2many(
        'whatsapp.account',
        string="Cuentas WhatsApp donde actúa el bot",
        help="Lista de cuentas donde el bot procesa mensajes entrantes. "
             "Si está vacío, el bot actúa en todas las cuentas. "
             "v1.9.0: configurar [5, 8] para que el bot actúe en Crilimp (mayorista, id=8) "
             "Y Compras (institucional, id=5). Info (id=3) queda fuera."
    )

    # ─────────── v1.77 — Compras en modo consulta (pedido de Sergio) ───────────
    purchase_consult_enabled = fields.Boolean(
        "Compras: modo consulta", default=False,
        help="Prendido: cuando un proveedor escribe al WhatsApp de Compras, se arma un "
             "borrador de respuesta y se le consulta al responsable. No sale nada sin su OK.")
    purchase_wa_account_id = fields.Many2one(
        'whatsapp.account', "Cuenta de WhatsApp de Compras", ondelete='set null')
    purchase_owner_user_id = fields.Many2one(
        'res.users', "Responsable de Compras", ondelete='set null',
        help="Quién aprueba los borradores (Sergio).")
    purchase_owner_whatsapp_number = fields.Char(
        "WhatsApp del responsable",
        help="Celular personal desde el que aprueba. Vacío = el celular de su contacto.")
    purchase_correction_direct = fields.Boolean(
        "Compras: la corrección sale sin segundo OK", default=False,
        help="Apagado (recomendado): cuando el responsable manda una corrección, se le "
             "muestra el borrador corregido y sale recién con su «dale». Prendido: el "
             "borrador corregido sale directo.")

    # ─────────── v1.83 — WhatsApp de empresas en modo borrador (pedido de Joaco) ───────────
    client_draft_enabled = fields.Boolean(
        "Empresas: modo borrador", default=False,
        help="Prendido: cuando un cliente escribe al WhatsApp de empresas, se arma un borrador "
             "de respuesta (y la cotización, si es un pedido). No sale nada sin el OK.")
    client_draft_wa_account_id = fields.Many2one(
        'whatsapp.account', "Cuenta de WhatsApp de empresas", ondelete='set null')
    client_draft_owner_user_id = fields.Many2one(
        'res.users', "Quién aprueba los borradores", ondelete='set null',
        help="Vacío = el dueño configurado arriba (Joaco).")
    client_draft_notify_whatsapp = fields.Boolean(
        "Empresas: avisar por WhatsApp lo que espera el OK", default=True,
        help="Prendido: todo lo que espera aprobación (pedidos, reclamos, consultas, pagos) "
             "se le avisa a quien aprueba por su chat con Claudio.")
    # v1.97 — camino a la autonomía, etapa 2: lo seguro sale solo y se avisa después
    client_draft_auto_enabled = fields.Boolean(
        "Empresas: contestar solo lo seguro", default=False,
        help="Prendido: las respuestas que pasan todos los controles salen sin esperar el OK "
             "y se avisan después. Apagado: todo espera aprobación (modo borrador).")
    client_draft_auto_pedido = fields.Boolean(
        "Empresas · solo: acuse de pedidos", default=True,
        help="Pedido resuelto entero con el historial de la cuenta. La cotización queda en "
             "borrador: confirmarla sigue siendo manual.")
    client_draft_auto_pago = fields.Boolean(
        "Empresas · solo: facturas, saldos y comprobantes", default=True)
    client_draft_auto_derivar = fields.Boolean(
        "Empresas · solo: derivar a mayorista o consumidor final", default=True)
    client_draft_auto_consulta = fields.Boolean(
        "Empresas · solo: consultas de producto y precio", default=False)
    # v1.98 — etapa 3: el pedido que pasa la lista de control se confirma solo
    client_draft_confirm_enabled = fields.Boolean(
        "Empresas: confirmar solo los pedidos que pasan los controles", default=False,
        help="Solo para pedidos cuyo acuse salió solo. Lo que no pasa queda en borrador con "
             "el motivo, para confirmarlo a mano.")
    client_draft_confirm_factor = fields.Float(
        "Empresas · confirmar: hasta cuántas veces su pedido habitual", default=1.5,
        help="El total no puede superar este múltiplo del promedio de los últimos pedidos "
             "de la cuenta (o de la sede).")
    client_draft_confirm_min_orders = fields.Integer(
        "Empresas · confirmar: pedidos previos mínimos", default=3)
    client_draft_confirm_block_overdue = fields.Boolean(
        "Empresas · confirmar: frenar si tiene deuda vencida", default=True)
    # v1.108 — etapa final: contesta y resuelve todo solo, con tope de gasto
    client_draft_auto_all = fields.Boolean(
        "Empresas: trabajar solo (todo)", default=False,
        help="Prendido: contesta todos los mensajes sin esperar el OK, cambia el pedido en "
             "curso, confirma lo que pasa el control y avisa solo lo que tiene que hacer una "
             "persona, más un resumen al cierre del día.")
    client_draft_model_top = fields.Char(
        "Empresas: modelo para revisar", default='claude-opus-5-5',
        help="Entra solo cuando el control encuentra algo raro en un pedido o una respuesta.")
    client_draft_budget_usd = fields.Float(
        "Empresas: tope de gasto por mes (US$)", default=70.0,
        help="Al 90 % deja de usar el modelo más caro. Al 100 % sigue contestando con el "
             "básico hasta fin de mes. 0 = sin tope.")
    client_draft_budget_alert = fields.Char("Empresas: último aviso de gasto", readonly=True)
    client_draft_digest_last = fields.Date("Empresas: último resumen del día", readonly=True)
    client_draft_wait_seconds = fields.Integer(
        "Empresas: espera antes de armar el borrador (segundos)", default=45,
        help="Los clientes suelen mandar el pedido en varios mensajes seguidos.")
    client_draft_quiet_hours = fields.Integer(
        "Empresas: horas sin borradores después de que conteste una persona", default=2,
        help="Si alguien contestó el chat desde Odoo o desde el celular, durante este tiempo "
             "no se arman borradores en ese chat. 0 = nunca se corre.")
    # v1.84 — seguimientos que arrancamos nosotros (recompra y atraso), siempre con OK
    client_draft_outbound_enabled = fields.Boolean(
        "Empresas: armar seguimientos de recompra", default=False,
        help="Prendido: cada mañana se arma el mensaje para las cuentas de «Mi día» que son "
             "de recompra o atraso y se le muestran juntos a quien aprueba. No sale ninguno "
             "sin su OK.")
    client_draft_outbound_max = fields.Integer(
        "Empresas: máximo de seguimientos por día", default=8)
    # v1.85 — venta cruzada en los seguimientos
    client_draft_push_product_ids = fields.Many2many(
        'product.product', 'cristal_agent_config_push_product_rel', 'config_id', 'product_id',
        string="Empresas: productos que queremos sumar",
        help="Lo que queremos venderle a quien todavía no lo compra. En cada seguimiento se "
             "elige, de esta lista, lo que tenga sentido para esa cuenta y se suma a la "
             "cotización como sugerencia.")
    client_draft_push_note = fields.Text(
        "Empresas: argumentos de venta",
        help="Por qué conviene cada producto y a quién ofrecérselo. Un renglón por producto.")
    client_draft_push_max = fields.Integer(
        "Empresas: opcionales fuertes por cotización", default=2,
        help="Cuántos opcionales (sin descuento) se ofrecen como máximo en cada cotización. "
             "0 = ninguno. Nunca se rellena: si no hay nada que cierre, no se ofrece.")
    client_draft_chiche_enabled = fields.Boolean(
        "Empresas: ofrecer un chiche", default=True,
        help="Un opcional con descuento, válido solo sumándolo a ese pedido. Uno por cliente "
             "por mes. Solo si respeta el piso de margen (precio / 1,21 ≥ costo × 1,25).")
    client_draft_chiche_max_discount = fields.Integer(
        "Empresas: descuento máximo del chiche (%)", default=15)
    client_draft_outbound_last = fields.Date(
        "Empresas: último día con seguimientos armados", readonly=True)
    client_draft_last_template_at = fields.Datetime(
        "Empresas: última plantilla de aviso", readonly=True,
        help="Con la ventana de 24 h cerrada se manda una sola plantilla por día.")
    client_draft_knowledge = fields.Text(
        "Empresas: conocimiento del rubro",
        help="Lo que hay que saber para entender a los clientes y contestarles: cómo viene "
             "cada producto, cómo le dicen, qué se hace ante un reclamo. Una regla por renglón. "
             "Se usa en cada borrador; se puede cambiar cuando haga falta.")
    client_draft_selftest_log = fields.Text(
        "Empresas: último autotest", readonly=True)

    purchase_selftest_log = fields.Text(
        "Compras: último autotest", readonly=True,
        help="Resultado del autotest que corre solo en cada actualización del módulo.")

    # ═════════════════ RANGOS DE NIVELES (en LITROS mensuales) ═════════════════
    # Los niveles se miden internamente en monto pero al cliente se le habla en litros.
    level_bronce_max_liters = fields.Integer(
        string="Máximo BRONCE (L/mes)",
        default=500,
        help="Hasta este consumo mensual el cliente es BRONCE.",
    )
    level_plata_max_liters = fields.Integer(
        string="Máximo PLATA (L/mes)",
        default=1500,
        help="Hasta este consumo mensual el cliente es PLATA (5% off). Por encima → ORO.",
    )

    # ═════════════════ NIVELES Y REFERIDOS (v1.56) ═════════════════
    level_plata_discount = fields.Float(
        string="Descuento PLATA (%)", default=5.0,
        help="Se aplica solo en las cotizaciones mayoristas de clientes PLATA (sin 20% de "
             "primera compra ni promos de precio cerrado).")
    level_oro_discount = fields.Float(string="Descuento ORO (%)", default=10.0)
    referral_discount = fields.Float(
        string="Crédito por referido (%)", default=5.0,
        help="El referido lo usa en su primer pedido (si no tiene el 20% de Río Cuarto) y "
             "quien lo recomendó, en su próximo pedido cuando ese primer pedido se confirma.")
    referral_max_per_month = fields.Integer(string="Máximo de referidos premiados por mes", default=3)

    # ═════════════════ CONFIRMACIÓN AUTOMÁTICA DE PEDIDOS MAYORISTAS (v1.53) ═════════════════
    auto_confirm_enabled = fields.Boolean(
        string="Claudio confirma pedidos mayoristas", default=True,
        help="Si cumple la lista de control (Río Cuarto / Las Higueras o retiro, hasta el monto, "
             "stock de lo envasado, sin facturas vencidas, dirección, bidones, pago en efectivo o "
             "transferencia), Claudio confirma el pedido solo. Los de la ruta del camión y los "
             "que no cumplen siguen yendo a Joaco.")
    auto_confirm_max_amount = fields.Float(
        string="Monto máximo que confirma solo (sin IVA)", default=200000.0,
        digits='Product Price',
        help="Por encima de este subtotal sin IVA el pedido lo confirma Joaco. 0 = sin tope.")

    # ═════════════════ CICLO DE VIDA Y PRÓXIMA MEJOR ACCIÓN (v1.52) ═════════════════
    lifecycle_mode = fields.Selection([
        ('off', 'Apagado'),
        ('dry_run', 'En seco: calcula y registra, no manda nada'),
        ('live', 'Real: agenda la acción a Claudio'),
    ], string="Motor de ciclo de vida", default='dry_run',
        help="Todas las mañanas clasifica a cada mayorista por etapa y elige UNA próxima "
             "acción por cliente y semana. En seco solo deja el registro (menú Ciclo de "
             "vida); en real se la agenda a Claudio como actividad.")
    lifecycle_live_actions = fields.Char(
        string="Acciones en modo real", default='c_',
        help="Códigos o prefijos separados por coma que SÍ se ejecutan en modo real; el resto "
             "queda en seco. Vacío = todas. Prefijos: c_ cotizado sin comprar, n_ cliente nuevo, "
             "a_ activo (a_ruta_proxima: reenganche de ruta; a_encuesta: encuesta por plantilla), "
             "q_ calificado sin cotizar, r_ en riesgo, d_ dormido, o_ ritual Oro.")
    lifecycle_holdout_pct = fields.Integer(
        string="Grupo de control (%)", default=10,
        help="Porcentaje de clientes que NO reciben la acción, para medir cuánto suma.")
    lifecycle_daily_cap = fields.Integer(
        string="Máximo de acciones por día", default=30,
        help="Tope de acciones agendadas a Claudio por día (modo real).")
    lifecycle_default_cycle_days = fields.Integer(
        string="Ciclo de recompra por defecto (días)", default=30,
        help="Se usa cuando el cliente todavía no tiene historia suficiente.")
    lifecycle_visit_user_id = fields.Many2one(
        'res.users', string="Responsable de visitas (dormidos)",
        help="A quién se le agenda la visita de un cliente dormido de Río Cuarto con "
             "ticket alto (modo real). Vacío = solo se registra.")
    lifecycle_visit_min_ticket = fields.Float(
        string="Ticket mínimo para sugerir visita", default=100000.0,
        digits='Product Price')

    # ─────────── v1.58 — Pauta Cristal (contenido y campañas automáticas) ───────────
    pauta_enabled = fields.Boolean(
        string="Pauta automática", default=True,
        help="Interruptor general del motor de pauta: cron de contenido por salida y "
             "registro de creativos. Apagado = no genera nada.")
    pauta_autonomy_level = fields.Selection([
        ('0', '0 · Solo propone'),
        ('1', '1 · Ejecuta cambios reversibles ≤ 20 % y publica la ruta recurrente'),
        ('2', '2 · Además crea creativos nuevos y publica remarketing'),
    ], string="Nivel de autonomía", default='1',
        help="Lo lee la rutina semanal de pauta (Claude) para saber qué puede ejecutar "
             "sin un «dale» en el canal interno.")
    pauta_weekly_budget_cap = fields.Float(
        string="Tope semanal de pauta", default=120000.0, digits='Product Price',
        help="Gasto máximo por semana entre todas las campañas (ruta + Río Cuarto + remarketing).")
    pauta_route_budget = fields.Float(
        string="Presupuesto por salida de ruta", default=50000.0, digits='Product Price')
    pauta_route_lead_days = fields.Integer(
        string="Días antes de la salida para generar el contenido", default=7)
    pauta_route_promo_qty = fields.Integer(
        string="Promo de ruta: bidones que se compran", default=7,
        help="7 → «7 bidones de 20 L + 1 de regalo». Si hay una oferta activa de la ruta en "
             "Ofertas, el texto de la oferta manda en la charla; las placas usan este número.")
    pauta_route_free_from = fields.Float(
        string="Ruta: envío gratis desde", default=150000.0, digits='Product Price')
    pauta_route_pack_from = fields.Float(
        string="Ruta: pack de regalo desde", default=170000.0, digits='Product Price')
    higgsfield_min_credits = fields.Integer(
        string="Saldo mínimo de Higgsfield para generar video", default=100,
        help="Por debajo, la salida sale solo con placas y se avisa.")
    # v1.59 — orgánico mensual y revisión mensual
    pauta_organic_enabled = fields.Boolean(
        string="Contenido orgánico mensual", default=True,
        help="Desde el día indicado arma el calendario del mes siguiente (martes y viernes) "
             "y la rutina semanal lo sube a Metricool para revisión.")
    pauta_organic_day = fields.Integer(
        string="Día del mes para armar el orgánico del mes siguiente", default=25)
    pauta_story_enabled = fields.Boolean(
        string="Historias diarias (9:16)", default=True,
        help="El orgánico de cada mes suma una historia por día.")
    delivery_issue_user_id = fields.Many2one(
        'res.users', string="Responsable de entregas y reclamos",
        help="Claudio le deriva directo las consultas de entrega, faltantes y reclamos de "
             "pedidos confirmados, con el pedido identificado (v1.65).")
    payment_receipt_user_id = fields.Many2one(
        'res.users', string="Verifica los comprobantes de transferencia",
        help="Cuando un cliente manda un comprobante por WhatsApp, Claudio lo guarda en el "
             "pedido y le deja a esta persona la tarea de verificarlo en el banco (v1.66).")
    route_aviso_auto = fields.Boolean(
        string="Aviso de paso automático por WhatsApp", default=True,
        help="Entre 2 y 6 días antes de cada salida manda solo el aviso de paso a los contactos "
             "del circuito (hasta 100 por día y salida). Necesita la plantilla aprobada por Meta.")
    order_confirm_notice = fields.Boolean(
        string="Aviso de pedido confirmado por WhatsApp", default=True,
        help="Cuando una persona confirma un pedido mayorista, le avisa al cliente por "
             "WhatsApp con la fecha de entrega y el total (si lo confirma Claudio, ya se lo "
             "dice él).")
    pauta_rc_every_days = fields.Integer(
        string="Días entre tandas de placas de Río Cuarto", default=14)
    monthly_review_enabled = fields.Boolean(
        string="Revisión mensual automática", default=True,
        help="El día 1 publica en el canal interno la revisión del mes anterior.")

    # ─────────── Métricas computadas ───────────
    runs_today = fields.Integer(
        string="Ejecuciones hoy",
        compute='_compute_runs_today',
    )
    runs_total = fields.Integer(
        string="Ejecuciones totales",
        compute='_compute_runs_total',
    )

    # ─────────── Métodos ───────────
    @api.model
    def get_active(self):
        """Devuelve la configuración activa. Si no hay, crea una con defaults."""
        config = self.search([('active', '=', True)], limit=1)
        if not config:
            _logger.warning("No hay config activa. Creando una con defaults.")
            config = self.sudo().create({})
        return config

    @api.model
    def get_api_key(self):
        """API key de Anthropic (solo ir.config_parameter desde v1.43)."""
        return self.env['ir.config_parameter'].sudo().get_param(
            'cristal_agent.anthropic_api_key') or False

    @api.model
    def get_openai_key(self):
        """API key de OpenAI para transcribir audios (solo ir.config_parameter)."""
        return self.env['ir.config_parameter'].sudo().get_param(
            'cristal_agent.openai_api_key') or False

    _KEY_PARAMS = {'anthropic_api_key': 'cristal_agent.anthropic_api_key',
                   'openai_api_key': 'cristal_agent.openai_api_key'}

    @api.model
    def _stash_keys(self, vals):
        """v1.43 — Las claves van a ir.config_parameter y NO quedan en el registro
        (cristal.agent.config se puede leer desde el conector MCP)."""
        vals = dict(vals)
        for field, param in self._KEY_PARAMS.items():
            if vals.get(field):
                self.env['ir.config_parameter'].sudo().set_param(param, vals[field].strip())
            if field in vals:
                vals[field] = False
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([self._stash_keys(v) for v in vals_list])

    def write(self, vals):
        """Las claves se guardan en ir.config_parameter (ver _stash_keys)."""
        vals = self._stash_keys(vals)
        res = super().write(vals)
        # v1.10.2 — si subieron un PDF de reporte, materializarlo como
        # ir.attachment standalone y apuntar el m2o que usa el bot.
        if 'institutional_report_pdf' in vals:
            for rec in self:
                rec._sync_institutional_report_attachment()
        return res

    def _sync_institutional_report_attachment(self):
        """Crea un ir.attachment standalone a partir del PDF subido y lo asigna
        a institutional_report_attachment_id (el que adjunta send_whatsapp)."""
        self.ensure_one()
        if not self.institutional_report_pdf:
            return
        name = self.institutional_report_pdf_filename or 'Reporte de muestra - Quimica Cristal.pdf'
        att = self.env['ir.attachment'].sudo().create({
            'name': name,
            'datas': self.institutional_report_pdf,
            'mimetype': 'application/pdf',
            'type': 'binary',
        })
        # No re-dispara el sync porque vals no incluye institutional_report_pdf.
        self.institutional_report_attachment_id = att.id

    @api.constrains('active')
    def _check_only_one_active(self):
        for rec in self:
            if rec.active:
                others = self.search([('active', '=', True), ('id', '!=', rec.id)])
                if others:
                    raise ValidationError(_(
                        "Solo puede haber UNA configuración activa. "
                        "Desactive primero las demás."
                    ))

    @api.constrains('max_iterations')
    def _check_max_iterations(self):
        for rec in self:
            if rec.max_iterations < 1 or rec.max_iterations > 100:
                raise ValidationError(_("max_iterations debe estar entre 1 y 100."))

    @api.constrains('max_tokens')
    def _check_max_tokens(self):
        for rec in self:
            if rec.max_tokens < 256 or rec.max_tokens > 16384:
                raise ValidationError(_("max_tokens debe estar entre 256 y 16384."))

    def _compute_runs_today(self):
        Run = self.env['cristal.agent.run']
        today_start = fields.Datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        for rec in self:
            rec.runs_today = Run.search_count([('create_date', '>=', today_start)])

    def _compute_runs_total(self):
        Run = self.env['cristal.agent.run']
        for rec in self:
            rec.runs_total = Run.search_count([])

    def action_test_connection(self):
        """Botón en la UI para testear que la API key funciona."""
        self.ensure_one()
        api_key = self.get_api_key()
        if not api_key:
            raise UserError(_("No hay API key configurada."))

        try:
            import requests
        except ImportError:
            raise UserError(_("Falta el paquete Python 'requests'. Instalalo con pip."))

        headers = {
            "x-api-key": api_key,
            "anthropic-version": self.anthropic_version,
            "content-type": "application/json",
        }
        body = {
            "model": self.anthropic_model,
            "max_tokens": 1024,
            "messages": [{"role": "user", "content": "Decí 'OK' si me leés."}],
        }
        from ..services.claude_client import _is_modern_model
        if _is_modern_model(self.anthropic_model):
            body["output_config"] = {"effort": "low"}  # razona poco para un "OK"
        try:
            resp = requests.post(self.anthropic_api_url, headers=headers, json=body, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            text = ""
            for block in data.get("content", []):
                if block.get("type") == "text":
                    text += block.get("text", "")
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'type': 'success',
                    'title': _("Conexión OK"),
                    'message': _("Claude respondió: %s") % (text or "(sin texto)"),
                    'sticky': False,
                },
            }
        except Exception as e:
            raise UserError(_("Error al conectar con Anthropic: %s") % str(e))

    # ════════════════════════════════════════════════════════════════════
    # v1.9.0 — Helpers de routing institucional vs mayorista
    # ════════════════════════════════════════════════════════════════════

    # IDs de las cuentas WhatsApp. Hardcoded por ahora — si Joaco cambia
    # las cuentas, hay que actualizar acá.
    WA_ACCOUNT_CRILIMP = 8       # Mayorista (flow Claudio v3.1)
    WA_ACCOUNT_COMPRAS = 5       # Institucional (flow Plan Control)
    WA_ACCOUNT_INFO = 3          # No usar

    # Categorías de partner que indican el tipo (fallback cuando no hay
    # wa_account_id claro). Pueden estar superpuestas en algunos partners.
    CATEGORY_MAYORISTA = 16
    CATEGORY_EMPRESA = 1

    # Partners internos a EXCLUIR del filtro de "cliente activo" para no
    # contar comprobantes X de consumo propio (Sergio, Joaquin, Claudio bot, etc).
    INTERNAL_PARTNER_IDS = [2, 3, 60023, 65371, 65374, 75679, 79526, 79653, 80799, 64675]

    @api.model
    def detect_client_type(self, wa_account_id=None, partner=None):
        """
        Devuelve 'mayorista' / 'institucional' / 'unknown'.

        Criterio principal: wa_account_id por donde entró el mensaje.
        Fallback: categorías del partner.
        """
        # CRITERIO 1: wa_account_id (la fuente más confiable)
        if wa_account_id == self.WA_ACCOUNT_CRILIMP:
            return 'mayorista'
        if wa_account_id == self.WA_ACCOUNT_COMPRAS:
            return 'institucional'

        # CRITERIO 2: categorías del partner
        if partner:
            cats = partner.category_id.ids
            if self.CATEGORY_MAYORISTA in cats:
                return 'mayorista'
            if self.CATEGORY_EMPRESA in cats:
                return 'institucional'

        return 'unknown'

    @api.model
    def has_recent_real_sale(self, partner, days=180):
        """
        True si el partner (o su commercial_partner) tiene una venta REAL
        (no muestra, no comprobante interno) en los últimos N días.

        Filtros:
        - state = 'sale' (confirmada)
        - company_id = 1 (Crilim S.A.S.)
        - amount_total > 0 (excluye muestras de $0)
        - commercial_partner NO está en lista de internos
        - date_order >= today - N días
        """
        if not partner:
            return False

        # Excluir el propio partner si es interno (no aplica bypass)
        commercial_id = partner.commercial_partner_id.id
        if commercial_id in self.INTERNAL_PARTNER_IDS:
            return False

        cutoff = fields.Date.today() - timedelta(days=days)
        count = self.env['sale.order'].sudo().search_count([
            ('partner_id.commercial_partner_id', '=', commercial_id),
            ('state', '=', 'sale'),
            ('company_id', '=', 1),
            ('amount_total', '>', 0),
            ('partner_id.commercial_partner_id', 'not in', self.INTERNAL_PARTNER_IDS),
            ('date_order', '>=', cutoff),
        ])
        return count > 0

    @api.model
    def should_bypass_qualification(self, client_type, partner, memory):
        """
        Devuelve (bool, reason) indicando si el bot debe saltarse el
        flow de calificación y activar takeover directamente.

        IMPORTANTE: el bypass aplica SOLO a client_type='institucional'.
        Para mayorista (Claudio v3.1) NUNCA se hace bypass.
        """
        if client_type != 'institucional':
            return (False, None)

        # Si ya estaba calificado en el pasado, no recalificar
        if memory and memory.qual_qualified:
            return (True, "Ya calificado previamente")

        # Si tiene venta real reciente, es cliente activo
        if self.has_recent_real_sale(partner):
            return (True, "Cliente activo con ventas recientes")

        return (False, None)
