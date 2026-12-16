# -*- coding: utf-8 -*-
"""
Prompt builder.

Construye el system prompt y el user message iniciales de cada conversación
con Claude. El system prompt incluye:
- El prompt base (Claudio v2)
- Contexto del cliente (si existe)
- Conocimiento relevante de la KB
- Ofertas vigentes aplicables al cliente

El user message incluye:
- Datos técnicos del mensaje entrante (mobile, channel, etc.)
- El texto del cliente
- Instrucciones específicas del disparador
"""
import json
import logging
from datetime import datetime

from .helpers import date_context_ar

_logger = logging.getLogger(__name__)


def build_system_prompt(env, partner=None, base_prompt=None, client_type=None):
    """
    Construye el system prompt para Claude, partido en DOS bloques:

        (stable_text, dynamic_text)

    - stable_text: idéntico para TODOS los clientes del mismo client_type
      (prompt base + temporal del día + capacidades + KB global + ofertas +
      reglas duras). claude_client lo marca con cache_control → se escribe UNA
      vez por hora y lo REUSAN los ~120 runs/día. Este es el gran ahorro de
      costo: antes el contexto por-cliente vivía dentro del bloque cacheado, así
      que cada run reescribía ~14k tokens (cache WRITE a 2x). Ahora el prefijo es
      compartido y estable.
    - dynamic_text: lo único que cambia por cliente (su ficha + observaciones +
      ciudad/zona). Va DESPUÉS del breakpoint de cache, sin cachear: se procesa
      como input barato (~$1/M) en vez de invalidar el cache.

    v1.11.0 — antes esta función devolvía un único string. Sigue aceptando las
    mismas firmas; ahora retorna una tupla (stable, dynamic). Los call sites en
    claude_client fueron actualizados.

    v1.9.0: si client_type='institucional' y hay system_prompt_institutional
    configurado, lo usa entero. Si no, usa el mayorista de siempre.
    """
    Config = env['cristal.agent.config'].sudo()
    config = Config.get_active()

    stable_parts = []

    # ─── 1. Base prompt — switch por client_type (v1.9.0) ───
    if base_prompt:
        stable_parts.append(base_prompt)
    elif client_type == 'institucional' and config.system_prompt_institutional:
        inst_prompt = config.system_prompt_institutional
        # v1.10.0 — inyectar el ID del reporte de muestra (PDF) que el bot
        # adjunta en la propuesta. Si no está configurado, dejamos NO_CONFIGURADO
        # y el prompt instruye al bot a mandar sin adjunto + avisar a Joaco.
        report_id = config.institutional_report_attachment_id.id \
            if config.institutional_report_attachment_id else None
        inst_prompt = inst_prompt.replace(
            "{{REPORTE_MUESTRA_ATTACHMENT_ID}}",
            str(report_id) if report_id else "NO_CONFIGURADO",
        )
        stable_parts.append(inst_prompt)
        _logger.info("📝 Usando system prompt INSTITUCIONAL (reporte_id=%s)", report_id)
    else:
        stable_parts.append(config.system_prompt or "")
        if client_type == 'institucional':
            _logger.warning(
                "⚠️ client_type=institucional pero no hay system_prompt_institutional "
                "configurado. Usando el mayorista como fallback."
            )

    # ─── 2. Contexto temporal (estable durante el día) ───
    # La hora exacta del mensaje va en el user_message (sin cachear). Acá solo
    # fecha + día → el prefijo cacheado solo cambia una vez por día.
    # v1.33: SIEMPRE hora de Argentina (el servidor está en UTC, 3 h adelante).
    cal = date_context_ar(env)
    stable_parts.append(f"\n\n## CONTEXTO TEMPORAL (hora Argentina)\n"
                        f"- HOY es {cal['hoy']}.\n"
                        f"- MAÑANA es {cal['manana']}. PASADO MAÑANA es {cal['pasado']}.\n"
                        f"- Usá SIEMPRE estos días tal cual: NUNCA calcules el día de la "
                        f"semana de memoria. Al nombrar un día, poné día + fecha "
                        f"(ej: \"{cal['manana']}\"), nunca \"mañana\" solo.\n"
                        f"- Horarios de la planta y de entrega: SOLO los de la KB "
                        f"\"Dirección y horarios de la planta (OFICIAL)\". No uses otros.\n"
                        f"- (La hora exacta del mensaje viene en el bloque del mensaje entrante.)")
    # v1.36 — feriados y días cerrados (caso: el lunes 12/10 feriado dijo "hoy
    # estamos abiertos hasta las 19:30").
    from .helpers import holiday_context_lines
    stable_parts.append("\n".join(holiday_context_lines(env)))

    # ─── 3. Capacidades habilitadas (feature flags) — global ───
    stable_parts.append(_build_capabilities_status(env, config))

    # ─── 4. Conocimiento GLOBAL de la KB (no targeteado por cliente) ───
    # Se consulta sin partner/level para que sea idéntico para todos → cacheable.
    stable_parts.append(_build_knowledge_context(env, partner=None, client_type=client_type))

    # ─── 5. Ofertas vigentes (globales) ───
    stable_parts.append(_build_offers_context(env, partner=None))

    # ─── 5.b Combo Emprendedor (v1.12) — global ───
    stable_parts.append(_build_combo_context(env, config))

    # ─── 5.c Combos para la casa (v1.60) — catálogo real: qué trae cada uno ───
    from .cf_combos import prompt_block as _cf_combos_block
    stable_parts.append(_cf_combos_block(env))

    # ─── 6. REGLAS DURAS (siempre al final del bloque estable) ───
    stable_parts.append(_build_hard_rules())

    stable_text = "\n".join(p for p in stable_parts if p)

    # ─── Bloque DINÁMICO (por cliente, SIN cachear) ───
    dynamic_text = ""
    if partner:
        dynamic_text = _build_partner_context(env, partner)

    return stable_text, dynamic_text


