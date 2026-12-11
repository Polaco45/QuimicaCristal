# -*- coding: utf-8 -*-
{
    "name": "QC Permisos del reparto",
    "summary": "El usuario de reparto no puede modificar pedidos de venta a mano",
    "description": """
Los usuarios del grupo «QC · Solo reparto» (el repartidor) no pueden modificar,
confirmar ni cancelar pedidos de venta desde las pantallas de Odoo.
Lo que el sistema actualiza solo en el pedido al validar una entrega sigue
funcionando igual.

Pedido por Sergio Ramello el 3/12/2026.
""",
    "version": "18.0.1.0.0",
    "category": "Sales",
    "author": "Quimica Cristal",
    "license": "LGPL-3",
    "depends": ["sale"],
    "data": [],
    "installable": True,
    "application": False,
    "auto_install": False,
}
