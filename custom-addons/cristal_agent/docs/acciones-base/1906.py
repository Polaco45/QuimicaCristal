# Copia textual del código de una acción de servidor de la base.
# NO se instala ni se ejecuta desde acá: es documentación.
# id: 1906
# nombre: QC · Parte diario · Compra X automática de pagos sin comprobante y confirmación de servicios sin pedido
# modelo: account.journal
# la dispara: la llama la acción 1884 (parte diario, cron 252)
# última modificación en la base: 2026-12-02 21:58:21 UTC
# copiada el: 2026-12-02 21:59:30 UTC (con el freno de anticipos y pagos de órdenes de compra)
# ----------------------------------------------------------------------
# QC · Parte diario · Compra X automatica de pagos sin comprobante (E2) y confirmacion de servicios sin pedido (G2).
# Armado por el agente de Administracion el 2/12/2026 (Sergio, 18:25: 'la tiene que crear sola'; reglas del 2/12 10:16 y 10:17).
# Lo llama el parte diario (accion 1884) despues de la accion 1897 y trabaja SOLO sobre lo que la 1897 ya clasifico:
#  E2) Renglones de la seccion E (claves E:P<pago> y E:B<renglon de banco>), que son los 'pagos sueltos' (no lo de 'Aparte').
#      Con 3 dias habiles o mas sin comprobante: primero busca la factura fiscal en todo lo que ya esta en Odoo de ese
#      proveedor (cualquier diario de compras, borrador o confirmada con saldo, importe con pocos pesos de diferencia,
#      fecha cercana). Una sola, confirmada y abierta: imputa el pago a esa factura. Mas de una o en borrador: 'hay
#      factura posible' y NO crea nada. Si no hay ninguna y el contacto tiene antecedente claro (al menos
#      qc.pagosueltos.antecedentes_min compras X anteriores, 1 desde el 2/12/2026 22:00, y el 80 % o mas de las ultimas
#      6 enteras a UNA misma cuenta),
#      crea la compra X en el diario Compras X (31) por el saldo sin imputar del pago, con la fecha del pago, sin IVA,
#      la confirma y la concilia con el pago (el pago ya existe: no se crea ningun pago ni sale plata).
#      Sin contacto, contacto generico, sin antecedente o antecedente repartido: no crea nada y lo deja con el motivo.
#      Freno (2/12/2026 noche, por el caso ABA Color): NO imputa ni crea y lo deja para Sergio como 'parece anticipo o
#      pago de una orden de compra' si el contacto tiene ordenes de compra confirmadas en los ultimos 12 meses, si el
#      texto o la referencia del pago nombra una orden (P0xxxx), una proforma o un e-cheq/cheque, o si la cuenta del
#      antecedente no es de gasto (nunca una de activo o pasivo como 'Mercaderia en transito').
#  G2) Borradores que la seccion G marco 'se confirmaria sola': los confirma (action_post) y deja nota. No paga ni imputa.
#      No toca los que tienen la marca [Agente: confirmar] (esos los confirma la automatizacion 71).
#      Regla de Sergio (2/12/2026 22:00): 'se confirman solas; me saltan las que vienen con un importe MUY DISTINTO al mes
#      anterior o son de un proveedor nuevo'. Por eso ademas NO confirma: variacion de mas de qc.servicios.variacion_pct
#      (30) para arriba O para abajo contra la ultima confirmada de ese proveedor de los ultimos qc.servicios.dias_anterior
#      (90) dias (sin ninguna en ese plazo = proveedor nuevo); fletes de Cuarto de Milla y lo que va por costo en destino
#      (regla 70); contactos provisorios o 'a identificar'; borradores incompletos (sin numero, fecha, total, renglones
#      con cuenta o, en factura A de responsable inscripto, sin impuestos). No copia cuenta ni impuestos de la anterior.
#      E2 lista ademas las compras X automaticas vigentes de los ultimos 60 dias, para reemplazarlas en el cruce de ARCA.
#      Devuelve en params.qc_resueltos las claves (E:..., G:...) de lo que resolvio hoy, para que el parte no las repita.
# Modos: qc.pagosueltos.modo y qc.servicios.modo ('prueba' informa lo que haria / 'activo' lo hace). Con el contexto
# qc_x_solo_informa nunca escribe (lo usa el parte cuando corre en solo texto). Otros parametros:
# qc.pagosueltos.tolerancia_pct (3: diferencia de importe para tomar una factura como posible; minimo $ 500) y
# qc.pagosueltos.genericos (ids de contactos genericos a los que nunca se les crea la compra X).
# qc.pagosueltos.dias_factura (45: dias de diferencia entre el pago y la factura) y qc.arca.ultimo_cruce (AAAA-MM-DD,
# fecha del ultimo cruce de Mis Comprobantes recibidos de ARCA; vacio = nunca: ninguna compra X se crea sola).
# Toda compra X creada sola lleva la referencia '[Compra X automática] pago ...' y una nota: asi se la encuentra para
# reemplazarla por la factura fiscal cuando aparezca en ARCA.
# No borra nada, no manda mensajes, no crea actividades.
ICP = env['ir.config_parameter'].sudo()
SOLO = bool(env.context.get('qc_x_solo_informa'))
MODO_X = 'prueba' if SOLO else (ICP.get_param('qc.pagosueltos.modo') or 'prueba')
MODO_S = 'prueba' if SOLO else (ICP.get_param('qc.servicios.modo') or 'prueba')
TOL_PCT = float(ICP.get_param('qc.pagosueltos.tolerancia_pct') or 3)
IMP_MAX = float(ICP.get_param('qc.pagosueltos.imputa_dif_max') or 100)
ANT_MIN = max(1, int(ICP.get_param('qc.pagosueltos.antecedentes_min') or 1))
VAR_S = float(ICP.get_param('qc.servicios.variacion_pct') or 30)
DIAS_S = int(ICP.get_param('qc.servicios.dias_anterior') or 90)
EXCL_S = [int(x) for x in (ICP.get_param('qc.servicios.excluidos') or '').split(',') if x.strip().isdigit()]
PROVIS = ('a confirmar', 'a identificar', 'provisorio', 'varios')
DIAS_F = int(ICP.get_param('qc.pagosueltos.dias_factura') or 45)
ARCA_CRUCE = (ICP.get_param('qc.arca.ultimo_cruce') or '').strip()
GENERICOS = [int(x) for x in (ICP.get_param('qc.pagosueltos.genericos') or '1,83065').split(',') if x.strip().isdigit()]
hoy = (datetime.datetime.now() - datetime.timedelta(hours=3)).date()
fer = [x.strip() for x in (ICP.get_param('qc.cobranza.feriados') or '').split(',') if x.strip()]
AM = env['account.move'].sudo()
lineas = env.context.get('qc_c4_lineas')
claves = env.context.get('qc_c4_claves')
if not claves:
    r4 = env['ir.actions.server'].sudo().browse(1897).with_context(qc_c4_sin_memoria=1, qc_parte_sin_memoria=1).run()
    lineas = r4['params']['message'].split('\n')
    claves = r4['params'].get('claves') or []


