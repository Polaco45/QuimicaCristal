# -*- coding: utf-8 -*-
"""Cuentas del día de trabajo. Sin Odoo: se prueban con
    python3 custom-addons/cristal_jornada/tests/test_plan_dia.py

Tiempos dados por Sergio el 11/12/2026:
  · reparto en Río Cuarto: 5 pedidos por hora;
  · envasar: 2 horas cada 1.000 litros;
  · preparar una fabricación: 30 minutos (20 de materia prima y 10 de carga);
  · controlar la materia prima: 5 minutos; lavar el tanque: 10 minutos;
    preparar un pedido: 5 minutos; lavar un bidón de 20 L: 2 minutos (19/11);
  · reparto habitual: 10 a 12 pedidos por día; algún día 20, otros 4 o 5;
  · jornada: 8 a 13 y 17 a 20; sábado 9 a 13; domingo no se trabaja.
Las horas son minutos desde las 0:00, hora de Córdoba.
"""
import math

PEDIDOS_POR_HORA = 5.0
MIN_POR_1000_L = 120.0
MIN_PREPARAR_MP = 20
MIN_CARGAR_TANQUE = 10
MIN_CONTROL_MP = 5
MIN_VISCOSIDAD = 15
MIN_CONTAR_CERRAR = 15
MIN_LAVAR_TANQUE = 10
MIN_LAVAR_BIDON = 2
MIN_ACOMODAR = 10
# Líquidos (no viscosos): cargar el agua y la materia prima lleva 15 a 20
# minutos en total y se mezcla rápido (Sergio, 11/12/2026).
MIN_PREPARAR_MP_LIQUIDO = 10
MIN_HUECO = 15          # un rato libre más corto que esto no se programa
MIN_RELLENO_MAX = 60    # tope de una tarea de rato libre
MIN_ETIQUETAR_POR_100_L = 10
MIN_PREPARAR_PEDIDO = 5
MIN_CONTROL_CARGA = 15
MIN_RENDICION = 15
MIN_RECEPCION = 15
MIN_CONTEO = 60

SEMANA = [(8 * 60, 13 * 60), (17 * 60, 20 * 60)]
SABADO = [(9 * 60, 13 * 60)]


def bloques(fecha, no_se_trabaja=()):
    """Tramos de trabajo de ese día: lista de (desde, hasta) en minutos."""
    if fecha.isoformat() in set(no_se_trabaja) or fecha.weekday() == 6:
        return []
    return list(SABADO if fecha.weekday() == 5 else SEMANA)


def minutos_reparto(pedidos, por_hora=PEDIDOS_POR_HORA):
    return int(math.ceil(max(pedidos, 0) * 60.0 / por_hora))


def minutos_envasado(litros):
    """Múltiplos de 5 minutos, con un mínimo de 10."""
    return max(10, int(math.ceil(max(litros, 0) * MIN_POR_1000_L / 1000.0 / 5.0)) * 5)


def minutos_etiquetar(litros):
    return max(10, int(math.ceil(max(litros, 0) / 100.0)) * MIN_ETIQUETAR_POR_100_L)


def factor_aprendido(pares, minimo=5):
    """pares: [(previsto, real)] de las últimas tareas de ese tipo. Devuelve
    por cuánto multiplicar el tiempo previsto, entre 0,5 y 2. Con pocas
    tareas no corrige nada."""
    pares = [(p, r) for p, r in pares if p and r and r > 0]
    if len(pares) < minimo:
        return 1.0
    f = sum(r for _, r in pares) / float(sum(p for p, _ in pares))
    return min(2.0, max(0.5, round(f, 2)))


def _recortar(tramos, desde):
    out = []
    for a, b in tramos:
        a = max(a, desde)
        if b > a:
            out.append((a, b))
    return out


def armar(tramos, tareas, desde=0):
    """Reparte las tareas, en el orden en que vienen, dentro de los tramos.

    tareas: [{'clave', 'minutos', 'fija': bool, 'entera': bool, 'no_antes': min}]
      · fija: va sí o sí (el reparto); si no entra, queda con 'excede' > 0.
      · entera: no se corta entre la mañana y la tarde (preparar, controlar).
        El envasado sí se puede cortar: sigue a la tarde.
      · no_antes: no puede empezar antes de esa hora.
    Devuelve (puestas, pasan):
      puestas: [{'clave', 'inicio', 'fin', 'excede'}]
      pasan:   claves de lo que no entra hoy y se pasa al día siguiente.
    Una tarea que no entra no frena a las de atrás: si una más corta entra,
    se pone.
    """
    libres = _recortar(tramos, desde)
    puestas, pasan = [], []
    for t in tareas:
        mins = int(t.get('minutos') or 0)
        cand = _recortar(libres, t.get('no_antes') or 0)
        if mins <= 0:
            ini = cand[0][0] if cand else (libres[0][0] if libres else desde)
            puestas.append({'clave': t['clave'], 'inicio': ini, 'fin': ini, 'excede': 0})
            continue
        usados, falta = [], mins
        if t.get('entera'):
            for a, b in cand:
                if b - a >= mins:
                    usados, falta = [(a, a + mins)], 0
                    break
        else:
            for a, b in cand:
                usa = min(b - a, falta)
                usados.append((a, a + usa))
                falta -= usa
                if not falta:
                    break
        if falta and not t.get('fija'):
            pasan.append(t['clave'])
            continue
        if not usados:  # fija y sin lugar: se anota al final del día
            fin_dia = tramos[-1][1] if tramos else desde
            puestas.append({'clave': t['clave'], 'inicio': fin_dia, 'fin': fin_dia, 'excede': mins})
            continue
        puestas.append({'clave': t['clave'], 'inicio': usados[0][0], 'fin': usados[-1][1], 'excede': falta})
        libres = _restar(libres, usados)
    return puestas, pasan


def _restar(libres, usados):
    out = []
    for a, b in libres:
        partes = [(a, b)]
        for ua, ub in usados:
            nuevas = []
            for x, y in partes:
                if ub <= x or ua >= y:
                    nuevas.append((x, y))
                    continue
                if ua > x:
                    nuevas.append((x, ua))
                if ub < y:
                    nuevas.append((ub, y))
            partes = nuevas
        out.extend(partes)
    return out


def minutos_libres(tramos, puestas, desde=0):
    """Minutos de la jornada que quedaron sin tarea (aprox.: lo que dura la
    jornada desde 'desde' menos lo programado que entra)."""
    total = sum(b - a for a, b in _recortar(tramos, desde))
    usado = sum(max(0, (p['fin'] - p['inicio'])) for p in puestas)
    return max(0, total - usado)


def proximo_dia_de_trabajo(fecha, no_se_trabaja=(), sin_jueves=False):
    """El día de trabajo que sigue. sin_jueves: para envasado y fabricación
    (el jueves es reparto de zona con el camión)."""
    import datetime
    d = fecha
    for _ in range(14):
        d = d + datetime.timedelta(days=1)
        if not bloques(d, no_se_trabaja):
            continue
        if sin_jueves and d.weekday() == 3:
            continue
        return d
    return d


def hora_texto(minutos):
    return '%d:%02d' % (minutos // 60, minutos % 60)
