# -*- coding: utf-8 -*-
import logging

from odoo import models

_logger = logging.getLogger(__name__)


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    def _action_done(self):
        """Cuando el depósito valida el PACK, el pedido pasa a la ubicación de
        Reparto: está cargado en el vehículo. En ese momento su entrega (OUT)
        entra sola al recorrido y el orden se rearma (Sergio, 10/12/2026)."""
        res = super()._action_done()
        try:
            entregas = self.filtered(lambda p: p.state == 'done' and p.picking_type_code != 'outgoing') \
                .mapped('move_ids.move_dest_ids.picking_id') \
                .filtered(lambda p: p.picking_type_code == 'outgoing' and p.state == 'assigned')
            if entregas:
                self.env['cristal.reparto.recorrido'].sudo()._sumar_entregas(entregas)
        except Exception:  # noqa: BLE001 — el reparto nunca frena una validación del depósito
            _logger.exception("Reparto: no se pudo sumar la entrega al recorrido")
        try:
            # La entrega validada marca sola su parada como hecha, con hora y coordenadas.
            salidas = self.filtered(lambda p: p.state == 'done' and p.picking_type_code == 'outgoing')
            if salidas:
                paradas = self.env['cristal.reparto.parada'].sudo().search([
                    ('picking_id', 'in', salidas.ids), ('state', '=', 'pendiente'),
                ])
                paradas._actualizar_importe()
                paradas._marcar_hecha()
        except Exception:  # noqa: BLE001
            _logger.exception("Reparto: no se pudo marcar la parada como hecha")
        return res
