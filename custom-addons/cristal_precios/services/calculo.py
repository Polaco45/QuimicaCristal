# -*- coding: utf-8 -*-
"""Cuentas de precios, sin Odoo, para poder probarlas solas.

Criterio único definido por Sergio Ramello el 14/12/2026:

  1. El precio de compra solo cambia con una lista o una factura real.
  2. El precio de venta sube por inflación si en el mes no hubo lista ni compra.
  3. Costo de reposición × margen es el piso: si da más que el precio de venta,
     el precio sube; si da menos, no baja.
  4. Ningún precio de venta baja solo.
  5. Toda suba de costo mueve el precio de venta sola, en lo fabricado y en lo
     comprado (Sergio, 30/12/2026). El tope (100 %) solo frena un error de carga.
  6. Nunca se vende a pérdida, tampoco en los tramos por cantidad.
"""
import math

ESTADO_OK = 'ok'
ESTADO_SOBRE = 'sobre_margen'
ESTADO_BAJO = 'bajo_piso'
ESTADO_ESPERA = 'espera'
ESTADO_REVISAR = 'revisar'

# Un precio se considera «en su margen» si está hasta este % por encima del piso.
TOLERANCIA_OK = 3.0


def redondear(valor, paso=10.0):
    """Redondea al múltiplo de `paso` más cercano (mitad hacia arriba)."""
    if not paso:
        return valor
    return math.floor(valor / paso + 0.5) * paso


def redondear_arriba(valor, paso=10.0):
    """Redondea hacia arriba al múltiplo de `paso` (para pisos)."""
    if not paso:
        return valor
    return math.ceil(round(valor / paso, 6)) * paso


def precio_piso(costo_reposicion, factor, paso=10.0):
    """Precio de lista base que da el costo de reposición por el margen."""
    if not costo_reposicion or costo_reposicion <= 0 or not factor:
        return 0.0
    return redondear(costo_reposicion * factor, paso)


def diferencia_pct(precio, piso):
    """Cuánto está el precio por encima (+) o por debajo (−) del piso, en %."""
    if not piso:
        return 0.0
    return (precio / piso - 1.0) * 100.0


def decidir(precio_actual, piso, tope_suba=100.0):
    """Qué hacer con un producto al comparar su precio con el piso.

    Devuelve (estado, precio_nuevo). `precio_nuevo` es None cuando no hay que
    tocar el precio. Nunca devuelve un precio menor al actual.
    """
    if not piso or piso <= 0:
        return ESTADO_REVISAR, None
    if not precio_actual or precio_actual <= 0:
        # Producto sin precio: toma el de su costo y margen.
        return ESTADO_BAJO, piso
    if piso <= precio_actual:
        dif = diferencia_pct(precio_actual, piso)
        return (ESTADO_OK if dif <= TOLERANCIA_OK else ESTADO_SOBRE), None
    suba = (piso / precio_actual - 1.0) * 100.0
    if suba > tope_suba:
        return ESTADO_ESPERA, piso
    return ESTADO_BAJO, piso


def precio_con_inflacion(precio_actual, ipc_pct, piso=0.0, paso=10.0):
    """Precio de venta con la inflación del mes; nunca queda bajo el piso."""
    if not precio_actual or precio_actual <= 0:
        return precio_actual
    nuevo = redondear(precio_actual * (1.0 + (ipc_pct or 0.0) / 100.0), paso)
    nuevo = max(nuevo, precio_actual)
    if piso and piso > nuevo:
        nuevo = piso
    return nuevo


def corresponde_inflacion(tuvo_lista_o_compra, atado_al_dolar, es_fabricado):
    """La inflación va solo a lo comprado en pesos que no tuvo lista ni compra.

    Lo atado al dólar y lo fabricado siguen a su costo (el piso), no al IPC.
    Lo que tuvo una compra al mismo costo queda como está hasta que el
    proveedor aumente; lo que ya no se compra sigue subiendo por inflación.
    """
    return not (tuvo_lista_o_compra or atado_al_dolar or es_fabricado)


def escalar_tramo(precio_tramo, base_anterior, base_nueva, paso=10.0):
    """Mueve un tramo por cantidad en la misma proporción que el precio base."""
    if not base_anterior or base_anterior <= 0:
        return precio_tramo
    return redondear(precio_tramo * base_nueva / base_anterior, paso)


