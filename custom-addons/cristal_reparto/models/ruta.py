# -*- coding: utf-8 -*-
"""Cuentas del recorrido, sin Odoo: distancias y orden de las paradas.

Va aparte para poder probarlo solo (tests/test_ruta.py corre con python a secas).
"""
import math

RADIO_TIERRA_KM = 6371.0


def distancia_km(a, b):
    """Distancia en línea recta entre dos puntos (lat, lon), en km."""
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * RADIO_TIERRA_KM * math.asin(min(1.0, math.sqrt(h)))


def ordenar_paradas(origen, paradas):
    """Ordena las paradas de una vuelta que sale de `origen` y vuelve a `origen`.

    paradas: lista de dicts {'id', 'lat', 'lon', 'desde', 'hasta'}; 'desde' y
    'hasta' son horas decimales (12.0 = mediodía) o None si no tiene horario.

    Regla (Sergio, 10/12/2026): por cercanía, pero respetando las horas. Las
    paradas con hora «desde» van al final de la vuelta, de la más temprana a la
    más tarde; las que tienen «hasta» sin «desde» van primero, la que vence antes
    primero; el resto por vecino más cercano. Las que no están ubicadas en el
    mapa quedan al final de su grupo.

    Devuelve (ids en orden, km en línea recta con ida y vuelta).
    """
    def ubicada(p):
        return bool(p.get('lat')) and bool(p.get('lon'))

    urgentes = sorted([p for p in paradas if p.get('hasta') is not None and p.get('desde') is None],
                      key=lambda p: p['hasta'])
    tardias = sorted([p for p in paradas if p.get('desde') is not None],
                     key=lambda p: (p['desde'], p.get('hasta') or 24))
    libres = [p for p in paradas if p.get('desde') is None and p.get('hasta') is None]

    orden, km, cur = [], 0.0, origen

    def visitar(p):
        nonlocal km, cur
        orden.append(p['id'])
        if ubicada(p):
            km += distancia_km(cur, (p['lat'], p['lon']))
            cur = (p['lat'], p['lon'])

    for p in urgentes:
        visitar(p)
    pend = [p for p in libres if ubicada(p)]
    while pend:
        mejor = min(pend, key=lambda p: distancia_km(cur, (p['lat'], p['lon'])))
        pend.remove(mejor)
        visitar(mejor)
    for p in libres:
        if not ubicada(p):
            visitar(p)
    for p in tardias:
        visitar(p)
    if orden and cur != origen:
        km += distancia_km(cur, origen)
    return orden, round(km, 1)


def km_del_recorrido(puntos):
    """Km de una lista de puntos (lat, lon) en orden. Descarta saltos de GPS
    de menos de 15 m (ruido con el vehículo parado)."""
    km, prev = 0.0, None
    for p in puntos:
        if prev is not None:
            d = distancia_km(prev, p)
            if d < 0.015:
                continue
            km += d
        prev = p
    return round(km, 1)


def distancia_a_ruta_km(punto, ruta):
    """Distancia de un punto a la ruta prevista (lista de (lat, lon) en orden),
    medida contra cada tramo recto. Sirve para avisar desvíos."""
    if not ruta:
        return 0.0
    if len(ruta) == 1:
        return distancia_km(punto, ruta[0])
    k = math.cos(math.radians(punto[0]))

    def plano(q):
        return ((q[1] - punto[1]) * k * 111.32, (q[0] - punto[0]) * 110.57)

    mejor = None
    for i in range(len(ruta) - 1):
        ax, ay = plano(ruta[i])
        bx, by = plano(ruta[i + 1])
        dx, dy = bx - ax, by - ay
        largo2 = dx * dx + dy * dy
        t = 0.0 if not largo2 else max(0.0, min(1.0, -(ax * dx + ay * dy) / largo2))
        d = math.hypot(ax + t * dx, ay + t * dy)
        mejor = d if mejor is None else min(mejor, d)
    return mejor
