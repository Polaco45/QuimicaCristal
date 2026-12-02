# Copia textual del código de una acción de servidor de la base.
# NO se instala ni se ejecuta desde acá: es documentación.
# id: 1901
# nombre: QC · Parte diario · Finanzas: cheques, e-cheqs propios, pagos, vencimientos y cierre de mes (solo informa)
# modelo: account.journal
# la dispara: la llaman otras acciones o se corre a mano
# última modificación en la base: 2026-12-02 18:48:39.419476 UTC
# copiada el: 2026-12-02 20:05:26 UTC
# ----------------------------------------------------------------------
# QC · Parte diario · Finanzas: cheques, e-cheqs propios, pagos, vencimientos y cierre de mes.
# Armado por el agente de Administracion el 2/12/2026 con lo que Sergio definio ese dia (15:28).
# SOLO LEE E INFORMA: no asienta, no deposita, no endosa, no paga, no crea actividades ni manda mensajes.
# La decision sobre cada cheque es SIEMPRE de Sergio: aca solo se propone.
# Lo llama el parte diario (accion 1884), que le agrega el arrastre ('sigue de ayer'); tambien se puede correr sola.
#  H) Cartera de cheques de terceros (diarios 33 y 35), con propuesta de destino: endosar / depositar / guardar.
#  I) E-cheqs propios emitidos que se debitan en los proximos 14 dias, contra el disponible (cuentas 579, 910 y 592).
#  J) Stock de e-cheqs propios emitidos pendientes (cuenta 384), con el total por semana de debito.
#  K) Pagos a proveedores y K2) personal y honorarios: facturas con saldo, vencidas y por vencer en 7 dias (sin las ya cubiertas por un e-cheq).
#  L) Vencimientos de impuestos y fijos de los proximos 7 dias (parametro qc.vencimientos: dia|concepto|quien).
#  M) Control de cierre de mes (del 1 al 7).
# Parametros: qc.cheques.modo (prueba / activo: en los dos solo propone), qc.cheques.ventana_dias (5: cuantos dias despues
# del vencimiento de la factura puede ser la fecha de pago del cheque para proponer el endoso), qc.cheques.no_endosar (ids de
# contactos a los que no se les propone endosar: Sergio y el personal), qc.vencimientos, qc.cobranza.feriados.
# Contexto para probar: qc_fin_fecha (AAAA-MM-DD), qc_fin_cierre (muestra M aunque no sea del 1 al 7),
# qc_d_linea (renglon de las cuatro puntas que le pasa el parte).
ICP = env['ir.config_parameter'].sudo()
MODO_CH = ICP.get_param('qc.cheques.modo') or 'prueba'
hoy = (datetime.datetime.now() - datetime.timedelta(hours=3)).date()
if env.context.get('qc_fin_fecha'):
    hoy = datetime.datetime.strptime(env.context.get('qc_fin_fecha'), '%Y-%m-%d').date()
fer = [x.strip() for x in (ICP.get_param('qc.cobranza.feriados') or '').split(',') if x.strip()]
VENT = int(ICP.get_param('qc.cheques.ventana_dias') or 5)
NOEND = [int(x) for x in (ICP.get_param('qc.cheques.no_endosar') or '3,75484,65374,65371,60023,81774').split(',') if x.strip().isdigit()]
AML = env['account.move.line'].sudo()
AM = env['account.move'].sudo()
CHK = env['l10n_latam.check'].sudo()
MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre']
DIAS = ['lun', 'mar', 'mie', 'jue', 'vie', 'sab', 'dom']


def plata(x):
    s = str(int(round(abs(x))))
    r = ''
    while len(s) > 3:
        r = '.' + s[-3:] + r
        s = s[:-3]
    return ('-' if x < -0.5 else '') + '$ ' + s + r


def fch(d):
    return d.strftime('%d/%m')


def es_habil(d):
    return d.weekday() < 5 and str(d) not in fer


def prox_fecha(dia):
    y = hoy.year
    m = hoy.month
    d = hoy
    for i in (0, 1):
        if m == 12:
            fin = 31
        else:
            fin = (datetime.date(y, m + 1, 1) - datetime.timedelta(days=1)).day
        d = datetime.date(y, m, min(dia, fin))
        if d >= hoy:
            return d
        m += 1
        if m == 13:
            m = 1
            y += 1
    return d