def _build_entry_combos_context(env):
    """v1.68 — Los 3 combos de entrada y cómo elegir uno con preguntas."""
    try:
        from .tools.quote_entry_combo import combo_catalog_text
        catalog = combo_catalog_text(env)
    except Exception as e:  # noqa: BLE001
        _logger.warning("combos de entrada: %s", e)
        return ""
    return "\n".join([
        "\n## 🎁 COMBOS DE ENTRADA (para el que ARRANCA o no sabe qué llevar)",
        catalog,
        "CÓMO ELEGIR — preguntá de a una, cortito, solo lo que no sepas (sin interrogar):",
        "1) ¿Ya vende limpieza suelta o arranca de cero?  2) ¿Qué negocio tiene?  "
        "3) Para esta primera compra, ¿cuánto quiere invertir: hasta $60 mil, hasta $75 mil "
        "o más?  4) ¿Tiene bidones de 20 L vacíos? (para saber cuántos bidones nuevos lleva).",
        "REGLA: arranca de cero o quiere invertir poco → `prueba`; quiere surtido o hasta "
        "$75 mil → `arranque`; ya vende con clientela, lavadero o más de $75 mil → "
        "`completo`. **Ruta del camión: nunca `prueba`** (el mínimo es $75.000). Si duda, "
        "ofrecé el de un escalón más abajo, nunca más arriba. Ofrecé UNO solo, con qué trae, "
        "el precio y cuánto ahorra contra comprarlo suelto.",
        "CÓMO COTIZAR: `quote_entry_combo(partner_id, combo, bidones_nuevos, delivery_mode)` "
        "(aplica sola el 20 % de primera compra si corresponde) → generate_quote_pdf → PDF. "
        "Si prefiere elegir producto por producto, cotizá lo que pida como siempre.",
    ])


def _build_combo_context(env, config):
    """Inyecta los combos de entrada (v1.68) y el Combo Emprendedor (solo si lo piden
    por nombre o responden al broadcast con "YO")."""
    entry = _build_entry_combos_context(env)
    if not config or not getattr(config, 'combo_emprendedor_active', False):
        return entry
    lines = config.combo_emprendedor_line_ids
    if not lines:
        return ""
    name = config.combo_emprendedor_name or 'Combo Emprendedor'
    pitch = (config.combo_emprendedor_pitch or '').strip()
    items = []
    for ln in lines:
        if not ln.product_id:
            continue
        uom = ln.product_id.uom_id.name or ''
        items.append(f"- {ln.qty:g} {uom} de {ln.product_id.display_name}")
    if not items:
        return entry
    body = [entry, f"\n## {name.upper()} (solo si lo pide por nombre o responde \"YO\" al aviso del combo)"]
    if pitch:
        body.append(pitch)
    body.append("Incluye:")
    body.extend(items)
    body.append(
        "CUÁNDO: SOLO si el cliente lo pide por nombre o contesta \"YO\" a la difusión del "
        "combo. Para el resto de los que arrancan usá los COMBOS DE ENTRADA."
    )
    body.append(
        "CÓMO cotizarlo: create_sale_order con EXACTAMENTE estos productos y cantidades + "
        "(sin descuento: el 20% de 1ra compra ya no existe) → generate_quote_pdf → mandá el PDF. Queda "
        "en borrador colgado de la oportunidad; Joaco confirma."
    )
    return "\n".join(body)


def _build_capabilities_status(env, config):
    """Reporta al bot qué capacidades están apagadas para que no las intente."""
    disabled = []
    flag_labels = {
        'enable_send_whatsapp': 'mandar WhatsApp texto libre',
        'enable_send_whatsapp_templates': 'mandar templates de WhatsApp',
        'enable_create_leads': 'crear leads en CRM',
        'enable_update_leads': 'actualizar leads',
        'enable_schedule_activities': 'agendar actividades CRM',
        'enable_escalate_to_joaco': 'escalar a Joaco',
        'enable_create_sale_orders': 'crear cotizaciones',
        'enable_generate_quote_pdf': 'generar PDF de cotización',
        'enable_generate_pricelist_pdf': 'generar PDF de Lista Mayorista',
        'enable_confirm_sample': 'confirmar envío de muestras',
        'enable_apply_offers': 'aplicar ofertas vigentes',
        'enable_qualification': 'calificar nuevos mayoristas',
    }
    for flag, label in flag_labels.items():
        if not getattr(config, flag, True):
            disabled.append(f"- ❌ {label} ({flag}=False)")

    if not disabled:
        return ""

    text = "\n\n## ⚠️ CAPACIDADES DESHABILITADAS POR JOACO\n\n"
    text += "Las siguientes capacidades están **APAGADAS**. Si necesitás usar alguna, "
    text += "ESCALÁ a Joaco (no intentes la tool — el sistema la va a bloquear):\n\n"
    text += "\n".join(disabled)
    return text