def plata(x):
    s = str(int(round(abs(x))))
    r = ''
    while len(s) > 3:
        r = '.' + s[-3:] + r
        s = s[:-3]
    return ('-' if x < -0.5 else '') + '$ ' + s + r


def habiles(d):
    n = 0
    x = d
    while x < hoy:
        x = x + datetime.timedelta(days=1)
        if x.weekday() < 5 and str(x) not in fer:
            n += 1
    return n


def orden_en(t):
    t = t or ''
    n = len(t)
    for a in range(n):
        if t[a] in 'Pp' and (a == 0 or not t[a - 1].isalnum()):
            b = a + 1
            while b < n and t[b].isdigit():
                b += 1
            if b - a - 1 >= 4:
                return t[a:b]
    return ''


# ---------- E2) Compra X automatica ----------
items_x = []
creadas = []
esperan = []
resueltos = []
for i in range(len(claves)):
    k = claves[i] or ''
    if not (k.startswith('E:P') or k.startswith('E:B')) or not k[3:].isdigit():
        continue
    if k.startswith('E:P'):
        org = env['account.payment'].sudo().browse(int(k[3:]))
        if not org.exists():
            continue
        mov = org.move_id
        nombre = org.name or mov.name or ''
        texto = org.memo or ''
        otra_moneda = org.currency_id != org.company_id.currency_id
        importe = abs(org.amount_company_currency_signed)
    else:
        org = env['account.bank.statement.line'].sudo().browse(int(k[3:]))
        if not org.exists():
            continue
        mov = org.move_id
        nombre = mov.name or ''
        texto = org.payment_ref or ''
        otra_moneda = bool(org.foreign_currency_id)
        importe = abs(org.amount)
    fecha = org.date
    socio = org.partner_id.commercial_partner_id
    ab_ids = [l.id for l in mov.line_ids if l.account_id.account_type == 'liability_payable' and not l.reconciled and l.amount_residual > 0]
    abiertas = env['account.move.line'].sudo().browse(ab_ids)
    monto = round(sum(abiertas.mapped('amount_residual')), 2)
    eti = '%s %s, %s por %s' % (fecha.strftime('%d/%m'), nombre, socio.name or 'sin contacto', plata(monto or importe))
    dh = habiles(fecha)
    if dh < 3:
        items_x.append([k.replace('E:', 'X:'), False, eti + ': lleva %s dias habiles, todavia se busca la factura' % dh])
        continue
    motivo = ''
    if not socio:
        motivo = 'no tiene contacto'
    elif not abiertas or monto < 1:
        motivo = 'el pago no tiene saldo a imputar en la cuenta del proveedor (esta asentado directo a otra cuenta)'
    elif socio.id in GENERICOS or [p for p in PROVIS if p in (socio.name or '').lower()]:
        motivo = 'el contacto es generico'
    elif otra_moneda:
        motivo = 'el pago es en otra moneda'
    if motivo:
        items_x.append([k.replace('E:', 'X:'), False, eti + ': NO se crea la compra X, ' + motivo + ': decide Sergio'])
        continue
    # Freno de anticipos y pagos de ordenes de compra: ni imputa ni crea, decide Sergio.
    txt_pago = ((texto or '') + ' ' + (mov.ref or '')).strip()
    txt_l = txt_pago.lower()
    pos = env['purchase.order'].sudo().search([('partner_id', 'child_of', socio.id), ('state', 'in', ('purchase', 'done')), ('date_order', '>=', str(hoy - datetime.timedelta(days=365)))], order='date_order desc', limit=4)
    freno = ''
    if orden_en(txt_pago):
        freno = 'el pago nombra la orden ' + orden_en(txt_pago).upper()
    elif 'proforma' in txt_l:
        freno = 'el pago nombra una proforma'
    elif pos:
        freno = 'el contacto tiene ordenes de compra confirmadas en los ultimos 12 meses (%s)' % ', '.join(pos.mapped('name')[:3])
    elif 'e-cheq' in txt_l or 'echeq' in txt_l or 'cheque' in txt_l:
        freno = 'el pago nombra un e-cheq o cheque de pago a proveedor'
    if freno:
        items_x.append([k.replace('E:', 'X:'), False, eti + ': NO se crea la compra X, parece anticipo o pago de una orden de compra: ' + freno + ': decide Sergio'])
        continue
    # 1) Factura fiscal posible (Sergio, 2/12/2026 18:31): todo lo que ya esta en Odoo de ese proveedor, en cualquier diario
    #    de compras, en borrador o confirmada con saldo, por importe con hasta 'tol' de diferencia y fecha a no mas de
    #    DIAS_F dias del pago; y borradores del diario 20 por ese importe aunque figuren con otro contacto.
    #    Una sola, confirmada y abierta: se imputa el pago a esa factura (no se crea nada). Mas de una, o en borrador:
    #    queda como 'hay factura posible'. Facturas abiertas del proveedor por otro importe: puede ser un pago a cuenta.
    tol = max(500.0, monto * TOL_PCT / 100.0)
    f1 = fecha - datetime.timedelta(days=DIAS_F)
    f2 = fecha + datetime.timedelta(days=DIAS_F)
    base = [('move_type', '=', 'in_invoice'), ('company_id', '=', 1)]
    cands = AM.search(base + [('state', '=', 'posted'), ('commercial_partner_id', '=', socio.id), ('payment_state', 'in', ('not_paid', 'partial')), ('amount_residual', '>=', monto - tol), ('amount_residual', '<=', monto + tol), ('invoice_date', '>=', f1), ('invoice_date', '<=', f2)])
    b_soc = AM.search(base + [('state', '=', 'draft'), ('commercial_partner_id', '=', socio.id), '|', ('invoice_date', '=', False), '&', ('invoice_date', '>=', f1), ('invoice_date', '<=', f2)])
    borr = AM.browse([c.id for c in b_soc if not c.amount_total or abs(c.amount_total - monto) <= tol])
    borr |= AM.search(base + [('state', '=', 'draft'), ('journal_id', '=', 20), ('amount_total', '>=', monto - tol), ('amount_total', '<=', monto + tol)])
    # Imputa sola solo si es una unica factura confirmada y la diferencia es de pocos pesos (qc.pagosueltos.imputa_dif_max, $ 100).
    if len(cands) == 1 and not borr and abs(cands.amount_residual - monto) <= IMP_MAX:
        c_ids = [l.id for l in cands.line_ids if l.account_id.account_type == 'liability_payable' and not l.reconciled]
        c_accs = [l.account_id.id for l in cands.line_ids if l.id in c_ids]
        p_ids = [l.id for l in abiertas if l.account_id.id in c_accs]
        dif = round(cands.amount_residual - monto, 2)
        txt = 'el pago a la factura %s del %s (saldo %s%s)' % (cands.name, cands.invoice_date.strftime('%d/%m'), plata(cands.amount_residual), (', diferencia %s' % plata(dif)) if abs(dif) >= 0.01 else '')
        if not c_ids or len(p_ids) != len(abiertas):
            items_x.append([k.replace('E:', 'X:'), False, eti + ': NO se crea la compra X, hay factura posible: ' + cands.name + ' (no se pudo imputar sola: otra cuenta)'])
        elif MODO_X != 'activo':
            items_x.append([k.replace('E:', 'X:'), False, eti + ': NO hace falta compra X, se IMPUTARIA ' + txt])
        else:
            sp = env.cr.savepoint()
            try:
                env['account.move.line'].sudo().browse(c_ids + p_ids).reconcile()
                cands.message_post(body='[Pago sin comprobante] El parte diario imputó solo el pago %s a esta factura: mismo proveedor, importe con %s de diferencia y fecha cercana.' % (nombre, plata(dif)))
                sp.close(rollback=False)
                resueltos.append(k)
                creadas.append(eti + ': IMPUTADO ' + txt + ('; quedo un saldo de %s para revisar' % plata(dif) if abs(dif) >= 0.01 else ''))
            except Exception as e:
                sp.close(rollback=True)
                items_x.append([k.replace('E:', 'X:'), False, eti + ': no se pudo imputar ' + txt + ' (' + str(e)[:120] + '): decide Sergio'])
        continue
    if cands or borr:
        det = ['%s%s por %s' % (c.name if c.state == 'posted' else ('borrador %s del diario %s' % (c.id, c.journal_id.name)), (' de ' + c.commercial_partner_id.name) if c.commercial_partner_id and c.commercial_partner_id != socio else '', plata(c.amount_residual if c.state == 'posted' else c.amount_total)) for c in (cands | borr)[:4]]
        items_x.append([k.replace('E:', 'X:'), False, eti + ': NO se crea la compra X, hay factura posible: ' + '; '.join(det) + ((' y %s mas' % (len(cands | borr) - 4)) if len(cands | borr) > 4 else '')])
        continue
    otras = AM.search(base + [('state', '=', 'posted'), ('commercial_partner_id', '=', socio.id), ('payment_state', 'in', ('not_paid', 'partial')), ('amount_residual', '>', 0)])
    if otras:
        items_x.append([k.replace('E:', 'X:'), False, eti + ': NO se crea la compra X, el proveedor tiene %s factura(s) abierta(s) por otro importe (%s en total): puede ser un pago a cuenta, decide Sergio' % (len(otras), plata(sum(otras.mapped('amount_residual'))))])
        continue
    # 2) Antecedente: compras X anteriores del mismo contacto
    prevs = [b for b in AM.search([('move_type', '=', 'in_invoice'), ('state', '=', 'posted'), ('journal_id', '=', 31), ('commercial_partner_id', '=', socio.id)], order='invoice_date desc, id desc', limit=8) if 'provisoria' not in (b.ref or '').lower()][:6]
    cuentas = {}
    ejemplo = {}
    for b in prevs:
        ls = [l for l in b.invoice_line_ids if l.display_type == 'product']
        accs = []
        for l in ls:
            if l.account_id.id not in accs:
                accs.append(l.account_id.id)
        if len(accs) == 1:
            cuentas[accs[0]] = cuentas.get(accs[0], 0) + 1
            if accs[0] not in ejemplo:
                ejemplo[accs[0]] = ls[0]
    mejor = 0
    cta_id = 0
    for c in cuentas:
        if cuentas[c] > mejor:
            mejor = cuentas[c]
            cta_id = c
    if len(prevs) < ANT_MIN or mejor < 1 or mejor < 0.8 * len(prevs):
        if len(prevs) < ANT_MIN:
            motivo = 'sin antecedente (%s compras X anteriores de ese contacto)' % len(prevs)
        else:
            motivo = 'el antecedente esta repartido (%s de las ultimas %s compras X van enteras a una misma cuenta)' % (mejor, len(prevs))
        items_x.append([k.replace('E:', 'X:'), False, eti + ': NO se crea la compra X, ' + motivo + ': decide Sergio'])
        continue
    cta = env['account.account'].sudo().browse(cta_id)
    if not (cta.account_type or '').startswith('expense'):
        items_x.append([k.replace('E:', 'X:'), False, eti + ': NO se crea la compra X, parece anticipo o pago de una orden de compra: el antecedente va a %s %s, que no es una cuenta de gasto: decide Sergio' % (cta.code, cta.name)])
        continue
    base_txt = eti + ': compra X a %s %s (%s de las ultimas %s compras X de ese contacto)' % (cta.code, cta.name, mejor, len(prevs))
    # 3) (Sergio, 2/12/2026 18:40) ARCA solo se cruza cuando Sergio abre la sesion. La compra X se crea recien si el ultimo
    #    cruce (qc.arca.ultimo_cruce, AAAA-MM-DD, lo actualiza la conciliacion) es posterior al tercer dia habil desde el
    #    pago: ya se miro ARCA despues de darle tiempo al proveedor y la factura no estaba. Si no, espera.
    dia3 = fecha
    qc_n = 0
    while qc_n < 3:
        dia3 = dia3 + datetime.timedelta(days=1)
        if dia3.weekday() < 5 and str(dia3) not in fer:
            qc_n += 1
    if not ARCA_CRUCE or ARCA_CRUCE <= str(dia3):
        esperan.append((fecha, monto))
        continue
    if MODO_X != 'activo':
        items_x.append([k.replace('E:', 'X:'), False, base_txt.replace(': compra X a', ': CREARIA la compra X a')])
        continue
    sp = env.cr.savepoint()
    try:
        bill = AM.create({'move_type': 'in_invoice', 'journal_id': 31, 'partner_id': abiertas[0].partner_id.id or socio.id, 'invoice_date': fecha, 'date': fecha,
                          'ref': '[Compra X automática] pago ' + nombre,
                          'invoice_line_ids': [(0, 0, {'name': ('Compra X automática por el pago %s %s' % (nombre, texto)).strip()[:200], 'account_id': cta_id, 'quantity': 1, 'price_unit': monto,
                                                      'tax_ids': [(6, 0, [t.id for t in ejemplo[cta_id].tax_ids if not t.amount])]})]})
        bill.action_post()
        b_ids = [l.id for l in bill.line_ids if l.account_id.account_type == 'liability_payable' and not l.reconciled]
        b_accs = [l.account_id.id for l in bill.line_ids if l.id in b_ids]
        p_ids = [l.id for l in abiertas if l.account_id.id in b_accs]
        if abs(bill.amount_total - monto) > 0.01 or not b_ids or len(p_ids) != len(abiertas):
            raise UserError('la compra X no cerro igual que el pago (total %s contra %s)' % (bill.amount_total, monto))
        env['account.move.line'].sudo().browse(b_ids + p_ids).reconcile()
        bill.message_post(body='[Compra X automática] Creada sola por el parte diario: el pago %s llevaba %s días hábiles sin comprobante. Cuenta %s %s, por el antecedente de las compras X anteriores de este contacto. Quedó conciliada con ese pago; no se creó ningún pago nuevo.' % (nombre, dh, cta.code, cta.name))
        sp.close(rollback=False)
        resueltos.append(k)
        creadas.append(base_txt.replace(': compra X a', ': CREADA la compra X ' + (bill.name or '') + ' a'))
    except Exception as e:
        sp.close(rollback=True)
        items_x.append([k.replace('E:', 'X:'), False, eti + ': no se pudo crear la compra X (' + str(e)[:160] + '): decide Sergio'])