secs = []

# ---------- Disponible y e-cheqs propios ----------
saldos = {579: 0.0, 910: 0.0, 592: 0.0}
for g in AML.read_group([('account_id', 'in', [579, 910, 592]), ('parent_state', '=', 'posted')], ['balance:sum'], ['account_id']):
    saldos[g['account_id'][0]] = g['balance'] or 0.0
disp = saldos[579] + saldos[910] + saldos[592]
propios = CHK.search([('issue_state', '=', 'handed'), ('payment_method_code', '=', 'own_checks'), ('original_journal_id.company_id', '=', 1)], order='payment_date, id')
lim14 = hoy + datetime.timedelta(days=14)
corr = disp
faltas = []
pie_i = []
n_i = 0
t_i = 0.0
for c in propios:
    if c.payment_date > lim14:
        continue
    n_i += 1
    t_i += c.amount
    corr -= c.amount
    txt = '%s %s e-cheq %s a %s por %s: queda %s' % (DIAS[c.payment_date.weekday()], fch(c.payment_date), (c.name or '').lstrip('0'), c.partner_id.name or '', plata(c.amount), plata(corr))
    if c.payment_date < hoy:
        txt += ' (la fecha ya paso y sigue sin debitar)'
    if corr < 0:
        txt += ' NO ALCANZA, faltan ' + plata(-corr)
        faltas.append((c.payment_date, -corr, (c.name or '').lstrip('0')))
    pie_i.append(txt)
tit_i = 'I) E-CHEQS PROPIOS QUE SE DEBITAN HASTA EL %s (%s por %s) contra el disponible de hoy %s (Galicia %s, Brubank %s, Mercado Pago %s), sin contar otros pagos ni cobros' % (
    fch(lim14), n_i, plata(t_i), plata(disp), plata(saldos[579]), plata(saldos[910]), plata(saldos[592]))
if not pie_i:
    pie_i = ['ninguno']
elif faltas:
    pie_i.append('FALTA PLATA desde el %s: %s para cubrir todo hasta el %s' % (fch(faltas[0][0]), plata(faltas[-1][1]), fch(lim14)))
else:
    pie_i.append('alcanza con el disponible de hoy')

# ---------- H) Cartera de cheques de terceros ----------
# Criterio de endoso (Claudio, 2/12/2026): se propone endosar solo a proveedores (nunca a qc.cheques.no_endosar), contra una
# factura con saldo mayor o igual al cheque, y solo si (a) la factura ya esta vencida: sirve cualquier cheque y se elige la
# vencida mas vieja; o (b) la fecha de pago del cheque es igual o anterior al vencimiento de la factura mas
# qc.cheques.ventana_dias (5). Si no hay a quien endosar: depositar solo si hace falta para cubrir un e-cheq propio; si no, guardar.
cartera = [c for c in CHK.search([('current_journal_id', 'in', [33, 35])], order='payment_date, id') if c.payment_state not in ('draft', 'canceled', 'rejected')]
abiertas = AM.search([('move_type', '=', 'in_invoice'), ('state', '=', 'posted'), ('company_id', '=', 1), ('payment_state', 'in', ('not_paid', 'partial')), ('amount_residual', '>', 0)], order='invoice_date_due, id')
resto = {}
for b in abiertas:
    resto[b.id] = b.amount_residual
