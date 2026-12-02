# Copia textual del código de una acción de servidor de la base.
# NO se instala ni se ejecuta desde acá: es documentación.
# id: 1842
# nombre: Ejecutar código
# modelo: res.partner
# la dispara: automatización 126 «QC · Todo cliente nuevo con un dato de contacto (mail o WhatsApp)» (on_create), activa
# última modificación en la base: 2026-12-02 12:26:33.596753 UTC
# copiada el: 2026-12-02 20:05:26 UTC
# ----------------------------------------------------------------------
# (Sergio, 27/11/2026; armado 2/12/2026) Todo cliente nuevo nace con plazo de pago 'Contado' (account.payment.term 1).
# La cuenta corriente y su plazo se cargan en la ficha solo con el OK de Sergio. Vale para todo cliente nuevo sin plazo,
# lo cargue quien lo cargue (tambien el bot de WhatsApp y el punto de venta; no OdooBot, que crea los remitentes de mails); no toca contactos hijos ni proveedores puros.
# qc.contado.modo: 'prueba' solo deja una nota en la ficha / 'activo' pone el plazo Contado.
qc_contado_modo = env['ir.config_parameter'].sudo().get_param('qc.contado.modo') or 'prueba'
for qc_p in records:
    if qc_p.parent_id or qc_p.type != 'contact' or qc_p.property_payment_term_id:
        continue
    if qc_p.supplier_rank and not qc_p.customer_rank:
        continue
    if env.user.id == 1:
        continue  # OdooBot: contactos que crea el correo entrante, no son clientes
    if qc_contado_modo == 'activo':
        qc_p.sudo().write({'property_payment_term_id': 1})
    else:
        qc_p.sudo().message_post(body='[Plazo Contado · PRUEBA] Este cliente nuevo habria quedado con plazo de pago Contado.', subtype_xmlid='mail.mt_note')

# QC · Todo cliente nuevo con un dato de contacto. Creado por Claudio (gerencia) el 27/11/2026 a pedido de Sergio:
# 'de ahora en más todos los clientes que se carguen tienen que tener un contacto, preferentemente mail y WhatsApp;
# uno de los dos obligatorio'. Sirve para que los avisos (factura, resumen, recibo, deuda) siempre tengan por dónde salir.
# Vale como WhatsApp un número con 10 dígitos o más (el '+54' que viene cargado solo no cuenta, ni un fijo de 7 dígitos).
# No se aplica a direcciones o contactos hijos, a proveedores, ni a lo que crean los robots (OdooBot, Crilimp Bot) o el portal.
for p in records:
    if p.parent_id or p.type != 'contact':
        continue
    if p.supplier_rank and not p.customer_rank:
        continue
    if env.user.id in (1, 4) or env.user.share:
        continue
    mail_ok = '@' in (p.email or '')
    tel_ok = False
    for raw in (p.mobile, p.phone):
        if len([c for c in (raw or '') if c in '0123456789']) >= 10:
            tel_ok = True
    if not (mail_ok or tel_ok):
        raise UserError('Para cargar un cliente hace falta al menos un dato de contacto: el mail o el WhatsApp (celular con característica). Cargá uno de los dos y volvé a guardar.')

