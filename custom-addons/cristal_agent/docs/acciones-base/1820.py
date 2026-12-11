# Copia textual del código de una acción de servidor de la base.
# NO se instala ni se ejecuta desde acá: es documentación.
# id: 1820
# nombre: Química Cristal: revisión diaria de Conciliar (clientes y proveedores)
# modelo: account.move
# la dispara: cron 235, cada 1 days, próxima corrida 2026-12-03 09:00:00 UTC, activo
# última modificación en la base: 2026-12-02 12:28:31.600000 UTC
# copiada el: 2026-12-02 20:05:26 UTC
# ----------------------------------------------------------------------
# Creado por Claudio (gerencia) el 24/11/2026 a pedido de Sergio.
# Revision diaria de Contabilidad > Conciliar, para que no quede nada suelto:
#   1) cliente o proveedor cuyos saldos abiertos suman cero: se cierran entre si.
#   2) cliente con un pago a cuenta y facturas impagas (no del punto de venta): el pago se imputa a las facturas, de la mas vieja a la mas nueva.
#   3) lo que sigue abierto con saldos a favor y en contra queda listado en una nota en el diario Banco Galicia (id 24).
# No toca notas de credito sin usar ni pagos a proveedores sin factura: eso se decide a mano.
# EXCLUIDOS: clientes que no se cierran ni se imputan solos; quedan listados para consultarle a Sergio.
#   61524 Cultural Britanica (pago doble de $123.630 del 5/11/2026; Sergio, 24/11/2026).
EXCLUIDOS = [61524]
Aml = env['account.move.line']
lineas = Aml.search([
    ('account_id.account_type', 'in', ['asset_receivable', 'liability_payable']),
    ('parent_state', '=', 'posted'),
    ('reconciled', '=', False),
    ('amount_residual', '!=', 0),
    ('company_id', '=', 1),
    ('partner_id', '!=', False),
    ('partner_id', '!=', 1),
], order='date, id')
grupos = {}
for l in lineas:
    k = (l.account_id.id, l.partner_id.id)
    if k not in grupos:
        grupos[k] = Aml.browse()
    grupos[k] |= l
cerrados = []
imputados = []
pendientes = []
for k in grupos:
    g = grupos[k]
    pos = Aml.browse()
    neg = Aml.browse()
    for l in g:
        if l.amount_residual > 0:
            pos |= l
        else:
            neg |= l
    if not pos or not neg:
        continue
    nombre = g[0].partner_id.name or ''
    excluido = k[1] in EXCLUIDOS
    if not excluido:
        try:
            total = sum(g.mapped('amount_residual'))
            if float_compare(total, 0, precision_digits=2) == 0:
                g.reconcile()
                cerrados.append(nombre)
                continue
            if g[0].account_id.account_type == 'asset_receivable':
                facturas = Aml.browse()
                pagos = Aml.browse()
                for l in pos:
                    if l.move_id.move_type == 'out_invoice' and not l.move_id.pos_order_ids:
                        facturas |= l
                for l in neg:
                    if l.payment_id:
                        pagos |= l
                if facturas and pagos:
                    (facturas | pagos).reconcile()
                    imputados.append(nombre + ' (' + ', '.join(pagos.mapped('move_name')) + ')')
        except Exception as e:
            log('Revision Conciliar, no se pudo cerrar ' + nombre + ': ' + str(e), level='error')
    a_favor = 0.0
    en_contra = 0.0
    for l in g:
        if l.amount_residual > 0:
            en_contra += l.amount_residual
        elif l.amount_residual < 0:
            a_favor += -l.amount_residual
    if a_favor > 0.005 and en_contra > 0.005:
        clase = 'cliente' if g[0].account_id.account_type == 'asset_receivable' else 'proveedor'
        aviso = ' - CONSULTAR A SERGIO antes de imputar' if excluido else ''
        pendientes.append(nombre + ' [' + clase + ']: a favor ' + str(round(a_favor, 2)) + ' / en contra ' + str(round(en_contra, 2)) + aviso)
if cerrados or imputados or pendientes:
    texto = '[Revision diaria de Conciliar] Cerrados porque sumaban cero: ' + (', '.join(cerrados) or 'ninguno')
    texto += ' || Pagos a cuenta imputados a facturas: ' + (', '.join(imputados) or 'ninguno')
    texto += ' || Siguen abiertos para decidir (' + str(len(pendientes)) + '): ' + (' | '.join(pendientes[:60]) or 'ninguno')
    env['account.journal'].browse(24).message_post(body=texto)