def _build_hard_rules():
    """Reglas duras que el bot no puede violar — siempre al final del prompt."""
    return """

## ⚠️ REGLAS DURAS (NO NEGOCIABLES)

### 1. CRM — creación obligatoria de leads
Cuando un cliente NUEVO se identifica como Mayorista o Empresa Y te da nombre + algún dato más (productos, ubicación, volumen, email):
- LLAMÁ a `create_partner` si el partner no existe
- LLAMÁ a `create_lead` con los datos que tengas (incluso parciales)
- LLAMÁ a `schedule_activity` para agendar el siguiente seguimiento
NO esperes a tener TODOS los datos para crear el lead. Mejor crear lead parcial y completarlo después con `update_lead`. El lead vive en CRM y se asigna automáticamente al vendedor correcto.

### 2. Adjuntos por WhatsApp
PODÉS adjuntar PDFs por WhatsApp:
- Para mandar una cotización: llamá a `generate_quote_pdf(sale_order_id=X)` → te devuelve attachment_id → pasáselo a `send_whatsapp(..., attachment_ids=[attachment_id])`
- Para mandar lista de precios: llamá a `generate_pricelist_pdf(pricelist_name='Lista Mayorista')` → mismo flujo
NO digas "te lo paso por mail" si podés mandarlo directo por WA. Solo escalás a Joaco si te pide algo que no sea un PDF estándar (catálogo con fotos, listado custom, etc.).

### 3. Observaciones obligatorias
Cuando aprendés algo del cliente (preferencia, dato comercial, episodio destacado), LLAMÁ a `update_observation(partner_id, observation)` antes de terminar la conversación. Sé conciso (1 línea).

### 4. Escalación obligatoria
SIEMPRE escalá a Joaco con `escalate_to_joaco` en estos casos:
- Reclamo o queja
- Audio del cliente (todavía no procesamos audios)
- Cliente cita a Joaco ("Joaco me dijo X")
- Decisión de descuento/plazo fuera de la política estándar
- Cliente nuevo es Empresa (no Mayorista)
- Producto que no manejamos
Si escalás, NO sigas avanzando con el cliente — pausá con `pause_bot(partner_id, duration_hours=2)`.

### 5. Eficiencia de tokens
La conversación reciente ya viene en el contexto del cliente: `read_message_history` solo si necesitás mensajes más viejos, y UNA vez. Si necesitás más datos del cliente, usá `read_partner` UNA vez.

### 6. Cuando NO sepas
Si no entendés qué quiere el cliente o no estás seguro de cómo responder, ESCALÁ a Joaco con un resumen breve. NO inventes. NO digas que tenés un "problema técnico". Sé honesto: "Te paso esto con Joaquín que te resuelve mejor."
"""


