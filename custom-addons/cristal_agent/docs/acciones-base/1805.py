# Copia textual del código de una acción de servidor de la base.
# NO se instala ni se ejecuta desde acá: es documentación.
# id: 1805
# nombre: Ejecutar código
# modelo: stock.picking
# la dispara: automatización 120 «[Reparto] Recambio de bidones al validar la entrega» (on_write), activa
# última modificación en la base: 2026-11-20 20:39:23.591805 UTC
# copiada el: 2026-12-02 20:05:26 UTC
# ----------------------------------------------------------------------
# [Reparto] Recambio de bidones al validar la entrega (Sergio 20/11/2026, version 3).
# Lee el renglon de recambio que confirmo Adrian. La diferencia entre los bidones que tenian que volver (productos por 20 L
# entregados, mas granel cada 20 L, menos bidones facturados) y los que volvieron queda como "Bidones de 20 L que debe" del cliente.
# Los que volvieron se suman, como "Bidon 20 L sucio", al traslado pendiente de la tarjeta Devoluciones del reparto, que valida Guillermo.
X = 12466
SUC = 12484
PROD = 15
ORIG = 'Bidones sucios que volvieron del reparto'
for p in records:
    try:
        rm = [m for m in p.move_ids if m.product_id.id == X]
        if rm:
            n20 = 0.0
            vend = 0.0
            for m in p.move_ids:
                if m.state == 'done':
                    nombre = (m.product_id.name or '').lower()
                    if m.product_id.id == 5258:
                        vend += m.quantity
                    elif 'x 20 lts' in nombre:
                        n20 += m.quantity
                    elif 'a granel' in nombre and m.product_uom.name == 'Lt':
                        n20 += m.quantity / 20.0
            n20 = int(round(n20))
            vend = int(round(vend))
            hecho = int(round(sum(m.quantity for m in rm if m.state == 'done')))
            esperados = max(0, n20 - vend)
            socio = p.partner_id.commercial_partner_id
            Pk = env['stock.picking'].sudo()
            comp = min(n20, vend)
            if comp > 0:
                pk = Pk.create({'picking_type_id': 5, 'location_id': 78, 'location_dest_id': 8, 'origin': 'Bidones facturados en %s' % p.name, 'move_ids': [(0, 0, {'name': 'Bidones 20 L', 'product_id': 5258, 'product_uom_qty': comp, 'product_uom': 1, 'location_id': 78, 'location_dest_id': 8})]})
                pk.action_confirm()
                for mm in pk.move_ids:
                    mm.write({'quantity': comp, 'picked': True})
                pk.with_context(skip_backorder=True).button_validate()
            dif = esperados - hecho
            if dif and socio:
                socio.sudo().write({'x_bidones_adeudados': (socio.x_bidones_adeudados or 0) + dif})
            p.sudo().message_post(body='Recambio de bidones: tenian que volver %s, volvieron %s. Bidones que debe el cliente: %s.' % (esperados, hecho, (socio.sudo().x_bidones_adeudados if socio else 0)))
            if hecho > 0:
                ab = Pk.search([('picking_type_id', '=', 59), ('state', 'in', ['draft', 'confirmed', 'assigned', 'waiting']), ('origin', '=', ORIG)], limit=1)
                if ab and ab.move_ids:
                    mv = ab.move_ids[0]
                    mv.write({'product_uom_qty': mv.product_uom_qty + hecho})
                else:
                    ab = Pk.create({'picking_type_id': 59, 'location_id': PROD, 'location_dest_id': 8, 'origin': ORIG, 'user_id': 15, 'move_ids': [(0, 0, {'name': 'Bidones 20 L sucios que volvieron', 'product_id': SUC, 'product_uom_qty': hecho, 'product_uom': 1, 'location_id': PROD, 'location_dest_id': 8})]})
                    ab.action_confirm()
                ab.action_assign()
    except Exception as e:
        log('Recambio de bidones %s: %s' % (p.name, e), level='error')

