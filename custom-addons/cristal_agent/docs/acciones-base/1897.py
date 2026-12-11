# Copia textual del código de una acción de servidor de la base.
# NO se instala ni se ejecuta desde acá: es documentación.
# id: 1897
# nombre: QC · Parte diario · Compras: las cuatro puntas, pagos sin comprobante y servicios sin pedido (solo informa)
# modelo: account.journal
# la dispara: la llaman otras acciones o se corre a mano
# última modificación en la base: 2026-12-02 18:56:11.127619 UTC
# copiada el: 2026-12-02 20:05:26 UTC
# ----------------------------------------------------------------------
# QC · Parte diario · Compras abiertas: las cuatro puntas, pagos sin comprobante y servicios sin pedido.
# Version 2 (2/12/2026 tarde), con lo que Sergio corrigio al revisar la primera lista real.
# SOLO LEE E INFORMA: no asienta, no confirma, no imputa, no frena pagos, no crea actividades ni manda mensajes.
# Lo llama el parte diario (accion 1884) y devuelve el texto en action['params']['message'], un renglon por linea.
# D) Compras desde el 01/10/2026: pedido = recibido = facturado = pagado. Las ordenes unidas por una misma factura se
#    miran juntas (no se cuentan dos veces). El importe se compara por el TOTAL neto facturado contra el total neto pedido
#    de lo facturado, contando bonificaciones y renglones sueltos; solo si el total difiere se baja al detalle por producto.
#    Todo se compara en la moneda de la orden y con el cambio de la orden (la diferencia de cambio no es aumento de precio).
#    Siempre informa lo que vino distinto al pedido (de mas, de menos, sin pedir, en otro producto) y los cambios de precio,
#    con el estado del precio de proveedor y del precio de venta de L.C 1 (lista 19). No cambia ningun precio.
# E) Pagos (caja y bancos) desde el 01/10/2026 con saldo abierto en proveedores, asentados directo a gasto sin factura o
#    sin conciliar. No cuentan: pagos cruzados a mano y totalmente conciliados, tarjeta con resumen, impuestos y planes,
#    gastos del banco, transferencias propias, movimientos de Sergio.
# F) Facturas de mercaderia sin orden de compra.  G) Borradores de servicios y gastos sin pedido.
# Cierre: una orden, un pago o una factura deja de salir cuando coincide o cuando tiene en su historial una nota que
# empieza con "[Cuatro puntas] se acepta".
# G) Servicios: se confirmaria sola salvo proveedor nuevo o importe MAS de 30 % MAYOR que la ultima factura (una baja no frena).
#    El personal (qc.cheques.no_endosar) y los impuestos (por nombre del proveedor) quedan FUERA de la regla: no se confirman solos.
# Devuelve ademas action['params']['claves']: una clave estable por cada linea del mensaje, en el mismo orden
#    (D:P00514, D:P00479+P00493, E:P<id del pago>, E:B<id del renglon de banco>, F:<id de la factura>, G:<id de la factura>;
#    los subrenglones de D llevan D:<tipo y producto (orden)>; titulos D, E, F, G; renglones de resumen, clave vacia).
# Parametros: qc.compras4.modo (prueba / activo), qc.servicios.modo, qc.pagosueltos.modo, qc.compras4.paga_antes, qc.compras4.factura_con_pedido,
# qc.compras4.no_mandaron_avisados (renglones de orden que el proveedor no mando) y qc.compras4.precios_avisados (renglones de
# factura con cambio de precio): memoria de lo que se avisa UNA sola vez. Se escriben tambien en modo prueba; no se escriben
# si el contexto trae qc_c4_sin_memoria o qc_parte_sin_memoria.
# B2) Cambios de precio de proveedores, ultimos 30 dias: cada renglon de factura de mercaderia contra la compra anterior del
#    mismo producto al mismo proveedor en la misma moneda (1 % o mas, o primera compra). Va despues de D. Claves B2:<id renglon>.
# qc.compras4.control_dolar = si (apagado si no existe): en ordenes en dolares con factura en pesos compara el total al cambio
#    de Odoo del dia de la factura, con 3 % de tolerancia. Sin eso, en esas ordenes el precio no se compara.
# Contexto para probar: qc_c4_tope (renglones por seccion), qc_c4_sin_memoria, qc_c4_ver_aceptadas (muestra tambien las ordenes aceptadas), qc_c4_desde (otra fecha de inicio, solo para probar).
ICP = env['ir.config_parameter'].sudo()
MODO = ICP.get_param('qc.compras4.modo') or 'prueba'
MODO_SERV = ICP.get_param('qc.servicios.modo') or 'prueba'
MODO_PAGOS = ICP.get_param('qc.pagosueltos.modo') or 'prueba'
DESDE = env.context.get('qc_c4_desde') or '2026-10-01'
DESDE_TXT = DESDE[8:10] + '/' + DESDE[5:7] + '/' + DESDE[0:4]
PERSONAL = set([3, 75484, 65374, 65371, 60023, 81774])
for x in (ICP.get_param('qc.cheques.no_endosar') or '').replace(';', ',').split(','):
    if x.strip().isdigit():
        PERSONAL.add(int(x.strip()))