def _build_partner_context(env, partner):
    """Sección con contexto del cliente actual."""
    lines = ["\n## CONTEXTO DEL CLIENTE ACTUAL"]
    lines.append(f"- partner_id: {partner.id}")
    lines.append(f"- name: {partner.name or '(sin nombre)'}")
    lines.append(f"- mobile: {partner.mobile or partner.phone or '(sin tel)'}")
    lines.append(f"- email: {partner.email or '(sin email)'}")

    # v1.109 — Joaco (16/12/2026): ficha completa, "hace falta fuerza".
    try:
        from .partner_identity import identity_problems
        missing = identity_problems(partner)
    except Exception:  # noqa: BLE001 — el aviso no frena la respuesta
        missing = []
    if missing:
        lines.append(
            "- ⚠️ FICHA INCOMPLETA: " + "; ".join(missing) + ". Pedíselo "
            "si todavía no se lo pediste (junto con lo que te pidió, sin frenar la venta): \"Para dejarle la ficha "
            "completa, ¿me pasa su nombre y apellido y un email?\". La cotización se arma igual "
            "(no frenes la venta), pero sin nombre y apellido + email NO se confirma. Guardalo con update_partner(name=..., "
            "email=...). Si ya se lo pediste y no contestó, no lo repitas en cada mensaje: "
            "recordáselo al cotizar o al confirmar. El nombre de perfil de WhatsApp NO sirve.")

    # Ciudad / zona (v1.11.0 — segmentación geográfica)
    zone_label = dict(partner._fields['agent_zone'].selection).get(
        partner.agent_zone, partner.agent_zone
    ) if 'agent_zone' in partner._fields and partner.agent_zone else None
    if partner.city or zone_label:
        loc = partner.city or '(sin ciudad)'
        if zone_label and partner.agent_zone != 'unknown':
            loc += f" — zona: {zone_label}"
        lines.append(f"- ubicación: {loc}")

    # v1.36 — 20% de primera compra: SOLO Río Cuarto / Las Higueras.
    from .helpers import first_purchase_discount_status
    from .helpers import first_purchase_20_enabled
    fp_status, fp_reason = first_purchase_discount_status(env, partner)
    if not first_purchase_20_enabled(env):
        lines.append("- 20% OFF 1ra compra: ❌ YA NO EXISTE (Joaco lo dio de baja el 16/12/2026). "
                     "NO lo ofrezcas, NO lo menciones y NO pases discount_percent. Si ves el 20% "
                     "en otra parte de estas instrucciones, está viejo: ignoralo.")
    elif fp_status == 'allowed':
        lines.append("- 20% OFF 1ra compra: APLICA si nunca compró (cliente de Río Cuarto / "
                     "Las Higueras).")
    elif fp_status == 'blocked':
        lines.append(f"- 20% OFF 1ra compra: ❌ NO APLICA CON ENVÍO ({fp_reason}). Con envío no "
                     f"lo ofrezcas ni pases discount_percent. SÍ aplica si nunca compró y "
                     f"RETIRA en el local (San Martín 2350, Río Cuarto): cotizá con "
                     f"delivery_mode='retiro' y discount_percent=20. Sí vale la promo Ariel/Skip "
                     f"$600/L desde 100 L.")
    else:
        lines.append("- 20% OFF 1ra compra: todavía NO sé si es de Río Cuarto → NO lo "
                     "menciones hasta saber su localidad (es SOLO para Río Cuarto / Las "
                     "Higueras).")

    # Etiquetas
    tags = [t.name for t in partner.category_id]
    lines.append(f"- etiquetas: {', '.join(tags) if tags else '(sin etiquetas)'}")

    # Tipo de cliente (helpers)
    if partner.is_mayorista():
        lines.append("- TIPO: MAYORISTA — aplica la estrategia comercial completa")
    elif partner.is_consumidor_final():
        lines.append("- TIPO: CONSUMIDOR FINAL — compra para su casa: vendele VOS (sección 4b): combos, "
                     "precio público, envío $6.500 (gratis desde $65.000) o retiro, confirmás con confirm_cf_order")
    elif partner.is_empresa():
        lines.append("- TIPO: EMPRESA — derivá a Joaco, NO avances ciclo comercial")
    else:
        lines.append("- TIPO: SIN ETIQUETA (cliente nuevo) — si NOMBRA un combo para la casa o una promo de "
                     "consumidor final, YA ES consumidor final: no le preguntes si es para su casa o para "
                     "revender; contale qué trae ese combo (bloque COMBOS PARA LA CASA) y seguí la sección 4b. "
                     "Si no, preguntá en UNA línea si es para su casa o para revender/comercio. Si su primer "
                     "mensaje es el saludo de un anuncio (\"Quiero más información\"), puede venir del anuncio "
                     "de COMBOS para la casa o del anuncio mayorista: preguntá igual y, si es para su casa, "
                     "ofrecé el combo (sección 4b); si revende, lista mayorista. No mandes la lista mayorista "
                     "sin saberlo.")

    # v1.70 — Beneficios de retención vigentes (se aplican solos al cotizar).
    try:
        cpct, ccap = partner.agent_active_coupon()
        if cpct:
            lines.append((f"- CUPÓN vigente: {cpct:g}% (tope ${ccap:,.0f}) hasta el "
                          f"{partner.sudo().agent_coupon_expires:%d/%m} — "
                          f"{partner.sudo().agent_coupon_note or ''}. Se aplica solo en la "
                          f"cotización; decíselo con la fecha.").replace(',', '.'))
        fs = partner.sudo().agent_free_shipping_until
        if fs and fs >= datetime.now().date():
            lines.append(f"- ENVÍO SIN CARGO en su próximo pedido hasta el {fs:%d/%m} "
                         f"(en la ruta se mantiene el mínimo de compra).")
        fpct, fwhy = partner.agent_frequency_discount()
        if fpct:
            lines.append(f"- DESCUENTO POR FRECUENCIA: {fpct:g}% ({fwhy}); se aplica solo. "
                         f"Lo mantiene mientras no pasen 45 días sin comprar; con 5 pedidos "
                         f"en 60 días sube a 5%.")
    except Exception:  # noqa: BLE001
        pass

    # Nivel
    if partner.agent_level and partner.agent_level != 'none':
        lines.append(f"- nivel: {partner.agent_level.upper()}")
        lines.append(f"- volumen mensual promedio: ${partner.agent_monthly_volume_avg:,.0f}")

    # Fase comercial
    if partner.agent_strategy_phase and partner.agent_strategy_phase != 'not_qualified':
        phase_label = dict(partner._fields['agent_strategy_phase'].selection).get(
            partner.agent_strategy_phase, partner.agent_strategy_phase
        )
        lines.append(f"- fase comercial: {phase_label}")

    # Última compra
    if partner.agent_last_purchase_at:
        lines.append(f"- última compra: {partner.agent_last_purchase_at.strftime('%Y-%m-%d')}")
        lines.append(f"- días desde última compra: {partner.agent_days_since_last_purchase}")

    # v1.52 — Etapa del ciclo de vida, origen, comportamiento de compra y última
    # acción automática (para que no repita lo que el sistema ya hizo).
    if partner.agent_lifecycle:
        lc_label = dict(partner._fields['agent_lifecycle'].selection).get(partner.agent_lifecycle)
        lines.append(f"- etapa: {lc_label} ({partner.agent_lifecycle_reason or ''})")
    if partner.agent_origin_code:
        lines.append(f"- origen: {partner.agent_origin_code}"
                     + (" (vino de un anuncio)" if partner.agent_origin_code not in ('ORGANICO',) else ""))
    # v1.61 — sin código de origen: preguntar una vez cómo nos conoció (set_origin)
    if (not partner.agent_origin_code or partner.agent_origin_code == 'ORGANICO') \
            and not partner.agent_last_purchase_at and partner.create_date \
            and (datetime.utcnow() - partner.create_date).days <= 7:
        lines.append("- origen desconocido: en este intercambio preguntá UNA vez, natural y corto, "
                     "cómo nos conoció, y guardalo con set_origin.")
    # v1.82 — Cupones de eventos (HISPANO15 / OUTLON15): texto exacto del día 0 y estado.
    try:
        lines.extend(env['cristal.agent.event.contact'].sudo().prompt_lines(partner))
    except Exception as e:  # noqa: BLE001
        _logger.warning("Cupón de evento: no pude armar el contexto de %s: %s", partner.id, e)
    if 'cristal_segment' in partner._fields and partner.cristal_segment \
            and partner.cristal_segment != 'sin_compras':
        seg = dict(partner._fields['cristal_segment'].selection).get(partner.cristal_segment)
        lines.append(f"- comportamiento: segmento {seg}, ticket promedio "
                     f"${partner.cristal_avg_ticket:,.0f}, compra cada ~{partner.cristal_cycle_days} días"
                     .replace(',', '.'))
    if 'cristal.agent.nba' in partner.env:
        from datetime import timedelta as _td
        from odoo import fields as _f
        # Solo acciones de días ANTERIORES: la de hoy puede ser justo la actividad [NBA]
        # que está ejecutando (caso Daniela 03/11: se saltó su propio seguimiento).
        nba = partner.env['cristal.agent.nba'].sudo().search([
            ('partner_id', '=', partner.id), ('state', 'in', ('planned', 'done')),
            ('date', '>=', _f.Date.today() - _td(days=14)),
            ('date', '<', _f.Date.today())], limit=1)
        if nba:
            lines.append(f"- última acción automática: {nba.action_label} el "
                         f"{nba.date.strftime('%d/%m')} — no la repitas; si el cliente la "
                         f"menciona, seguí desde ahí.")

    # v1.42 — No contactar
    if partner.agent_opt_out:
        lines.append(
            f"- ⛔ NO CONTACTAR: {partner.agent_opt_out_reason or 'no quiere propuestas'}. "
            f"NO le ofrezcas nada por iniciativa propia. Si escribe él, atendelo normal; "
            f"si vuelve a pedir productos, llamá mark_opt_out(undo=true).")

    # v1.44 — Permiso para avisos por WhatsApp (campos de cristal_minorista, si está)
    # Joaco, 04/11/2026: ya no se pide permiso; los avisos y promos le llegan a todos y el que
    # no quiere se da de baja. Por eso nunca se muestra "todavía no se le preguntó" (la regla
    # del prompt solo pregunta en ese caso) y set_promo_consent queda solo para la baja.
    if 'cristal_mkt_optin' in partner._fields:
        if partner.cristal_mkt_optout:
            lines.append("- avisos por WhatsApp: pidió la baja de promos (no le ofrezcas promos por iniciativa propia).")
        else:
            lines.append("- avisos por WhatsApp: le llegan (NO le preguntes si los quiere; si pide no "
                         "recibir más promos, set_promo_consent(accepted=false)).")

    # v1.47 — Último mensaje automático de fidelización (cristal_fidelizacion, si está)
    if 'cristal.fid.touch' in partner.env:
        from datetime import timedelta
        from odoo import fields as _f
        touch = partner.env['cristal.fid.touch'].sudo().search([
            ('partner_id', '=', partner.id), ('state', '=', 'sent'),
            ('date', '>=', _f.Datetime.now() - timedelta(days=3))], limit=1)
        if touch:
            body = touch.flow_id.template_body or ''
            for i, value in enumerate((touch.variables or '').split(' | '), start=1):
                body = body.replace('{{%s}}' % i, value)
            answer = (f"respondió «{touch.reply_text}»" if touch.reply_text
                      else "todavía no respondió")
            cart = touch.sale_order_id if touch.sale_order_id and touch.sale_order_id.state in ('draft', 'sent') else False
            if cart:
                next_step = (f"Ya tiene el carrito web {cart.name} (order_id={cart.id}, ${cart.amount_total:,.0f}) con "
                             f"esos productos: NO lo vuelvas a cotizar. Si quiere terminarlo, acordá entrega o retiro y "
                             f"pago (efectivo/transferencia) y confirmalo con confirm_cf_order(order_id={cart.id}).").replace(',', '.')
            else:
                next_step = ("Si dice que sí o quiere pedir: cotizá ESE producto (consumidor final: "
                             "consumidor_final=true), preguntá envío o retiro y cerrá.")
            lines.append(
                f"- 📩 MENSAJE AUTOMÁTICO que le mandamos el {touch.date.strftime('%d/%m')} "
                f"({touch.flow_id.name}): «{body}» — {answer}. {next_step} "
                f"Si dice que no: una línea cordial, sin insistir.")

    # Observaciones acumuladas
    if partner.agent_observations:
        lines.append(f"\n### Observaciones acumuladas sobre este cliente:\n{partner.agent_observations}")

    # v1.42 — Lo que pasó con este cliente, a la vista (Haiku se contradecía cuando
    # no leía el historial; además ahorra la vuelta de read_message_history).
    lines.extend(_open_quotes_lines(env, partner))
    lines.extend(_recent_conversation_lines(env, partner))

    return "\n".join(lines)


