# Copia textual del código de una acción de servidor de la base.
# NO se instala ni se ejecuta desde acá: es documentación.
# id: 1884
# nombre: QC · Parte diario de Administración (cobranza, compras, cheques, pagos, vencimientos, cierre y actividades)
# modelo: account.journal
# la dispara: cron 252, cada 1 days, próxima corrida 2026-12-03 09:30:00 UTC, activo
# última modificación en la base: 2026-12-02 21:52:12 UTC
# copiada el: 2026-12-02 21:53:53 UTC (llama a la acción 1906 y no repite en E ni en G lo que la 1906 resolvió ese día)
# ----------------------------------------------------------------------
# QC · Parte diario de Administracion. Armado por Claudio el 2/12/2026 con lo que Sergio definio el 27/11 y el 2/12/2026.
# Corre de lunes a sabado a las 10:30 (despues de la conciliacion de la manana y antes del aviso de deuda de las 11).
# Deja UNA nota en el diario Banco Galicia (24). No crea actividades ni manda mensajes en ningun modo.
#  A) Recibos provisorios de la aplicacion Cobranza que siguen 'Por validar' de dias anteriores (plata que tiene el reparto).
#  B) Entregas del dia habil anterior a clientes de Contado (o sin plazo) que siguen sin cobrar.
#  B1) Facturas de Contado impagas que esperan la decision de Sergio (plazo en la ficha o 'Cobrar ya').
#  C) Saldos chicos (hasta el minimo de cobranza del modulo) de mas de 3 meses sin compra, una vez por cliente por mes.
#  C2) Contactos cuyo stand-by ya se cumplio (vuelven a salir hasta que se saque su linea de qc.parte.standby).
#  D a G) Compras: las cuatro puntas, pagos sin comprobante, facturas sin orden y servicios sin pedido (accion 1897).
#  H a M) Finanzas: cheques, e-cheqs propios, pagos, vencimientos y cierre de mes (accion 1901).
#  N) Actividades de Odoo de Sergio vencidas o de hoy, vencidas de los demas y notificaciones sin leer de 72 horas
#     (reemplaza a la tarea de las 6:53; solo lectura).
# TEXTO PARA EL CONECTOR: ademas de la nota, el texto se guarda partido en renglones de 90 letras en el asunto de mensajes
#   sueltos (mail.message con model ir.actions.server y res_id 1884), porque el conector de Odoo corta los textos largos.
# ARRASTRE (Sergio, 2/12/2026): lo que ya salio en un parte anterior y sigue igual sale marcado '[sigue de ayer, lleva N dias]'.
#   La memoria se guarda en qc.parte.ultimo (una linea 'clave|primer dia'). Para los renglones de la accion 1897 se usan
#   las claves que devuelve (params.claves) en D, E, F y G; su B2 no lleva marca (se avisa una sola vez, con su memoria).
# STAND-BY: qc.parte.standby, una linea 'id_del_contacto|AAAA-MM-DD': hasta esa fecha sus renglones no se repiten
#   (queda un solo renglon de resumen arriba).
# MINIMO DE COBRANZA: unica fuente, cobranza_min_amount de la configuracion del modulo (cristal.agent.config).
# Parametro qc.parte.modo: 'prueba' marca la nota como PRUEBA / 'activo' la deja sin esa marca.
# Contexto para probar: qc_parte_desde (AAAA-MM-DD, primer dia de entregas a mirar), qc_parte_forzar (corre aunque sea
# feriado), qc_parte_solo_texto (devuelve el texto y NO deja nota ni guarda memoria), qc_parte_sin_memoria,
# qc_parte_fecha (AAAA-MM-DD, simula el dia), qc_parte_dias (dias de la seccion C).
ICP = env['ir.config_parameter'].sudo()
MODO = ICP.get_param('qc.parte.modo') or 'prueba'
SOLO_TEXTO = bool(env.context.get('qc_parte_solo_texto'))
SIN_MEMORIA = SOLO_TEXTO or bool(env.context.get('qc_parte_sin_memoria'))
ahora = datetime.datetime.now() - datetime.timedelta(hours=3)
hoy = ahora.date()
if env.context.get('qc_parte_fecha'):
    hoy = datetime.datetime.strptime(env.context.get('qc_parte_fecha'), '%Y-%m-%d').date()
