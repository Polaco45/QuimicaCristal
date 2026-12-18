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

    def button_validate(self):
        """Al validar la entrega desde el reparto, si esa parada tiene cobro, se
        abre sola la pantalla para cargarlo (Sergio, 18/12/2026): el repartidor
        no decide si cobra, lo trae definido el pedido."""
        res = super().button_validate()
        try:
            if res is True and len(self) == 1 and self.state == 'done' and self.picking_type_code == 'outgoing':
                parada = self.env['cristal.reparto.parada'].sudo().search([
                    ('picking_id', '=', self.id), ('state', '=', 'hecha'), ('cobro_estado', '=', 'falta'),
                    ('recorrido_id.state', '=', 'en_curso'), ('recorrido_id.chofer_id', '=', self.env.uid),
                ], limit=1)
                if parada:
                    parada = parada.with_env(self.env)
                    if parada.forma_pago == 'transferencia' or 'x_cobro_provisorio' not in self.env:
                        return {'type': 'ir.actions.act_window', 'res_model': 'cristal.reparto.parada',
                                'res_id': parada.id, 'view_mode': 'form', 'target': 'current'}
                    return parada.action_cobrar()
        except Exception:  # noqa: BLE001 — abrir el cobro nunca frena la entrega
            _logger.exception("Reparto: no se pudo abrir el cobro después de la entrega")
        return res