TOPE = int(env.context.get('qc_c4_tope') or 40)
CON_MEMORIA = not env.context.get('qc_c4_sin_memoria') and not env.context.get('qc_parte_sin_memoria')
hoy = (datetime.datetime.now() - datetime.timedelta(hours=3)).date()
fer = [x.strip() for x in (ICP.get_param('qc.cobranza.feriados') or '').split(',') if x.strip()]
ANTES = [int(x) for x in (ICP.get_param('qc.compras4.paga_antes') or '83136,64254,64232,74756').split(',') if x.strip()]
CONPED = [int(x) for x in (ICP.get_param('qc.compras4.factura_con_pedido') or '64105,82962').split(',') if x.strip()]
AVISADOS = set([int(x) for x in (ICP.get_param('qc.compras4.no_mandaron_avisados') or '').split(',') if x.strip()])
PRECIOS_AV = set([int(x) for x in (ICP.get_param('qc.compras4.precios_avisados') or '').split(',') if x.strip()])
MARCA = '[Cuatro puntas] se acepta'
CONTROL_DOLAR = (ICP.get_param('qc.compras4.control_dolar') or 'no') == 'si' or bool(env.context.get('qc_c4_control_dolar'))
LISTA_VENTA = 19
BANCARIAS = ['5.4', '5.6', '999']
FISCALES = ['1.1.4', '2.1.3']
TXT_IMPUESTO = [' afip', ' arca', ' vep', 'rentas', 'planrg', 'plan de pago', 'monotrib', 'municip', 'sircreb', 'autonom', 'autónom', 'iibb', 'ingresos brutos', 'impuesto']
TXT_TARJETA = ['pago visa', 'visa empresa', 'resumen visa', 'resumen de tarjeta', 'pago tarjeta', 'pago de tarjeta']
ETIQUETAS = [('DE-MAS', 'llego de mas'), ('SIN-PEDIR', 'vino sin estar pedido'), ('OTRO-PRODUCTO', 'recibido en otro producto'), ('FACTURADO-Y-NO-LLEGO', 'facturado y no llego'), ('FACTURARON-DE-MAS', 'facturaron de mas'), ('FALTA-FACTURA', 'llego y falta la factura'), ('NO-MANDARON', 'no mandaron (se avisa una vez)')]
TXT_SERGIO = ['retiro sergio', 'retiro de sergio', 'retiros sergio', 'prestamo', 'préstamo', 'retiro socio', 'retiro del socio', 'cuenta particular']


def plata_txt(x):
    s = str(int(round(abs(x))))
    r = ''
    while len(s) > 3:
        r = '.' + s[-3:] + r
        s = s[:-3]
    return ('-' if x < -0.5 else '') + '$ ' + s + r


def cant_txt(x):
    t = '%.2f' % x
    if t.endswith('.00'):
        t = t[:-3]
    return t


def habiles(d):
    n = 0
    x = d
    while x < hoy:
        x = x + datetime.timedelta(days=1)
        if x.weekday() < 5 and str(x) not in fer:
            n += 1
    return n


def clase_txt(t):
    t = ' ' + (t or '').lower() + ' '
    for k in (' de arca', ' en arca', ' de afip', ' en afip'):
        t = t.replace(k, ' ')
    for k in TXT_IMPUESTO:
        if k in t:
            return 'impuesto'
    for k in TXT_TARJETA:
        if k in t:
            return 'tarjeta'
    for k in TXT_SERGIO:
        if k in t:
            return 'sergio'
    return ''


def aceptados(modelo, ids):
    res = set()
    if not ids:
        return res
    for m in env['mail.message'].sudo().search([('model', '=', modelo), ('res_id', 'in', list(ids)), ('body', 'ilike', MARCA)]):
        i = (m.body or '').find(MARCA)
        if 0 <= i <= 60:
            res.add(m.res_id)
    return res


def dia_txt(dt):
    return (dt - datetime.timedelta(hours=3)).strftime('%d/%m')


def precio_txt(v, moneda):
    if moneda and moneda.name != 'ARS':
        return '%s %.2f' % (moneda.name, v)
    if abs(v) < 100:
        return '$ %.2f' % v
    return plata_txt(v)


def factor_fact(m):
    # bonificacion general cargada como renglon suelto negativo: se reparte entre los renglones de producto
    pos = 0.0
    neg = 0.0
    for x in m.invoice_line_ids:
        if x.display_type != 'product':
            continue
        if x.product_id and x.price_subtotal > 0:
            pos += x.price_subtotal
        elif not x.product_id and x.price_subtotal < 0:
            neg += x.price_subtotal
    return ((pos + neg) / pos) if pos > 0.01 else 1.0


def estado_precios(prod, socios, ffac):
    si = env['product.supplierinfo'].sudo().search([('partner_id', 'in', socios), ('product_tmpl_id', '=', prod.product_tmpl_id.id), '|', ('product_id', '=', False), ('product_id', '=', prod.id)], order='write_date desc', limit=1)
    if not si:
        t_prov = 'sin precio de proveedor cargado'
    elif ffac and (si.write_date - datetime.timedelta(hours=3)).date() >= ffac:
        t_prov = 'precio de proveedor actualizado el ' + dia_txt(si.write_date)
    else:
        t_prov = 'precio de proveedor SIN actualizar (ultimo cambio ' + dia_txt(si.write_date) + ')'
    it = env['product.pricelist.item'].sudo().search([('pricelist_id', '=', LISTA_VENTA), '|', ('product_id', '=', prod.id), '&', ('product_id', '=', False), ('product_tmpl_id', '=', prod.product_tmpl_id.id)], order='write_date desc', limit=1)
    if not it:
        t_venta = 'sin precio fijo en L.C 1'
    elif ffac and (it.write_date - datetime.timedelta(hours=3)).date() >= ffac:
        t_venta = 'precio de venta actualizado el ' + dia_txt(it.write_date)
    else:
        t_venta = 'precio de venta SIN actualizar (ultimo cambio ' + dia_txt(it.write_date) + ')'
    return t_prov + '; ' + t_venta


AM = env['account.move'].sudo()
PO = env['purchase.order'].sudo()
SM = env['stock.move'].sudo()
out = []
claves = []


def pon(clave, texto):
    out.append(texto)
    claves.append(clave)


# ---------- D) Ordenes de compra: las cuatro puntas ----------
ordenes = PO.search([('state', 'in', ['purchase', 'done']), ('date_approve', '>=', DESDE + ' 03:00:00'), ('company_id', '=', 1)])
alcance = set(ordenes.ids)
acept = set() if env.context.get('qc_c4_ver_aceptadas') else aceptados('purchase.order', ordenes.ids)
grupo_de = {}
grupos = []
for o in ordenes:
    if o.id in grupo_de:
        continue
    pend = [o]
    miembros = PO.browse()
    while pend:
        x = pend.pop()
        if x.id in grupo_de:
            continue
        grupo_de[x.id] = o.id
        miembros = miembros | x
        for m in x.invoice_ids:
            if m.state != 'posted':
                continue
            for y in m.invoice_line_ids.mapped('purchase_line_id.order_id'):
                if y.id in alcance and y.id not in grupo_de:
                    pend.append(y)
    grupos.append(miembros)

