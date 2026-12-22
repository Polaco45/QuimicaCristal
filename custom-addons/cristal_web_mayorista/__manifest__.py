# -*- coding: utf-8 -*-
{
    'name': 'Cristal — Web Cristal Mayorista',
    'version': '18.0.1.0.6',
    'summary': 'Tienda mayorista propia para cristalmayorista.com.ar: pantallas, carrito y '
               'pedido hechos a medida (letra y botones grandes, pocos pasos, repetir pedido, '
               'WhatsApp). Los pedidos se arman y confirman con las mismas reglas de Claudio.',
    'author': 'Química Cristal',
    'category': 'Website/Website',
    'license': 'LGPL-3',
    'depends': ['website', 'website_sale', 'sale', 'stock', 'cristal_agent'],
    'data': [
        'security/ir.model.access.csv',
        'data/params.xml',
        'data/secciones.xml',
        'views/backend_views.xml',
        'views/templates.xml',
    ],
    'application': False,
    'installable': True,
}
