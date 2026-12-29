# -*- coding: utf-8 -*-
{
    'name': 'Cristal — Control de precios',
    'version': '18.0.1.1.0',
    'summary': 'Los precios de venta siempre al día, calculados por Odoo, y una '
               'pantalla que muestra costo, margen, precio y por qué cambió.',
    'description': """
Cristal — Control de precios
============================
Diseño aprobado por Sergio Ramello el 18/12/2026 (criterio único del 14/12/2026).

  · El precio de compra solo cambia con una lista o una factura real.
  · El precio de venta sube por inflación si en el mes no hubo lista ni compra.
  · Costo de reposición por el margen de la categoría es el piso: si da más que
    el precio de venta, sube en el momento; si da menos, no baja.
  · Ningún precio de venta baja solo.
  · Una suba de 10 % o más espera aprobación en la pantalla.
  · Listas de empresa: L.E 2 solo para grandes clientes (300.000 por mes), con
    canasta por cliente que sube 3 % por mes (llave cristal_precios.modo_empresas).

Llave: cristal_precios.modo = prueba | activo. Nace en prueba (calcula y
muestra, no cambia ningún precio) y con el cron apagado.

Ver INSTALAR_Y_PROBAR.md.
""",
    'author': 'Química Cristal',
    'category': 'Sales/Sales',
    'license': 'LGPL-3',
    'depends': ['product', 'sale', 'purchase', 'mrp', 'mail'],
    'data': [
        'security/ir.model.access.csv',
        'data/parametros.xml',
        'data/cron.xml',
        'views/control_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