borradores = [c for c in CHK.search([('payment_method_code', '=', 'own_checks'), ('issue_state', '=', False)]) if c.payment_state == 'draft']
al_dia = [c for c in cartera if c.payment_date <= hoy]
futuros = [c for c in cartera if c.payment_date > hoy]
items_h = []
prop_partner = {}
for c in al_dia + futuros:
    cands = []
    for b in abiertas:
        if b.commercial_partner_id.id in NOEND or not b.invoice_date_due or resto[b.id] + 0.01 < c.amount:
            continue
        if b.invoice_date_due < hoy:
            cands.append((0, b.invoice_date_due, b.id))
        elif c.payment_date <= b.invoice_date_due + datetime.timedelta(days=VENT):
            cands.append((1, b.invoice_date_due, b.id))
    destino = ''
    if cands:
        elegido = sorted(cands)[0]
        b = AM.browse(elegido[2])
        cubre = 'cubre' if abs(resto[b.id] - c.amount) < 1 else 'cubre parte de'
        resto[b.id] = resto[b.id] - c.amount
        prop_partner[c.id] = b.commercial_partner_id.id
        if elegido[0] == 0:
            destino = 'endosar a %s: %s la factura %s vencida hace %s dias (saldo %s)' % (b.commercial_partner_id.name, cubre, b.name, (hoy - b.invoice_date_due).days, plata(b.amount_residual))
        else:
            destino = 'endosar a %s: %s la factura %s que vence el %s, y el cheque es del %s (saldo %s)' % (b.commercial_partner_id.name, cubre, b.name, fch(b.invoice_date_due), fch(c.payment_date), plata(b.amount_residual))
    if not destino:
        for d in borradores:
            if d.payment_date and d.amount + 0.01 >= c.amount and c.payment_date <= d.payment_date + datetime.timedelta(days=VENT):
                destino = 'endosar a %s en lugar de emitir el e-cheq en borrador %s (%s, pago %s)' % (d.partner_id.name or '', (d.name or '').lstrip('0'), plata(d.amount), fch(d.payment_date))
                break
    if not destino:
        for f in faltas:
            if f[0] >= c.payment_date:
                destino = 'depositar: hace falta para cubrir el e-cheq %s del %s' % (f[2], fch(f[0]))
                break
    if not destino:
        destino = 'guardar en cartera'
    dd = (c.payment_date - hoy).days
    if dd > 0:
        cuando = 'pago %s (faltan %s dias)' % (fch(c.payment_date), dd)
    else:
        tope = c.payment_date + datetime.timedelta(days=30)
        cuando = 'YA ESTA AL DIA desde el %s (se puede presentar hasta el %s)' % (fch(c.payment_date), fch(tope))
        if (tope - hoy).days <= 7:
            cuando += ' OJO: SE VENCE EL PLAZO'
    items_h.append(['CHQ:%s' % c.id, False, '%s %s de %s por %s, %s: %s' % ('e-cheq' if c.current_journal_id.id == 35 else 'cheque fisico', (c.name or '').lstrip('0'), c.partner_id.name or '', plata(c.amount), cuando, destino)])
tit_h = 'H) CARTERA DE CHEQUES DE TERCEROS (%s por %s; %s ya al dia). Propuesta, decide Sergio (modo %s)' % (len(cartera), plata(sum([c.amount for c in cartera])), len(al_dia), MODO_CH)
secs.append([tit_h, items_h, [], 'no hay cheques en cartera'])
secs.append([tit_i, [], pie_i, ''])

# ---------- J) Stock de e-cheqs propios pendientes ----------
semanas = {}
for c in propios:
    lunes = c.payment_date - datetime.timedelta(days=c.payment_date.weekday())
    k = str(lunes)
    if k not in semanas:
        semanas[k] = [lunes, 0.0, 0]
    semanas[k][1] += c.amount
    semanas[k][2] += 1
pie_j = []
for k in sorted(semanas.keys()):
    pie_j.append('semana del %s: %s (%s)' % (semanas[k][0].strftime('%d/%m/%Y'), plata(semanas[k][1]), semanas[k][2]))
t_j = sum([c.amount for c in propios])
ab384 = 0.0
for g in AML.read_group([('account_id', '=', 384), ('parent_state', '=', 'posted'), ('reconciled', '=', False)], ['amount_residual:sum'], ['account_id']):
    ab384 = -(g['amount_residual'] or 0.0)
if abs(ab384 - t_j) > 1:
    pie_j.append('OJO: la cuenta 384 tiene abierto %s y el listado suma %s: revisar la diferencia de %s' % (plata(ab384), plata(t_j), plata(ab384 - t_j)))
else:
    pie_j.append('coincide con la cuenta 384')
secs.append(['J) STOCK DE E-CHEQS PROPIOS EMITIDOS PENDIENTES (%s por %s). Comprometido por semana de debito, para mirar antes de emitir otro' % (len(propios), plata(t_j)), [], pie_j, ''])

