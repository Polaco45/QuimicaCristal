# -*- coding: utf-8 -*-
"""
Reglas del sueldo del mes del equipo de Química Cristal.

Funciones PURAS: no importan Odoo ni hacen pedidos de red, así se prueban con
Python suelto (ver tests/test_sueldos_reglas.py).

Reglas de Sergio que aplican (ver cristal_agent/docs/reglas-establecidas.md):
- La factura del mes se genera el PRIMER DÍA HÁBIL del mes siguiente, por lo
  trabajado el mes anterior (Sergio, 2/12/2026).
- Monotributistas (Joaquín, Guillermo): factura C a Crilim S.A.S. por el sueldo
  de bolsillo MÁS la cuota de monotributo que pagó Crilim. Nunca X (29/10/2026).
- Concepto: «<honorarios por ...> - <mes> <año> - incluye cuota de monotributo».
"""
import base64
import json
from datetime import date, timedelta

MESES = ('enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio',
         'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre')

# Datos fijos de ARCA para la factura C de servicios a Crilim.
TIPO_CBTE_FACTURA_C = 11
CONCEPTO_SERVICIOS = 2
TIPO_DOC_CUIT = 80
CONDICION_IVA_RESPONSABLE_INSCRIPTO = 1   # condición del receptor (RG 5616)
CUIT_CRILIM = '30718551273'


def parse_feriados(texto):
    """«2026-12-08,2026-12-25» → {date(2026,12,8), date(2026,12,25)}. Ignora lo que no es fecha."""
    feriados = set()
    for parte in (texto or '').replace(';', ',').split(','):
        parte = parte.strip()
        if not parte:
            continue
        try:
            anio, mes, dia = (int(x) for x in parte.split('-'))
            feriados.add(date(anio, mes, dia))
        except ValueError:
            continue
    return feriados


def es_habil(dia, feriados=()):
    return dia.weekday() < 5 and dia not in feriados


def primer_dia_habil(anio, mes, feriados=()):
    dia = date(anio, mes, 1)
    while not es_habil(dia, feriados):
        dia += timedelta(days=1)
    return dia


def es_dia_de_liquidar(hoy, feriados=()):
    """True si hoy es el primer día hábil del mes."""
    return hoy == primer_dia_habil(hoy.year, hoy.month, feriados)


def periodo_anterior(hoy):
    """(primer día, último día) del mes anterior a hoy."""
    hasta = hoy.replace(day=1) - timedelta(days=1)
    return hasta.replace(day=1), hasta


def nombre_mes(dia):
    return '%s %s' % (MESES[dia.month - 1], dia.year)


def concepto(texto_base, periodo_desde, modalidad):
    """Texto del renglón de la factura del mes.

    C: «Honorarios por servicios comerciales (ventas y marketing) - noviembre 2026 - incluye cuota de monotributo»
    X: «Sueldo noviembre 2026»
    """
    mes = nombre_mes(periodo_desde)
    if modalidad == 'c':
        base = (texto_base or 'Honorarios por servicios').strip()
        return '%s - %s - incluye cuota de monotributo' % (base, mes)
    return 'Sueldo %s' % mes


def total_a_facturar(sueldo, monotributo, modalidad):
    """C: sueldo + cuota de monotributo. X: solo el sueldo (no tiene monotributo)."""
    sueldo = round(float(sueldo or 0.0), 2)
    if modalidad == 'c':
        return round(sueldo + float(monotributo or 0.0), 2)
    return sueldo


def elegir_monotributo(pagado, estimado):
    """Cuota a sumar en la C: lo pagado en el mes si se encontró; si no, la cuota de la ficha.

    Devuelve (importe, origen) con origen 'pagado' | 'estimado' | 'sin_dato'.
    """
    pagado = round(float(pagado or 0.0), 2)
    if pagado > 0:
        return pagado, 'pagado'
    estimado = round(float(estimado or 0.0), 2)
    if estimado > 0:
        return estimado, 'estimado'
    return 0.0, 'sin_dato'


def solo_digitos(texto):
    return ''.join(c for c in (texto or '') if c.isdigit())


