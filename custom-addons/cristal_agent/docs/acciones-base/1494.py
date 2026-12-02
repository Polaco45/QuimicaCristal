# Copia textual del código de una acción de servidor de la base.
# NO se instala ni se ejecuta desde acá: es documentación.
# id: 1494
# nombre: Cristal Cobranza: Cadencia diaria (0/5/10/15/20)
# modelo: cristal.agent.run
# la dispara: cron 105, cada 1 days, próxima corrida 2026-12-03 14:00:00 UTC, activo
# última modificación en la base: 2026-12-02 18:44:24.827360 UTC
# copiada el: 2026-12-02 20:05:26 UTC
# ----------------------------------------------------------------------
# Cristal Cobranza · cadencia diaria (cambiado el 30/10/2026 por Claudio, supervisor de cobranza).
# Antes: model.cron_cobranza() (mandaba WhatsApp + mail en los días 0/5/10).
# Ahora, con las funciones del mismo módulo cristal_cobranza:
#  - Dos canales juntos (Sergio, 30/10 17:02): WhatsApp (plantillas de la config: día 0/5/10, cuenta adm)
#    y, si el cliente tiene mail de facturación, también el mail (plantillas 85/86/87, desde
#    admin@quimicacristal.com.ar). Si el WhatsApp falla, el mail sale igual.
#  - El número se elige bien: se saltean los celulares basura ("+54") y los fijos cortos.
#  - Los datos de pago (Galicia) salen de la configuración del agente, en el PDF del estado de cuenta.
# ESCALADA A JOAQUÍN (regla de Sergio, 30/10/2026 16:49; reemplaza al «consultar a Sergio»):
#  - Primero se le avisa al cliente: WhatsApp y mail los días 0, 5 y 10 (sea cual sea el monto), llamada (15)
#    y visita (20) de Joaquín. Si a la semana de la visita sigue debiendo, pasa a SEGUIMIENTO de Joaquín.
#  - Si la deuda más vieja ya tiene más de 30 días cuando el cliente entra a la cobranza, no se le manda
#    el «día 0»: pasa directo a seguimiento. Lo mismo si no tiene WhatsApp válido ni mail y pasó los 30 días.
#  - Seguimiento = UNA actividad To Do para Joaquín en el contacto, «Cobranza · seguimiento Joaquín: ...»,
#    con facturas vencidas, último pago y teléfono, vence a los 7 días. Cada lunes se actualiza (saldo,
#    días, vence ese lunes); si Joaquín la marcó hecha y el cliente sigue debiendo, el lunes se crea otra.
#  - Si el cliente paga todo lo vencido, la actividad se cierra sola con «pagó el dd/mm» (action_feedback)
#    y vuelve al circuito normal. Las viejas «Cobranza · consultar a Sergio» se convierten en seguimiento.
#  - Aviso semanal: UNA actividad «Cobranza semanal: ...» para Joaquín en el contacto 1 (Crilim) con la
#    lista de clientes en seguimiento; se actualiza en cada corrida y vence cada lunes.
#  - Nunca se le escribe a Sergio. No se manda mail a los clientes desde el seguimiento.
# Pruebas: contexto {'cobranza_dry_run': True} no escribe ni manda nada (devuelve el detalle).
#   {'cobranza_only_partner': <id> o [ids]} procesa solo esos clientes.
#   {'cobranza_sin_envios': True} escribe actividades pero NUNCA manda WhatsApp ni mail.
#   {'cobranza_fecha': 'AAAA-MM-DD'} (solo con dry_run) simula la corrida de ese día.
config = env['cristal.agent.config'].sudo().get_active()
dry = env.context.get('cobranza_dry_run')
sin_envios = env.context.get('cobranza_sin_envios')
only = env.context.get('cobranza_only_partner')
if only and not isinstance(only, (list, tuple)):
    only = [only]
