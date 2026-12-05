# -*- coding: utf-8 -*-
"""
Cierre de recepciones — las reglas (decisión pura).

Este archivo NO importa Odoo: recibe datos ya leídos y devuelve qué se hace con ellos.
Así las reglas se prueban sin base (tests/test_cierre_recepciones_reglas.py).

Quién usa qué:
  * models/agent_cierre_recepciones.py busca en Odoo, escribe (solo en modo activo) y
    arma el resumen para el parte diario;
  * este archivo decide: precio de proveedor, flete de Cuarto de Milla y recepciones
    sin factura.

De dónde sale cada regla: docs/cierre-recepciones.md.
"""
from datetime import datetime, timedelta

MARCA = '[Cierre de recepciones]'

# ── Precio de proveedor ────────────────────────────────────────────────────
TOL_IGUAL_PCT = 0.5       # % de diferencia que se toma como el mismo precio (redondeos)
TOL_LISTA_PCT = 1.0       # proveedor con lista: más de 1 % contra la lista no se toca, se informa
INFORMAR_PCT = 10.0       # más de 10 % se actualiza igual, pero se informa como suba o baja grande
CONSULTAR_PCT = 25.0      # más de 25 % no se aplica: lo decide Sergio

CREAR = 'crear'
ACTUALIZAR = 'actualizar'
IGUAL = 'igual'
CONSULTAR = 'consultar'

# ── Flete ─────────────────────────────────────────────────────────────────
CUARTO_DE_MILLA = 'cuarto_de_milla'
SIN_FLETE = 'sin_flete'
RETIRA = 'retira'
DESCONOCIDO = 'desconocido'

FLETE_MERCADERIA_PCT = 4.0
FLETE_MATERIA_PRIMA_PCT = 2.5
CATEGORIA_MATERIAS_PRIMAS = 48
PLANTILLAS_CUNETES_CLORO = (6891, 6893, 7928)

# ── Recepciones sin factura ───────────────────────────────────────────────
DIAS_SIN_FACTURA = 3


# ═════════════════════════ precio de proveedor ═════════════════════════

def neto(precio, descuento=0.0):
    """Precio con el descuento del renglón aplicado."""
    return float(precio or 0.0) * (1.0 - float(descuento or 0.0) / 100.0)


def variacion_pct(anterior, nuevo):
    if not anterior:
        return None
    return (float(nuevo) / float(anterior) - 1.0) * 100.0


def decidir_precio_proveedor(actual_neto, nuevo_neto, con_lista=False, misma_moneda=True):
    """Qué se hace con el precio de proveedor de la ficha después de una factura.

    ``actual_neto``: el neto vigente en la ficha (None si no hay renglón de ese proveedor).
    ``nuevo_neto``: el neto facturado, en la misma unidad que la ficha.
    ``con_lista``: el proveedor trabaja con lista de precios (manda la lista, no la factura).

    Devuelve {'accion', 'variacion', 'motivo', 'informar'}.
    """
    if not nuevo_neto or nuevo_neto <= 0:
        return {'accion': CONSULTAR, 'variacion': None, 'informar': True,
                'motivo': "la factura trae el renglón en $ 0"}
    if not misma_moneda:
        return {'accion': CONSULTAR, 'variacion': None, 'informar': True,
                'motivo': "la factura está en otra moneda que el precio de la ficha"}
    if actual_neto is None:
        return {'accion': CREAR, 'variacion': None, 'informar': True,
                'motivo': "primera compra a este proveedor: se crea el precio"}
    var = variacion_pct(actual_neto, nuevo_neto)
    if var is None:  # precio de ficha en 0: se carga el de la factura
        return {'accion': ACTUALIZAR, 'variacion': None, 'informar': True,
                'motivo': "la ficha tenía el precio en $ 0"}
    if abs(var) <= TOL_IGUAL_PCT:
        return {'accion': IGUAL, 'variacion': var, 'informar': False, 'motivo': "igual"}
    if con_lista:
        if abs(var) <= TOL_LISTA_PCT:
            return {'accion': IGUAL, 'variacion': var, 'informar': False,
                    'motivo': "dentro del 1 % de la lista"}
        return {'accion': CONSULTAR, 'variacion': var, 'informar': True,
                'motivo': "la factura difiere %s de la lista del proveedor" % pct_texto(var)}
    if abs(var) > CONSULTAR_PCT:
        return {'accion': CONSULTAR, 'variacion': var, 'informar': True,
                'motivo': "cambio de %s contra la ficha: verificar la factura" % pct_texto(var)}
    return {'accion': ACTUALIZAR, 'variacion': var, 'informar': abs(var) > INFORMAR_PCT,
            'motivo': "%s contra la ficha" % pct_texto(var)}


# ═════════════════════════ flete de Cuarto de Milla ═════════════════════════

def _normal(texto):
    texto = (texto or '').lower()
    for con, sin in (('á', 'a'), ('é', 'e'), ('í', 'i'), ('ó', 'o'), ('ú', 'u')):
        texto = texto.replace(con, sin)
    return ' '.join(texto.split())