filas = []
cerradas = 0
aceptadas = 0
nuevos_avisados = []
for g in grupos:
    rep = g.filtered(lambda x: x.id not in acept)
    aceptadas += len(g) - len(rep)
    if not rep:
        continue
    prov = g[0].partner_id.commercial_partner_id
    tol = (prov.x_dias_despacho or 0) + (prov.x_dias_transporte or 0)
    if tol <= 0:
        tol = 10
    modalidad = 'paga antes' if prov.id in ANTES else ('factura con el pedido' if prov.id in CONPED else 'ciclo normal')
    facts = AM.browse()
    for x in g:
        facts = facts | x.invoice_ids.filtered(lambda m: m.state == 'posted' and m.move_type in ('in_invoice', 'in_refund'))
    facts = facts | facts.mapped('reversal_move_ids').filtered(lambda m: m.state == 'posted')
    borr = g.mapped('invoice_ids').filtered(lambda m: m.state == 'draft')
    lineas_g = set(g.mapped('order_line').ids)
    rate_g = g[0].currency_rate or 1.0
    # --- importe: total neto facturado contra total neto pedido de lo facturado ---
    inv_net = 0.0
    factor = {}
    extras = []
    creditos = 0.0
    otra_moneda = False
    for m in facts:
        vinc = 0.0
        desc = 0.0
        sg = 1.0 if m.move_type == 'in_invoice' else -1.0
        if m.currency_id != g[0].currency_id:
            otra_moneda = True
        for il in m.invoice_line_ids:
            if il.display_type != 'product':
                continue
            val = sg * il.price_subtotal / rate_g
            if il.purchase_line_id:
                if il.purchase_line_id.id in lineas_g:
                    vinc += val
                continue
            cod = il.account_id.code or ''
            if [f for f in FISCALES if cod.startswith(f)]:
                continue
            if m.move_type == 'in_refund':
                creditos += val
                inv_net += val
            elif val < 0:
                desc += val
            else:
                extras.append((val, (il.name or '')[:50]))
                inv_net += val
        inv_net += vinc + desc
        factor[m.id] = ((vinc + desc) / vinc) if abs(vinc) > 0.01 else 1.0
    exp_net = 0.0
    for l in g.mapped('order_line'):
        if l.display_type or not l.product_id:
            continue
        rate = l.order_id.currency_rate or 1.0
        pu_o = ((l.price_subtotal / l.product_qty) if l.product_qty else l.price_unit * (1 - (l.discount or 0.0) / 100.0)) / rate
        exp_net += pu_o * l.qty_invoiced
    dif_tot = inv_net - exp_net
    cosas = []
    detalle = []
    alerta = False
    plata = 0.0
    solo_info = True
    if abs(dif_tot) > 100 and not otra_moneda and facts:
        v_precio = 0.0
        for l in rep.mapped('order_line'):
            if l.display_type or not l.product_id:
                continue
            rate = l.order_id.currency_rate or 1.0
            pu_o = ((l.price_subtotal / l.product_qty) if l.product_qty else l.price_unit * (1 - (l.discount or 0.0) / 100.0)) / rate
            sq = 0.0
            sv = 0.0
            ffac = False
            for il in l.invoice_lines:
                if il.parent_state != 'posted' or il.move_id.move_type not in ('in_invoice', 'in_refund'):
                    continue
                if il.product_uom_id and l.product_uom and il.product_uom_id != l.product_uom:
                    continue
                sq += il.quantity if il.move_id.move_type == 'in_invoice' else -il.quantity
                sv += (il.price_subtotal if il.move_id.move_type == 'in_invoice' else -il.price_subtotal) / rate * factor.get(il.move_id.id, 1.0)
                if il.move_id.invoice_date and (not ffac or il.move_id.invoice_date > ffac):
                    ffac = il.move_id.invoice_date
            if abs(sq) <= 0.0001 and abs(sv) > 1:
                v_precio += sv
                detalle.append('PRECIO %s (%s): se facturo y se anulo con nota de credito por otro importe: quedan %s %s, sin IVA' % ((l.product_id.display_name or '')[:55], l.order_id.name, plata_txt(abs(sv)), 'en contra' if sv > 0 else 'a favor'))
                continue
            if sq <= 0.0001 or pu_o <= 0:
                continue
            pu_f = sv / sq
            pct = (pu_f - pu_o) / pu_o * 100.0
            if abs(pct) < 0.5 or abs((pu_f - pu_o) * sq) <= 1:
                continue
            v_precio += (pu_f - pu_o) * sq
            si = env['product.supplierinfo'].sudo().search([('partner_id', 'in', [prov.id, l.order_id.partner_id.id]), ('product_tmpl_id', '=', l.product_id.product_tmpl_id.id), '|', ('product_id', '=', False), ('product_id', '=', l.product_id.id)], order='write_date desc', limit=1)
            if not si:
                t_prov = 'sin precio de proveedor cargado'
            elif ffac and (si.write_date - datetime.timedelta(hours=3)).date() >= ffac:
                t_prov = 'precio de proveedor actualizado el ' + dia_txt(si.write_date)
            else:
                t_prov = 'precio de proveedor SIN actualizar (ultimo cambio ' + dia_txt(si.write_date) + ')'
            it = env['product.pricelist.item'].sudo().search([('pricelist_id', '=', LISTA_VENTA), '|', ('product_id', '=', l.product_id.id), '&', ('product_id', '=', False), ('product_tmpl_id', '=', l.product_id.product_tmpl_id.id)], order='write_date desc', limit=1)
            if not it:
                t_venta = 'sin precio fijo en L.C 1'
            elif ffac and (it.write_date - datetime.timedelta(hours=3)).date() >= ffac:
                t_venta = 'precio de venta actualizado el ' + dia_txt(it.write_date)
            else:
                t_venta = 'precio de venta SIN actualizar (ultimo cambio ' + dia_txt(it.write_date) + ')'
            detalle.append('PRECIO %s (%s): pedido %s, facturado %s (%s%.1f %%), sin IVA; %s; %s' % ((l.product_id.display_name or '')[:55], l.order_id.name, plata_txt(pu_o), plata_txt(pu_f), '+' if pct > 0 else '', pct, t_prov, t_venta))
        ext_v = sum([e[0] for e in extras])
        if abs(v_precio) > 1:
            alerta = True
            solo_info = False
            plata += abs(v_precio)
            cosas.append('precio facturado %s que el pedido: %s sin IVA' % ('mas caro' if v_precio > 0 else 'mas barato', plata_txt(abs(v_precio))))
        if ext_v > 1:
            alerta = True
            solo_info = False
            plata += ext_v
            cosas.append('facturaron ademas, sin estar en el pedido: ' + ', '.join(['%s %s' % (e[1], plata_txt(e[0])) for e in extras[:4]]))
        if creditos < -1:
            cosas.append('nota de credito suelta por ' + plata_txt(-creditos))
            solo_info = False
        if abs(v_precio) <= 1 and ext_v <= 1 and creditos >= -1 and len(rep) == len(g):
            alerta = True
            solo_info = False
            plata += abs(dif_tot)
            cosas.append('el total facturado no coincide con el pedido (%s de %s, sin IVA) y ningun renglon lo explica: revisar' % (plata_txt(abs(dif_tot)), 'mas' if dif_tot > 0 else 'menos'))
    pesos = g[0].company_id.currency_id
    if CONTROL_DOLAR and otra_moneda and facts and g[0].currency_id != pesos and not [m for m in facts if m.currency_id != pesos] and len(rep) == len(g):
        # orden en dolares con factura en pesos: se compara el total al cambio de Odoo del dia de la factura, con 3 % de tolerancia
        f0s = [m.invoice_date for m in facts if m.invoice_date]
        tc_rec = env['res.currency.rate'].sudo().search([('currency_id', '=', g[0].currency_id.id), ('name', '<=', min(f0s) if f0s else hoy), ('company_id', 'in', [1, False])], order='name desc', limit=1)
        tc = tc_rec.inverse_company_rate if tc_rec else 0.0
        exp_p = exp_net * rate_g * tc
        inv_p = inv_net * rate_g
        if tc and exp_p > 0 and abs(inv_p - exp_p) > 0.03 * exp_p:
            alerta = True
            solo_info = False
            plata += abs(inv_p - exp_p)
            cosas.append('orden en dolares y factura en pesos: lo facturado da %s%.1f %% contra el pedido al cambio de Odoo del dia de la factura (%s por dolar): %s sin IVA, revisar' % ('+' if inv_p > exp_p else '', (inv_p - exp_p) / exp_p * 100.0, plata_txt(tc), plata_txt(abs(inv_p - exp_p))))
    # --- cantidades: lo que vino distinto al pedido ---
    fechas = [m.invoice_date for m in facts if m.invoice_date and m.move_type == 'in_invoice']
    dias_fact = (hoy - min(fechas)).days if fechas else 0
    q_ped = 0.0
    q_rec = 0.0
    for o in rep:
        rate = o.currency_rate or 1.0
        dias_ord = (hoy - (o.date_approve - datetime.timedelta(hours=3)).date()).days
        abiertas = o.picking_ids.filtered(lambda p: p.state not in ('done', 'cancel'))
        hechas = o.picking_ids.filtered(lambda p: p.state == 'done' and p.picking_type_code == 'incoming')
        ya_mando = bool(hechas) or bool(o.invoice_ids.filtered(lambda m: m.state == 'posted'))
        v_nada = 0.0
        v_camino = 0.0
        # lo que entro sin estar pedido (renglon en cero o movimiento sin renglon), en esta orden o en otra recepcion con el mismo origen
        sobr = []
        for l in o.order_line:
            if l.display_type or not l.product_id or l.product_id.type == 'service':
                continue
            if not l.product_qty and l.qty_received > 0:
                sobr.append([l.product_id, l.qty_received, l.qty_invoiced, l.price_unit * l.qty_received / rate])
        sueltos_mv = {}
        otros = SM.search([('state', '=', 'done'), ('purchase_line_id', '=', False), '|', ('picking_id', 'in', o.picking_ids.ids), '&', '&', ('picking_id.picking_type_code', '=', 'incoming'), ('picking_id.partner_id', 'child_of', prov.id), ('picking_id.origin', 'ilike', o.name)])
        for mv in otros:
            q = mv.quantity if mv.location_id.usage == 'supplier' else (-mv.quantity if mv.location_dest_id.usage == 'supplier' else 0.0)
            if q:
                sueltos_mv[mv.product_id.id] = sueltos_mv.get(mv.product_id.id, 0.0) + q
        for pid in sueltos_mv:
            if sueltos_mv[pid] > 0.0001:
                sobr.append([env['product.product'].sudo().browse(pid), sueltos_mv[pid], 0.0, 0.0])
        for l in o.order_line:
            if l.display_type or not l.product_id or l.product_id.type == 'service' or not l.product_qty:
                continue
            ped = l.product_qty
            rec = l.qty_received
            fac = l.qty_invoiced
            q_ped += ped
            q_rec += rec
            unit = l.price_total / ped / rate
            nom = (l.product_id.display_name or '')[:55]
            base = '%s (%s): pedido %s, llegaron %s, facturado %s' % (nom, o.name, cant_txt(ped), cant_txt(rec), cant_txt(fac))
            if rec > ped + 0.0001:
                alerta = True
                solo_info = False
                plata += (rec - ped) * unit
                detalle.append('DE-MAS ' + base + ': llegaron %s de mas (%s)' % (cant_txt(rec - ped), plata_txt((rec - ped) * unit)))
            if rec < ped - 0.0001:
                falt = ped - rec
                otro = [s for s in sobr if s[0] != l.product_id and (abs(s[1] - falt) < 0.0001 or abs(s[1] - ped) < 0.0001)]
                if otro:
                    sobr.remove(otro[0])
                    alerta = True
                    solo_info = False
                    detalle.append('OTRO-PRODUCTO ' + base + ': se recibieron %s de %s. Recibido en otro producto: revisar' % (cant_txt(otro[0][1]), (otro[0][0].display_name or '')[:55]))
                else:
                    nolleg = max(min(fac, ped) - rec, 0.0)
                    resto = ped - max(rec, fac)
                    if nolleg > 0.0001:
                        mal = dias_fact > tol or not abiertas
                        alerta = alerta or mal
                        solo_info = False
                        plata += nolleg * unit
                        if hechas:
                            detalle.append('FACTURADO-Y-NO-LLEGO ' + base + ': faltan %s (%s; factura de hace %s dias, este proveedor tarda unos %s%s)' % (cant_txt(nolleg), plata_txt(nolleg * unit), dias_fact, tol, '' if abiertas else '; no queda recepcion abierta'))
                        else:
                            v_nada += nolleg * unit
                    if resto > 0.0001:
                        if ya_mando:
                            if l.id not in AVISADOS:
                                nuevos_avisados.append(l.id)
                                detalle.append('NO-MANDARON ' + base + ': %s que no mandaron ni facturaron (%s). No es faltante a reclamar: la orden se cierra con lo que llego' % (cant_txt(resto), plata_txt(resto * unit)))
                        else:
                            mal = dias_ord > tol
                            alerta = alerta or mal
                            solo_info = False
                            plata += resto * unit
                            v_camino += resto * unit
            sinfac = min(rec, ped) - fac
            if sinfac > 0.0001:
                dias_rec = (hoy - o.effective_date.date()).days if o.effective_date else 0
                mal = modalidad != 'ciclo normal' or dias_rec > 3
                alerta = alerta or mal
                solo_info = False
                plata += sinfac * unit
                detalle.append('FALTA-FACTURA ' + base + ': llego y falta facturar %s (%s; recibido hace %s dias)' % (cant_txt(sinfac), plata_txt(sinfac * unit), dias_rec))
            demas_f = fac - max(ped, rec)
            if demas_f > 0.0001:
                alerta = True
                solo_info = False
                plata += demas_f * unit
                detalle.append('FACTURARON-DE-MAS ' + base + ': facturaron %s de mas (%s)' % (cant_txt(demas_f), plata_txt(demas_f * unit)))
        for s in sobr:
            alerta = True
            solo_info = False
            plata += s[3]
            detalle.append('SIN-PEDIR %s (%s): no estaba en el pedido, llegaron %s, facturado %s%s' % ((s[0].display_name or '')[:55], o.name, cant_txt(s[1]), cant_txt(s[2]), (' (' + plata_txt(s[3]) + ')') if s[3] > 1 else ''))
        if v_nada > 1:
            cosas.append('%s: %s y NO LLEGO nada todavia: %s (factura de hace %s dias; este proveedor tarda unos %s%s)' % (o.name, 'pagado' if modalidad == 'paga antes' else 'facturado', plata_txt(v_nada), dias_fact, tol, '' if abiertas else '; no queda recepcion abierta'))
        if v_camino > 1:
            cosas.append('%s: pedido en camino, todavia sin recepcion ni factura: %s (pedido hace %s dias; tarda unos %s)' % (o.name, plata_txt(v_camino), dias_ord, tol))
    # --- pagado ---
    v_fact = -sum(facts.mapped('amount_total_signed'))
    v_resid = -sum(facts.mapped('amount_residual_signed'))
    v_pag = v_fact - v_resid
    v_ped = sum([x.amount_total / (x.currency_rate or 1.0) for x in g])
    vencidas = [m for m in facts if m.move_type == 'in_invoice' and m.amount_residual > 0.5 and m.invoice_date_due and m.invoice_date_due < hoy]
    if v_resid > 1:
        alerta = alerta or bool(vencidas)
        solo_info = False
        plata += v_resid
        cosas.append('falta pagar %s (%s)' % (plata_txt(v_resid), 'VENCIDO' if vencidas else 'todavia no vence'))
    if v_resid < -1:
        alerta = True
        solo_info = False
        plata += -v_resid
        cosas.append('saldo a favor sin usar: ' + plata_txt(-v_resid))
    if borr:
        cosas.append('tiene una factura en borrador')
        solo_info = False
    if not cosas and not detalle:
        cerradas += len(rep)
        continue
    if otra_moneda:
        cosas.append('orden y factura en distinta moneda: el precio por producto no se compara')
    grupos_dif = {}
    for d in detalle:
        k = d.split(' ')[0]
        grupos_dif[k] = grupos_dif.get(k, 0) + 1
    for k in ETIQUETAS:
        if grupos_dif.get(k[0]):
            cosas.append('%s: %s producto(s)' % (k[1], grupos_dif[k[0]]))
    nombres = ' + '.join(rep.mapped('name'))
    ya = g - rep
    if len(g) > 1:
        nombres += ' (una misma factura' + ((' que ' + ', '.join(ya.mapped('name')) + ', ya aceptada') if ya else '') + ')'
    if alerta:
        estado = 'ALERTA'
    elif solo_info:
        estado = 'informativo: no es reclamo'
    else:
        estado = 'normal para este proveedor: ' + modalidad
    resumen = '; '.join(cosas)
    txt = '%s %s%s: pedido %s, llegaron %s de %s, facturado %s, pagado %s. %s. [%s] En juego: %s' % (
        prov.name, nombres, ' (en dolares, pasado a pesos)' if g[0].currency_id != g[0].company_id.currency_id else '',
        plata_txt(v_ped), cant_txt(q_rec), cant_txt(q_ped), plata_txt(v_fact), plata_txt(v_pag), resumen, estado, plata_txt(plata))
    filas.append((plata, alerta, txt, detalle, 'D:' + '+'.join(sorted(rep.mapped('name')))))