# 4) Restos chicos de cobros. Criterio de Sergio del 2/12/2026 9:19 (reemplaza el de $ 2.000 a 919 del 27/11):
#    restos de hasta qc.restos.tope ($ 200) se cierran en esta revision de cada manana contra diferencia de efectivo:
#    si el cliente debia (factura ya cobrada en parte) a 587 Perdida; si quedo a favor (sobrante de un cobro, sin facturas
#    abiertas) a 586 Ganancia. Los saldos mayores quedan abiertos en la cuenta del cliente.
#    Nunca si la factura no tuvo ningun cobro (ahi el saldo es la compra) ni si el cliente practica retenciones (510 o 301).
#    qc.restos.modo: 'prueba' solo informa en la nota del diario Galicia / 'activo' asienta en Operaciones varias (21).
qc_icp = env['ir.config_parameter'].sudo()
QC_MODO = qc_icp.get_param('qc.restos.modo') or 'prueba'
QC_TOPE = float(qc_icp.get_param('qc.restos.tope') or 200)
qc_hechos = []
qc_hoy = (datetime.datetime.now() - datetime.timedelta(hours=3)).date()
qc_ret = env['account.move.line'].sudo().search([('account_id', 'in', (510, 301)), ('parent_state', '=', 'posted')]).mapped('partner_id.commercial_partner_id').ids
qc_restos = env['account.move'].sudo().search([('move_type', '=', 'out_invoice'), ('state', '=', 'posted'), ('company_id', '=', 1),
    ('payment_state', '=', 'partial'), ('amount_residual', '>', 0), ('amount_residual', '<=', QC_TOPE), ('invoice_date', '>=', '2026-07-01')])
qc_casos = []
for qc_inv in qc_restos:
    qc_p = qc_inv.commercial_partner_id
    if qc_inv.amount_residual > qc_inv.amount_total * 0.10 or qc_p.id in qc_ret:
        continue
    qc_lines = qc_inv.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable' and not l.reconciled)
    if qc_lines:
        qc_casos.append((qc_p, qc_lines, qc_inv.name, 587))
qc_afavor = env['account.move.line'].sudo().search([('company_id', '=', 1), ('parent_state', '=', 'posted'), ('reconciled', '=', False),
    ('account_id.account_type', '=', 'asset_receivable'), ('amount_residual', '<', 0), ('amount_residual', '>=', -QC_TOPE), ('payment_id', '!=', False),
    ('partner_id', '!=', False), ('date', '<', qc_hoy)])
for qc_l in qc_afavor:
    qc_p = qc_l.partner_id.commercial_partner_id
    if qc_p.id in qc_ret or qc_p.id == 3:
        continue
    if env['account.move.line'].sudo().search_count([('partner_id.commercial_partner_id', '=', qc_p.id), ('account_id', '=', qc_l.account_id.id),
            ('reconciled', '=', False), ('parent_state', '=', 'posted'), ('amount_residual', '>', 0)]):
        continue
    qc_casos.append((qc_p, qc_l, 'sobrante del cobro ' + (qc_l.move_id.name or ''), 586))
for qc_p, qc_lines, qc_doc, qc_cta in qc_casos:
    qc_monto = round(sum(qc_lines.mapped('amount_residual')), 2)
    if not qc_monto or abs(qc_monto) > QC_TOPE:
        continue
    qc_txt = 'Resto chico %s (hasta $ %s) a diferencia de efectivo' % (qc_doc, int(QC_TOPE))
    if QC_MODO != 'activo':
        qc_hechos.append('PRUEBA %s %s $ %s a %s' % (qc_doc, qc_p.name, qc_monto, qc_cta))
        continue
    qc_rec = qc_lines[0].account_id.id
    if qc_monto > 0:
        qc_vals = [(0, 0, {'account_id': qc_cta, 'partner_id': qc_p.id, 'name': qc_txt, 'debit': qc_monto, 'credit': 0.0}),
                   (0, 0, {'account_id': qc_rec, 'partner_id': qc_p.id, 'name': qc_txt, 'debit': 0.0, 'credit': qc_monto})]
    else:
        qc_vals = [(0, 0, {'account_id': qc_rec, 'partner_id': qc_p.id, 'name': qc_txt, 'debit': -qc_monto, 'credit': 0.0}),
                   (0, 0, {'account_id': qc_cta, 'partner_id': qc_p.id, 'name': qc_txt, 'debit': 0.0, 'credit': -qc_monto})]
    qc_mv = env['account.move'].sudo().create({'move_type': 'entry', 'journal_id': 21, 'date': qc_hoy, 'ref': qc_txt, 'line_ids': qc_vals})
    qc_mv.action_post()
    qc_par = qc_lines
    for qc_x in qc_mv.line_ids:
        if qc_x.account_id.id == qc_rec:
            qc_par = qc_par + qc_x
    qc_par.reconcile()
    qc_hechos.append('%s %s $ %s a %s (%s)' % (qc_doc, qc_p.name, qc_monto, qc_cta, qc_mv.name))
if qc_hechos:
    env['account.journal'].browse(24).message_post(body='[Restos chicos a diferencia de efectivo, modo ' + QC_MODO + ', tope $ ' + str(int(QC_TOPE)) + '] ' + '; '.join(qc_hechos))

