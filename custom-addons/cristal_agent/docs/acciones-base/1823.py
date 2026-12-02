# Copia textual del código de una acción de servidor de la base.
# NO se instala ni se ejecuta desde acá: es documentación.
# id: 1823
# nombre: Química Cristal: conciliación automática de bancos (cobros Galicia y Brubank, liquidaciones MP, depósitos de efectivo)
# modelo: account.move
# la dispara: cron 238, cada 12 hours, próxima corrida 2026-12-03 03:40:00 UTC, activo
# última modificación en la base: 2026-12-02 12:37:57.917506 UTC
# copiada el: 2026-12-02 20:05:26 UTC
# ----------------------------------------------------------------------
# Quimica Cristal: conciliacion automatica de bancos. Creada por Claudio el 25/11/2026 (cobros del Galicia) a pedido de Sergio.
# Ampliada el 2/12/2026 (decisiones de Sergio del 27/11) con: cobros del Brubank, identificacion por CUIT, liquidaciones de
# Mercado Pago contra el punto de venta y depositos de efectivo contra la salida que carga Guillermo en la Caja Sucursal. Cada parte tiene su propio modo:
#   qc.cobros.modo          cobros del Galicia (diario 24)              'activo' carga y concilia / 'prueba' solo informa
#   qc.cobros.brubank.modo  cobros del Brubank (diario 53)
#   qc.cobros.cuit.modo     identificar al cliente por el CUIT que trae el banco (si no hay antecedente)
#   qc.mp.modo              liquidaciones de Mercado Pago (diario 30) contra las lineas 922/923/924 del punto de venta
#   qc.deposito.modo        depositos de efectivo (Dep.efvo) contra la salida de la Caja Sucursal (diario 28) por 588
# Otros: qc.cobros.antecedentes (NOMBRE=id del cliente), qc.cobros.solo_linea (id de un renglon, para probar),
# qc.mp.tasas (costo total de MP en % del bruto, separados por coma). Contexto: qc_prueba (todo en prueba), qc_dias.
# Regla: nunca banco contra factura. Factura -> recibo imputado -> banco conciliado contra el recibo (582).
# Las transferencias de mostrador (recibos en 582/921/990) se buscan sin importar a que banco entraron.
ICP = env['ir.config_parameter'].sudo()
FORZAR_PRUEBA = bool(env.context.get('qc_prueba'))
DIAS = int(env.context.get('qc_dias') or 30)
SOLO = (ICP.get_param('qc.cobros.solo_linea') or '').strip()
def_modo = 'prueba'
MODO_CUIT = 'prueba' if FORZAR_PRUEBA else (ICP.get_param('qc.cobros.cuit.modo') or def_modo)
MODO_MP = 'prueba' if FORZAR_PRUEBA else (ICP.get_param('qc.mp.modo') or def_modo)
MODO_DEP = 'prueba' if FORZAR_PRUEBA else (ICP.get_param('qc.deposito.modo') or def_modo)
ante = {}
raw = ICP.get_param('qc.cobros.antecedentes') or ''
for row in raw.split('\n'):
    if '=' in row:
        kv = row.split('=')
        if kv[1].strip().isdigit():
            ante[kv[0].strip()] = int(kv[1].strip())
hoy = datetime.date.today()
desde = hoy - datetime.timedelta(days=DIAS)
AML = env['account.move.line']
nuevos = False
TIPOS = ('Transferencia De Terceros', 'Credito Transferencia Coelsa', 'Servicio Pago A Proveedores', 'Transferencias Cash Proveedores')
BANCOS = [(24, 'Galicia', 'qc.cobros.modo', 'qc.cobros.ultimo_pend'), (53, 'Brubank', 'qc.cobros.brubank.modo', 'qc.cobros.ultimo_pend.53')]