filas = sorted(filas, key=lambda f: -f[0])
n_alerta = len([f for f in filas if f[1]])
pon('D', 'D) COMPRAS ABIERTAS: LAS CUATRO PUNTAS (desde el ' + DESDE_TXT + ': %s abiertas por %s, %s en alerta; %s ordenes cerradas bien; %s aceptadas por Sergio)' % (len(filas), plata_txt(sum([f[0] for f in filas])), n_alerta, cerradas, aceptadas))
for f in filas[:TOPE]:
    pon(f[4], '- ' + f[2])
    for d in f[3][:25]:
        pon('D:' + (d[:d.find('): ') + 1] if d.find('): ') > 0 else d[:60]), '  · ' + d)
    if len(f[3]) > 25:
        pon('', '  · y %s renglones mas' % (len(f[3]) - 25))
if len(filas) > TOPE:
    pon('', '- y %s compras mas' % (len(filas) - TOPE))
if CON_MEMORIA and nuevos_avisados:
    try:
        ICP.set_param('qc.compras4.no_mandaron_avisados', ','.join([str(x) for x in sorted(AVISADOS | set(nuevos_avisados))]))
    except Exception as e:
        pon('', '- No se pudo guardar la memoria de «no mandaron» (' + str(e) + '): manana se repite')