def _money(v):
    return '$' + f"{v:,.0f}".replace(',', '.')


def _open_quotes_lines(env, partner, limit=3):
    """Cotizaciones abiertas (borrador/enviada) del cliente, compactas."""
    try:
        orders = env['sale.order'].sudo().search([
            ('partner_id', 'child_of', partner.commercial_partner_id.id),
            ('state', 'in', ('draft', 'sent')),
        ], order='id desc', limit=limit)
    except Exception:
        return []
    if not orders:
        return ["\n### Cotizaciones abiertas: ninguna."]
    from .helpers import to_ar
    out = ["\n### Cotizaciones abiertas (las más nuevas primero) — usá ESTOS datos, no los "
           "recalcules de memoria:"]
    for o in orders:
        state = 'borrador' if o.state == 'draft' else 'enviada'
        when = to_ar(env, o.create_date).strftime('%d/%m') if o.create_date else ''
        extra = []
        mode = getattr(o, 'cristal_delivery_mode', False)
        if mode:
            extra.append('retira en planta' if mode == 'retiro' else 'con envío')
        dep = getattr(o, 'route_departure_id', False)
        if dep:
            extra.append(f'salida {dep.name}')
        items = ', '.join(
            f"{l.product_uom_qty:g} {l.product_id.name}" for l in o.order_line
            if not l.display_type)[:400]
        out.append(f"- {o.name} ({state}, {when}) {_money(o.amount_untaxed)} sin IVA"
                   + (f" — {'; '.join(extra)}" if extra else '') + f": {items}")
    return out


