# -*- coding: utf-8 -*-
{
    'name': "Cristal · Tipo de cambio (dólar billete BNA)",
    'version': '18.0.1.0.0',
    'summary': "Carga sola, cada día hábil, el dólar billete vendedor del Banco Nación. "
               "Nace apagado y en modo prueba.",
    'description': """
Cristal · Tipo de cambio
========================

Baja de la página del Banco de la Nación Argentina la cotización
«Dolar U.S.A · billete · venta» (nunca divisa) y, si pasa los controles, la deja
como tipo de cambio del USD del día en Odoo.

* Nace apagado: el cron viene inactivo y el parámetro ``qc.dolar_bna.modo`` en
  ``prueba`` (lee y anota, no escribe tasas).
* Controles: la cotización tiene que ser de hoy, ser un número positivo y no
  variar más que el tope contra el último tipo de cambio cargado.
* Si algo falla no rompe: queda el motivo en el log.

Ver README.md.
""",
    'author': "Química Cristal",
    'website': "https://www.quimicacristal.com.ar",
    'category': 'Accounting/Accounting',
    'license': 'LGPL-3',
    'depends': ['account'],
    'data': [
        'data/ir_config_parameter.xml',
        'data/cron.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