# ---------- B2) Cambios de precio de proveedores, ultimos 30 dias ----------
AML = env['account.move.line'].sudo()
desde30 = hoy - datetime.timedelta(days=30)
DOM_COMPRA = [('move_id.move_type', '=', 'in_invoice'), ('parent_state', '=', 'posted'), ('company_id', '=', 1), ('move_id.payment_state', '!=', 'reversed'), ('display_type', '=', 'product'), ('product_id', '!=', False), ('quantity', '>', 0), ('price_subtotal', '>', 0)]
lin30 = AML.search(DOM_COMPRA + [('move_id.invoice_date', '>=', desde30)])
fac_b2 = {}
cambios = []
ya_b2 = 0
for il in lin30:
    if il.product_id.type == 'service':
        continue
    if il.id in PRECIOS_AV:
        ya_b2 += 1
        continue
    m = il.move_id
    cp = m.commercial_partner_id
    if m.id not in fac_b2:
        fac_b2[m.id] = factor_fact(m)
    pu = il.price_subtotal * fac_b2[m.id] / il.quantity
    cands = AML.search(DOM_COMPRA + [('move_id.commercial_partner_id', '=', cp.id), ('product_id', '=', il.product_id.id), ('currency_id', '=', il.currency_id.id), ('move_id.invoice_date', '<=', m.invoice_date), ('move_id', '!=', m.id)])
    ant = False
    for c in cands:
        if c.product_uom_id != il.product_uom_id or not c.move_id.invoice_date:
            continue
        if c.move_id.invoice_date == m.invoice_date and c.move_id.id > m.id:
            continue
        if not ant or (c.move_id.invoice_date, c.move_id.id) > (ant.move_id.invoice_date, ant.move_id.id):
            ant = c
    nomp = (il.product_id.display_name or '')[:55]
    cab = '%s · %s: %s del %s a %s' % (cp.name, nomp, m.name, m.invoice_date.strftime('%d/%m'), precio_txt(pu, il.currency_id))
    if not ant:
        otra = AML.search_count(DOM_COMPRA + [('move_id.commercial_partner_id', '=', cp.id), ('product_id', '=', il.product_id.id), ('move_id.invoice_date', '<=', m.invoice_date), ('move_id', '!=', m.id)])
        cambios.append((-100000.0, il.id, '%s; %s; %s' % (cab, 'sin compra anterior en la misma moneda o unidad' if otra else 'primera compra a este proveedor', estado_precios(il.product_id, [cp.id, m.partner_id.id], m.invoice_date)), 'P'))
        continue
    if ant.move_id.id not in fac_b2:
        fac_b2[ant.move_id.id] = factor_fact(ant.move_id)
    pu_a = ant.price_subtotal * fac_b2[ant.move_id.id] / ant.quantity
    if pu_a <= 0:
        continue
    pct = (pu - pu_a) / pu_a * 100.0
    if abs(pct) < 1.0:
        continue
    cambios.append((pct, il.id, '%s; compra anterior del %s a %s (%s%.1f %%); %s' % (cab, ant.move_id.invoice_date.strftime('%d/%m/%Y'), precio_txt(pu_a, il.currency_id), '+' if pct > 0 else '', pct, estado_precios(il.product_id, [cp.id, m.partner_id.id], m.invoice_date)), 'A' if pct > 0 else 'B'))
