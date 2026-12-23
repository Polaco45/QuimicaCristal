# -*- coding: utf-8 -*-
{
    'name': 'Cristal — Precio de lista y efectivo en la caja',
    'version': '18.0.1.0.0',
    'summary': 'La venta al público arranca con el precio de lista y pasa sola a la lista '
               'de efectivo cuando se cobra todo en efectivo.',
    'author': 'Química Cristal',
    'website': 'https://github.com/Polaco45/QuimicaCristal',
    'category': 'Sales/Point of Sale',
    'license': 'LGPL-3',
    'depends': ['point_of_sale'],
    'data': [
        'views/pos_config_views.xml',
    ],
    'assets': {
        'point_of_sale._assets_pos': [
            'cristal_pos_efectivo/static/src/pos/**/*',
        ],
    },
    'application': False,
    'installable': True,
}
