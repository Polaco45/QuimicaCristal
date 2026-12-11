# -*- coding: utf-8 -*-
{
    'name': 'Cristal — Reparto',
    'version': '18.0.1.5.0',
    'summary': 'Una sola aplicación para el reparto: lista del día, hoja de ruta, '
               'entregas, cobros en la calle, recorrido por GPS y rendición.',
    'description': """
Cristal — Reparto
=================
Diseño aprobado por Sergio Ramello el 5/12 y el 10/12/2026.

  · Guillermo arma el reparto del día: Odoo propone entregas y cobros, él saca o
    agrega, y al confirmar se arma la hoja de ruta (se rearma sola si cambia).
  · Sergio, Joaquín o administración cargan un «Pasar a cobrar»: entra como parada.
  · Adrián ve la próxima parada, entrega, cobra y cierra el recorrido en el negocio.
  · El celular de la empresa manda la posición (Traccar Client) y queda el recorrido.
  · Guillermo recibe la rendición: efectivo, cheques, bidones, devoluciones.

Llave: cristal_reparto.modo = prueba | activo (sin crear = prueba).
En prueba no escribe en entregas ni manda mensajes.
""",
    'author': 'Química Cristal',
    'category': 'Inventory/Delivery',
    'license': 'LGPL-3',
    'depends': ['stock', 'sale_stock', 'account', 'mail', 'cristal_agent', 'cristal_ruteo'],
    'data': [
        'security/reparto_security.xml',
        'security/ir.model.access.csv',
        'data/reparto_data.xml',
        'views/reparto_views.xml',
    ],
    'application': True,
    'installable': True,
}
