# Copia textual del código de una acción de servidor de la base.
# NO se instala ni se ejecuta desde acá: es documentación.
# id: 1834
# nombre: QC · Control diario de bandejas
# modelo: project.task
# la dispara: cron 240, cada 1 days, próxima corrida 2026-12-03 11:05:00 UTC, activo
# última modificación en la base: 2026-11-26 15:55:23.863686 UTC
# copiada el: 2026-12-02 20:05:26 UTC
# ----------------------------------------------------------------------
# QC · Control diario de bandejas (pedido de Sergio, 26/11/2026). Lunes a sábado 8:05.
# Revisa las tareas abiertas de Administración, Compras, Bandeja general y Ventas: les pone fecha a las que no tienen
# y le manda a Sergio por WhatsApp lo vencido y lo que entró en las últimas 24 horas.
ahora = datetime.datetime.now()
if ahora.weekday() != 6:
    Task = env['project.task'].sudo()
    abiertas = Task.search([('project_id', 'in', [12, 13, 14, 15]), ('stage_id', '!=', 76), ('state', 'not in', ['1_done', '1_canceled'])])
    dia = ahora.date() + datetime.timedelta(days=1)
    while dia.weekday() == 6:
        dia = dia + datetime.timedelta(days=1)
    sin_fecha = abiertas.filtered(lambda t: not t.date_deadline)
    if sin_fecha:
        sin_fecha.write({'date_deadline': datetime.datetime.combine(dia, datetime.time(21, 0)), 'user_ids': [(4, 2)]})
    vencidas = abiertas.filtered(lambda t: t.date_deadline and t.date_deadline < ahora).sorted(lambda t: t.date_deadline)
    nuevas = abiertas.filtered(lambda t: t.create_date and t.create_date > ahora - datetime.timedelta(days=1))
    area = {12: 'Adm', 13: 'Compras', 14: 'Bandeja', 15: 'Ventas'}
    partes = []
    for t in vencidas[:6]:
        partes.append('%s: %s (venció %s)' % (area.get(t.project_id.id, ''), (t.name or '')[:70], t.date_deadline.strftime('%d/%m')))
    if len(vencidas) > 6:
        partes.append('y %d vencidas más' % (len(vencidas) - 6))
    if nuevas:
        partes.append('entraron %d nuevas en 24 hs' % len(nuevas))
    if partes:
        texto = '%d abiertas, %d vencidas. %s' % (len(abiertas), len(vencidas), ' · '.join(partes))
        env['ir.actions.server'].sudo().browse(1829).with_context(qc_texto=texto).run()