fer = [x.strip() for x in (ICP.get_param('qc.cobranza.feriados') or '').split(',') if x.strip()]
correr = bool(env.context.get('qc_parte_forzar')) or (hoy.weekday() != 6 and str(hoy) not in fer)
texto_final = ''
if correr:
    # dia habil anterior
    ant = hoy - datetime.timedelta(days=1)
    while ant.weekday() == 6 or str(ant) in fer:
        ant = ant - datetime.timedelta(days=1)
    if env.context.get('qc_parte_desde'):
        ant = datetime.datetime.strptime(env.context.get('qc_parte_desde'), '%Y-%m-%d').date()
    ini_utc = datetime.datetime.combine(ant, datetime.time(3, 0))
    fin_utc = datetime.datetime.combine(hoy, datetime.time(3, 0))
    partes = []
    # Memoria del arrastre y stand-by
    mem = {}
    for row in (ICP.get_param('qc.parte.ultimo') or '').split('\n'):
        kv = row.split('|')
        if len(kv) == 2 and kv[0] and kv[1]:
            mem[kv[0]] = kv[1].strip()
    vistos = {}
    standby = {}
    for row in (ICP.get_param('qc.parte.standby') or '').split('\n'):
        kv = row.split('|')
        if len(kv) >= 2 and kv[0].strip().isdigit():
            standby[int(kv[0].strip())] = kv[1].strip()
    sb = {}

    def lleva(clave):
        k = clave.replace('|', ' ').replace('\n', ' ')
        desde = mem.get(k)
        vistos[k] = desde or str(hoy)
        if desde and desde < str(hoy):
            qc_n = (hoy - datetime.datetime.strptime(desde, '%Y-%m-%d').date()).days
            return ' [sigue de ayer, lleva %s dia%s]' % (qc_n, '' if qc_n == 1 else 's')
        return ''

    def letras(t):
        return ''.join([c for c in t if c.isalpha()])[:60]

    def filas_de(items):
        # items: [clave, id del contacto o False, texto]. Devuelve los renglones visibles, con la marca de arrastre.
        res = []
        for it in items:
            marca = lleva(it[0])
            if it[1] and standby.get(it[1]) and standby.get(it[1]) > str(hoy):
                sb[it[1]] = sb.get(it[1], 0) + 1
                continue
            res.append(it[2] + marca)
        return res

    # A) Provisorios sin validar
    provs = env['x_cobro_provisorio'].sudo().search([('x_estado', '=', 'enviado'), ('x_fecha', '<', fin_utc)], order='x_fecha')
    tot = 0.0
    items = []
    for p in provs:
        tot += p.x_total or 0.0
        items.append(['PROV:%s' % p.id, False, '%s %s %s $ %s (cobro %s)' % (p.x_name or '', (p.x_fecha - datetime.timedelta(hours=3)).strftime('%d/%m'), p.x_partner_id.name or '', round(p.x_total or 0.0, 2), p.x_cobrador_id.name or '')])
    filas = filas_de(items)
    partes.append('A) Recibos provisorios sin validar: ' + (str(len(provs)) + ' por $ ' + str(round(tot, 2)) + ': ' + ' | '.join(filas) if provs else 'ninguno'))
    # B) Entregado sin cobrar a clientes de Contado
    picks = env['stock.picking'].sudo().search([('picking_type_code', '=', 'outgoing'), ('state', '=', 'done'), ('date_done', '>=', ini_utc), ('date_done', '<', fin_utc), ('sale_id', '!=', False)], order='date_done')
    vistos_so = []
    items = []
    for pk in picks:
        so = pk.sale_id
        if so.id in vistos_so:
            continue
        vistos_so.append(so.id)
        cli = so.partner_id.commercial_partner_id
        if cli.id == 3 or cli.cobranza_exclude:
            continue
        plazo = so.payment_term_id or cli.property_payment_term_id
        if plazo and plazo.id != 1:
            continue
        facts = so.invoice_ids.filtered(lambda m: m.move_type == 'out_invoice' and m.state == 'posted')
        if facts:
            debe = round(sum(facts.mapped('amount_residual')), 2)
        else:
            debe = round(so.amount_total, 2)
        if debe <= 0.01:
            continue
        prov = env['x_cobro_provisorio'].sudo().search_count([('x_partner_id', 'child_of', cli.id), ('x_estado', 'in', ('enviado', 'confirmado')), ('x_fecha', '>=', ini_utc)])
        if prov:
            continue
        posible = env['account.bank.statement.line'].sudo().search_count([('journal_id', 'in', [24, 53, 30]), ('is_reconciled', '=', False), ('amount', '=', debe), ('date', '>=', ant - datetime.timedelta(days=2))])
        txt = '%s %s %s, entregado %s, debe $ %s%s%s' % (so.name, cli.name, (plazo.name if plazo else 'sin plazo'), (pk.date_done - datetime.timedelta(hours=3)).strftime('%d/%m'), debe, (' (factura ' + ', '.join(facts.mapped('name')) + ')') if facts else ' (sin factura)', ' [hay un ingreso de banco sin conciliar por ese importe]' if posible else '')
        items.append(['ENT:%s' % so.id, False, txt])
    filas = filas_de(items)
    partes.append('B) Entregado sin cobrar a clientes de Contado (' + str(len(filas)) + '): ' + (' | '.join(filas) or 'ninguno'))
    # B1) (antes B2; la B2 es ahora la de cambios de precio de la accion 1897) (Sergio, 2/12/2026 9:41) Sin actividad en Odoo: alcanza con esta nota; Claudio se lo dice a Sergio en la conciliacion.
    # Facturas de Contado (o sin plazo) impagas que siguen esperando su decision (plazo en la ficha o 'Cobrar ya').
    items = []
    for m in env['account.move'].sudo().search([('move_type', '=', 'out_invoice'), ('state', '=', 'posted'), ('company_id', '=', 1), ('payment_state', 'in', ('not_paid', 'partial')),
            ('amount_residual', '>', 0), ('invoice_payment_term_id', 'in', (False, 1)), ('x_cobrar_ya', '=', False), ('invoice_date', '<', hoy)], order='invoice_date'):
        cli = m.commercial_partner_id
        if cli.id == 3 or cli.cobranza_exclude or (cli.property_payment_term_id and cli.property_payment_term_id.id != 1):
            continue
        items.append(['CONT:%s' % m.id, cli.id, '%s %s $ %s (%s)' % (m.name, cli.name, round(m.amount_residual, 2), m.invoice_date.strftime('%d/%m'))])
    filas = filas_de(items)
    partes.append('B1) Contado sin cobrar esperando la decision de Sergio, sin avisos al cliente (' + str(len(filas)) + '): ' + (' | '.join(filas[:40]) or 'ninguno'))
    # C) (Sergio, 2/12/2026 9:35) Saldos chicos viejos: cliente que debe hasta el minimo de cobranza, con la factura
    #    abierta mas vieja de mas de 3 meses y sin ninguna compra desde entonces. Solo se listan para que decida Sergio
    #    (no se asienta nada), una sola vez por cliente por mes (memoria en qc.parte.saldos_chicos_avisados = 'AAAA-MM:id,id').
    #    El minimo sale de la configuracion del modulo de cobranza (cobranza_min_amount), unica fuente desde el 2/12/2026.
    qc_min = env['cristal.agent.config'].sudo().get_active().cobranza_min_amount or 0.0
    mes = hoy.strftime('%Y-%m')
    memc = (ICP.get_param('qc.parte.saldos_chicos_avisados') or '')
    ya_ids = []
    if memc.startswith(mes + ':'):
        ya_ids = [int(x) for x in memc[len(mes) + 1:].split(',') if x.strip().isdigit()]
    Move = env['account.move'].sudo()
    abiertas = Move.search([('move_type', '=', 'out_invoice'), ('state', '=', 'posted'), ('company_id', '=', 1), ('payment_state', 'in', ('not_paid', 'partial')), ('amount_residual', '>', 0)], order='invoice_date, id')
    por_cli = {}
    for m in abiertas:
        por_cli.setdefault(m.commercial_partner_id.id, []).append(m)
    limite = hoy - datetime.timedelta(days=int(env.context.get('qc_parte_dias') or 90))  # qc_parte_dias: solo para probar
    chicos = []
    for cid in por_cli:
        if cid in ya_ids or cid == 3:
            continue
        if standby.get(cid) and standby.get(cid) > str(hoy):
            continue
        movs = por_cli[cid]
        saldo = round(sum([m.amount_residual for m in movs]), 2)
        vieja = movs[0]
        if saldo > qc_min or not vieja.invoice_date or vieja.invoice_date > limite:
            continue
        cli = env['res.partner'].sudo().browse(cid)
        if cli.cobranza_exclude:
            continue
        if Move.search_count([('commercial_partner_id', '=', cid), ('move_type', '=', 'out_invoice'), ('state', '=', 'posted'), ('invoice_date', '>', vieja.invoice_date)]):
            continue
        chicos.append('%s $ %s (%s del %s)' % (cli.name, saldo, ', '.join([m.name for m in movs]), vieja.invoice_date.strftime('%d/%m/%Y')))
        ya_ids.append(cid)
    partes.append('C) Saldos chicos de mas de 3 meses sin compra: decide Sergio (' + str(len(chicos)) + '): ' + (' | '.join(chicos) or 'ninguno nuevo este mes'))
    if chicos and not SIN_MEMORIA:
        ICP.set_param('qc.parte.saldos_chicos_avisados', mes + ':' + ','.join([str(x) for x in ya_ids]))
    # C2) Stand-by cumplido: el contacto vuelve a salir hasta que Sergio decida y se saque su linea de qc.parte.standby.
    vuelven = []
    for pid in standby:
        if standby[pid] <= str(hoy):
            movs = por_cli.get(pid, [])
            vuelven.append(['SB:%s' % pid, False, '%s (estaba en stand-by hasta el %s): debe $ %s en %s facturas, decide Sergio' % (env['res.partner'].sudo().browse(pid).name, standby[pid], round(sum([m.amount_residual for m in movs]), 2), len(movs))])
    if vuelven:
        partes.append('C2) Volvieron del stand-by (' + str(len(vuelven)) + '): ' + ' | '.join(filas_de(vuelven)))
    # D a G) (Sergio, 2/12/2026 10:03 a 10:17) Compras: las cuatro puntas, pagos sin comprobante, facturas sin orden y servicios sin pedido.
    #    Lo arma la accion 1897, que solo lee e informa. Si falla, el parte sale igual con el aviso.
    d_linea = ''
    lns = []
    cls = []
    resueltos = []
    x_partes = []
    try:
        r4 = env['ir.actions.server'].sudo().browse(1897).with_context(qc_parte_sin_memoria=SIN_MEMORIA).run()
        lns = r4['params']['message'].split('\n')
        cls = r4['params'].get('claves') or []
        con_claves = len(cls) == len(lns)
        # E2 y G2) (Sergio, 2/12/2026 18:25 a 22:00) Compra X automatica de los pagos sin comprobante y confirmacion de los
        #    servicios sin pedido. Lo hace la accion 1906 sobre lo que acaba de listar la 1897; cada cosa tiene su llave
        #    (qc.pagosueltos.modo y qc.servicios.modo) y en solo texto nunca escribe. Lo que la 1906 resuelve hoy ya no se
        #    repite como pendiente en E ni en G. Si falla, el parte sale igual con el aviso.
        try:
            rx = env['ir.actions.server'].sudo().browse(1906).with_context(qc_c4_lineas=lns, qc_c4_claves=cls, qc_x_solo_informa=SIN_MEMORIA).run()
            resueltos = rx['params'].get('qc_resueltos') or []
            for s in rx['params']['qc_secciones']:
                x_partes.append(s[0] + ': ' + (' | '.join(filas_de(s[1]) + s[2]) or s[3]))
        except Exception as e:
            x_partes.append('E2) Compra X automatica y servicios sin pedido: no se pudo armar (' + str(e) + ')')
        bloques = []
        for i in range(len(lns)):
            ln = lns[i]
            if con_claves and cls[i] and cls[i] in resueltos:
                continue
            if con_claves and resueltos and cls[i] in ('E', 'G') and [x for x in resueltos if x.startswith(cls[i] + ':')]:
                ln = ln + ' [%s de esta lista se resolvieron hoy solos: estan en %s2 y ya no figuran aca]' % (len([x for x in resueltos if x.startswith(cls[i] + ':')]), cls[i])
            if ln.startswith('D)'):
                d_linea = ln
            if con_claves:
                es_titulo = bool(cls[i]) and ':' not in cls[i]
                if cls[i] and cls[i][:2] in ('D:', 'E:', 'F:', 'G:'):
                    ln = ln + lleva('C4:' + cls[i])
            else:
                es_titulo = ln[:2] in ('D)', 'E)', 'F)', 'G)') or ln.startswith('B2)')
                if ln.startswith('- ') and not ln.startswith('- y ') and not ln.startswith('- Aparte'):
                    ln = ln + lleva('T:' + letras(ln))
            if es_titulo or not bloques:
                bloques.append([])
            bloques[-1].append(ln)
        for bl in bloques:
            partes.append(' | '.join(bl))
    except Exception as e:
        partes.append('D) Compras, las cuatro puntas: no se pudo armar (' + str(e) + ')')
    # E2 y G2) Lo que armo la accion 1906 (compra X automatica y confirmacion de servicios sin pedido).
    for xp in x_partes:
        partes.append(xp)
    # H a M) (Sergio, 2/12/2026 15:28) Finanzas: cheques, e-cheqs propios, pagos, vencimientos y cierre de mes.
    #    Lo arma la accion 1901, que solo lee e informa. Si falla, el parte sale igual con el aviso.
    try:
        rf = env['ir.actions.server'].sudo().browse(1901).with_context(qc_d_linea=d_linea, qc_fin_fecha=str(hoy)).run()
        for s in rf['params']['qc_secciones']:
            filas = filas_de(s[1]) + s[2]
            partes.append(s[0] + ': ' + (' | '.join(filas) or s[3]))
    except Exception as e:
        partes.append('H) Finanzas: no se pudo armar (' + str(e) + ')')
    # N) (Sergio, 2/12/2026 15:58) Actividades y notificaciones de Odoo: reemplaza a la tarea de las 6:53. Solo lectura:
    #    no cierra, no reasigna ni crea nada. Automaticos = lo que no escribio una persona (tipo distinto de comentario,
    #    mail o WhatsApp) o lo que firma OdooBot, Crilimp Bot o el usuario de Sergio (con el que corren los crons).
    try:
        AUTOMATICOS = (2, 3, 4)

        def socio_de(modelo, rid):
            try:
                if not standby or not modelo or not rid:
                    return False
                if modelo == 'res.partner':
                    return env['res.partner'].sudo().browse(rid).commercial_partner_id.id
                rec = env[modelo].sudo().browse(rid)
                if 'partner_id' in rec._fields and rec.exists():
                    return rec.partner_id.commercial_partner_id.id
            except Exception:
                return False
            return False

        Act = env['mail.activity'].sudo()
        items = []
        for a in Act.search([('user_id', '=', 2), ('date_deadline', '<=', hoy)], order='date_deadline, id'):
            items.append(['ACT:%s' % a.id, socio_de(a.res_model, a.res_id), '%s %s sobre %s: %s' % (a.date_deadline.strftime('%d/%m'), a.activity_type_id.name or 'Actividad', a.res_name or a.res_model or '', (a.summary or 'sin resumen').strip())])
        filas = filas_de(items)
        txt = 'N) ACTIVIDADES DE ODOO de Sergio vencidas o de hoy (' + str(len(filas)) + '): ' + (' | '.join(filas[:20]) or 'ninguna')
        if len(filas) > 20:
            txt += ' | y %s mas' % (len(filas) - 20)
        otros = []
        for g in Act.read_group([('user_id', '!=', 2), ('date_deadline', '<', hoy)], ['user_id'], ['user_id']):
            if g['user_id']:
                otros.append((-g['user_id_count'], g['user_id'][1], g['user_id_count']))
        txt += ' | Actividades vencidas de los demas: ' + (', '.join(['%s %s' % (o[1], o[2]) for o in sorted(otros)]) or 'ninguna')
        nots = env['mail.notification'].sudo().search([('res_partner_id', '=', 3), ('is_read', '=', False), ('mail_message_id.date', '>=', datetime.datetime.now() - datetime.timedelta(hours=72))])
        items = []
        autos = {}
        for m in nots.mapped('mail_message_id').sorted(lambda x: (x.date, x.id)):
            if m.message_type in ('comment', 'email', 'whatsapp_message') and m.author_id.id not in AUTOMATICOS:
                items.append(['MSG:%s' % m.id, socio_de(m.model, m.res_id), '%s %s sobre %s: %s' % ((m.date - datetime.timedelta(hours=3)).strftime('%d/%m %H:%M'), m.author_id.name or m.email_from or 'sin autor', m.record_name or m.model or 'sin registro', (m.preview or '')[:140])])
            else:
                k = '%s en %s' % (m.author_id.name or 'sin autor', m.model or 'sin registro')
                autos[k] = autos.get(k, 0) + 1
        filas = filas_de(items)
        txt += ' | NOTIFICACIONES SIN LEER de Sergio escritas por personas, ultimas 72 horas (' + str(len(filas)) + '): ' + (' | '.join(filas[:15]) or 'ninguna')
        if len(filas) > 15:
            txt += ' | y %s mas' % (len(filas) - 15)
        txt += ' | Avisos automaticos sin leer en 72 horas: %s%s' % (sum([autos[k] for k in autos]), (' (' + ', '.join(['%s %s' % (autos[k], k) for k in autos]) + ')') if autos else '')
        partes.append(txt)
    except Exception as e:
        partes.append('N) Actividades y notificaciones de Odoo: no se pudo armar (' + str(e) + ')')
    if sb:
        res_sb = []
        for pid in sb:
            res_sb.append('%s hasta el %s (%s renglones)' % (env['res.partner'].sudo().browse(pid).name, standby[pid], sb[pid]))
        partes.insert(0, 'En stand-by por decision de Sergio (no se repiten hasta esa fecha): ' + '; '.join(res_sb))
    titulo = '[Parte diario de Administracion' + (' · PRUEBA' if MODO != 'activo' else '') + ' ' + hoy.strftime('%d/%m') + ']'
    texto_final = titulo + ' ' + ' ### '.join(partes)
    if not SIN_MEMORIA:
        ICP.set_param('qc.parte.ultimo', '\n'.join([k + '|' + vistos[k] for k in vistos]))
    if not SOLO_TEXTO:
        env['account.journal'].browse(24).message_post(body=texto_final)
        # Copia para el conector de Odoo (corta los textos largos): renglones de 90 letras en el asunto de mensajes sueltos
        # (model ir.actions.server, res_id 1884). Se reusan siempre los mismos; el primero dice la fecha y cuantos trozos son.
        try:
            MM = env['mail.message'].sudo()
            trozos = [texto_final[i:i + 90] for i in range(0, len(texto_final), 90)]
            filas_t = ['QCPARTE %s trozos=%s' % (ahora.strftime('%Y-%m-%d %H:%M'), len(trozos))] + ['%03d|%s' % (i + 1, trozos[i]) for i in range(len(trozos))]
            pool = MM.search([('model', '=', 'ir.actions.server'), ('res_id', '=', 1884)], order='id')
            for i in range(max(len(filas_t), len(pool))):
                val = filas_t[i] if i < len(filas_t) else ''
                if i < len(pool):
                    if (pool[i].subject or '') != val:
                        pool[i].write({'subject': val})
                else:
                    MM.create({'model': 'ir.actions.server', 'res_id': 1884, 'message_type': 'notification', 'subject': val, 'body': ''})
        except Exception as e:
            env['account.journal'].browse(24).message_post(body='[Parte diario] No se pudo guardar la copia para el conector: ' + str(e))
if SOLO_TEXTO:
    action = {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {'title': 'Parte diario (solo texto, sin nota)', 'message': texto_final or 'Hoy no corre (domingo o feriado).', 'sticky': True}}