pie_x = [('hecho hoy: ' + c) for c in creadas]
if esperan:
    pie_x.append('esperan cruce con ARCA: %s pagos por %s (el mas viejo del %s; ultimo cruce cargado: %s). Hace falta que Sergio abra ARCA' % (len(esperan), plata(sum([e[1] for e in esperan])), min([e[0] for e in esperan]).strftime('%d/%m'), ARCA_CRUCE or 'ninguno'))
# Compras X automaticas vigentes de los ultimos 60 dias: a la vista para reemplazarlas por la factura fiscal en el cruce de ARCA.
vig = AM.search([('move_type', '=', 'in_invoice'), ('state', '=', 'posted'), ('journal_id', '=', 31), ('company_id', '=', 1), ('ref', '=like', '[Compra X automática]%'), ('create_date', '>=', str(hoy - datetime.timedelta(days=60)))], order='invoice_date, id')
if vig:
    pie_x.append('compras X automaticas vigentes de los ultimos 60 dias (%s por %s), para reemplazar por la factura fiscal en el cruce de ARCA: %s' % (len(vig), plata(sum(vig.mapped('amount_total'))), '; '.join(['%s del %s, %s, %s' % (v.name, v.invoice_date.strftime('%d/%m'), v.commercial_partner_id.name, plata(v.amount_total)) for v in vig[:15]]) + ((' y %s mas' % (len(vig) - 15)) if len(vig) > 15 else '')))