cambios = sorted(cambios, key=lambda c: -c[0])
pon('B2', 'B2) CAMBIOS DE PRECIO DE PROVEEDORES, ultimos 30 dias (%s sin avisar: %s aumentos, %s bajas, %s primera compra; %s ya avisados; contra la compra anterior, sin IVA; se avisa una sola vez)' % (len(cambios), len([c for c in cambios if c[3] == 'A']), len([c for c in cambios if c[3] == 'B']), len([c for c in cambios if c[3] == 'P']), ya_b2))
for c in cambios[:TOPE]:
    pon('B2:%s' % c[1], '- ' + c[2])
if len(cambios) > TOPE:
    pon('', '- y %s cambios mas, que salen en el proximo parte' % (len(cambios) - TOPE))
if CON_MEMORIA and cambios:
    try:
        ICP.set_param('qc.compras4.precios_avisados', ','.join([str(x) for x in sorted((PRECIOS_AV & set(lin30.ids)) | set([c[1] for c in cambios[:TOPE]]))]))
    except Exception as e:
        pon('', '- No se pudo guardar la memoria de precios avisados (' + str(e) + '): manana se repite')

# ---------- E) Pagos sin comprobante (caja y bancos) ----------
pagos = env['account.payment'].sudo().search([('payment_type', '=', 'outbound'), ('date', '>=', DESDE), ('state', 'in', ['in_process', 'paid']), ('company_id', '=', 1)], order='date')
movs = env['account.bank.statement.line'].sudo().search([('amount', '<', 0), ('date', '>=', DESDE), ('company_id', '=', 1), ('journal_id.type', 'in', ['bank', 'cash'])], order='date')
ac_pago = aceptados('account.payment', pagos.ids)
ac_mov = aceptados('account.move', movs.mapped('move_id').ids)
sueltos = []
aparte = {'impuesto': [0, 0.0], 'tarjeta': [0, 0.0], 'sergio': [0, 0.0], 'banco': [0, 0.0], 'aceptado': [0, 0.0]}
for p in pagos:
    if p.is_internal_transfer or p.partner_id == p.company_id.partner_id:
        continue
    resid = 0.0
    motivo = ''
    if p.move_id:
        resid = sum([abs(l.amount_residual) for l in p.move_id.line_ids if l.account_id.account_type in ('liability_payable', 'asset_receivable')])
        if resid > 1:
            motivo = 'tiene saldo sin imputar a ninguna factura'
        elif not p.reconciled_bill_ids:
            # cruzado a mano con un asiento: vale si el asiento lo lleva a una factura; no vale si lo manda a gasto o deja saldo
            for l in p.move_id.line_ids:
                if l.account_id.account_type not in ('liability_payable', 'asset_receivable'):
                    continue
                otras = l.matched_debit_ids.mapped('debit_move_id') | l.matched_credit_ids.mapped('credit_move_id')
                for cm in otras.mapped('move_id'):
                    if cm.move_type != 'entry' or cm == p.move_id or len(cm.line_ids) > 8:
                        continue
                    for l2 in cm.line_ids:
                        a = l2.account_id
                        if a.account_type == 'expense' and abs(l2.balance) > 1 and not [b for b in BANCARIAS if (a.code or '').startswith(b)]:
                            resid += abs(l2.balance)
                            motivo = 'cruzado a mano contra la cuenta ' + (a.name or '') + ', sin factura'
                        elif a.account_type == 'liability_payable' and abs(l2.amount_residual) > 1:
                            resid += abs(l2.amount_residual)
                            motivo = 'cruzado a mano y quedo saldo sin imputar'
    elif not p.reconciled_bill_ids and not p.invoice_ids and not p.is_matched:
        resid = abs(p.amount_company_currency_signed)
        motivo = 'registrado sin ninguna factura'
    if not motivo:
        continue
    cl = 'aceptado' if p.id in ac_pago else clase_txt((p.memo or '') + ' ' + (p.partner_id.name or ''))
    if cl:
        aparte[cl][0] += 1
        aparte[cl][1] += resid
        continue
    sueltos.append((resid, p.date, p.journal_id.name, p.partner_id.name or 'sin nombre', (p.memo or '').strip(), p.name or '', motivo, 'E:P%s' % p.id))
