# Copia textual del código de una acción de servidor de la base.
# NO se instala ni se ejecuta desde acá: es documentación.
# id: 1829
# nombre: QC · Avisar a Sergio por WhatsApp
# modelo: res.partner
# la dispara: la llaman otras acciones o se corre a mano
# última modificación en la base: 2026-11-26 16:07:01.418190 UTC
# copiada el: 2026-12-02 20:05:26 UTC
# ----------------------------------------------------------------------
# QC · Avisar a Sergio por WhatsApp (plantilla aviso_gerencia, cuenta Quimica Cristal adm)
# Se llama con contexto qc_texto. El texto va en una sola línea (Meta no acepta saltos en las variables).
tpl = env['whatsapp.template'].sudo().browse(275)
texto = ' '.join((env.context.get('qc_texto') or '').split())[:900]
# Sergio, 26/11/2026 13:05: «no me envíes nada por WhatsApp todavía». Se prende con qc.aviso_sergio_whatsapp = si.
prendido = env['ir.config_parameter'].sudo().get_param('qc.aviso_sergio_whatsapp') == 'si'
if texto and prendido and tpl.status == 'approved':
    comp = env['whatsapp.composer'].sudo().with_context(active_model='res.partner', active_id=3, active_ids=[3]).create({
        'res_model': 'res.partner',
        'res_ids': '[3]',
        'wa_template_id': tpl.id,
        'phone': '(dato omitido)',
        'free_text_1': texto,
    })
    comp.action_send_whatsapp_template()
    log('Aviso a Sergio enviado: %s' % texto[:300])
elif texto:
    log('Aviso a Sergio NO enviado (avisos %s, plantilla %s): %s' % ('prendidos' if prendido else 'apagados', tpl.status, texto[:300]), level='info')