def _recent_conversation_lines(env, partner, limit=10):
    """Últimos mensajes del chat de WhatsApp del cliente, del más viejo al más nuevo."""
    try:
        Channel = env['discuss.channel'].sudo()
        from .helpers import customer_wa_channel
        channel = customer_wa_channel(env, partner)
        if not channel:
            return []
        msgs = env['mail.message'].sudo().search([
            ('model', '=', 'discuss.channel'), ('res_id', '=', channel.id),
            ('message_type', 'in', ('whatsapp_message', 'comment')),
        ], order='id desc', limit=limit)
    except Exception:
        return []
    if not msgs:
        return []
    import html as _html
    import re as _re
    from .helpers import to_ar
    config = env['cristal.agent.config'].sudo().get_active()
    bot_pid = config.bot_partner_id.id if config and config.bot_partner_id else 2
    out = [f"\n### Conversación reciente (canal {channel.id}, del más viejo al más nuevo; "
           f"los últimos del cliente pueden ser el mensaje que estás respondiendo):"]
    for m in reversed(msgs):
        text = _html.unescape(_re.sub(r'<[^>]+>', ' ', m.body or ''))
        text = _re.sub(r'\s+', ' ', text).strip()
        if not text and m.attachment_ids:
            text = '[adjunto]'
        if not text:
            continue
        if m.author_id.id == bot_pid:
            who = 'Claudio'
        elif m.author_id.id == partner.id or m.author_id in partner.child_ids:
            who = 'Cliente'
        else:
            who = m.author_id.name or 'Equipo'
        when = to_ar(env, m.date).strftime('%d/%m %H:%M') if m.date else ''
        out.append(f"- [{when}] {who}: {text[:350]}")
    return out


def _build_knowledge_context(env, partner=None, client_type=None):
    """Sección con conocimiento relevante de la KB.

    Las entries con priority >= 100 (campañas activas, alertas críticas) se
    muestran COMPLETAS en una sección destacada al inicio, sin truncar.
    El resto se trunca a 350 chars para ahorrar tokens.
    """
    Knowledge = env['cristal.agent.knowledge'].sudo()
    level = partner.agent_level if partner and partner.agent_level != 'none' else None
    partner_id = partner.id if partner else None

    entries = Knowledge.search_for_agent(
        category=None,
        partner_id=partner_id,
        level=level,
        client_type=client_type,
        limit=15,
    )

    if not entries:
        return ""

    # Separar entries críticas (priority >= 100) del resto
    criticas = [e for e in entries if e.get('priority', 0) >= 100]
    normales = [e for e in entries if e.get('priority', 0) < 100]

    lines = []

    # ─── Bloque CRÍTICO: campañas y alertas, contenido COMPLETO ───
    if criticas:
        lines.append("\n## 🚨 CAMPAÑAS / ALERTAS ACTIVAS — APLICAR OBLIGATORIAMENTE")
        lines.append(
            "⚠️ Lo siguiente tiene prioridad sobre cualquier otra regla. "
            "Cuando aplica, seguilo TEXTUAL — no resumas, no simplifiques, "
            "no omitas partes. Si la entrada incluye una plantilla de "
            "respuesta, usala con todos sus puntos.\n"
        )
        for item in criticas:
            lines.append(f"### {item['name']}")
            lines.append(item['content'])  # Sin truncar
            lines.append("")

    # ─── Bloque NORMAL: knowledge general, contenido truncado ───
    if normales:
        lines.append("\n## CONOCIMIENTO ACTIVO (revisalo antes de responder)")
        by_category = {}
        for e in normales:
            by_category.setdefault(e['category'], []).append(e)

        for category, items in by_category.items():
            lines.append(f"\n### {category}")
            for item in items:
                content = item['content']
                if len(content) > 350:
                    content = content[:350] + "..."
                lines.append(f"- **{item['name']}**: {content}")

    return "\n".join(lines)


