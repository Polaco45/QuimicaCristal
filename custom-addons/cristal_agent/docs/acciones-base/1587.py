# Copia textual del código de una acción de servidor de la base.
# NO se instala ni se ejecuta desde acá: es documentación.
# id: 1587
# nombre: [Admin auto] Factura + remito firmado por mail
# modelo: account.move
# la dispara: automatización 26 «Envio de Email auto de facturas» (on_create_or_write), activa
# última modificación en la base: 2026-12-02 18:44:25.553950 UTC
# copiada el: 2026-12-02 20:05:26 UTC
# ----------------------------------------------------------------------
# [Admin auto] Factura + remito firmado por mail (Sistemas, 30/10/2026)
# Va en la regla 26 en lugar de la accion 1324. Manda la factura con la plantilla 8
# (De: admin@quimicacristal.com.ar) y le suma el remito (stock.action_report_delivery)
# de la entrega FIRMADA que la origino (validada +-15 min de la creacion de la factura).
# Si el remito falla, la factura sale igual sin remito y queda una nota interna:
# nunca frena la validacion de la entrega.
# Prueba sin enviar: correr con contexto admin_auto_prueba=True (corta con un aviso y deshace todo).
PLANTILLA_ID = 8
plantilla = env['mail.template'].browse(PLANTILLA_ID)
subtipo = env['ir.model.data']._xmlid_to_res_id('mail.mt_comment')
prueba = env.context.get('admin_auto_prueba')
for factura in records:
    remitos = []
    error_remito = False
    sp = env.cr.savepoint()
    try:
        entregas = factura.invoice_line_ids.sale_line_ids.move_ids.picking_id.filtered(
            lambda p: p.state == 'done' and p.picking_type_code == 'outgoing' and p.signature and p.date_done
            and abs((p.date_done - factura.create_date).total_seconds()) <= (prueba and 999999999 or 900))
        for entrega in entregas:
            pdf = env['ir.actions.report']._render_qweb_pdf('stock.action_report_delivery', entrega.ids)[0]
            adjunto = env['ir.attachment'].create({
                'name': 'Remito firmado %s.pdf' % entrega.name.replace('/', '-'),
                'type': 'binary', 'raw': pdf, 'mimetype': 'application/pdf',
                'res_model': 'mail.compose.message', 'res_id': 0})
            remitos.append(adjunto.id)
        sp.close(rollback=False)
    except Exception as e:
        sp.close(rollback=True)
        remitos = []
        error_remito = str(e)[:300]
    ctx = dict(env.context)
    ctx.pop('default_type', None)
    ctx.pop('default_parent_id', None)
    ctx.update({'mail_create_nosubscribe': True, 'mail_post_autofollow': True,
                'default_composition_mode': 'comment', 'default_model': 'account.move',
                'default_res_ids': factura.ids, 'default_template_id': plantilla.id})
    composer = env['mail.compose.message'].with_context(ctx).create({'message_type': 'auto_comment', 'subtype_id': subtipo})
    # Saldo anterior (Sergio, 27/11/2026 12:16 y 18:44): si el cliente tiene un saldo vencido chico que no se reclama
    # (menos del mínimo de cobranza), el mail de la factura nueva lo suma en una línea. La factura no cambia.
    saldo_txt = ''
    try:
        qc_par = factura.partner_id.commercial_partner_id
        qc_min = env['cristal.agent.config'].sudo().get_active().cobranza_min_amount or 0.0
        qc_viejas = env['account.move'].sudo().search([('partner_id', 'child_of', qc_par.id), ('move_type', '=', 'out_invoice'), ('state', '=', 'posted'),
            ('payment_state', 'in', ('not_paid', 'partial')), ('amount_residual', '>', 0), ('id', '!=', factura.id), ('invoice_date_due', '<', datetime.date.today())])
        qc_retiene = env['account.move.line'].sudo().search_count([('partner_id', 'child_of', qc_par.id), ('account_id', 'in', (510, 301)), ('parent_state', '=', 'posted')])
        if qc_retiene:
            qc_viejas = qc_viejas.filtered(lambda m: not (m.payment_state == 'partial' and m.amount_residual <= m.amount_total * 0.05))
        qc_saldo = sum(qc_viejas.mapped('amount_residual'))
        if factura.move_type == 'out_invoice' and qc_viejas and 0 < qc_saldo < qc_min and not qc_par.cobranza_exclude and qc_par.id != 3:
            qc_fmt = qc_par.cobranza_format_amount
            qc_nombres = qc_viejas.sorted(lambda m: (m.invoice_date, m.id)).mapped('name')
            qc_ref = ('factura ' + qc_nombres[0]) if len(qc_nombres) == 1 else ('facturas ' + ', '.join(qc_nombres[:-1]) + ' y ' + qc_nombres[-1])
            saldo_txt = 'Saldo anterior: %s (%s) | Total a pagar: %s' % (qc_fmt(qc_saldo), qc_ref, qc_fmt(qc_saldo + factura.amount_residual))
            qc_linea = '<p><b>Saldo anterior:</b> %s (%s)<br/><b>Total a pagar:</b> %s</p>' % (qc_fmt(qc_saldo), qc_ref, qc_fmt(qc_saldo + factura.amount_residual))
            qc_body = str(composer.body or '')
            qc_pos = qc_body.find('<p data-o-mail-quote')
            if qc_pos > 0:
                qc_body = qc_body[:qc_pos] + qc_linea + qc_body[qc_pos:]
            else:
                qc_body = qc_body + qc_linea
            composer.write({'body': qc_body})
    except Exception as e:
        saldo_txt = 'ERROR saldo anterior: %s' % e
    if remitos:
        # primero se calcula el PDF de la factura (plantilla) y despues se suma el remito
        actuales = composer.attachment_ids.ids
        composer.write({'attachment_ids': [(6, 0, actuales + remitos)]})
    if prueba:
        raise UserError('PRUEBA (no se mando nada): factura=%s | de=%s | para=%s | asunto=%s | adjuntos=%s | error_remito=%s' % (
            factura.name, composer.email_from, ', '.join([p.email_formatted or (p.name + ' SIN MAIL') for p in composer.partner_ids]) or 'nadie',
            composer.subject, ', '.join(composer.attachment_ids.mapped('name')), error_remito) + ' | ' + saldo_txt + ' | CUERPO: ' + str(composer.body)[-700:])
    composer._action_send_mail()
    if error_remito:
        factura.message_post(body='[Admin auto] La factura salio por mail sin el remito firmado (error al generarlo): %s' % error_remito,
                             message_type='comment', subtype_xmlid='mail.mt_note')

