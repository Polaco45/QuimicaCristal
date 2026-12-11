# -*- coding: utf-8 -*-
"""Bloqueo de pedidos de venta para el usuario de reparto.

El repartidor necesita el permiso de Inventario para hacer las entregas, y ese
permiso trae consigo poder modificar pedidos de venta (Odoo lo necesita para
actualizar lo entregado). Acá se bloquea solo lo que se hace a mano desde las
pantallas de pedidos: guardar cambios, confirmar, cancelar, etc. Lo que se
actualiza solo al validar una entrega no pasa por esas pantallas y sigue igual.
"""
from odoo import models
from odoo.exceptions import UserError
from odoo.http import request

GRUPO_SOLO_REPARTO = "QC · Solo reparto"
MODELOS_BLOQUEADOS = ("sale.order", "sale.order.line")
MENSAJE = (
    "Tu usuario es solo para reparto: no puede modificar pedidos de venta. "
    "Si hay que cambiar algo del pedido, avisá en el negocio."
)


def _pantalla_de_pedidos():
    """True si la petición web actual va directo a un pedido o a sus renglones."""
    if not request:
        return False
    try:
        path = request.httprequest.path or ""
    except RuntimeError:
        return False
    partes = path.split("/")
    return any(modelo in partes for modelo in MODELOS_BLOQUEADOS)


def _es_repartidor(env):
    grupo = (
        env["res.groups"]
        .sudo()
        .with_context(lang="en_US", active_test=False)
        .search([("name", "=", GRUPO_SOLO_REPARTO)], limit=1)
    )
    return bool(grupo) and env.uid in grupo.users.ids


def _chequear(env):
    if env.su or not _pantalla_de_pedidos():
        return
    if _es_repartidor(env):
        raise UserError(MENSAJE)


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def write(self, vals):
        _chequear(self.env)
        return super().write(vals)

    def unlink(self):
        _chequear(self.env)
        return super().unlink()


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    def write(self, vals):
        _chequear(self.env)
        return super().write(vals)

    def unlink(self):
        _chequear(self.env)
        return super().unlink()