def _build_offers_context(env, partner=None):
    """Sección con ofertas vigentes aplicables. Incluye productos exactos
    asociados (campo product_ids) para que el bot NO invente que aplica
    a productos no incluidos."""
    Offer = env['cristal.agent.offer'].sudo()
    level = partner.agent_level if partner and partner.agent_level != 'none' else None

    # Buscar las offer records directamente para tener acceso a product_ids
    from datetime import date
    today = date.today()
    domain = [
        ('active', '=', True),
        '|', ('valid_from', '=', False), ('valid_from', '<=', today),
        '|', ('valid_until', '=', False), ('valid_until', '>=', today),
    ]
    offers = Offer.search(domain, limit=10, order='priority desc, write_date desc')

    if not offers:
        return ""

    lines = ["\n## OFERTAS VIGENTES ACTUALMENTE"]
    lines.append(
        "⚠️ IMPORTANTE: cada oferta tiene productos específicos asociados. "
        "Si el cliente pregunta '¿aplica a todos?' la respuesta es NO, "
        "aplica SOLO a los productos listados. Si quiere otros productos → "
        "precio normal de lista, NO mencionar el descuento de la oferta."
    )
    for o in offers:
        line = f"\n- **{o.name}**"
        if o.offer_type:
            line += f" (tipo: {dict(o._fields['offer_type'].selection).get(o.offer_type, o.offer_type)})"
        if o.description:
            line += f"\n  Descripción literal: \"{o.description}\""
        if o._zone_note():
            line += f"\n  📍 {o._zone_note()}: a los demás no se la ofrezcas ni se la menciones"
        if o.valid_until:
            line += f"\n  Vigente hasta: {o.valid_until}"
        if o.discount_percent:
            line += f"\n  Descuento: {o.discount_percent}%"

        # Productos asociados (CRÍTICO)
        product_ids_field = None
        for fname in ['product_ids', 'product_tmpl_ids', 'products_ids']:
            if fname in o._fields:
                product_ids_field = fname
                break
        if product_ids_field:
            products = getattr(o, product_ids_field, False)
            if products:
                product_names = [p.display_name if hasattr(p, 'display_name') else p.name for p in products]
                line += f"\n  ✅ APLICA EXCLUSIVAMENTE A: {', '.join(product_names)}"
            else:
                line += f"\n  Aplica exactamente a lo que dice la descripción, sin agregarle nada"

        lines.append(line)

    return "\n".join(lines)


def build_user_message_for_whatsapp(env, wa_message, partner, plain_text):
    """
    Arma el user message para una activación por mensaje WhatsApp entrante.
    """
    Config = env['cristal.agent.config'].sudo()
    config = Config.get_active()

    # Channel id si lo podemos determinar
    channel_id = None
    if wa_message.mail_message_id:
        channel_id = wa_message.mail_message_id.res_id
    # v1.42: si no vino el mensaje de WhatsApp (ráfaga sin registro, reproceso), el
    # canal, la cuenta y el número salen del chat de WhatsApp del cliente. Sin esto
    # Claudio no tenía por dónde responder y (con razón) no adivinaba.
    fb_account_id = None
    if not channel_id:
        from .helpers import customer_wa_channel
        fb = customer_wa_channel(env, partner)
        if fb:
            channel_id = fb.id
            fb_account_id = fb.wa_account_id.id if 'wa_account_id' in fb._fields else None

    # Detectar si el mobile del wa_message coincide con OTRO partner (duplicado).
    # Si hay duplicado, el bot tiene que saberlo para no saludar con el nombre
    # equivocado.
    import re
    mob_clean = re.sub(r'[^\d+]', '', wa_message.mobile_number or '')
    duplicados_info = ""
    if mob_clean and len(mob_clean) >= 10:
        last10 = mob_clean[-10:]
        otros = env['res.partner'].sudo().search([
            ('id', '!=', partner.id),
            '|', ('mobile', 'ilike', last10), ('phone', 'ilike', last10),
        ], limit=3)
        if otros:
            nombres = ", ".join([f"{p.name} (id={p.id})" for p in otros])
            duplicados_info = (
                f"\n⚠️ ATENCIÓN: el mismo número de WhatsApp está cargado en "
                f"otros partners: {nombres}. La persona que escribe puede "
                f"NO ser {partner.name}. Si no estás 100% seguro del nombre, "
                f"saludá con \"¡Hola!\" sin nombre — es preferible al nombre "
                f"equivocado."
            )

    parts = []
    parts.append("MENSAJE WHATSAPP ENTRANTE")
    parts.append("")
    # v1.10.5 — la hora exacta va acá (no en el system prompt cacheado).
    _cal = date_context_ar(env)
    parts.append(f"Recibido: HOY {_cal['hoy']} a las {_cal['hora']} (hora Argentina)")
    from .helpers import attention_status_line
    parts.append(attention_status_line(env))
    parts.append(f"Datos técnicos del mensaje:")
    parts.append(f"- partner_id del cliente: {partner.id}")
    parts.append(f"- name: {partner.name}")
    parts.append(f"- mobile_number: {wa_message.mobile_number or partner.mobile or partner.phone or 'N/A'}")
    parts.append(f"- mail_message_id: {wa_message.mail_message_id.id if wa_message.mail_message_id else 'N/A'}")
    parts.append(f"- whatsapp_message_id: {wa_message.id}")
    parts.append(f"- wa_account_id: {wa_message.wa_account_id.id if wa_message.wa_account_id else (fb_account_id or 'N/A')}")
    if channel_id:
        parts.append(f"- channel_id (discuss.channel): {channel_id}")
    if duplicados_info:
        parts.append(duplicados_info)
    parts.append("")
    parts.append(f"Texto del cliente:")
    parts.append(f'"{plain_text}"')
    parts.append("")

    # v1.10.3 — ESTADO DEL HILO para el STEP 0 TRIAGE institucional.
    # Señal de "previa intervención del bot": hay datos de calificación en curso
    # y/o el bot ya posteó mensajes en este canal (author_id = bot_partner).
    try:
        bot_partner_id = config.bot_partner_id.id if config.bot_partner_id else 2
        mem = env['cristal.agent.memory'].sudo().search(
            [('partner_id', '=', partner.id)], limit=1
        )
        thread_reasons = []
        if mem and mem.qualification_data:
            thread_reasons.append("hay datos de calificación en curso")
        if channel_id:
            bot_msgs = env['mail.message'].sudo().search_count([
                ('model', '=', 'discuss.channel'),
                ('res_id', '=', channel_id),
                ('author_id', '=', bot_partner_id),
            ])
            if bot_msgs:
                thread_reasons.append("el bot ya mandó mensajes en este canal")
        if thread_reasons:
            parts.append(
                "## ESTADO DEL HILO\n"
                f"⚠️ HILO ACTIVO ({'; '.join(thread_reasons)}). El mensaje entrante es la "
                "CONTINUACIÓN/RESPUESTA a tu última pregunta. NO es ruido. Seguí el flujo "
                "donde estabas."
            )
        else:
            parts.append(
                "## ESTADO DEL HILO\n"
                "MENSAJE FRÍO: no hay intervención previa tuya en este hilo."
            )
        parts.append("")
    except Exception:
        pass

    parts.append("Procedé según las reglas del system prompt. "
                 "Si hay CAMPAÑAS/ALERTAS ACTIVAS arriba, aplicalas SIN omitir partes. "
                 "Respondé al cliente vía send_whatsapp y, cuando termines, "
                 "devolveme un resumen de UNA línea de lo que hiciste.")

    return "\n".join(parts)


