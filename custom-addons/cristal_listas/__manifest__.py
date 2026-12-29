# -*- coding: utf-8 -*-
{
    'name': 'Cristal — Precio de lista y descuento por forma de pago',
    'version': '18.0.1.0.0',
    'summary': 'Un solo precio de lista para todos; L1 y L2 como descuento de cliente; '
               'descuento por forma de pago (efectivo, transferencia) en la caja y en los pedidos.',
    'author': 'Química Cristal',
    'website': 'https://github.com/Polaco45/QuimicaCristal',
    'category': 'Sales',
    'license': 'LGPL-3',
    'depends': ['sale_stock', 'point_of_sale'],
    'data': [
        'data/parametros.xml',
        'views/views.xml',
    ],
    'assets': {
        'point_of_sale._assets_pos': [
            'cristal_listas/static/src/pos/**/*',
        ],
    },
    'application': False,
    'installable': True,
}