for s in movs:
    j = s.journal_id
    motivo = ''
    monto = 0.0
    cl = 'aceptado' if s.move_id.id in ac_mov else clase_txt((s.payment_ref or '') + ' ' + (s.partner_id.name or s.partner_name or ''))
    for l in s.move_id.line_ids:
        a = l.account_id
        if a == j.default_account_id:
            continue
        if j.suspense_account_id and a == j.suspense_account_id:
            motivo = 'movimiento todavia sin conciliar'
            monto += abs(l.balance)
        elif a.account_type in ('liability_payable', 'asset_receivable'):
            if abs(l.amount_residual) > 1:
                motivo = 'tiene saldo sin imputar a ninguna factura'
                monto += abs(l.amount_residual)
        elif a.account_type.startswith('expense') or a.account_type == 'asset_fixed':
            if [b for b in BANCARIAS if (a.code or '').startswith(b)]:
                aparte['banco'][0] += 1
                aparte['banco'][1] += abs(l.balance)
            else:
                motivo = 'asentado directo a la cuenta ' + (a.name or '') + ', sin factura'
                monto += abs(l.balance)
    if not motivo or monto <= 1:
        continue
    if cl:
        aparte[cl][0] += 1
        aparte[cl][1] += monto
        continue
    sueltos.append((monto, s.date, j.name, s.partner_id.name or s.partner_name or 'sin nombre', (s.payment_ref or '').strip(), s.move_id.name or '', motivo, 'E:B%s' % s.id))
sueltos = sorted(sueltos, key=lambda f: -f[0])
pon('E', 'E) PAGOS SIN COMPROBANTE, caja y bancos desde el ' + DESDE_TXT + ' (%s por %s; modo %s: solo informa). Regla: a los 3 dias habiles sin factura fiscal se carga una compra X' % (len(sueltos), plata_txt(sum([f[0] for f in sueltos])), MODO_PAGOS))
for f in sueltos[:TOPE]:
    dh = habiles(f[1])
    texto = f[4]
    vago = (not texto) or texto.lower().strip(' .') in ('varios', 'pago', 'pagos', 'gasto', 'gastos', 'pago varios')
    if dh <= 3:
        marca = '%s dias habiles: se sigue buscando la factura' % dh
    elif vago:
        marca = '%s dias habiles, PASO LOS 3 y no se sabe que fue: decide Sergio' % dh
    else:
        marca = '%s dias habiles, PASO LOS 3: toca compra X' % dh
    pon(f[7], '- %s %s, %s: %s. Texto: "%s" (%s). %s. [%s]' % (f[1].strftime('%d/%m'), f[2], f[3], plata_txt(f[0]), texto or 'sin texto', f[5], f[6], marca))
if len(sueltos) > TOPE:
    pon('', '- y %s pagos mas' % (len(sueltos) - TOPE))