def build_user_message_for_cron(env, partner, cron_type, extra_context=None):
    """
    Arma el user message para una activación por cron.
    cron_type: 'cadence_step', 'level_recompute', 'churn_detection', 'recovery_45d', 'ritual', etc.
    """
    parts = [f"DISPARO POR CRON: {cron_type.upper()}"]
    parts.append("")
    _cal = date_context_ar(env)
    parts.append(f"Ahora: HOY {_cal['hoy']} a las {_cal['hora']} (hora Argentina)")
    from .helpers import attention_status_line
    parts.append(attention_status_line(env))
    parts.append(f"Cliente target: {partner.name} (id={partner.id})")
    if partner.mobile:
        parts.append(f"Mobile: {partner.mobile}")
    parts.append("")
    if extra_context:
        parts.append("Contexto adicional:")
        for k, v in extra_context.items():
            parts.append(f"- {k}: {v}")
        parts.append("")

    instructions = {
        'cadence_step_phase2': "El cliente recibió una muestra hace X días. Mandale el mensaje "
                               "que corresponda según la cadencia de Fase 2 (ver system prompt).",
        'cadence_step_phase3': "El cliente hizo su 1ra compra hace X días. Mandale el mensaje "
                               "que corresponda según la cadencia de Onboarding (Fase 3).",
        'cadence_step_quoted': "El cliente recibió una COTIZACIÓN hace unos días y todavía no "
                               "respondió. Hacele un seguimiento corto y cordial: recordale el "
                               "total, el 20% OFF de primera compra SOLO si la cotización lo tiene, las formas de pago "
                               "(efectivo contraentrega o transferencia) y preguntá si la cierra. "
                               "PRIMERO mirá la conversación reciente del contexto: si ya hubo charla "
                               "reciente sobre esta cotización, NO insistas. Mandalo con "
                               "send_whatsapp: si la ventana de 24 h está cerrada sale solo por "
                               "la plantilla aprobada. Es AUTÓNOMO: NO escales a Joaco por esto.",
        'cadence_step_quote_cancel': "La cotización cumplió 7 días sin confirmar y el "
                               "sistema YA la canceló. Mandale un último mensaje de reenganche, "
                               "cordial y corto: contale que se canceló por el tiempo y preguntá "
                               "si quiere confirmar el pedido o modificar algo para NO perder los "
                               "beneficios (el 20% OFF de primera compra, SOLO si la cotización lo tenía). Ej: 'Tu cotización se "
                               "canceló por el tiempo transcurrido. ¿La reactivamos? Si confirmás "
                               "o ajustás algo mantenemos las condiciones.' Si "
                               "responde que sí, armá la cotización de nuevo (create_sale_order). "
                               "Mandalo con send_whatsapp (con la ventana cerrada sale solo por "
                               "la plantilla). AUTÓNOMO: NO escales a Joaco.",
        'level_change_up': "El cliente subió de nivel. Mandale el mensaje de felicitación con "
                           "los beneficios del nuevo nivel.",
        'level_change_down': "El cliente está por bajar de nivel (mes de gracia). Mandale el "
                             "mensaje de aviso para que pueda mantener el nivel.",
        'churn_alert': "El cliente muestra señales de churn. Evaluá si corresponde "
                       "mandarle un mensaje proactivo de chequeo.",
        'recovery_45d': "El cliente lleva 45+ días sin comprar. Activá el flujo de "
                        "recuperación: mensaje + escalar a Joaco para llamada.",
        'ritual_oro': "Es el ritual mensual de los clientes ORO. Mandales un audio (o texto) "
                      "personalizado.",
    }
    parts.append(instructions.get(cron_type, "Decidí qué hacer según el system prompt."))

    return "\n".join(parts)