def piso_lista_derivada(costo_reposicion, margen_minimo=25.0, iva=21.0, paso=10.0):
    """Piso (con IVA) de las listas derivadas: deja al menos `margen_minimo` %."""
    if not costo_reposicion or costo_reposicion <= 0:
        return 0.0
    return redondear_arriba(
        costo_reposicion * (1.0 + iva / 100.0) * (1.0 + margen_minimo / 100.0), paso)


def precio_lista_derivada(precio_base, descuento_pct, paso):
    """Precio que da la fórmula de una lista derivada sobre la lista base."""
    return redondear(precio_base * (1.0 - descuento_pct / 100.0), paso)


def precio_tramo_derivado(precio_fijo, formula, piso):
    """Precio que tiene que tener un tramo por cantidad de una lista derivada.

    `precio_fijo` es el del renglón propio (None si va por fórmula). Devuelve
    None cuando no hay que tocarlo; nunca devuelve menos de lo que hay.
    """
    if precio_fijo is None:
        return piso if formula < piso else None
    objetivo = max(formula, piso)
    return objetivo if precio_fijo < objetivo else None


def leer_ipc(texto):
    """Lee el parámetro del IPC: 'AAAA-MM:2,5' → ('AAAA-MM', 2.5). None si no sirve."""
    if not texto or ':' not in texto:
        return None
    periodo, valor = texto.strip().split(':', 1)
    periodo = periodo.strip()
    try:
        pct = float(valor.strip().replace('%', '').replace(',', '.'))
    except ValueError:
        return None
    if len(periodo) != 7 or periodo[4] != '-' or not (0.0 <= pct <= 50.0):
        return None
    return periodo, pct


# ───────────────────────── listas de empresa (Sergio, 22/12/2026) ─────────────────────────
def armar_canasta(ventas_por_producto, cobertura_pct=65.0):
    """Productos que suman `cobertura_pct` % de lo que compra el cliente.

    `ventas_por_producto` = {product_id: monto}. Devuelve los ids, del que más
    compra al que menos, hasta cubrir ese porcentaje.
    """
    filas = sorted(((m, pid) for pid, m in ventas_por_producto.items() if m and m > 0),
                   key=lambda f: (-f[0], f[1]))
    total = sum(m for m, _pid in filas)
    if total <= 0:
        return []
    canasta, acumulado = [], 0.0
    for monto, pid in filas:
        if acumulado >= total * cobertura_pct / 100.0:
            break
        canasta.append(pid)
        acumulado += monto
    return canasta


def precio_canasta_mes(precio_referencia, precio_lista, descuento_pct, suba_pct=3.0, paso=10.0):
    """Precio de canasta del mes y el descuento sobre la lista que lo da.

    La canasta sube `suba_pct` % en total por mes respecto del precio que tenía
    en la aplicación anterior (`precio_referencia`). Si la lista ya subió más
    que eso (aumento real), se toma el aumento completo. Nunca pasa el precio
    de lista ni baja. Devuelve (precio, descuento %).
    """
    if not precio_lista or precio_lista <= 0:
        return 0.0, 0.0
    siguiendo_lista = redondear(precio_lista * (1.0 - (descuento_pct or 0.0) / 100.0), paso)
    objetivo = siguiendo_lista
    if precio_referencia and precio_referencia > 0:
        objetivo = max(siguiendo_lista, redondear(precio_referencia * (1.0 + suba_pct / 100.0), paso))
    objetivo = min(objetivo, precio_lista)
    descuento = max(0.0, round((1.0 - objetivo / precio_lista) * 100.0, 4))
    return objetivo, descuento


def promedio_mensual(total, dias=90):
    """Promedio por mes de un total vendido en `dias` días."""
    if not dias or dias <= 0:
        return 0.0
    return total / (dias / 30.0)


def decidir_lista_empresa(promedio_mes, minimo, dias_como_grande, dias_de_gracia=90):
    """Qué le corresponde a una empresa con lista de grandes clientes.

    'esperar' durante los primeros `dias_de_gracia` días; después 'grande' si
    promedia `minimo` o más por mes y 'empresa' (lista común) si no llega.
    """
    if dias_como_grande < dias_de_gracia:
        return 'esperar'
    return 'grande' if promedio_mes >= minimo else 'empresa'