def tipo_flete(campo_ficha, ciudad='', provincia='', proveedor_sin_flete=False):
    """Cómo llega la mercadería de un proveedor.

    ``campo_ficha``: el campo «Flete» de la ficha del proveedor (manda siempre).
    Si está vacío: proveedor de Río Cuarto (ciudad Y provincia Córdoba) o de la lista de
    proveedores sin flete (Makro, Superimperio, Ed Servicios) → sin flete. Si no, no se
    sabe: no se carga y va al parte (criterio fletes_cuarto_de_milla).
    """
    if campo_ficha in (CUARTO_DE_MILLA, SIN_FLETE):
        return campo_ficha
    if campo_ficha == RETIRA:
        return SIN_FLETE
    if proveedor_sin_flete:
        return SIN_FLETE
    if _normal(ciudad) in ('rio cuarto', 'rio iv') and 'cordoba' in _normal(provincia):
        return SIN_FLETE
    return DESCONOCIDO


def es_materia_prima(categoria_ids, plantilla_id):
    """Materia prima: categoría Materias Primas (48, o una hija) o cuñete de cloro pileta."""
    return (CATEGORIA_MATERIAS_PRIMAS in (categoria_ids or ())
            or plantilla_id in PLANTILLAS_CUNETES_CLORO)


def calcular_flete(renglones):
    """``renglones``: lista de (neto_sin_impuestos, es_materia_prima).

    Devuelve {'neto', 'importe', 'porcentaje'} con el importe redondeado al peso, como
    se cargaron los fletes hasta hoy (142.006,50 × 2,5 % = 3.550). ``porcentaje`` es el
    texto para el renglón: «4 %», «2,5 %» o «4 % y 2,5 %» si la factura mezcla.
    """
    neto_total = 0.0
    importe = 0.0
    tasas = set()
    for neto_renglon, mp in renglones:
        tasa = FLETE_MATERIA_PRIMA_PCT if mp else FLETE_MERCADERIA_PCT
        neto_total += neto_renglon
        importe += neto_renglon * tasa / 100.0
        tasas.add(tasa)
    if tasas == {FLETE_MERCADERIA_PCT, FLETE_MATERIA_PRIMA_PCT}:
        texto = "4 % y 2,5 %"
    elif tasas:
        texto = pct_texto(tasas.pop(), signo=False)
    else:
        texto = ''
    return {'neto': round(neto_total, 2), 'importe': float(round(importe)),
            'porcentaje': texto}


def nombre_flete(proveedor, comprobante, neto_total, porcentaje, recepcion):
    """Renglón de la factura del flete, igual que los cargados a mano hasta hoy:
    «Flete Pire Esencias FA-A 00006-00007414 · neto $142.006,50 · 2,5 % · SM/IN/00447»."""
    return "Flete %s %s · neto $%s · %s · %s" % (
        proveedor, comprobante, pesos(neto_total), porcentaje, recepcion)


def referencia_flete(recepcion):
    return "Flete %s" % recepcion


def repartir_neto(neto_renglon, cantidad_facturada, cantidades_por_recepcion):
    """Una factura puede cubrir mercadería de varias recepciones. El neto de cada renglón
    se reparte según lo recibido en cada una (lo que excede lo facturado no suma).

    ``cantidades_por_recepcion``: {recepcion: cantidad recibida de ese renglón de la orden}.
    Devuelve {recepcion: neto}.
    """
    if not cantidad_facturada or not cantidades_por_recepcion:
        return {}
    resto = float(cantidad_facturada)
    reparto = {}
    for recepcion, cantidad in cantidades_por_recepcion.items():
        if resto <= 0:
            break
        usada = min(float(cantidad), resto)
        resto -= usada
        reparto[recepcion] = neto_renglon * usada / float(cantidad_facturada)
    return reparto


# ═════════════════════════ recepciones sin factura ═════════════════════════

def recepciones_sin_factura(recepciones, hoy, dias=DIAS_SIN_FACTURA):
    """``recepciones``: lista de dicts con 'nombre', 'fecha' (date o datetime de
    validación), 'facturada' (bool) y lo que se quiera llevar al parte.
    Devuelve las que tienen más de ``dias`` sin factura, de la más vieja a la más nueva."""
    limite = hoy - timedelta(days=dias)
    salida = []
    for r in recepciones:
        fecha = r.get('fecha')
        if isinstance(fecha, datetime):
            fecha = fecha.date()
        if not fecha or r.get('facturada'):
            continue
        if fecha <= limite:
            item = dict(r)
            item['fecha'] = fecha
            item['dias'] = (hoy - fecha).days
            salida.append(item)
    return sorted(salida, key=lambda x: x['fecha'])


# ═════════════════════════ textos ═════════════════════════

def pesos(valor):
    """142006.5 → «142.006,50»."""
    entero, dec = ('%.2f' % float(valor or 0)).split('.')
    signo = '-' if entero.startswith('-') else ''
    entero = entero.lstrip('-')
    grupos = []
    while entero:
        grupos.insert(0, entero[-3:])
        entero = entero[:-3]
    return '%s%s,%s' % (signo, '.'.join(grupos) or '0', dec)


def pct_texto(valor, signo=True):
    """2.5 → «+2,5 %»; 4.0 → «+4 %»; -12.345 → «-12,3 %»."""
    v = round(float(valor), 1)
    texto = ('%.1f' % abs(v)).rstrip('0').rstrip('.').replace('.', ',')
    if not signo:
        return '%s %%' % texto
    return '%s%s %%' % ('-' if v < 0 else '+', texto)
