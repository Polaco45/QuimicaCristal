# -*- coding: utf-8 -*-
{
    'name': 'Cristal — Mi día',
    'version': '18.0.0.2.0',
    'summary': 'El día de trabajo de cada persona en una sola pantalla: reparto, '
               'fabricación, envasado y control, con Iniciar y Finalizar.',
    'description': """
Cristal — Mi día
================
Diseño aprobado por Sergio Ramello el 11/12/2026.

  · Cada noche Odoo arma el día de cada persona: primero el reparto (5 pedidos
    por hora) y, en lo que queda, la fabricación por urgencia (preparar 30
    minutos; envasar 2 horas cada 1.000 litros).
  · Lo que no entra se pasa al día siguiente desde la noche anterior.
  · Cada tarea tiene Iniciar y Finalizar. Una tarea no se inicia si la
    anterior de esa orden no está finalizada.
  · Al volver del reparto, lo que queda del día se reacomoda solo.
  · Lo que no se cerró pide el motivo; a la noche sale un solo aviso.

Llave: cristal_jornada.modo = prueba | activo (sin crear = prueba).
En prueba arma y muestra el día, pero no mueve la fecha de ninguna orden de
fabricación ni manda avisos.
""",
    'author': 'Química Cristal',
    'category': 'Manufacturing',
    'license': 'LGPL-3',
    'depends': ['mrp', 'stock', 'mail', 'cristal_reparto'],
    'data': [
        'security/jornada_security.xml',
        'security/ir.model.access.csv',
        'data/jornada_data.xml',
        'views/jornada_views.xml',
    ],
    'application': True,
    'installable': True,
}
