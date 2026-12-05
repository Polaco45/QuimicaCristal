# -*- coding: utf-8 -*-
"""
Vender solo lo que hay (Sergio, diseño de Fabricación del 2/12/2026).

«El vendedor IA no vende lo que no hay: mira el stock y, si no hay, da la fecha en que está
planificado.» Hasta acá los productos de fabricación propia (rubros Fabricación y Fraccionado)
se daban siempre por disponibles («se fabrica a pedido»). Desde el 20/11/2026 ya no se vende
granel: se venden presentaciones envasadas (1, 5, 10 y 20 L) que tienen stock propio, y la
planta trabaja con una cola (piso de 14 días, techo de 60) en vez de fabricar parches para el
día siguiente. Entonces, al confirmar un pedido, cada presentación propia se mira así:

1. stock: lo que hay en el depósito menos lo ya vendido sin entregar alcanza → se confirma;
2. orden: no alcanza, pero hay órdenes de fabricación (envasado) confirmadas que lo cubren →
   se confirma con la fecha de esa orden;
3. sin orden: no alcanza y no hay orden → NO se confirma; se le da al cliente la fecha
   estimada de la cola y el pedido queda anotado para que el Repaso diario lo tome primero
   («vendido sin stock» es el primer lugar de la cola).

Parámetro de sistema `qc.vendesinstock.modo` (regla del repo: todo lo nuevo nace en prueba):
- prueba (o sin parámetro): no frena nada; deja una nota en la cotización con lo que habría
  hecho, para revisarlo contra la realidad;
- activo: aplica lo de arriba;
- apagado: no mira nada (como antes).

La decisión (`evaluar`, `fecha_estimada`) es pura y se prueba sin Odoo
(tests/test_fabricacion_stock.py). Lo de Odoo está en `disponibilidad` y `revisar_pedido`.
"""
import logging
from datetime import date, datetime, time, timedelta

_logger = logging.getLogger(__name__)

PARAM_MODO = 'qc.vendesinstock.modo'
PARAM_NO_SE_TRABAJA = 'qc.fabricacion.no_se_trabaja'   # "2026-12-08,2026-12-25,..."
MODOS = ('apagado', 'prueba', 'activo')

# Calendario de planta (config/fabricacion_repaso del tablero, 4/12/2026): se fabrica y se
# envasa de lunes a viernes menos el jueves (reparto a la zona); el sábado es solo lavado de
# bidones y bases. Feriados y días sin planta, en el parámetro de arriba.
NO_SE_TRABAJA = (date(2026, 12, 8), date(2026, 12, 25), date(2027, 1, 1))
DIAS_SIN_ENVASADO = (3, 5, 6)   # jueves, sábado, domingo (weekday())
# Un lote nuevo lleva tres días de planta: se prepara a la tarde, reposa el día siguiente y se
# envasa a la otra mañana (ciclo del mezclador).
DIAS_DE_COLA = 3
ESTADOS_ORDEN = ('confirmed', 'progress', 'to_close')
NOTA = '[Vender con stock]'


# ───────────────────────────── decisión pura ─────────────────────────────

def evaluar(neto, pedido, ordenes):
    """neto: stock físico menos lo vendido sin entregar. pedido: lo que pide este cliente.
    ordenes: [(fecha, cantidad_pendiente, nombre)] abiertas de ese producto.
    Devuelve {'estado': 'stock'|'orden'|'sin_orden', 'fecha', 'orden', 'falta'}."""
    neto = float(neto or 0.0)
    pedido = float(pedido or 0.0)
    if neto >= pedido:
        return {'estado': 'stock', 'fecha': None, 'orden': None, 'falta': 0.0}
    acumulado = neto
    for fecha, cantidad, nombre in sorted(ordenes, key=lambda o: (o[0], o[2] or '')):
        acumulado += max(float(cantidad or 0.0), 0.0)
        if acumulado >= pedido:
            return {'estado': 'orden', 'fecha': fecha, 'orden': nombre,
                    'falta': pedido - max(neto, 0.0)}
    return {'estado': 'sin_orden', 'fecha': None, 'orden': None,
            'falta': pedido - max(acumulado, 0.0)}


def es_dia_de_envasado(dia, no_se_trabaja=NO_SE_TRABAJA):
    return dia.weekday() not in DIAS_SIN_ENVASADO and dia not in set(no_se_trabaja or ())


def fecha_estimada(hoy, no_se_trabaja=NO_SE_TRABAJA, dias=DIAS_DE_COLA):
    """El día de planta número `dias` contando desde mañana: cuándo queda envasado un lote
    que entra hoy a la cola. Es una estimación: la fecha firme la pone el Repaso diario."""
    dia, cuenta = hoy, 0
    while cuenta < dias:
        dia += timedelta(days=1)
        if es_dia_de_envasado(dia, no_se_trabaja):
            cuenta += 1
    return dia


def fecha_de_la_orden(fecha_orden, hoy):
    """Una orden atrasada (fecha anterior a hoy, sin cerrar) no promete nada antes de hoy."""
    return max(fecha_orden, hoy) if fecha_orden else hoy


# ───────────────────────────── Odoo ─────────────────────────────

def modo(env):
    valor = (env['ir.config_parameter'].sudo().get_param(PARAM_MODO) or '').strip().lower()
    return valor if valor in MODOS else 'prueba'


