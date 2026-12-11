# Copia textual del código de una acción de servidor de la base.
# NO se instala ni se ejecuta desde acá: es documentación.
# id: 1840
# nombre: QC · Resumen de cuenta del día 1 (mail)
# modelo: res.partner
# la dispara: cron 241, cada 1 days, próxima corrida 2026-12-03 13:00:00 UTC, activo
# última modificación en la base: 2026-12-02 18:44:25.335356 UTC
# copiada el: 2026-12-02 20:05:26 UTC
# ----------------------------------------------------------------------
# QC · Resumen de cuenta del día 1 (aviso cero). Creado por Claudio (gerencia) el 27/11/2026 a pedido de Sergio.
# El primer día hábil del mes a las 10:00 manda un aviso informativo con las facturas abiertas y el total:
#   a) a los clientes con plazo 'Fin de mes' (id 6), que pagan del 1 al 5;
#   b) a los clientes con un saldo vencido chico (menos de $ 5.000), que quedan fuera de la cadencia de reclamo.
# Canales (Sergio, 27/11 13:16): sale por los dos, mail y WhatsApp, por donde el cliente tenga dato. Siempre lleva
# los datos del Banco Galicia (salen de la configuración del agente). El WhatsApp usa la plantilla
# 'resumen_de_cuenta_mensual' de la cuenta de administración (id 5) y solo sale si Meta la aprobó.
# Adjunto (Sergio, 27/11 13:57): el PDF 'Estado de cuenta' del módulo de cobranza, que el día 1 muestra las facturas de
# 'Fin de mes' en 'Por vencer en los próximos 5 días' y trae los datos del Banco Galicia.
# El texto del mail no usa la palabra 'vencido'. No va a los clientes en pausa (cobranza_exclude: personal, familia, proveedores,
# retenciones) ni a los que solo tienen restos de retenciones. No toca el módulo cristal_cobranza.
# Prueba sin enviar: contexto qc_resumen_prueba=True (y qc_resumen_fecha='AAAA-MM-DD' para simular el día).
prueba = env.context.get('qc_resumen_prueba')
forzar = env.context.get('qc_resumen_forzar')
fecha_sim = env.context.get('qc_resumen_fecha') if prueba else False
hoy = datetime.datetime.strptime(fecha_sim, '%Y-%m-%d').date() if fecha_sim else (datetime.datetime.now() - datetime.timedelta(hours=3)).date()
# Primer día hábil: no cuentan sábados, domingos ni los feriados del parámetro qc.cobranza.feriados.
qc_feriados = (env['ir.config_parameter'].sudo().get_param('qc.cobranza.feriados') or '').replace(' ', '').split(',')
primero = hoy.replace(day=1)
for qc_i in range(7):
    if primero.weekday() >= 5 or primero.strftime('%Y-%m-%d') in qc_feriados:
        primero = primero + datetime.timedelta(days=1)