# ---------- K y K2) Pagos: facturas vencidas y por vencer en 7 dias ----------
# (Claudio, 2/12/2026) Dos bloques que no se suman entre si: K proveedores de mercaderia y servicios; K2 personal y
# honorarios (los contactos de qc.cheques.no_endosar). El cheque de cartera solo se nombra en el proveedor que propone H.
lim7 = hoy + datetime.timedelta(days=7)
grupos = {}
orden = []
for b in abiertas:
    if not b.invoice_date_due or b.invoice_date_due > lim7:
        continue
    pid = b.commercial_partner_id.id
    if pid not in grupos:
        grupos[pid] = [b.commercial_partner_id.name, 0.0, 0.0, b.invoice_date_due, []]
        orden.append(pid)
    g = grupos[pid]
    if b.invoice_date_due < hoy:
        g[1] += b.amount_residual
    else:
        g[2] += b.amount_residual
    g[4].append(b.name)
for paso in (0, 1):
    items_k = []
    tv = 0.0
    tp = 0.0
    for pid in orden:
        if (pid in NOEND) != bool(paso):
            continue
        g = grupos[pid]
        tv += g[1]
        tp += g[2]
        total = g[1] + g[2]
        nombres = ', '.join(g[4][:3]) + ((' y %s mas' % (len(g[4]) - 3)) if len(g[4]) > 3 else '')
        if g[3] < hoy:
            cuando = 'la mas vieja vencio el %s (%s dias)' % (g[3].strftime('%d/%m/%Y'), (hoy - g[3]).days)
        elif g[3] == hoy:
            cuando = 'vence hoy'
        else:
            cuando = 'vence el %s' % fch(g[3])
        txt = '%s: %s en %s factura%s (%s), %s' % (g[0], plata(total), len(g[4]), '' if len(g[4]) == 1 else 's', nombres, cuando)
        if g[1] and g[2]:
            txt += ' [vencido %s, por vencer %s]' % (plata(g[1]), plata(g[2]))
        if not paso:
            mios = [c for c in cartera if prop_partner.get(c.id) == pid]
            if mios:
                txt += ' [H propone endosarle: %s]' % '; '.join(['%s por %s del %s' % ((c.name or '').lstrip('0'), plata(c.amount), fch(c.payment_date)) for c in mios])
        items_k.append(['PAG:%s' % pid, False, txt])
    if paso:
        secs.append(['K2) PERSONAL Y HONORARIOS (no se suma a K): vencido %s y por vencer hasta el %s %s (%s)' % (plata(tv), fch(lim7), plata(tp), len(items_k)), items_k, [], 'nada vencido ni por vencer en 7 dias'])
    else:
        secs.append(['K) PAGOS A PROVEEDORES de mercaderia y servicios: vencido %s y por vencer hasta el %s %s (%s proveedores; no incluye lo ya cubierto con un e-cheq emitido)' % (plata(tv), fch(lim7), plata(tp), len(items_k)), items_k, [], 'nada vencido ni por vencer en 7 dias'])

# ---------- L) Vencimientos de impuestos y fijos ----------
venc = []
for row in (ICP.get_param('qc.vencimientos') or '').split('\n'):
    kv = [x.strip() for x in row.split('|')]
    if len(kv) >= 2 and kv[0].isdigit() and 1 <= int(kv[0]) <= 31:
        d = prox_fecha(int(kv[0]))
        if (d - hoy).days <= 7:
            venc.append((d, kv[1], kv[2] if len(kv) > 2 else ''))
pie_l = []
for v in sorted(venc):
    pie_l.append('%s %s %s%s%s' % (DIAS[v[0].weekday()], fch(v[0]), v[1], (' (' + v[2] + ')') if v[2] else '', '' if es_habil(v[0]) else ' [cae en dia no habil]'))
d1 = datetime.date(hoy.year, hoy.month, 1)
while not es_habil(d1):
    d1 = d1 + datetime.timedelta(days=1)