# ---------- 1) Cobros de clientes (Galicia y Brubank) ----------
for jid, banco, pmodo, pult in BANCOS:
    MODO = 'prueba' if FORZAR_PRUEBA else (ICP.get_param(pmodo) or def_modo)
    hechos = []
    pend = []
    dom = [('journal_id', '=', jid), ('is_reconciled', '=', False), ('amount', '>', 0), ('date', '>=', desde)]
    if SOLO.isdigit():
        dom = [('id', '=', int(SOLO)), ('journal_id', '=', jid), ('is_reconciled', '=', False)]
    lines = env['account.bank.statement.line'].search(dom, order='date,id')
    pml = env['account.payment.method.line'].search([('journal_id', '=', jid), ('payment_type', '=', 'inbound'), ('payment_account_id', '=', 582)], limit=1)
    for l in lines:
        ref = l.payment_ref or ''
        payer = ''
        cuit = ''
        if jid == 24:
            parts = ref.split('|')
            tipo = parts[0].strip()
            if len(parts) > 1:
                payer = ' '.join(parts[1].upper().replace(',', ' ').replace('/', ' ').replace('=', ' ').split())
            if tipo not in TIPOS or not payer:
                continue
            ult = payer.split()[-1]
            if ult.isdigit() and len(ult) == 11:
                cuit = ult
        else:
            # Brubank: 'NOMBRE VAR|FAC [concepto] 20-12345678-9' o 'Proveedor - NOMBRE 30-12345678-9' (pago a proveedores del cliente)
            txt = ref.strip()
            if txt.upper().startswith('PROVEEDOR - '):
                txt = txt[12:]
            toks = txt.upper().replace(',', ' ').replace('/', ' ').replace('=', ' ').split()
            if len(toks) < 2:
                continue
            dig = ''.join([c for c in toks[-1] if c in '0123456789'])
            if len(dig) != 11:
                continue
            cuit = dig
            corte = len(toks) - 1
            for i in range(len(toks) - 1):
                if toks[i] in ('VAR', 'FAC'):
                    corte = i
                    break
            payer = ' '.join(toks[:corte]) + ' ' + cuit
        if 'CRILIM' in payer:
            continue
        if 'RAMELLO' in payer and 'SERGIO' in payer:
            continue
        amt = l.amount
        pid = ante.get(payer)
        nota_cuit = ''
        if not pid and cuit:
            socios = env['res.partner'].search([('vat', '=', cuit)])
            cps = []
            for s in socios:
                if s.commercial_partner_id.id not in cps:
                    cps.append(s.commercial_partner_id.id)
            if len(cps) == 1 and env['res.partner'].browse(cps[0]).customer_rank > 0:
                if MODO_CUIT == 'activo':
                    pid = cps[0]
                else:
                    nota_cuit = ' [PRUEBA CUIT: seria ' + (env['res.partner'].browse(cps[0]).name or '') + ']'
        aml = AML
        target = env['account.move']
        etiqueta = banco + ' ' + str(l.date) + ' $' + str(amt) + ' ' + payer
        pays = env['account.payment'].search([('payment_type', '=', 'inbound'), ('state', '=', 'in_process'), ('amount', '=', amt), ('date', '>=', l.date - datetime.timedelta(days=12)), ('date', '<=', l.date + datetime.timedelta(days=15))])
        cand = AML.search([('payment_id', 'in', pays.ids), ('account_id', 'in', [582, 921, 990]), ('reconciled', '=', False)])
        if pid and len(cand) > 1:
            cand = AML.search([('id', 'in', cand.ids), ('partner_id.commercial_partner_id', '=', pid)])
        if len(cand) == 1:
            aml = cand
            if cand.account_id.id == 582 and cand.partner_id and payer not in ante:
                ante[payer] = cand.partner_id.commercial_partner_id.id
                nuevos = True
        elif len(cand) > 1:
            pend.append(etiqueta + ': hay ' + str(len(cand)) + ' recibos cargados por ese importe' + nota_cuit)
            continue
        else:
            base = [('move_type', '=', 'out_invoice'), ('state', '=', 'posted'), ('payment_state', 'in', ('not_paid', 'partial')), ('company_id', '=', 1), ('invoice_date', '<=', l.date)]
            if pid:
                invs = env['account.move'].search(base + [('commercial_partner_id', '=', pid)], order='invoice_date_due,id')
                total = 0.0
                for i in invs:
                    total += i.amount_residual
                    if not target and abs(i.amount_residual - amt) < 0.01:
                        target = i
                if not target and invs and abs(total - amt) < 0.01:
                    target = invs
                if not target:
                    pend.append(etiqueta + ': cliente conocido (' + (env['res.partner'].browse(pid).name or '') + ') pero el importe no coincide con sus facturas')
                    continue
            else:
                invs = env['account.move'].search(base + [('amount_residual', '=', amt)])
                if len(invs) == 1:
                    target = invs
                    pid = invs.commercial_partner_id.id
                else:
                    pend.append(etiqueta + ': sin identificar (' + str(len(invs)) + ' facturas abiertas por ese importe)' + nota_cuit)
                    continue
        quien = ''
        if target:
            quien = target[0].commercial_partner_id.name + ' ' + ', '.join(target.mapped('name'))
        elif aml:
            quien = (aml.partner_id.name or '') + ' recibo ' + (aml.move_id.name or '') + ' (' + aml.account_id.code + ')'
        if MODO != 'activo':
            hechos.append('PRUEBA ' + etiqueta + ' -> ' + quien + nota_cuit)
            continue
        if target:
            wiz = env['account.payment.register'].with_context(active_model='account.move', active_ids=target.ids).create({'journal_id': jid, 'payment_date': l.date, 'amount': amt, 'payment_method_line_id': pml.id, 'group_payment': True})
            pay = wiz._create_payments()
            aml = AML.search([('payment_id', 'in', pay.ids), ('account_id', '=', 582), ('reconciled', '=', False)])
            if payer not in ante:
                ante[payer] = pid
                nuevos = True
        if len(aml) != 1:
            pend.append(etiqueta + ': recibo creado pero no se pudo conciliar (' + quien + ')')
            continue
        w = env['bank.rec.widget'].with_context(default_st_line_id=l.id).new({})
        w._action_add_new_amls(aml, allow_partial=False)
        if w.state == 'valid':
            w._action_validate()
            hechos.append(etiqueta + ' -> ' + quien)
        else:
            pend.append(etiqueta + ': no cerro la conciliacion (' + quien + ')')
    pend_txt = ' || '.join(pend)
    if hechos or pend_txt != (ICP.get_param(pult) or ''):
        body = '[Cobros ' + banco + ' automatico, modo ' + MODO + '] Conciliados: ' + (' || '.join(hechos) or 'ninguno') + ' ### Sin resolver: ' + (pend_txt or 'nada')
        env['account.journal'].browse(jid).message_post(body=body)
        if not FORZAR_PRUEBA:
            ICP.set_param(pult, pend_txt)
