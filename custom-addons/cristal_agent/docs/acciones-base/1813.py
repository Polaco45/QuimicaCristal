# Copia textual del código de una acción de servidor de la base.
# NO se instala ni se ejecuta desde acá: es documentación.
# id: 1813
# nombre: Ejecutar código
# modelo: stock.picking
# la dispara: automatización 123 «[Reparto] Bidones sucios validados: salen de llenos y en clientes» (on_write), activa
# última modificación en la base: 2026-11-20 20:39:24.012169 UTC
# copiada el: 2026-12-02 20:05:26 UTC
# ----------------------------------------------------------------------
# [Reparto] Bidones sucios validados por Guillermo (Sergio 20/11/2026): al entrar los sucios al Deposito,
# la misma cantidad sale de "Bidones 20 L llenos y en clientes" (eran los limpios que se fueron llenos).
for p in records:
    try:
        d = int(round(sum(m.quantity for m in p.move_ids if m.state == 'done')))
        if d > 0:
            pk = env['stock.picking'].sudo().create({'picking_type_id': 5, 'location_id': 78, 'location_dest_id': 15, 'origin': 'Bidones que volvieron sucios (%s)' % p.name, 'move_ids': [(0, 0, {'name': 'Bidones 20 L', 'product_id': 5258, 'product_uom_qty': d, 'product_uom': 1, 'location_id': 78, 'location_dest_id': 15})]})
            pk.action_confirm()
            for mm in pk.move_ids:
                mm.write({'quantity': d, 'picked': True})
            pk.with_context(skip_backorder=True).button_validate()
    except Exception as e:
        log('Bidones sucios validados %s: %s' % (p.name, e), level='error')

