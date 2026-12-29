{
    'name': 'Cristal Contenidos',
    'version': '18.0.1.0.0',
    'summary': 'Centro de contenidos: calendario diario, aprobación, ideas, pauta en vivo, '
               'análisis, material y estado de los agentes. Publica en Facebook e Instagram.',
    'author': 'Química Cristal',
    'category': 'Marketing',
    'license': 'LGPL-3',
    'depends': ['mail', 'sale', 'mcp_server', 'cristal_tablero'],
    'data': [
        'security/groups.xml',
        'security/ir.model.access.csv',
        'data/conexion.xml',
        'data/cron.xml',
        'data/mcp.xml',
        'views/views.xml',
        'views/menu.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'cristal_contenidos/static/src/contenidos.scss',
            'cristal_contenidos/static/src/contenidos.js',
            'cristal_contenidos/static/src/contenidos.xml',
        ],
    },
    'post_init_hook': 'post_init_hook',
    'application': True,
    'installable': True,
}