secs = [['E2) COMPRA X AUTOMATICA de los pagos sin comprobante (modo %s; hechas hoy: %s; esperan cruce con ARCA: %s; compras X automaticas vigentes: %s)' % (MODO_X, len(creadas), len(esperan), len(vig)), items_x, pie_x, 'ningun pago suelto para tratar']]

# ---------- G2) Confirmacion de servicios y gastos sin pedido ----------
items_s = []
hechas = []
for i in range(len(claves)):
    k = claves[i] or ''
    if not k.startswith('G:') or not k[2:].isdigit() or 'se confirmaria sola' not in (lineas[i] or ''):
        continue
    d = AM.browse(int(k[2:]))
    if not d.exists() or d.state != 'draft':
        continue
    cp = d.commercial_partner_id
    desde = str(hoy - datetime.timedelta(days=DIAS_S))
    prev = AM.search([('move_type', '=', 'in_invoice'), ('state', '=', 'posted'), ('commercial_partner_id', '=', cp.id), ('id', '!=', d.id), ('invoice_date', '>=', desde)], order='invoice_date desc, id desc', limit=1)
    var = ((d.amount_total - prev.amount_total) / prev.amount_total * 100.0) if (prev and prev.amount_total) else 0.0
    vtxt = '%s%.0f %%' % ('+' if var > 0 else '', var)
    if prev:
        eti = '%s por %s (la anterior %s, %s)' % (cp.name, plata(d.amount_total), plata(prev.amount_total), vtxt)
    else:
        eti = '%s por %s' % (cp.name, plata(d.amount_total))
    ks = k.replace('G:', 'S:')
    if '[Agente: confirmar]' in (d.narration or ''):
        items_s.append([ks, False, eti + ': tiene la marca [Agente: confirmar], la confirma la automatizacion 71: no se toca'])
        continue
    nom_l = (cp.name or '').lower()
    ls = [l for l in d.invoice_line_ids if l.display_type == 'product']
    costo_destino = (d.ref or '').startswith('Flete SM/IN/')
    if 'landed_cost_ok' in env['product.product']._fields and [l for l in ls if l.product_id and l.product_id.landed_cost_ok]:
        costo_destino = True
    motivo = ''
    if 'cuarto de milla' in nom_l or costo_destino:
        motivo = 'es flete o va por costo en destino, tiene su propio circuito'
    elif cp.id in EXCL_S or d.partner_id.id in EXCL_S:
        motivo = 'el contacto esta excluido (qc.servicios.excluidos)'
    elif cp.id in GENERICOS or [p for p in PROVIS if p in nom_l]:
        motivo = 'el contacto es provisorio o a identificar'
    elif not prev:
        motivo = 'proveedor nuevo (sin factura confirmada en los ultimos %s dias)' % DIAS_S
    elif [l for l in prev.invoice_line_ids if l.purchase_line_id]:
        motivo = 'es proveedor de mercaderia, va con su orden'
    elif not prev.amount_total or abs(var) > VAR_S:
        motivo = 'importe muy distinto al anterior (%s, mas de %.0f %%)' % (vtxt, VAR_S)
    else:
        falta = []
        if d.journal_id.l10n_latam_use_documents and not d.l10n_latam_document_number:
            falta.append('numero de comprobante')
        if not d.invoice_date:
            falta.append('fecha')
        if d.amount_total <= 0:
            falta.append('total')
        if not ls or [l for l in ls if not l.account_id]:
            falta.append('renglones con cuenta')
        letra = d.l10n_latam_document_type_id.l10n_ar_letter or ''
        if letra == 'A' and cp.l10n_ar_afip_responsibility_type_id.code == '1' and not [l for l in ls if l.tax_ids]:
            falta.append('impuestos (factura A de responsable inscripto)')
        if falta:
            items_s.append([ks, False, eti + ': incompleta, no se confirma (falta ' + ', '.join(falta) + '): decide Sergio'])
            continue
    if motivo:
        items_s.append([ks, False, eti + ': NO se confirma sola, ' + motivo + ': decide Sergio'])
        continue
    if MODO_S != 'activo':
        items_s.append([ks, False, eti + ': se CONFIRMARIA sola'])
        continue
    sp = env.cr.savepoint()
    try:
        d.action_post()
        d.message_post(body='[Servicios sin pedido] confirmada sola: mismo proveedor, variación %s contra la anterior (%s).' % (vtxt, prev.name))
        sp.close(rollback=False)
        resueltos.append(k)
        hechas.append(eti + ': CONFIRMADA sola como ' + (d.name or ''))
    except Exception as e:
        sp.close(rollback=True)
        items_s.append([ks, False, eti + ': no se pudo confirmar (' + str(e)[:160] + '): decide Sergio'])
secs.append(['G2) SERVICIOS SIN PEDIDO, confirmacion automatica (modo %s; confirmadas hoy: %s)' % (MODO_S, len(hechas)), items_s, [('confirmada hoy: ' + c) for c in hechas], 'ninguna para confirmar'])

out = []
for s in secs:
    out.append(s[0])
    for it in s[1]:
        out.append('- ' + it[2])
    if not s[1] and not s[2]:
        out.append('- ' + s[3])
    for p in s[2]:
        out.append('- ' + p)
action = {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {'title': '[Compra X automatica y servicios sin pedido ' + hoy.strftime('%d/%m') + ']', 'message': '\n'.join(out), 'sticky': True, 'qc_secciones': secs, 'qc_resueltos': resueltos}}

