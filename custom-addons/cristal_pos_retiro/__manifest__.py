# -*- coding: utf-8 -*-
{
    'name': 'Cristal — Retiro a cuenta corriente con firma',
    'version': '18.0.1.0.2',
    'summary': 'En la caja, cuando se cobra a "Cuenta de cliente", pide quién retira '
               '(nombre, DNI y celular) y muestra un QR en la pantalla del cliente para '
               'que firme el retiro desde su celular. La firma queda guardada en la venta '
               'y el comprobante firmado se adjunta a la factura.',
    'author': 'Química Cristal',
    'website': 'https://github.com/Polaco45/QuimicaCristal',
    'category': 'Sales/Point of Sale',
    'license': 'LGPL-3',
    'depends': ['point_of_sale', 'mail', 'account'],
    'data': [
        'security/ir.model.access.csv',
        'data/cron.xml',
        'data/mail_template.xml',
        'report/retiro_report.xml',
        'views/retiro_views.xml',
        'views/retiro_page.xml',
    ],
    'assets': {
        'point_of_sale._assets_pos': [
            'cristal_pos_retiro/static/src/pos/**/*',
        ],
        'point_of_sale.customer_display_assets': [
            'cristal_pos_retiro/static/src/customer_display/**/*',
        ],
    },
    'application': False,
    # Se instala solo en el build de Odoo.sh (point_of_sale y mail ya están instalados).
    'auto_install': True,
    'installable': True,
}