if nuevos and not FORZAR_PRUEBA:
    rows = []
    for k in ante:
        rows.append(k + '=' + str(ante[k]))
    ICP.set_param('qc.cobros.antecedentes', '\n'.join(rows))

# ---------- 2) Liquidaciones de Mercado Pago (diario 30) ----------
# Cada 'Liquidacion de dinero' es el neto de un cobro con tarjeta o QR del punto de venta. Se busca la linea abierta
# 922/923/924 (bruto) de los 10 dias anteriores cuyo costo (bruto - neto) coincide con una tasa conocida de MP.
# Ley 25413: 0,6 % del bruto a 494; el resto con el modelo de conciliacion 9 (comision a 596 + IVA 571).
# Mas del 10 % o mas de un candidato: queda para Claudio.
try:
    tasas = []
    for t in (ICP.get_param('qc.mp.tasas') or '4.397,5.365,8.207').split(','):
        if t.strip():
            tasas.append(float(t.strip()) / 100.0)
    mp_hechos = []
    mp_pend = []
    mp_usadas = []
    reco9 = env['account.reconcile.model'].browse(9)
    mp_lines = env['account.bank.statement.line'].search([('journal_id', '=', 30), ('is_reconciled', '=', False), ('amount', '>', 0), ('date', '>=', desde), ('payment_ref', 'ilike', 'Liquidaci')], order='date,id')
    for l in mp_lines:
        N = l.amount
        cands = AML.search([('account_id', 'in', [922, 923, 924]), ('reconciled', '=', False), ('parent_state', '=', 'posted'), ('debit', '>', 0), ('date', '>=', l.date - datetime.timedelta(days=10)), ('date', '<=', l.date)], order='date,id')
        exactos = AML
        for c in cands:
            if c.id in mp_usadas:
                continue
            B = c.amount_residual
            for r in tasas:
                if abs(B * (1 - r) - N) <= max(1.0, B * 0.0002):
                    exactos |= c
                    break
        eti = 'MP ' + str(l.date) + ' neto $' + str(N)
        if len(exactos) != 1:
            mp_pend.append(eti + ': ' + str(len(exactos)) + ' ventas del punto de venta que coinciden')
            continue
        c = exactos
        B = c.amount_residual
        imp = round(B * 0.006, 2)
        resto = round(B - N - imp, 2)
        com = round(resto / 1.21, 2)
        iva = round(resto - com, 2)
        if (B - N) > B * 0.10 or resto <= 0:
            mp_pend.append(eti + ': costo fuera de rango con ' + c.move_id.name)
            continue
        det = eti + ' <- ' + c.move_id.name + ' (' + c.account_id.code + ') bruto $' + str(B) + ': Ley 25413 $' + str(imp) + ' (494), comision $' + str(com) + ' (596) + IVA $' + str(iva) + ' (571)'
        mp_usadas.append(c.id)
        w = env['bank.rec.widget'].with_context(default_st_line_id=l.id).new({})
        w._action_add_new_amls(c, allow_partial=False)
        ab = w.line_ids.filtered(lambda x: x.flag == 'auto_balance')
        ok = False
        if len(ab) == 1:
            ab.update({'account_id': 494})
            w._line_value_changed_account_id(ab)
            ab.update({'name': 'Impuesto Ley 25413 MP', 'amount_currency': imp})
            w._line_value_changed_amount_currency(ab)
            ab2 = w.line_ids.filtered(lambda x: x.flag == 'auto_balance')
            if len(ab2) == 1:
                w._action_select_reconcile_model(reco9)
                lineas = []
                for x in w.line_ids:
                    if x.flag not in ('liquidity', 'auto_balance'):
                        lineas.append(x.account_id.code + ' ' + str(round(x.balance, 2)))
                quedan = w.line_ids.filtered(lambda x: x.flag == 'auto_balance')
                ok = (w.state == 'valid') and not quedan
                det += ' | widget: ' + ', '.join(lineas) + (' | cierra' if ok else ' | NO cierra')
        if MODO_MP != 'activo':
            mp_hechos.append('PRUEBA ' + det)
            continue
        if ok:
            w._action_validate()
            mp_hechos.append(det)
        else:
            mp_pend.append(det)
    if mp_hechos or mp_pend:
        env['account.journal'].browse(30).message_post(body='[Liquidaciones MP automatico, modo ' + MODO_MP + '] Conciliadas: ' + (' || '.join(mp_hechos) or 'ninguna') + ' ### Sin resolver: ' + (' || '.join(mp_pend) or 'nada'))