def no_se_trabaja(env):
    texto = env['ir.config_parameter'].sudo().get_param(PARAM_NO_SE_TRABAJA) or ''
    dias = set(NO_SE_TRABAJA)
    for parte in texto.replace(';', ',').split(','):
        try:
            dias.add(date.fromisoformat(parte.strip()))
        except ValueError:
            continue
    return dias


def aplica(product):
    """Presentación de fabricación propia, con stock propio (no granel, no combo, no servicio)."""
    from .tools.search_products import is_made_to_order, is_granel
    if not product or product.type in ('combo', 'service'):
        return False
    if not getattr(product, 'is_storable', False):
        return False
    return is_made_to_order(product) and not is_granel(product)


def _hoy(env):
    from .helpers import now_ar
    return now_ar(env).date()


def disponibilidad(env, product, pedido):
    """Mira el stock y las órdenes de fabricación de un producto para `pedido` unidades."""
    from .helpers import to_ar
    hoy = _hoy(env)
    neto = (product.qty_available or 0.0) - (product.outgoing_qty or 0.0)
    ordenes = []
    if 'mrp.production' in env:
        for mo in env['mrp.production'].sudo().search(
                [('product_id', '=', product.id), ('state', 'in', ESTADOS_ORDEN)],
                order='date_start asc, id asc'):
            pendiente = (mo.product_qty or 0.0) - (getattr(mo, 'qty_produced', 0.0) or 0.0)
            if pendiente <= 0:
                continue
            dia = to_ar(env, mo.date_start).date() if mo.date_start else hoy
            ordenes.append((fecha_de_la_orden(dia, hoy), pendiente, mo.name))
    r = evaluar(neto, pedido, ordenes)
    r.update({'producto': product.display_name, 'pedido': float(pedido),
              'libre': max(neto, 0.0)})
    if r['estado'] == 'sin_orden':
        r['fecha'] = fecha_estimada(hoy, no_se_trabaja(env))
    return r


def _fmt(dia):
    return f"{dia:%d/%m}" if dia else 'sin fecha'


def revisar_pedido(env, order, lines):
    """Revisa las presentaciones propias de un pedido. Devuelve un dict:
    modo, problemas (lo que frena la confirmación en modo activo), fecha_lista (la fecha
    más tardía de las órdenes que cubren el pedido), detalle (uno por producto que no sale
    del stock) y texto (para la nota y para el bot)."""
    m = modo(env)
    out = {'modo': m, 'problemas': [], 'fecha_lista': None, 'detalle': [], 'texto': ''}
    if m == 'apagado':
        return out
    for line in lines:
        p = line.product_id
        if not aplica(p):
            continue
        r = disponibilidad(env, p, line.product_uom_qty)
        if r['estado'] == 'stock':
            continue
        out['detalle'].append(r)
        if r['estado'] == 'orden':
            if not out['fecha_lista'] or r['fecha'] > out['fecha_lista']:
                out['fecha_lista'] = r['fecha']
        else:
            out['problemas'].append(
                f"no hay stock de {r['producto']} ni orden de fabricación que lo cubra (pide "
                f"{r['pedido']:g}, quedan {r['libre']:g} libres): se fabrica, fecha estimada "
                f"{_fmt(r['fecha'])}")
    salida = getattr(order, 'route_departure_id', False)
    if out['fecha_lista'] and salida and salida.date and out['fecha_lista'] >= salida.date:
        out['problemas'].append(
            f"lo que se está fabricando queda listo el {_fmt(out['fecha_lista'])}, el día de "
            f"la salida del camión ({_fmt(salida.date)}) o después")
    partes = []
    for r in out['detalle']:
        if r['estado'] == 'orden':
            partes.append(f"{r['producto']}: pide {r['pedido']:g}, quedan {r['libre']:g} libres; "
                          f"lo cubre la orden {r['orden']} del {_fmt(r['fecha'])}")
        else:
            partes.append(f"{r['producto']}: pide {r['pedido']:g}, quedan {r['libre']:g} libres; "
                          f"sin orden cargada, fecha estimada de la cola {_fmt(r['fecha'])}")
    out['texto'] = '; '.join(partes)
    return out


def anotar(order, revision, confirmado):
    """Nota interna en la cotización (la lee el Repaso diario: «vendido sin stock»)."""
    if not revision.get('detalle'):
        return
    if revision['modo'] == 'prueba':
        cabeza = f"{NOTA} Modo prueba: no frené nada. En activo habría"
        cabeza += (" confirmado con fecha" if not revision['problemas'] else " dejado sin confirmar")
    elif confirmado:
        cabeza = f"{NOTA} Confirmado con fecha de fabricación {_fmt(revision['fecha_lista'])}"
    else:
        cabeza = f"{NOTA} NO confirmado: espera fabricación"
    try:
        order.with_context(from_cristal_agent=True).message_post(
            body=f"{cabeza}. {revision['texto']}.", message_type='comment',
            subtype_xmlid='mail.mt_note')
    except Exception:  # noqa: BLE001 — la nota no frena la venta
        _logger.exception("No pude dejar la nota de stock en %s", order.name)


def compromiso_utc(env, dia, hora=9.0):
    """Fecha comprometida a las 9:00 de Argentina, como datetime naive UTC (como Odoo)."""
    import pytz
    from .helpers import tz_ar
    local = tz_ar(env).localize(datetime.combine(dia, time(int(hora), 0)))
    return local.astimezone(pytz.utc).replace(tzinfo=None)