if hoy == primero or prueba or forzar:
    MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre']
    cierre = hoy.replace(day=1) - datetime.timedelta(days=1)
    config = env['cristal.agent.config'].sudo().get_active()
    Run = env['cristal.agent.run'].sudo()
    plantilla = env['whatsapp.template'].sudo().search([('template_name', '=', 'resumen_de_cuenta_mensual'), ('wa_account_id', '=', 5)], limit=1)
    wa_listo = bool(plantilla) and plantilla.status == 'approved'
    datos_pago = ('<p><b>Datos para el pago</b><br/>' + (config.cobranza_payment_bank or '') + ' · Titular: ' + (config.cobranza_payment_titular or '')
        + ' · CUIT ' + (config.cobranza_payment_cuit or '') + '<br/>' + (config.cobranza_payment_account or '')
        + '<br/>CBU ' + (config.cobranza_payment_cbu or '') + ' · Alias ' + (config.cobranza_payment_alias or '') + '</p>')
    Move = env['account.move'].sudo()
    abiertas = Move.search([('move_type', '=', 'out_invoice'), ('state', '=', 'posted'), ('company_id', '=', 1),
        ('payment_state', 'in', ('not_paid', 'partial')), ('amount_residual', '>', 0), ('invoice_date', '<=', cierre)])
    grupos = {}
    for m in abiertas:
        grupos.setdefault(m.commercial_partner_id.id, []).append(m)
    enviados = []
    sin_canal = []
    errores = []
    ejemplo = ''
    for pid in grupos:
        partner = env['res.partner'].sudo().browse(pid)
        movs = sorted(grupos[pid], key=lambda x: (x.invoice_date, x.name))
        if partner.cobranza_exclude:
            continue
        # (Sergio, 2/12/2026 9:32) Cliente con un recibo provisorio de Cobranza sin validar: no recibe el resumen
        # (solo con qc.provisorio.excluye.modo = activo).
        if env['ir.config_parameter'].sudo().get_param('qc.provisorio.excluye.modo') == 'activo' and env['x_cobro_provisorio'].sudo().search_count([('x_partner_id', 'child_of', partner.id), ('x_estado', '=', 'enviado')]):
            continue
        # (Sergio, 2/12/2026 9:41) Contado sin cobrar en espera de decision: tampoco recibe el resumen (solo con qc.contado.avisos.modo = activo).
        if env['ir.config_parameter'].sudo().get_param('qc.contado.avisos.modo') == 'activo' and (not partner.property_payment_term_id or partner.property_payment_term_id.id == 1):
            if all([(not m.x_cobrar_ya) and (not m.invoice_payment_term_id or m.invoice_payment_term_id.id == 1) for m in movs]):
                continue
        fin_de_mes = [m for m in movs if m.invoice_payment_term_id.id == 6]
        vencidas = [m for m in movs if m.invoice_date_due and m.invoice_date_due < hoy]
        total_vencido = sum([m.amount_residual for m in vencidas])
        solo_restos = bool(vencidas) and all([m.payment_state == 'partial' and m.amount_residual <= m.amount_total * 0.05 for m in vencidas])
        chico = (not fin_de_mes) and bool(vencidas) and total_vencido < (config.cobranza_min_amount or 0.0) and not solo_restos
        if not fin_de_mes and not chico:
            continue
        tipo = 'fin de mes' if fin_de_mes else 'saldo chico'
        total = sum([m.amount_residual for m in movs])
        importe = partner.cobranza_format_amount(total)
        billing = partner._cobranza_billing_contact()
        destino = (billing.email or partner.email or '').strip()
        numero = False
        for raw in [billing.mobile, billing.phone, partner.mobile, partner.phone]:
            n = Run._cobranza_normalize_mobile(raw or '')
            nd = len(n.replace('+', ''))
            if n.startswith('+54') and nd >= 12 and nd <= 13:
                numero = n
                break
        if not destino and not numero:
            sin_canal.append('%s (%s, %s)' % (partner.name, tipo, importe))
            continue
        frase = ('El pago se realiza del 1 al 5 de ' + MESES[hoy.month - 1] + '.') if fin_de_mes else 'Te lo recordamos por si quedó pendiente.'
        canales = []
        if destino:
            nombre = (partner.name or '').replace('&', '&amp;').replace('<', '&lt;')
            filas = ''.join(['<tr><td style="padding:4px 12px 4px 0">%s</td><td style="padding:4px 12px 4px 0">%s</td><td style="padding:4px 0; text-align:right">%s</td></tr>' % (m.name, m.invoice_date.strftime('%d/%m/%Y'), partner.cobranza_format_amount(m.amount_residual)) for m in movs])
            cuerpo = ('<div style="font-family:Arial, sans-serif; font-size:14px; color:#1a1a1a">'
                + '<p>Estimado/a ' + nombre + ',</p>'
                + '<p>Le enviamos el resumen de su cuenta al ' + cierre.strftime('%d/%m/%Y') + ', para que pueda preparar el pago.</p>'
                + '<table style="border-collapse:collapse"><tr><th style="text-align:left; padding:4px 12px 4px 0">Factura</th><th style="text-align:left; padding:4px 12px 4px 0">Fecha</th><th style="text-align:right; padding:4px 0">Importe</th></tr>' + filas + '</table>'
                + '<p><b>Total: ' + importe + '</b></p>'
                + ('<p>El pago se realiza del 1 al 5 de ' + MESES[hoy.month - 1] + '.</p>' if fin_de_mes else '')
                + datos_pago
                + '<p>Adjuntamos el estado de cuenta.</p>'
                + '<p>Si ya realizó algún pago, puede responder este mail con el comprobante.</p>'
                + '<p>Química Cristal · Administración</p></div>')
            asunto = 'Crilim S.A.S. Resumen de cuenta de ' + MESES[cierre.month - 1]
            if prueba and env.context.get('qc_resumen_probar_pdf') and not ejemplo:
                try:
                    adjp = Run._cobranza_generate_pdf(partner, 'cristal_cobranza.action_report_estado_cuenta', 0)
                    errores.append('PRUEBA PDF OK: %s (%s bytes, id %s)' % (adjp.name, adjp.file_size, adjp.id))
                except Exception as e:
                    errores.append('PRUEBA PDF FALLÓ: %s' % e)
            if not ejemplo:
                ejemplo = 'PARA: ' + destino + ' ¦ ASUNTO: ' + asunto + ' ¦ ' + cuerpo
            if not prueba:
                adj = False
                try:
                    adj = Run._cobranza_generate_pdf(partner, 'cristal_cobranza.action_report_estado_cuenta', 0)
                except Exception as e:
                    errores.append('%s: no se pudo armar el PDF (%s); el mail salió sin adjunto' % (partner.name, e))
                env['mail.mail'].sudo().create({'subject': asunto, 'body_html': cuerpo, 'email_to': destino,
                    'email_from': '"Química Cristal · Administración" <admin@quimicacristal.com.ar>', 'reply_to': 'admin@quimicacristal.com.ar',
                    'model': 'res.partner', 'res_id': partner.id, 'auto_delete': False, 'attachment_ids': [(6, 0, adj.ids if adj else [])]}).send()
            canales.append('mail a ' + destino)
        if numero and wa_listo:
            if not prueba:
                try:
                    env['whatsapp.composer'].sudo().with_context(active_model='res.partner', active_ids=[partner.id],
                        default_res_model='res.partner', default_res_ids=str(partner.id)).create({'res_model': 'res.partner', 'res_ids': str(partner.id),
                        'wa_template_id': plantilla.id, 'phone': numero, 'free_text_1': partner.name or '', 'free_text_2': cierre.strftime('%d/%m/%Y'),
                        'free_text_3': importe, 'free_text_4': ('1 factura' if len(movs) == 1 else str(len(movs)) + ' facturas'), 'free_text_5': frase}).action_send_whatsapp_template()
                    canales.append('WhatsApp a ...' + numero[-4:])
                except Exception as e:
                    errores.append('%s: no salió el WhatsApp (%s)' % (partner.name, e))
            else:
                canales.append('WhatsApp a ...' + numero[-4:])
        elif numero:
            canales.append('(WhatsApp a ...' + numero[-4:] + ' pendiente: plantilla sin aprobar)')
        if not prueba and canales:
            partner.message_post(body='Resumen de cuenta de %s enviado (%s): %s en %s facturas (%s).' % (MESES[cierre.month - 1], ' + '.join(canales), importe, len(movs), tipo))
        snap = partner.cobranza_snapshot(ventana_dias=config.cobranza_ventana_dias or 5, today=hoy)
        enviados.append('%s [%s]: %s en %s facturas -> %s ¦ PDF: %s vencidas y %s por vencer' % (partner.name, tipo, importe, len(movs), ' + '.join(canales), snap['cant_vencidas'], snap['cant_por_vencer']))
    texto = ('[Resumen de cuenta del día 1%s] Clientes: %s. Sin mail ni WhatsApp: %s. Plantilla de WhatsApp: %s.' % (' · PRUEBA, no se mandó nada' if prueba else '', len(enviados), len(sin_canal), 'aprobada' if wa_listo else 'sin aprobar')
        + '\n' + '\n'.join(enviados) + '\nSIN CANAL: ' + (' | '.join(sin_canal) or 'ninguno') + '\nERRORES: ' + (' | '.join(errores) or 'ninguno'))
    if prueba:
        action = {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {'message': texto + '\nEJEMPLO: ' + ejemplo, 'sticky': True}}
    else:
        env['account.journal'].sudo().browse(24).message_post(body=texto)

