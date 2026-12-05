# -*- coding: utf-8 -*-
"""
Precio de venta en L.C 1 cuando cambia el costo de reposición — las reglas (puras).

No importa Odoo. Lo usa models/agent_cierre_recepciones.py cuando una factura cambia el
precio de proveedor de un producto comprado. Es la parte «se aplica en el momento» de la
skill precios-quimica-cristal (pasos 3, 4, 5 y 7 bis); el día de actualización (IPC y
dólar del 15) sigue en su tarea.
"""
import math
import re

LC1 = 19
LISTAS_CON_PISO = (33, 6, 20)        # L.E 2, Mayorista, L.C 2
PISO_FACTOR = 1.21 * 1.25            # IVA contra IVA y 25 % de margen
CONSULTAR_PCT = 25.0
IGUAL_PCT = 0.5
PRECIOS_DE_RELLENO = (0.0, 1.0)      # renglón en $ 0 o $ 1: se toma como sin precio

APLICAR = 'aplicar'
IGUAL = 'igual'
CONSULTAR = 'consultar'
A_MANO = 'a_mano'
SIN_MARGEN = 'sin_margen'


def factor_categoria(categorias_de_raiz_a_hoja, descuentos_por_categoria):
    """Factor de la categoría más específica que tenga regla en L.C 1.

    ``categorias_de_raiz_a_hoja``: ids del parent_path (raíz primero).
    ``descuentos_por_categoria``: {categ_id: price_discount} de las reglas de L.C 1
    (un margen de 140 % es price_discount = -140 → factor 2,4).
    Devuelve None si ninguna categoría tiene regla.
    """
    for categ in reversed(list(categorias_de_raiz_a_hoja or ())):
        if categ in descuentos_por_categoria:
            return 1.0 - float(descuentos_por_categoria[categ]) / 100.0
    return None


def pct_flete(tipo_flete, es_materia_prima):
    """Flete para el costo de reposición (skill de precios, paso 3): sin flete 0 %;
    materia prima y cuñetes 2,5 %; el resto 4 %."""
    if tipo_flete in ('sin_flete', 'retira'):
        return 0.0
    return 2.5 if es_materia_prima else 4.0


def costo_reposicion(neto_proveedor, flete_pct, cotizacion=1.0):
    """Neto del proveedor (en su moneda) × cotización × (1 + flete)."""
    return float(neto_proveedor) * float(cotizacion or 1.0) * (1.0 + float(flete_pct) / 100.0)


def redondear(valor, a=10):
    return float(int(math.floor(float(valor) / a + 0.5)) * a)


def precio_calculado(cr, factor):
    return redondear(cr * factor, 10)


def decidir(actual, calculado, a_mano=False):
    """Qué se hace con el renglón de L.C 1. Devuelve {'accion', 'variacion', 'motivo'}."""
    if a_mano:
        return {'accion': A_MANO, 'variacion': None,
                'motivo': "precio puesto a mano: no se toca"}
    if actual is None or float(actual) in PRECIOS_DE_RELLENO:
        return {'accion': APLICAR, 'variacion': None, 'motivo': "no tenía precio de venta"}
    var = (calculado / float(actual) - 1.0) * 100.0
    if abs(var) <= IGUAL_PCT:
        return {'accion': IGUAL, 'variacion': var, 'motivo': "igual"}
    if abs(var) > CONSULTAR_PCT:
        return {'accion': CONSULTAR, 'variacion': var,
                'motivo': "cambia más de 25 %: lo decide Sergio"}
    return {'accion': APLICAR, 'variacion': var, 'motivo': "cambio de costo"}


def es_a_mano(write_date_iso, precio, ultimo_aplicado, corte_iso='2026-10-02 07:00:00'):
    """Skill de precios, paso 5: el renglón cambió a mano si se escribió después del corte
    y no figura en ninguna nota «[Agente precios] Aplicado», o si su precio es distinto al
    de la última nota en que figura (``ultimo_aplicado``: precio o None)."""
    if ultimo_aplicado is None:
        return bool(write_date_iso) and str(write_date_iso) > corte_iso
    return abs(float(precio) - float(ultimo_aplicado)) > 0.5


def piso(cr):
    """Precio mínimo con IVA en L.E 2, Mayorista y L.C 2: CR × 1,5125, a $10 para arriba."""
    return float(math.ceil(float(cr) * PISO_FACTOR / 10.0) * 10)


def precio_formula(precio_lc1, descuento_pct, redondeo):
    """Precio que da la fórmula de una lista basada en L.C 1."""
    valor = float(precio_lc1) * (1.0 - float(descuento_pct or 0.0) / 100.0)
    return redondear(valor, redondeo) if redondeo else valor


def renglones_piso(tramos_lc1, cr, descuento_pct, redondeo):
    """``tramos_lc1``: [(min_quantity, precio)] de L.C 1 para el producto.
    Devuelve [(min_quantity, precio_fijo o None)]: precio fijo donde la fórmula no llega al
    piso; None donde la fórmula ya lo supera (el renglón propio vuelve a fórmula)."""
    minimo = piso(cr)
    salida = []
    for cantidad, precio in tramos_lc1:
        formula = precio_formula(precio, descuento_pct, redondeo)
        salida.append((cantidad, minimo if formula < minimo else None))
    return salida


def parsear_nota_aplicado(texto):
    """De una nota «[Agente precios] Aplicado …» saca {item_id: precio}. Las notas escriben
    cada renglón como ``item_id:precio`` en medio del texto, por ejemplo
    «48230:7740 (Raid aerosol, …)» o «(50116:6950)»."""
    salida = {}
    for item, precio in re.findall(r'(?<![\d.,:])(\d{3,}):(\d+(?:\.\d+)?)(?![\d:])', texto or ''):
        salida[int(item)] = float(precio)
    return salida