fin_ant = datetime.date(hoy.year, hoy.month, 1) - datetime.timedelta(days=1)
ini_ant = datetime.date(fin_ant.year, fin_ant.month, 1)
mes_ant = MESES[fin_ant.month - 1]
if d1 <= hoy and hoy.day <= 7:
    # Facturas C de Joaquin (65374) y Guillermo (65371) y compra X de Adrian (60023) por el mes anterior.
    faltan = []
    for par in ((65374, 'factura C de Joaquin'), (65371, 'factura C de Guillermo'), (60023, 'compra X de Adrian')):
        if not AM.search_count([('move_type', '=', 'in_invoice'), ('state', '!=', 'cancel'), ('commercial_partner_id', '=', par[0]), ('invoice_date', '>=', ini_ant + datetime.timedelta(days=24)), ('invoice_date', '<=', hoy)]):
            faltan.append(par[1])
    if faltan:
        pie_l.append('RECORDATORIO (Sergio abre ARCA): de %s falta cargar %s' % (mes_ant, ', '.join(faltan)))
    elif hoy == d1:
        pie_l.append('Recordatorio del primer dia habil: las facturas C de Joaquin y Guillermo y la compra X de Adrian de %s ya estan cargadas' % mes_ant)
if hoy.day <= 7:
    pie_l.append('RECORDATORIO del 1 al 7 (Sergio abre ARCA): cierre e impuestos de %s' % mes_ant)
secs.append(['L) VENCIMIENTOS DE IMPUESTOS Y FIJOS hasta el %s' % fch(lim7), [], pie_l or ['ninguno en los proximos 7 dias'], ''])

# ---------- M) Control de cierre de mes (del 1 al 7) ----------
if hoy.day <= 7 or env.context.get('qc_fin_cierre'):
    items_m = []
    ABSL = env['account.bank.statement.line'].sudo()
    for j in env['account.journal'].sudo().browse([24, 53, 30, 28, 25]):
        ls = ABSL.search([('journal_id', '=', j.id), ('is_reconciled', '=', False), ('date', '<=', fin_ant)])
        if ls:
            items_m.append(['CIE:B%s' % j.id, False, '%s: %s renglones sin conciliar hasta el %s por %s (el mas viejo del %s)' % (j.name, len(ls), fch(fin_ant), plata(sum([abs(x.amount) for x in ls])), min(ls.mapped('date')).strftime('%d/%m/%Y'))])
    provs = env['x_cobro_provisorio'].sudo().search([('x_estado', 'in', ('enviado', 'borrador'))])
    if provs:
        items_m.append(['CIE:PROV', False, 'Recibos provisorios abiertos: %s por %s (%s por validar, %s sin enviar)' % (len(provs), plata(sum(provs.mapped('x_total'))), len([p for p in provs if p.x_estado == 'enviado']), len([p for p in provs if p.x_estado == 'borrador']))])
    d_linea = env.context.get('qc_d_linea') or ''
    if d_linea:
        items_m.append(['CIE:C4', False, 'Compras, las cuatro puntas: ' + d_linea[2:].strip()])
    borr = AM.search([('move_type', 'in', ('in_invoice', 'in_refund')), ('state', '=', 'draft'), ('company_id', '=', 1), '|', ('invoice_date', '<=', fin_ant), '&', ('invoice_date', '=', False), ('create_date', '<', datetime.datetime.combine(fin_ant + datetime.timedelta(days=1), datetime.time(3, 0)))])
    if borr:
        items_m.append(['CIE:BORR', False, 'Facturas de proveedor en borrador de %s o anteriores: %s por %s' % (mes_ant, len(borr), plata(sum(borr.mapped('amount_total'))))])
    secs.append(['M) CONTROL DE CIERRE DE %s (%s cosas abiertas)' % (mes_ant.upper(), len(items_m)), items_m, [], 'todo cerrado'])

out = []
for s in secs:
    out.append(s[0])
    for it in s[1]:
        out.append('- ' + it[2])
    if not s[1] and s[3]:
        out.append('- ' + s[3])
    for p in s[2]:
        out.append('- ' + p)
titulo = '[Finanzas: cheques, pagos y vencimientos ' + hoy.strftime('%d/%m') + ']'
action = {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {'title': titulo, 'message': '\n'.join(out), 'sticky': True, 'qc_secciones': secs}}

