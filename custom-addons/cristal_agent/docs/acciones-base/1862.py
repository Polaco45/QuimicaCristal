# Copia textual del código de una acción de servidor de la base.
# NO se instala ni se ejecuta desde acá: es documentación.
# id: 1862
# nombre: QC · Aviso del día del vencimiento (mail)
# modelo: account.move
# la dispara: cron 247, cada 1 days, próxima corrida 2026-12-03 13:00:00 UTC, activo
# última modificación en la base: 2026-12-02 18:44:25.095989 UTC
# copiada el: 2026-12-02 20:05:26 UTC
# ----------------------------------------------------------------------
# QC · Aviso del día del vencimiento (Sergio, 27/11/2026 11:14 y 18:31; texto aprobado 18:31)
# Mail informativo el día que vence la factura, sin la palabra 'vencido', para clientes con plazo (7, 15, 30 días...).
# Los de 'Fin de mes' no lo reciben: tienen el resumen del día 1. Solo por mail, desde admin@, con la factura adjunta.
# Sale en días hábiles; si la factura vence sábado, domingo o feriado, sale el día hábil anterior y dice la fecha.
# No sale: factura paga, resto de retención (hasta 5 % en factura ya cobrada en parte), cliente en pausa (cobranza_exclude),
# compras de Sergio, cliente sin mail, factura sin plazo (vence el mismo día) ni facturas ya avisadas.
# Parámetros: qc.vence.modo (prueba = solo informa / activo = envía) y qc.cobranza.feriados.
# Contexto: qc_vence_prueba, qc_vence_fecha (AAAA-MM-DD, para simular otro día), qc_vence_sin_smtp (arma el mail sin mandarlo).
ICP = env['ir.config_parameter'].sudo()
prueba = bool(env.context.get('qc_vence_prueba')) or (ICP.get_param('qc.vence.modo') or 'prueba') != 'activo'
feriados = ICP.get_param('qc.cobranza.feriados') or ''
hoy = (datetime.datetime.now() - datetime.timedelta(hours=3)).date()
if env.context.get('qc_vence_fecha'):
    hoy = datetime.datetime.strptime(env.context.get('qc_vence_fecha'), '%Y-%m-%d').date()
def habil(d):
    return d.weekday() < 5 and d.strftime('%Y-%m-%d') not in feriados
