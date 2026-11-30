{
    'name': 'Cristal Tablero',
    'version': '18.0.1.1.4',
    'summary': 'Tablero de ganancia en vivo: estado de resultados del mes, gastos en vivo de Meta Ads, '
               'Anthropic y WhatsApp, canales y clientes, marketing, caja y stock, evolución, '
               'objetivos, alertas e informes automáticos.',
    'author': 'Química Cristal',
    'category': 'Accounting/Accounting',
    'license': 'LGPL-3',
    'depends': ['account', 'sale', 'mail', 'stock_account', 'whatsapp'],
    'data': [
        'security/groups.xml',
        'security/ir.model.access.csv',
        'data/rubros.xml',
        'data/fuentes.xml',
        'data/cron.xml',
        'report/informe_report.xml',
        'views/rubro_views.xml',
        'views/config_views.xml',
        'views/menu.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'cristal_tablero/static/src/tablero.scss',
            'cristal_tablero/static/src/tablero.js',
            'cristal_tablero/static/src/tablero.xml',
        ],
    },
    'post_init_hook': 'post_init_hook',
    'application': True,
    'installable': True,
}
