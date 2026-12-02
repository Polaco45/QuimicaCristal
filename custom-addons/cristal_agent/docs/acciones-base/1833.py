# Copia textual del código de una acción de servidor de la base.
# NO se instala ni se ejecuta desde acá: es documentación.
# id: 1833
# nombre: Ejecutar código
# modelo: cristal.agent.supplier.draft
# la dispara: automatización 125 «QC · Hilo del WhatsApp de Compras → tarea» (on_create_or_write), activa
# última modificación en la base: 2026-11-26 15:53:55.555081 UTC
# copiada el: 2026-12-02 20:05:26 UTC
# ----------------------------------------------------------------------
# QC · Hilo del WhatsApp de Compras -> tarea de seguimiento (pedido de Sergio, 26/11/2026)
# Cada chat que pide o informa algo queda como UNA tarea abierta en la bandeja del área; cada mensaje nuevo se suma a esa tarea.
ICP = env['ir.config_parameter'].sudo()
reglas = []
for linea in (ICP.get_param('qc.whatsapp.ruteo') or '').splitlines():
    linea = linea.split('#')[0].strip()
    if '=' in linea:
        pat, dest = linea.rsplit('=', 1)
        if pat.strip():
            reglas.append((pat.strip().lower(), dest.strip().lower()))
PROY = {'admin': 12, 'compras': 13, 'bandeja': 14, 'ventas': 15}
ESTADOS = dict(env['cristal.agent.supplier.draft']._fields['state'].selection)
Task = env['project.task'].sudo()
Msg = env['mail.message'].sudo()
Att = env['ir.attachment'].sudo()
ahora = datetime.datetime.now()
dia = ahora.date() + datetime.timedelta(days=1)
while dia.weekday() == 6:
    dia = dia + datetime.timedelta(days=1)
vence = datetime.datetime.combine(dia, datetime.time(21, 0))

def esc(t):
    return (t or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace(chr(10), '<br/>')

for d in records.sudo():
    if not d.channel_id or d.state in ('collecting', 'superseded'):
        continue
    ch = d.channel_id
    nombre = (d.supplier_name or ch.name or '').strip()
    numero = ''.join([c for c in (d.mobile_number or ch.whatsapp_number or '') if c.isdigit()])
    busca = (nombre + ' ' + (ch.name or '')).lower()
    dest = False
    for pat, de in reglas:
        if (pat.isdigit() and pat in numero) or ((not pat.isdigit()) and pat in busca):
            dest = de
            break
    if not dest:
        p = d.supplier_id or d.partner_id
        dest = 'ventas' if (p and p.customer_rank and not p.supplier_rank) else 'compras'
    if dest not in PROY:
        continue
    lineas = [l.strip() for l in (d.incoming_text or '').splitlines() if l.strip() and not l.strip().startswith('[')]
    primera = lineas[0] if lineas else (d.incoming_text or 'mensaje').strip()
    primera_vez = not d.x_qc_task_id
    task = d.x_qc_task_id
    if not task:
        task = Task.search([('x_qc_chat_id', '=', ch.id), ('stage_id', '!=', 76), ('state', 'not in', ['1_done', '1_canceled'])], order='id desc', limit=1)
    sin_contenido = d.state in ('no_reply', 'handled') and not d.note and not d.draft_text
    desde = (d.create_date or ahora) - datetime.timedelta(minutes=30)
    hasta = (d.last_inbound_at or ahora) + datetime.timedelta(minutes=3)
    msgs = Msg.search([('model', '=', 'discuss.channel'), ('res_id', '=', ch.id), ('attachment_ids', '!=', False), ('date', '>=', desde), ('date', '<=', hasta)])
    adjuntos = msgs.mapped('attachment_ids')
    if not task:
        # Sin tarea abierta: se crea si el agente vio algo para hacer o si mandaron un archivo
        if sin_contenido and not adjuntos and d.state != 'pending':
            continue
        task = Task.create({
            'name': ('%s: %s' % (nombre, primera))[:120],
            'project_id': PROY[dest],
            'user_ids': [(6, 0, [2])],
            'date_deadline': vence,
            'x_qc_chat_id': ch.id,
            'tag_ids': [(4, 1)],
            'description': '<p>Entró por el WhatsApp de Compras. Contacto: %s (+%s). <a href="/odoo/discuss?active_id=discuss.channel_%d">Abrir el chat</a></p>' % (esc(nombre), numero, ch.id),
        })
    elif primera_vez and task.stage_id.id == 77:
        task.write({'stage_id': 75})
    if primera_vez:
        cuerpo = '<p><b>WhatsApp de Compras · %s</b> (%s)</p><p>%s</p>' % (esc(nombre), (d.last_inbound_at or ahora).strftime('%d/%m %H:%M UTC'), esc(d.incoming_text))
        if d.note:
            cuerpo += '<p><b>Nota del agente:</b> %s</p>' % esc(d.note)
        if d.draft_text:
            cuerpo += '<p><b>Borrador de respuesta:</b> %s</p>' % esc(d.draft_text)
        cuerpo += '<p>Estado: %s</p>' % esc(ESTADOS.get(d.state, d.state))
        nuevos = []
        for a in adjuntos:
            if not Att.search_count([('res_model', '=', 'project.task'), ('res_id', '=', task.id), ('checksum', '=', a.checksum)]):
                nuevos.append(a.copy({'res_model': 'project.task', 'res_id': task.id}).id)
                if a.index_content:
                    cuerpo += '<p><b>Contenido de %s:</b> %s</p>' % (esc(a.name), esc(a.index_content[:2000]))
        task.message_post(body=cuerpo, body_is_html=True, attachment_ids=nuevos, message_type='comment', subtype_xmlid='mail.mt_note')
        d.write({'x_qc_task_id': task.id})
    else:
        extra = d.resolution or d.sent_text or ''
        task.message_post(body='<p>%s%s</p>' % (esc(ESTADOS.get(d.state, d.state)), (' · ' + esc(extra)) if extra else ''), body_is_html=True, message_type='comment', subtype_xmlid='mail.mt_note')
    if d.state == 'pending':
        env['ir.actions.server'].sudo().browse(1829).with_context(qc_texto='%s escribió al WhatsApp de Compras: %s. Hay un borrador de respuesta esperando tu OK' % (nombre, primera[:200])).run()