fecha_sim = env.context.get('cobranza_fecha') if dry else False
LIM_DIAS = 30
DIAS_TRAS_VISITA = 7
SEG = 'Cobranza · seguimiento Joaquín'
RIESGO = 'Cobranza · consultar a Sergio'
SEMANAL = 'Cobranza semanal:'
if config and config.cobranza_enabled:
    Run = model.sudo()
    Act = env['cristal.cobranza.action'].sudo()
    Activity = env['mail.activity'].sudo().with_context(mail_activity_quick_update=True)
    run = Run.browse()
    if not dry:
        run = Run.create({'trigger': 'cron_cobranza', 'state': 'running'})
    todo_type = env['mail.activity.type'].sudo().browse(25).exists() or env['mail.activity.type'].sudo().search([('name', 'in', ['To-Do', 'To Do', 'Por hacer'])], limit=1)
    joaquin = config.cobranza_call_user_id or config.owner_user_id or env.user
    res_model_id = env['ir.model']._get_id('res.partner')
    hoy_dt = datetime.datetime.now()
    hace7 = hoy_dt - datetime.timedelta(days=7)
    hoy = datetime.datetime.strptime(fecha_sim, '%Y-%m-%d').date() if fecha_sim else (hoy_dt - datetime.timedelta(hours=3)).date()
    # (Sergio, 27/11/2026 14:09) Los avisos de deuda al cliente salen solo en días hábiles. Sábados, domingos y feriados
    # (parámetro qc.cobranza.feriados: fechas AAAA-MM-DD separadas por coma) no se le manda nada a nadie; el aviso sale
    # el primer día hábil siguiente, porque el modo 'sin envíos' no avanza la etapa del cliente.
    qc_feriados = (env['ir.config_parameter'].sudo().get_param('qc.cobranza.feriados') or '').replace(' ', '').split(',')
    if hoy.weekday() >= 5 or hoy.strftime('%Y-%m-%d') in qc_feriados:
        sin_envios = True
    lunes = hoy.weekday() == 0
    resumen = {'whatsapp': 0, 'email': 0, 'activity': 0, 'seguimiento': 0, 'cerradas': 0, 'sin_canal': 0, 'skipped': 0, 'reset': 0, 'error': 0}
    lineas = []
    seg_info = {}

    def ultimo_pago(p):
        return env['account.move.line'].sudo().search([
            ('partner_id', 'child_of', p.id),
            ('account_id.account_type', '=', 'asset_receivable'),
            ('parent_state', '=', 'posted'),
            ('credit', '>', 0),
            ('move_id.move_type', '=', 'entry'),
        ], order='date desc, id desc', limit=1)

    def telefono(p):
        billing = p._cobranza_billing_contact()
        crudos = [billing.mobile, billing.phone, p.mobile, p.phone]
        for raw in crudos:
            n = Run._cobranza_normalize_mobile(raw or '')
            nd = len(n.replace('+', ''))
            if n.startswith('+54') and nd >= 12 and nd <= 13:
                return n
        otros = [x for x in crudos if x and x.strip() not in ('', '+54')]
        if otros:
            return '%s (revisar: no es un celular válido)' % otros[0]
        return 'sin teléfono cargado'

    def seg_abiertas(p):
        return env['mail.activity'].sudo().search([
            ('res_model', '=', 'res.partner'), ('res_id', '=', p.id),
            '|', ('summary', '=like', SEG + '%'), ('summary', '=like', RIESGO + '%'),
        ], order='id desc')

    def nota_seg(p, snap, dias, motivo):
        filas = ''
        for m in snap['vencidas']:
            filas += '<li>%s · venció el %s · saldo %s</li>' % (
                m.name, m.invoice_date_due and m.invoice_date_due.strftime('%d/%m/%Y') or '-',
                p.cobranza_format_amount(m.amount_residual_signed))
        up = ultimo_pago(p)
        up_txt = up and ('%s el %s' % (p.cobranza_format_amount(up.credit), up.date.strftime('%d/%m/%Y'))) or 'no tiene pagos registrados'
        oldest = snap['oldest_due'] and snap['oldest_due'].strftime('%d/%m/%Y') or '-'
        return ('<p><b>Seguimiento de cobranza</b> (al %s). Motivo: %s.</p>'
                '<p>Total vencido: <b>%s</b> en %s factura(s); la más vieja venció el %s (%s días).</p>'
                '<ul>%s</ul>'
                '<p>Último pago: %s. Teléfono: %s.</p>'
                '<p>El cliente ya no recibe recordatorios automáticos. Esta actividad se actualiza cada lunes mientras siga debiendo '
                'y se cierra sola cuando pague todo lo vencido. Regla de Sergio del 30/10/2026.</p>') % (
                    hoy.strftime('%d/%m/%Y'), motivo, p.cobranza_format_amount(snap['total_vencido']),
                    snap['cant_vencidas'], oldest, dias, filas, up_txt, telefono(p))

    def cerrar(acts, texto):
        for a in acts:
            if not dry:
                a.action_feedback(feedback=texto)

    def seguimiento(p, snap, importe, dias, motivo):
        acts = seg_abiertas(p)
        resumen_txt = '%s: %s vencido, %s días' % (SEG, importe, dias)
        seg_info[p.id] = (p.name, snap['total_vencido'], importe, dias, telefono(p))
        resumen['seguimiento'] += 1
        que = ''
        hizo = False
        act = Activity.browse()
        if acts:
            act = acts[0]
            if len(acts) > 1:
                cerrar(acts[1:], 'Duplicada: el seguimiento sigue en la actividad %s.' % act.id)
            if (act.summary or '').startswith(RIESGO):
                que = 'convierte la de Sergio (%s) en seguimiento' % act.id
                vals = {'summary': resumen_txt, 'note': nota_seg(p, snap, dias, motivo), 'user_id': joaquin.id,
                        'activity_type_id': todo_type.id or act.activity_type_id.id, 'date_deadline': hoy + datetime.timedelta(days=7)}
            elif lunes:
                que = 'actualiza la %s (lunes, vence hoy)' % act.id
                vals = {'summary': resumen_txt, 'note': nota_seg(p, snap, dias, motivo), 'date_deadline': hoy}
            elif importe not in (act.summary or ''):
                que = 'actualiza el saldo de la %s' % act.id
                vals = {'summary': resumen_txt, 'note': nota_seg(p, snap, dias, motivo)}
            else:
                que = 'sigue abierta la %s' % act.id
                vals = {}
            if vals:
                hizo = True
                if not dry:
                    act.with_context(mail_activity_quick_update=True).write(vals)
        else:
            reciente = Act.search_count([('partner_id', '=', p.id), ('note', '=like', 'SEGUIMIENTO%'), ('create_date', '>=', hace7)])
            if lunes or not reciente:
                que = 'crea la actividad para Joaquín'
                hizo = True
                if not dry:
                    act = Activity.create({
                        'res_model_id': res_model_id,
                        'res_id': p.id,
                        'activity_type_id': todo_type.id or False,
                        'summary': resumen_txt,
                        'note': nota_seg(p, snap, dias, motivo),
                        'date_deadline': hoy if lunes else hoy + datetime.timedelta(days=7),
                        'user_id': joaquin.id,
                    })
            else:
                que = 'Joaquín la marcó hecha esta semana: se renueva el lunes'
        if not dry and act and hizo:
            Run._cobranza_log(p, 20, 'activity', snap, run, state='sent', activity=act,
                              note='SEGUIMIENTO Joaquín (%s): %s vencido, %s días. %s.' % (que, importe, dias, motivo))
        lineas.append('SEGUIMIENTO %s (id %s): %s, %s días -> %s. Motivo: %s' % (p.name, p.id, importe, dias, que, motivo))

    if fecha_sim:
        movs = env['account.move'].sudo().search([('move_type', 'in', ('out_invoice', 'out_refund')), ('state', '=', 'posted'),
                                                  ('payment_state', 'in', ('not_paid', 'partial')), ('amount_residual', '>', 0), ('invoice_date_due', '<', hoy)])
        partners = movs.mapped('commercial_partner_id').filtered(lambda p: not p.cobranza_exclude)
    else:
        partners = Run._cobranza_candidate_partners(config)
    if only:
        partners = partners.filtered(lambda p: p.id in only)
    # (Sergio, 27/11/2026) Ingresos de banco todavía sin conciliar de los últimos 15 días (Galicia, Brubank, Mercado Pago),
    # para el control de 'posible pago sin imputar' de más abajo.
    qc_ingresos = env['account.bank.statement.line'].sudo().search([('journal_id', 'in', (24, 53, 30)), ('is_reconciled', '=', False), ('amount', '>', 0), ('date', '>=', hoy - datetime.timedelta(days=15))])
    qc_montos = [round(x.amount, 2) for x in qc_ingresos]
    for partner in partners:
        try:
            snap = partner.cobranza_snapshot(ventana_dias=config.cobranza_ventana_dias or 5, today=hoy if fecha_sim else None)
            total = snap['total_vencido']
            dias = snap['dias_mora_max']
            importe = partner.cobranza_format_amount(total)
            if total <= 0:
                if partner.cobranza_last_stage or partner.cobranza_anchor_due:
                    if not dry:
                        partner.write({'cobranza_last_stage': False, 'cobranza_last_action_date': False, 'cobranza_anchor_due': False})
                    resumen['reset'] += 1
                else:
                    resumen['skipped'] += 1
                continue
            # (Sergio, 2/12/2026 9:19) Minimo de cobranza: saldos vencidos de menos de $ 3.000 no reciben avisos (se cobran con la
            # proxima compra); de $ 3.000 para arriba, cobranza normal. Con qc.cobranza.minimo.modo = activo vale qc.cobranza.minimo;
            # en prueba sigue el minimo de la configuracion del agente (cobranza_min_amount).
            qc_min_icp = env['ir.config_parameter'].sudo()
            qc_min = config.cobranza_min_amount or 0.0  # unica fuente del minimo (2/12/2026): la configuracion del modulo
            if total < qc_min:
                resumen['skipped'] += 1
                continue
            # (Sergio, 2/12/2026 9:41) Cliente de Contado (o sin plazo) que se llevo mercaderia sin pagar: no recibe ningun aviso
            # hasta que Sergio decida. Se libera de dos formas: cargando un plazo en la ficha del cliente (corren los avisos
            # normales) o marcando 'Cobrar ya' (x_cobrar_ya) en la factura. Si el cliente tambien debe facturas con plazo, sigue normal.
            # qc.contado.avisos.modo: 'prueba' solo lo anota en el resultado / 'activo' retiene el aviso.
            qc_ct_ficha = partner.property_payment_term_id
            if not qc_ct_ficha or qc_ct_ficha.id == 1:
                qc_ct_venc = env['account.move'].sudo().search([('commercial_partner_id', '=', partner.id), ('move_type', '=', 'out_invoice'), ('state', '=', 'posted'),
                    ('payment_state', 'in', ('not_paid', 'partial')), ('amount_residual', '>', 0), ('invoice_date_due', '<', hoy)])
                qc_ct_ret = True
                for qc_ct_m in qc_ct_venc:
                    if qc_ct_m.x_cobrar_ya or (qc_ct_m.invoice_payment_term_id and qc_ct_m.invoice_payment_term_id.id != 1):
                        qc_ct_ret = False
                if qc_ct_venc and qc_ct_ret:
                    if env['ir.config_parameter'].sudo().get_param('qc.contado.avisos.modo') == 'activo':
                        resumen['skipped'] += 1
                        lineas.append('CONTADO SIN COBRAR, espera la decision de Sergio (plazo o cobrar ya): %s (id %s) %s' % (partner.name, partner.id, ', '.join(qc_ct_venc.mapped('name'))))
                        continue
                    lineas.append('PRUEBA CONTADO SIN COBRAR: con la regla activa %s (id %s) no recibiria aviso hasta la decision de Sergio' % (partner.name, partner.id))
            # (Sergio, 27/11/2026) Cobro en la calle sin validar: si el reparto ya cobró y administración todavía no validó
            # el recibo provisorio (aplicación Cobranza), no se le reclama al cliente.
            if env['x_cobro_provisorio'].sudo().search_count([('x_partner_id', 'child_of', partner.id), ('x_estado', '=', 'enviado')]):
                resumen['skipped'] += 1
                lineas.append('COBRO PROVISORIO SIN VALIDAR, no se reclama: %s (id %s)' % (partner.name, partner.id))
                continue
            # (Sergio, 27/11/2026 18:40) El aviso del día del vencimiento reemplaza al día 0: si la factura más vencida
            # ya tuvo ese aviso (acción 1862), no sale el 'recordatorio de saldo vencido' y el primer reclamo es el del día 5.
            if (not partner.cobranza_last_stage or partner.cobranza_anchor_due != snap.get('oldest_due')) and snap.get('oldest_due'):
                qc_av = env['account.move'].sudo().search([('partner_id', 'child_of', partner.id), ('move_type', '=', 'out_invoice'), ('state', '=', 'posted'), ('payment_state', 'in', ('not_paid', 'partial')), ('invoice_date_due', '=', snap['oldest_due']), ('x_aviso_vence_el', '!=', False)], limit=1)
                if qc_av:
                    if not dry:
                        partner.write({'cobranza_last_stage': '0', 'cobranza_last_action_date': qc_av.x_aviso_vence_el, 'cobranza_anchor_due': snap['oldest_due']})
                    if dias < 5:
                        resumen['skipped'] += 1
                        lineas.append('AVISO DE VENCIMIENTO YA ENVIADO el %s, primer reclamo el día 5: %s (id %s), %s días' % (qc_av.x_aviso_vence_el.strftime('%d/%m'), partner.name, partner.id, dias))
                        continue
                    if dry:
                        resumen['skipped'] += 1
                        lineas.append('SIMULACIÓN: con aviso de vencimiento del %s le corresponde el reclamo del día 5: %s (id %s), %s días' % (qc_av.x_aviso_vence_el.strftime('%d/%m'), partner.name, partner.id, dias))
                        continue
            # (Sergio, 27/11/2026) Saldos que no son deuda: si TODO lo vencido son restos de cobros parciales
            # (cada factura vencida ya está cobrada en un 95 % o más), es una retención o una diferencia pendiente
            # de cargar. No se le reclama al cliente: lo resuelve Claudio en la conciliación de la mañana.
            fv = env['account.move'].sudo().search([('move_type', '=', 'out_invoice'), ('state', '=', 'posted'),
                ('commercial_partner_id', '=', partner.id), ('payment_state', 'in', ('not_paid', 'partial')),
                ('amount_residual', '>', 0), ('invoice_date_due', '<', hoy)])
            if fv and all(m.payment_state == 'partial' and m.amount_residual <= m.amount_total * 0.05 for m in fv):
                resumen['skipped'] += 1
                lineas.append('RETENCIÓN O DIFERENCIA, no se reclama: %s (id %s): %s en %s facturas' % (partner.name, partner.id, importe, len(fv)))
                continue
            # (Sergio, 27/11/2026) Control antes del aviso, ahora adentro de Odoo (reemplaza a la tarea de Claude de las 9:41).
            # 1) Posible pago sin imputar: hay un ingreso de banco sin conciliar por el total vencido o por el saldo de una
            #    factura vencida. No se reclama hasta que se concilie.
            qc_saldos = [round(total, 2)] + [round(m.amount_residual, 2) for m in fv]
            if [s for s in qc_saldos if s in qc_montos]:
                resumen['skipped'] += 1
                lineas.append('POSIBLE PAGO SIN IMPUTAR, no se reclama: %s (id %s): %s; hay un ingreso de banco sin conciliar por ese importe' % (partner.name, partner.id, importe))
                continue
            # 2) El cliente contestó: si después del último aviso (y en los últimos 6 días) mandó un mail, o escribió al WhatsApp
            #    de administración, no sale otro aviso automático hasta que se lea esa respuesta.
            qc_ref = hoy - datetime.timedelta(days=6)
            if partner.cobranza_last_action_date and partner.cobranza_last_action_date > qc_ref:
                qc_ref = partner.cobranza_last_action_date
            qc_ids = env['res.partner'].sudo().search([('id', 'child_of', partner.id)]).ids
            qc_resp = env['mail.message'].sudo().search_count([('author_id', 'in', qc_ids), ('message_type', '=', 'email'), ('date', '>=', qc_ref)])
            qc_ch = env['discuss.channel'].sudo().search([('channel_type', '=', 'whatsapp'), ('wa_account_id', '=', 5), ('whatsapp_partner_id', 'in', qc_ids)]).ids
            if qc_ch:
                qc_resp += env['mail.message'].sudo().search_count([('model', '=', 'discuss.channel'), ('res_id', 'in', qc_ch), ('author_id', 'in', qc_ids), ('message_type', '=', 'whatsapp_message'), ('date', '>=', qc_ref)])
            if partner.cobranza_last_stage and qc_resp:
                resumen['skipped'] += 1
                lineas.append('EL CLIENTE CONTESTÓ, no se reclama hasta leer la respuesta: %s (id %s): %s, %s mensajes desde %s' % (partner.name, partner.id, importe, qc_resp, qc_ref))
                continue
            # ── ¿Ya no le quedan avisos al cliente? → seguimiento de Joaquín ──
            last = int(partner.cobranza_last_stage) if partner.cobranza_last_stage else None
            en_circuito = last is not None and partner.cobranza_anchor_due == snap['oldest_due']
            gap_ult = (hoy - partner.cobranza_last_action_date).days if partner.cobranza_last_action_date else 999
            if en_circuito and last >= 20:
                if gap_ult >= DIAS_TRAS_VISITA:
                    seguimiento(partner, snap, importe, dias, 'terminó los avisos (WhatsApp 0, 5 y 10, llamada y visita) sin pagar')
                else:
                    resumen['skipped'] += 1
                continue
            if not en_circuito and dias > LIM_DIAS:
                seguimiento(partner, snap, importe, dias, 'la deuda más vieja ya tenía más de %s días al entrar a la cobranza (no se le manda el aviso del día 0)' % LIM_DIAS)
                continue
            # Vuelve al circuito normal (pagó lo más viejo y lo que queda es nuevo): se cierra su seguimiento.
            abiertas = seg_abiertas(partner)
            if abiertas and not en_circuito:
                up = ultimo_pago(partner)
                cerrar(abiertas, 'pagó lo vencido más viejo el %s; lo que queda (%s, %s días) vuelve a los recordatorios automáticos.' % (
                    (up and up.date or hoy).strftime('%d/%m'), importe, dias))
                resumen['cerradas'] += len(abiertas)
                lineas.append('CIERRA seguimiento %s (id %s): pagó lo más viejo; vuelve al circuito' % (partner.name, partner.id))
            stage = Run._cobranza_decide_stage(partner, snap, config)
            if stage is None:
                resumen['skipped'] += 1
                continue
            if stage in (0, 5, 10):
                template = {0: config.cobranza_template_day0_id, 5: config.cobranza_template_day5_id, 10: config.cobranza_template_day10_id}[stage]
                # (27/11/2026) El día 5 usa la plantilla corregida (sin la 'l' pegada al importe) apenas Meta la apruebe.
                if stage == 5:
                    qc_v2 = env['whatsapp.template'].sudo().search([('template_name', '=', 'cobranza_dia_5_seguimiento_v2'), ('status', '=', 'approved')], limit=1)
                    if qc_v2:
                        template = qc_v2
                billing = partner._cobranza_billing_contact()
                numero = False
                for raw in [billing.mobile, billing.phone, partner.mobile, partner.phone]:
                    n = Run._cobranza_normalize_mobile(raw or '')
                    nd = len(n.replace('+', ''))
                    if n.startswith('+54') and nd >= 12 and nd <= 13:
                        numero = n
                        break
                mail_dest = (billing.email or partner.email or '').strip()
                tiene_mail = bool(mail_dest)
                if not numero and not tiene_mail and dias > LIM_DIAS:
                    seguimiento(partner, snap, importe, dias, 'no tiene WhatsApp válido ni mail: los avisos no le llegan')
                    continue
                ok_wa = False
                ok_mail = False
                motivo = ''
                if not template or template.status != 'approved':
                    motivo = 'plantilla del día %s sin aprobar' % stage
                elif not numero:
                    motivo = 'sin WhatsApp válido'
                # (Sergio, 27/11/2026 13:23) Todos los avisos salen por los dos canales, WhatsApp y mail: el cliente lo ve y
                # lo contesta por donde quiere. (Se quitó la regla de 'días 0 y 5 solo por mail' puesta ese mismo día.)
                if dry or sin_envios:
                    ok_wa = not motivo
                    ok_mail = tiene_mail
                    canales = []
                    if ok_wa:
                        canales.append('WhatsApp a ...%s' % numero[-4:])
                    if ok_mail:
                        canales.append('mail a %s' % mail_dest)
                    txt = ' + '.join(canales) if canales else 'SIN CANAL (%s)' % motivo
                    if canales and motivo:
                        txt += ' (sin WhatsApp: %s)' % motivo
                    lineas.append('%sDÍA %s %s (id %s): %s, %s días -> %s' % ('NO ENVIADO (modo sin envíos) ' if sin_envios and not dry else '', stage, partner.name, partner.id, importe, dias, txt))
                    if sin_envios and not dry:
                        resumen['skipped'] += 1
                        continue
                else:
                    report_ref = 'cristal_cobranza.action_report_estado_cuenta_full' if stage == 0 else 'cristal_cobranza.action_report_estado_cuenta'
                    att = Run._cobranza_generate_pdf(partner, report_ref, stage)
                    if not motivo:
                        try:
                            composer = env['whatsapp.composer'].sudo().with_context(
                                active_model='res.partner', active_ids=[partner.id],
                                default_res_model='res.partner', default_res_ids=str(partner.id),
                            ).create({'res_model': 'res.partner', 'res_ids': str(partner.id), 'wa_template_id': template.id, 'phone': numero})
                            composer.action_send_whatsapp_template()
                            wa_msg = env['whatsapp.message'].sudo().search([('wa_template_id', '=', template.id)], order='id desc', limit=1)
                            if wa_msg and wa_msg.state in ('error', 'bounced'):
                                motivo = 'Meta rechazó el envío: %s' % (wa_msg.failure_reason or wa_msg.failure_type or '')
                                Run._cobranza_log(partner, stage, 'whatsapp', snap, run, state='failed', attachment=att, wa_message=wa_msg, note=motivo)
                            else:
                                ok_wa = True
                                Run._cobranza_log(partner, stage, 'whatsapp', snap, run, state='sent', attachment=att, wa_message=wa_msg,
                                                  note="Enviado template '%s' al ...%s con importe %s." % (template.name, numero[-4:], importe))
                                partner.message_post(body='Cobranza día %s enviada por WhatsApp — vencido %s (%s facturas).' % (stage, importe, snap['cant_vencidas']),
                                                     attachment_ids=att.ids if att else False)
                        except Exception as e:
                            motivo = 'no se pudo enviar el WhatsApp: %s' % e
                            Run._cobranza_log(partner, stage, 'whatsapp', snap, run, state='failed', attachment=att, note=motivo)
                    # Dos canales (Sergio, 30/10 17:02): si tiene mail de facturación, el mail sale SIEMPRE,
                    # además del WhatsApp, y también si el WhatsApp falló.
                    if tiene_mail:
                        ok_mail = Run._cobranza_do_email(partner, stage, snap, config, run, att)
                    elif not ok_wa:
                        ya = Act.search_count([('partner_id', '=', partner.id), ('note', '=like', 'SIN CANAL%'), ('create_date', '>=', hace7)])
                        if not ya:
                            Run._cobranza_log(partner, stage, 'whatsapp', snap, run, state='skipped', attachment=att,
                                              note='SIN CANAL: %s y sin mail. Cargar el celular del cliente.' % motivo)
                    canales = []
                    if ok_wa:
                        canales.append('WhatsApp')
                    if ok_mail:
                        canales.append('mail')
                    txt = ' + '.join(canales) if canales else 'SIN CANAL (%s)' % motivo
                    if canales and motivo:
                        txt += ' (sin WhatsApp: %s)' % motivo
                    lineas.append('DÍA %s %s (id %s): %s -> %s' % (stage, partner.name, partner.id, importe, txt))
                if ok_wa:
                    resumen['whatsapp'] += 1
                if ok_mail:
                    resumen['email'] += 1
                if ok_wa or ok_mail:
                    if not dry:
                        partner.write({'cobranza_last_stage': str(stage), 'cobranza_last_action_date': snap['today'], 'cobranza_anchor_due': snap['oldest_due']})
                else:
                    resumen['sin_canal'] += 1
            else:
                lineas.append('DÍA %s %s (id %s): %s -> actividad para Joaquín' % (stage, partner.name, partner.id, importe))
                if not dry and not sin_envios:
                    Run._cobranza_do_activity(partner, stage, snap, config, run)
                    partner.write({'cobranza_last_stage': str(stage), 'cobranza_last_action_date': snap['today'], 'cobranza_anchor_due': snap['oldest_due']})
                resumen['activity'] += 1
        except Exception as e:
            resumen['error'] += 1
            lineas.append('ERROR %s (id %s): %s' % (partner.name, partner.id, e))

    # ── Clientes que pagaron todo lo vencido: se cierra su seguimiento ──
    try:
        dominio = [('res_model', '=', 'res.partner'), '|', ('summary', '=like', SEG + '%'), ('summary', '=like', RIESGO + '%')]
        if only:
            dominio = dominio + [('res_id', 'in', list(only))]
        for a in env['mail.activity'].sudo().search(dominio):
            if a.res_id in seg_info:
                continue
            p = env['res.partner'].sudo().browse(a.res_id)
            if p.commercial_partner_id.cobranza_snapshot(ventana_dias=config.cobranza_ventana_dias or 5, today=hoy if fecha_sim else None)['total_vencido'] > 0:
                continue
            up = ultimo_pago(p.commercial_partner_id)
            fecha = (up and up.date or hoy).strftime('%d/%m')
            cerrar(a, 'pagó el %s' % fecha)
            resumen['cerradas'] += 1
            lineas.append('CIERRA %s (id %s): pagó el %s (actividad %s)' % (p.name, p.id, fecha, a.id))
    except Exception as e:
        resumen['error'] += 1
        lineas.append('ERROR al cerrar seguimientos pagados: %s' % e)

    # ── Aviso semanal a Joaquín: UNA actividad en el contacto 1 con todos sus clientes en seguimiento ──
    try:
        segs = env['mail.activity'].sudo().search([('res_model', '=', 'res.partner'), ('summary', '=like', SEG + '%')], order='res_id')
        filas = []
        total_seg = 0.0
        for a in segs:
            if a.res_id in seg_info:
                nombre, tot, imp, d, tel = seg_info[a.res_id]
                total_seg += tot
                filas.append('<li>%s: %s, %s días · tel. %s</li>' % (nombre, imp, d, tel))
            else:
                filas.append('<li>%s: %s</li>' % (a.res_name, (a.summary or '').replace(SEG + ': ', '')))
        if dry:
            for pid in seg_info:
                if pid not in segs.mapped('res_id'):
                    nombre, tot, imp, d, tel = seg_info[pid]
                    total_seg += tot
                    filas.append('<li>%s: %s, %s días · tel. %s</li>' % (nombre, imp, d, tel))
        sem = env['mail.activity'].sudo().search([('res_model', '=', 'res.partner'), ('res_id', '=', 1),
                                                   ('summary', '=like', SEMANAL + '%'), ('user_id', '=', joaquin.id)], order='id desc')
        crilim = env['res.partner'].sudo().browse(1)
        sem_resumen = '%s %s clientes en seguimiento, %s vencido (al %s)' % (SEMANAL, len(filas), crilim.cobranza_format_amount(total_seg), hoy.strftime('%d/%m'))
        sem_nota = ('<p><b>Clientes en seguimiento de cobranza</b> (ya no reciben recordatorios automáticos). '
                    'Cada uno tiene su actividad en el contacto; se cierra sola cuando paga.</p><ul>%s</ul>'
                    '<p>Se actualiza en cada corrida del cron 105 y vence cada lunes. Regla de Sergio del 30/10/2026.</p>') % ''.join(filas)
        if sem:
            if len(sem) > 1 and not dry:
                sem[1:].action_feedback(feedback='Duplicada: el aviso semanal sigue en la actividad %s.' % sem[0].id)
            if filas:
                vals = {'summary': sem_resumen, 'note': sem_nota}
                if lunes:
                    vals['date_deadline'] = hoy
                if not dry:
                    sem[0].write(vals)
                lineas.append('SEMANAL: actualiza la actividad %s -> %s' % (sem[0].id, sem_resumen))
            else:
                if not dry:
                    sem[0].action_feedback(feedback='Sin clientes en seguimiento al %s.' % hoy.strftime('%d/%m'))
                lineas.append('SEMANAL: cierra la actividad %s (sin clientes en seguimiento)' % sem[0].id)
        elif filas and lunes:
            if not dry:
                Activity.create({'res_model_id': res_model_id, 'res_id': 1, 'activity_type_id': todo_type.id or False,
                                 'summary': sem_resumen, 'note': sem_nota, 'date_deadline': hoy, 'user_id': joaquin.id})
            lineas.append('SEMANAL: crea el aviso del lunes -> %s' % sem_resumen)
        elif filas:
            lineas.append('SEMANAL: Joaquín marcó hecho el aviso; se crea de nuevo el lunes')
    except Exception as e:
        resumen['error'] += 1
        lineas.append('ERROR en el aviso semanal: %s' % e)

    texto = ('Cobranza %s. WhatsApp: %s · Mails: %s · Actividades: %s · Seguimiento Joaquín: %s · Cerradas por pago: %s · Sin canal: %s · Salteados: %s · Reseteados: %s · Errores: %s'
             % ('PRUEBA (no se mandó nada)' if dry else ('SIN ENVÍOS' if sin_envios else 'ejecutada'), resumen['whatsapp'], resumen['email'], resumen['activity'],
                resumen['seguimiento'], resumen['cerradas'], resumen['sin_canal'], resumen['skipped'], resumen['reset'], resumen['error']))
    texto = texto + '\n' + '\n'.join(lineas)
    if run:
        run.write({'state': 'done', 'final_response': texto})
    if dry:
        action = {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {'message': texto, 'sticky': True}}

