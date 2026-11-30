{
    'name': 'Cristal Tablero',
    'version': '18.0.1.0.0',
    'summary': 'Tablero de ganancia en vivo: estado de resultados del mes desde la contabilidad, '
               'con gastos fijos estimados cuando todavía no se cargaron.',
    'author': 'Química Cristal',
    'category': 'Accounting/Accounting',
    'license': 'LGPL-3',
    'depends': ['account', 'sale'],
    'data': [
        'security/groups.xml',
        'security/ir.model.access.csv',
        'data/rubros.xml',
        'views/rubro_views.xml',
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