except Exception as e:
    env['account.journal'].browse(30).message_post(body='[Liquidaciones MP automatico] ERROR en esta corrida: ' + str(e)[:300])

# ---------- 3) Depositos de efectivo (Dep.efvo) contra la Caja Sucursal ----------
# Criterio de Sergio (2/12/2026 9:29): la salida de la Caja Sucursal la sigue cargando Guillermo como hoy; esta regla solo UNE.
# Para cada 'Dep.efvo' sin conciliar busca un movimiento sin conciliar de la Caja Sucursal (diario 28) por el mismo importe
# (de 5 dias antes a 1 despues) y concilia las dos puntas contra 588 Transferencia de liquidez, cruzandolas entre si.
# Si no hay salida de caja no toca la caja: queda informado como posible cobro de un cliente, para que lo busque Claudio.
dep_hechos = []
dep_pend = []
deps = env['account.bank.statement.line'].search([('journal_id', 'in', [24, 53]), ('is_reconciled', '=', False), ('amount', '>', 0), ('date', '>=', desde), ('payment_ref', 'ilike', 'efvo')], order='date,id')
for l in deps:
    X = l.amount
    eti = 'Deposito ' + l.journal_id.name + ' ' + str(l.date) + ' $' + str(X)
    salidas = env['account.bank.statement.line'].search([('journal_id', '=', 28), ('is_reconciled', '=', False), ('amount', '=', -X), ('date', '>=', l.date - datetime.timedelta(days=5)), ('date', '<=', l.date + datetime.timedelta(days=1))])
    if len(salidas) > 1:
        dep_pend.append(eti + ': hay ' + str(len(salidas)) + ' salidas de caja por ese importe')
        continue
    if not salidas:
        dep_pend.append(eti + ': deposito sin salida de caja: puede ser de un cliente')
        continue
    det = eti + ' <- salida de caja ' + str(salidas.date) + ' ' + (salidas.payment_ref or '') + ', las dos a 588'
    if MODO_DEP != 'activo':
        dep_hechos.append('PRUEBA ' + det)
        continue
    cerradas = 0
    for sl in (l, salidas):
        w = env['bank.rec.widget'].with_context(default_st_line_id=sl.id).new({})
        ab = w.line_ids.filtered(lambda x: x.flag == 'auto_balance')
        if len(ab) == 1:
            ab.update({'account_id': 588})
            w._line_value_changed_account_id(ab)
            if w.state == 'valid':
                w._action_validate()
                cerradas += 1
    if cerradas == 2:
        par = AML.search([('move_id', 'in', [l.move_id.id, salidas.move_id.id]), ('account_id', '=', 588), ('reconciled', '=', False)])
        if len(par) == 2 and abs(sum(par.mapped('balance'))) < 0.01:
            par.reconcile()
        dep_hechos.append(det)
    else:
        dep_pend.append(det + ': no cerro la conciliacion')
if dep_hechos or dep_pend:
    env['account.journal'].browse(28).message_post(body='[Depositos de efectivo automatico, modo ' + MODO_DEP + '] Hechos: ' + (' || '.join(dep_hechos) or 'ninguno') + ' ### Sin resolver: ' + (' || '.join(dep_pend) or 'nada'))