pon('', '- Aparte, no son pago suelto: tarjeta con resumen %s por %s; impuestos, VEP y planes %s por %s; movimientos de Sergio %s por %s; gastos e impuestos que debita el banco %s por %s; aceptados por Sergio %s' % (
    aparte['tarjeta'][0], plata_txt(aparte['tarjeta'][1]), aparte['impuesto'][0], plata_txt(aparte['impuesto'][1]), aparte['sergio'][0], plata_txt(aparte['sergio'][1]), aparte['banco'][0], plata_txt(aparte['banco'][1]), aparte['aceptado'][0]))

# ---------- F) Facturas de mercaderia sin orden de compra ----------
sinoc = []
gast_n = 0
gast_v = 0.0
bills = AM.search([('move_type', '=', 'in_invoice'), ('state', '=', 'posted'), ('invoice_date', '>=', DESDE), ('company_id', '=', 1), ('payment_state', '!=', 'reversed')])
ac_bill = aceptados('account.move', bills.ids)
for b in bills:
    ls = b.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
    if [l for l in ls if l.purchase_line_id]:
        continue
    if b.id in ac_bill or (b.journal_id.id == 31 and (b.ref or '').startswith('Flete ')):
        gast_n += 1
        gast_v += abs(b.amount_total_signed)
        continue
    merc = [l for l in ls if (l.product_id and l.product_id.type != 'service') or (l.account_id.code or '').startswith('1.1.6')]
    v = abs(b.amount_total_signed)
    if merc:
        sinoc.append((v, '%s %s del %s: %s (%s)' % (b.commercial_partner_id.name, b.name, b.invoice_date.strftime('%d/%m'), plata_txt(v), (merc[0].product_id.display_name or merc[0].name or '')[:55]), 'F:%s' % b.id))
    else:
        gast_n += 1
        gast_v += v
sinoc = sorted(sinoc, key=lambda f: -f[0])
pon('F', 'F) FACTURAS DE MERCADERIA SIN ORDEN DE COMPRA desde el ' + DESDE_TXT + ' (%s por %s)' % (len(sinoc), plata_txt(sum([f[0] for f in sinoc]))))
for f in sinoc[:TOPE]:
    pon(f[2], '- ' + f[1])
if len(sinoc) > TOPE:
    pon('', '- y %s facturas mas' % (len(sinoc) - TOPE))
pon('', '- Aparte, facturas de servicios y gastos sin orden (luz, fletes, honorarios...): %s por %s (no llevan orden)' % (gast_n, plata_txt(gast_v)))

# ---------- G) Servicios y gastos sin pedido: que se haria con cada borrador ----------
serv = []
g_si = 0
g_no = 0
g_fuera = 0
for d in AM.search([('move_type', '=', 'in_invoice'), ('state', '=', 'draft'), ('journal_id', 'in', [20, 31]), ('partner_id', '!=', False), ('company_id', '=', 1)]):
    if [l for l in d.invoice_line_ids if l.purchase_line_id] or '[Provisoria' in (d.ref or ''):
        continue
    prev = AM.search([('move_type', '=', 'in_invoice'), ('state', '=', 'posted'), ('commercial_partner_id', '=', d.commercial_partner_id.id), ('id', '!=', d.id)], order='invoice_date desc, id desc', limit=1)
    nom = d.commercial_partner_id.name
    kg = 'G:%s' % d.id
    fuera = ''
    if d.commercial_partner_id.id in PERSONAL or d.partner_id.id in PERSONAL:
        fuera = 'personal'
    elif clase_txt(nom or '') == 'impuesto':
        fuera = 'impuesto'
    var = ((d.amount_total - prev.amount_total) / prev.amount_total * 100.0) if (prev and prev.amount_total and d.amount_total > 0) else 0.0
    vtxt = '%s%.0f %%' % ('+' if var > 0 else '', var)
    if fuera:
        g_fuera += 1
        if prev and d.amount_total > 0:
            serv.append((kg, '%s por %s (la anterior %s, %s): fuera de la regla: %s' % (nom, plata_txt(d.amount_total), plata_txt(prev.amount_total), vtxt, fuera)))
        else:
            serv.append((kg, '%s por %s: fuera de la regla: %s' % (nom, plata_txt(d.amount_total), fuera)))
    elif not prev:
        g_no += 1
        serv.append((kg, '%s: proveedor nuevo, decide Sergio (%s)' % (nom, plata_txt(d.amount_total))))
    elif [l for l in prev.invoice_line_ids if l.purchase_line_id]:
        g_no += 1
        serv.append((kg, '%s: es proveedor de mercaderia, va con su orden' % nom))
    elif d.amount_total <= 0:
        g_no += 1
        serv.append((kg, '%s: borrador sin importe, falta leer el comprobante' % nom))
    elif var > 30:
        g_no += 1
        serv.append((kg, '%s vino por %s; la anterior fue %s (%s): aumento de mas de 30 %%, NO se confirma sola' % (nom, plata_txt(d.amount_total), plata_txt(prev.amount_total), vtxt)))
    else:
        g_si += 1
        serv.append((kg, '%s por %s (la anterior %s, %s): se confirmaria sola con la cuenta e impuestos de %s' % (nom, plata_txt(d.amount_total), plata_txt(prev.amount_total), vtxt, prev.name)))
pon('G', 'G) SERVICIOS Y GASTOS SIN PEDIDO, borradores de hoy (%s: %s se confirmarian solas, %s no, %s fuera de la regla; modo %s: solo informa)' % (len(serv), g_si, g_no, g_fuera, MODO_SERV))
for t in serv[:TOPE]:
    pon(t[0], '- ' + t[1])

titulo = '[Compras: las cuatro puntas' + (' · PRUEBA' if MODO != 'activo' else '') + ' ' + hoy.strftime('%d/%m') + ']'
action = {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {'title': titulo, 'message': '\n'.join(out), 'sticky': True, 'claves': claves}}