enviados = []
no_van = []
if habil(hoy):
    fechas = [hoy]
    d = hoy + datetime.timedelta(days=1)
    while not habil(d):
        fechas.append(d)
        d = d + datetime.timedelta(days=1)
    config = env['cristal.agent.config'].sudo().get_active()
    datos_pago = ('<p><b>Datos para el pago</b><br/>' + (config.cobranza_payment_bank or '') + ' · Titular: ' + (config.cobranza_payment_titular or '')
        + ' · CUIT ' + (config.cobranza_payment_cuit or '') + '<br/>' + (config.cobranza_payment_account or '')
        + '<br/>CBU ' + (config.cobranza_payment_cbu or '') + ' · Alias ' + (config.cobranza_payment_alias or '') + '</p>')
    facturas = env['account.move'].sudo().search([('move_type', '=', 'out_invoice'), ('state', '=', 'posted'), ('company_id', '=', 1),
        ('payment_state', 'in', ('not_paid', 'partial')), ('amount_residual', '>', 0), ('invoice_date_due', 'in', fechas),
        ('invoice_payment_term_id', 'not in', (6, 7)), ('x_aviso_vence_el', '=', False)], order='partner_id, id')
    dias = ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo']
    # Un solo mail por cliente con todas las facturas que le vencen (Sergio, 27/11/2026 18:36).
    grupos = {}
    for m in facturas:
        partner = m.partner_id.commercial_partner_id
        etiqueta = '%s %s %s' % (m.name, partner.name, partner.cobranza_format_amount(m.amount_residual))
        if not m.invoice_date or m.invoice_date_due <= m.invoice_date:
            no_van.append(etiqueta + ': sin plazo (vence el mismo día)')
            continue
        # (Sergio, 2/12/2026 9:32) Cliente con un recibo provisorio de Cobranza sin validar: la plata ya la tiene el reparto,
        # no se le manda ningun aviso (el provisorio cubre toda su deuda abierta). qc.provisorio.excluye.modo: prueba / activo.
        if env['x_cobro_provisorio'].sudo().search_count([('x_partner_id', 'child_of', partner.id), ('x_estado', '=', 'enviado')]):
            if env['ir.config_parameter'].sudo().get_param('qc.provisorio.excluye.modo') == 'activo':
                no_van.append(etiqueta + ': cobro provisorio sin validar, no se avisa')
                continue
            no_van.append('PRUEBA ' + etiqueta + ': tiene un cobro provisorio sin validar; con la regla activa no saldria (hoy sale igual)')
        if partner.id == 3 or partner.cobranza_exclude or m.partner_id.cobranza_exclude:
            no_van.append(etiqueta + ': cliente en pausa (personal, familia, proveedor o retención abierta)')
            continue
        if m.payment_state == 'partial' and m.amount_residual <= m.amount_total * 0.05:
            no_van.append(etiqueta + ': resto de un cobro (retención o diferencia), no se avisa')
            continue
        # (Sergio, 2/12/2026 9:19) Saldos de menos de qc.cobranza.minimo ($ 3.000): quedan en la cuenta del cliente y no se
        # avisan (ni vencimiento, ni dia 5, ni deuda); se cobran cuando vuelve a comprar. qc.cobranza.minimo.modo: prueba / activo.
        qc_min_icp = env['ir.config_parameter'].sudo()
        qc_min = config.cobranza_min_amount or 0.0  # unica fuente del minimo (2/12/2026): la configuracion del modulo
        if qc_min:
            qc_saldo = sum(env['account.move'].sudo().search([('commercial_partner_id', '=', partner.id), ('move_type', '=', 'out_invoice'), ('state', '=', 'posted'), ('payment_state', 'in', ('not_paid', 'partial'))]).mapped('amount_residual'))
            if qc_saldo < qc_min:
                if qc_min_icp.get_param('qc.cobranza.minimo.modo') == 'activo':
                    no_van.append(etiqueta + ': saldo del cliente menor a $ ' + str(int(qc_min)) + ', no se avisa')
                    continue
                no_van.append('PRUEBA ' + etiqueta + ': con el minimo de $ ' + str(int(qc_min)) + ' no saldria (saldo del cliente $ ' + str(round(qc_saldo, 2)) + '); hoy sale igual')
        bc = partner._cobranza_billing_contact()
        destino = ((bc.email if bc else '') or partner.email or '').strip()
        if '@' not in destino:
            no_van.append(etiqueta + ': cliente sin mail')
            continue
        if partner.id not in grupos:
            grupos[partner.id] = [partner, destino, env['account.move'].sudo()]
        grupos[partner.id][2] = grupos[partner.id][2] | m
    for pid in grupos:
        partner = grupos[pid][0]
        destino = grupos[pid][1]
        fs = grupos[pid][2].sorted(lambda x: (x.invoice_date_due, x.id))
        fmt = partner.cobranza_format_amount
        def cuando_de(x):
            if x.invoice_date_due == hoy:
                return 'hoy'
            return 'el %s %s' % (dias[x.invoice_date_due.weekday()], x.invoice_date_due.strftime('%d/%m'))
        enviados.append('%s: %s -> %s' % (partner.name, ', '.join(['%s %s vence %s' % (x.name, fmt(x.amount_residual), x.invoice_date_due.strftime('%d/%m')) for x in fs]), destino))
        if prueba:
            continue
        adjuntos = env['ir.attachment'].sudo()
        for x in fs:
            adj = x.invoice_pdf_report_id
            if not adj:
                pdf = env['ir.actions.report'].sudo()._render_qweb_pdf('account.account_invoices', [x.id])[0]
                adj = env['ir.attachment'].sudo().create({'name': 'Factura %s.pdf' % x.name, 'type': 'binary', 'datas': b64encode(pdf),
                    'res_model': 'account.move', 'res_id': x.id, 'mimetype': 'application/pdf'})
            adjuntos = adjuntos | adj
        if len(fs) == 1:
            m = fs[0]
            if m.invoice_date_due == hoy:
                asunto = 'Crilim S.A.S. Hoy vence su factura %s' % m.name
            else:
                asunto = 'Crilim S.A.S. El %s vence su factura %s' % (m.invoice_date_due.strftime('%d/%m'), m.name)
            parrafo = '<p>Le recordamos que %s vence la factura %s por %s.</p>' % (cuando_de(m), m.name, fmt(m.amount_residual))
        else:
            asunto = 'Crilim S.A.S. Vencimiento de sus facturas %s' % ', '.join(fs.mapped('name'))
            parrafo = ('<p>Le recordamos el vencimiento de las siguientes facturas:</p><ul>'
                + ''.join(['<li>Factura %s por %s: vence %s</li>' % (x.name, fmt(x.amount_residual), cuando_de(x)) for x in fs])
                + '</ul><p>Total: %s</p>' % fmt(sum(fs.mapped('amount_residual'))))
        cuerpo = ('<div style="font-family:Arial,sans-serif;font-size:14px;color:#222;">'
            + '<p>Estimado/a %s,</p>' % (partner.name or '')
            + parrafo + datos_pago
            + '<p>Si ya realizó el pago, puede responder este mail con el comprobante.</p>'
            + '<p>Química Cristal · Administración</p></div>')
        mm = env['mail.mail'].sudo().create({'subject': asunto, 'body_html': cuerpo, 'email_to': destino,
            'email_from': '"Química Cristal · Administración" <admin@quimicacristal.com.ar>', 'reply_to': 'admin@quimicacristal.com.ar',
            'model': 'account.move', 'res_id': fs[0].id, 'auto_delete': False, 'attachment_ids': [(6, 0, adjuntos.ids)]})
        if not env.context.get('qc_vence_sin_smtp'):
            mm.send()
        fs.write({'x_aviso_vence_el': hoy})
        for x in fs:
            x.message_post(body='Aviso del día del vencimiento enviado por mail a %s.' % destino)
texto = '%sAviso de vencimiento (%s): %s %s, %s que no van.' % ('PRUEBA (no se mandó nada). ' if prueba else '', hoy.strftime('%d/%m/%Y'), len(enviados), 'saldrían' if prueba else 'enviados', len(no_van))
detalle = '\n'.join(['SALE: ' + x for x in enviados] + ['NO VA: ' + x for x in no_van])
if not prueba and enviados:
    env['account.journal'].sudo().browse(24).message_post(body='[Aviso de vencimiento automatico] ' + texto + '<br/>' + detalle.replace('\n', '<br/>'))
action = {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {'title': 'Aviso de vencimiento', 'message': texto + '\n' + detalle, 'sticky': True}}