def armar_factura_c(cuit_emisor, punto_venta, numero, fecha, desde, hasta, importe):
    """Parámetros de WSFEv1.CrearFactura para la factura C de servicios a Crilim.

    Monotributo: sin IVA, el total es el neto. Concepto servicios: lleva
    período y vencimiento de pago.
    """
    cuit_emisor = solo_digitos(cuit_emisor)
    if len(cuit_emisor) != 11:
        raise ValueError("CUIT del emisor inválido: %r" % cuit_emisor)
    if not punto_venta or int(punto_venta) <= 0:
        raise ValueError("Falta el punto de venta de ARCA del emisor")
    importe = round(float(importe), 2)
    if importe <= 0:
        raise ValueError("El importe tiene que ser positivo")
    yyyymmdd = lambda d: d.strftime('%Y%m%d')  # noqa: E731
    return {
        'concepto': CONCEPTO_SERVICIOS,
        'tipo_doc': TIPO_DOC_CUIT,
        'nro_doc': CUIT_CRILIM,
        'tipo_cbte': TIPO_CBTE_FACTURA_C,
        'punto_vta': int(punto_venta),
        'cbt_desde': int(numero),
        'cbt_hasta': int(numero),
        'imp_total': importe,
        'imp_tot_conc': 0.0,
        'imp_neto': importe,
        'imp_iva': 0.0,
        'imp_trib': 0.0,
        'imp_op_ex': 0.0,
        'fecha_cbte': yyyymmdd(fecha),
        'fecha_venc_pago': yyyymmdd(fecha),
        'fecha_serv_desde': yyyymmdd(desde),
        'fecha_serv_hasta': yyyymmdd(hasta),
        'moneda_id': 'PES',
        'moneda_ctz': '1.000',
        'condicion_iva_receptor_id': CONDICION_IVA_RESPONSABLE_INSCRIPTO,
    }


def numero_documento(punto_venta, numero):
    """(1, 4) → «00001-00000004», como lo guarda Odoo en l10n_latam_document_number."""
    return '%05d-%08d' % (int(punto_venta), int(numero))


def url_qr(cuit_emisor, punto_venta, numero, fecha, importe, cae):
    """Código QR de la factura (RG 4892): URL de ARCA con los datos en base64."""
    datos = {
        'ver': 1,
        'fecha': fecha.strftime('%Y-%m-%d'),
        'cuit': int(solo_digitos(cuit_emisor)),
        'ptoVta': int(punto_venta),
        'tipoCmp': TIPO_CBTE_FACTURA_C,
        'nroCmp': int(numero),
        'importe': round(float(importe), 2),
        'moneda': 'PES',
        'ctz': 1,
        'tipoDocRec': TIPO_DOC_CUIT,
        'nroDocRec': int(CUIT_CRILIM),
        'tipoCodAut': 'E',
        'codAut': int(solo_digitos(cae)),
    }
    crudo = json.dumps(datos, separators=(',', ':')).encode('utf-8')
    return 'https://www.afip.gob.ar/fe/qr/?p=%s' % base64.b64encode(crudo).decode('ascii')


def resumen(liquidaciones):
    """Texto corto para el parte / el canal: una línea por persona y el total.

    liquidaciones: lista de dicts {'nombre', 'modalidad', 'total', 'neto', 'estado'}.
    """
    if not liquidaciones:
        return 'Sueldos: no hay personas activas para liquidar.'
    lineas = []
    total_neto = 0.0
    for liq in liquidaciones:
        neto = liq.get('neto')
        if neto is None:
            neto = liq.get('total') or 0.0
        total_neto += neto
        lineas.append('- %s (%s): factura $ %s · a pagar $ %s · %s' % (
            liq['nombre'], 'C' if liq['modalidad'] == 'c' else 'X',
            importe_ar(liq.get('total') or 0.0), importe_ar(neto), liq.get('estado') or ''))
    lineas.append('Total a pagar: $ %s' % importe_ar(total_neto))
    return '\n'.join(lineas)


def importe_ar(valor):
    """1270497.18 → «1.270.497,18»."""
    texto = '{:,.2f}'.format(round(float(valor), 2))
    return texto.replace(',', '§').replace('.', ',').replace('§', '.')
