# Copia textual del código de una acción de servidor de la base.
# NO se instala ni se ejecuta desde acá: es documentación.
# id: 1812
# nombre: Ejecutar código
# modelo: stock.picking
# la dispara: automatización 122 «[Reparto] Línea de recambio de bidones en la entrega» (on_write), activa
# última modificación en la base: 2026-11-20 20:38:01.554982 UTC
# copiada el: 2026-12-02 20:05:26 UTC
# ----------------------------------------------------------------------
# [Reparto] Linea de recambio de bidones en la entrega (Sergio 20/11/2026): cuando la entrega queda lista, se le agrega
# un renglon "Bidones de 20 L que devuelve el cliente (recambio)" con los que tienen que volver: productos por 20 L
# (y granel ya vendido, cada 20 L) menos los bidones facturados. Adrian lo confirma como un producto mas, o corrige la cantidad.
X = 12466
for p in records:
    try:
        if not any(m.product_id.id == X for m in p.move_ids):
            n = 0.0
            for m in p.move_ids:
                if m.state != 'cancel':
                    nombre = (m.product_id.name or '').lower()
                    if m.product_id.id == 5258:
                        n -= m.product_uom_qty
                    elif 'x 20 lts' in nombre:
                        n += m.product_uom_qty
                    elif 'a granel' in nombre and m.product_uom.name == 'Lt':
                        n += m.product_uom_qty / 20.0
            n = int(round(n))
            if n > 0:
                enlace = []
                if p.sale_id:
                    linea = env['sale.order.line'].sudo().create({'order_id': p.sale_id.id, 'product_id': X, 'name': 'Bidones de 20 L que devuelve el cliente (recambio)', 'product_uom_qty': 0, 'price_unit': 0})
                    enlace = [linea.id]
                env['stock.move'].sudo().create({'name': 'Bidones de 20 L que devuelve el cliente (recambio)', 'product_id': X, 'product_uom_qty': n, 'product_uom': 1, 'picking_id': p.id, 'location_id': p.location_id.id, 'location_dest_id': p.location_dest_id.id, 'picking_type_id': p.picking_type_id.id, 'partner_id': p.partner_id.id, 'company_id': p.company_id.id, 'sale_line_id': (enlace[0] if enlace else False)})
                p.sudo().action_confirm()
                p.sudo().action_assign()
    except Exception as e:
        log('Linea de recambio de bidones %s: %s' % (p.name, e), level='error')

