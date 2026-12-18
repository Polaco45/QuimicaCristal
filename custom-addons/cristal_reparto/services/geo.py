# -*- coding: utf-8 -*-
"""Ubicar clientes en el mapa para el reparto, con control cruzado.

Medición del 11/12/2026 sobre 218 clientes reales con envío: el geocodificador
de cristal_ruteo (georef) ubicó bien solo el 59 %. Fallaba por dos motivos:
  1) direcciones «sucias»: aclaraciones entre paréntesis, barrio, «esq.»,
     «Nte», abreviaturas, número pegado a la calle;
  2) calles que georef no tiene numeradas y OpenStreetMap sí.

Acá: se limpia la dirección, se busca en georef Y en OpenStreetMap
(Nominatim), y solo se da por «Ubicado» cuando la dirección aparece con su
número EN LOS DOS mapas y los dos coinciden (y es la misma calle). Si no coinciden, si lo encontró uno solo, o solo se
encontró la calle, queda «Revisar». La ubicación definitiva la da el GPS del
reparto al entregar (ver reparto_parada._aprender_ubicacion).

No guarda nada por sí mismo: devuelve el resultado y el que llama lo escribe.
"""
import logging
import math
import re
import time

import requests

_logger = logging.getLogger(__name__)

NOMINATIM_URL = 'https://nominatim.openstreetmap.org/search'
USER_AGENT = 'cristal-reparto/1.0 (Odoo)'
TIMEOUT = 8
COINCIDEN_M = 250          # georef y OpenStreetMap «coinciden» si están a menos de esto
PAUSA_NOMINATIM = 1.1      # Nominatim pide una consulta por segundo como máximo

# Barrios que la gente carga como si fueran ciudad.
BARRIOS_DE_RIO_CUARTO = {'banda norte', 'banda sur', 'alberdi', 'centro', 'bimaco',
                         'las ferias', 'jardin norte', 'abilene', 'barrio norte'}

_ultima_nominatim = [0.0]


def _sin_acentos(s):
    import unicodedata
    return ''.join(c for c in unicodedata.normalize('NFD', s or '') if unicodedata.category(c) != 'Mn')


def distancia_m(a, b):
    """Metros entre dos (lat, lon)."""
    r = 6371000.0
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def localidad_real(city):
    """La ciudad a buscar: un barrio de Río Cuarto cargado como ciudad → Río Cuarto."""
    c = (city or '').strip()
    if not c or _sin_acentos(c).lower() in BARRIOS_DE_RIO_CUARTO:
        return 'Río Cuarto'
    return c


def limpiar(street):
    """Devuelve (dirección limpia, tiene_numero). Saca lo que no es calle y altura."""
    s = ' ' + (street or '') + ' '
    s = re.sub(r'\(.*?\)', ' ', s)                       # aclaraciones entre paréntesis
    s = re.split(r'\s[-–]\s', s)[0]                       # «Calle 123 - portón verde»
    s = s.split(',')[0]                                   # «Calle 123, Barrio X, Ciudad»
    s = re.sub(r'(?i)\b(b[°º]|barrio)\s.*$', ' ', s)      # barrio al final
    s = re.sub(r'(?i)^\s*(edificio|complejo)\s+', ' ', s)  # «Edificio Alberdi 1240»
    s = re.sub(r'(?i)\b(n[°º]|nro\.?|num\.?|numero)\s*', ' ', s)
    s = re.sub(r'(?i)\s+esq(\.|uina)?\s+', ' y ', s)      # esquina → intersección
    s = re.sub(r'(?i)\b(nte|norte|sud|sur|oeste|este)\.?(?=\s+\d)', ' ', s)  # «Tejerina Nte 502»
    s = re.sub(r'(?i)\bs\s*/\s*n\b', ' ', s)              # «S/N»: sin número
    s = re.sub(r'([A-Za-zÁÉÍÓÚáéíóúÑñ])(\d)', r'\1 \2', s)  # «Sarmiento1989»
    s = re.sub(r'(\d)\.(?=\s|$)', r'\1', s)                 # «1380.» → «1380»
    s = re.sub(r'\s+', ' ', s).strip(' .,-')
    s = _cortar_despues_de_la_altura(s)
    # Tiene altura si termina en un número y queda nombre de calle sin ese número
    # («Calle 24» no tiene altura: el 24 es el nombre). Una esquina también vale.
    tiene_numero = bool(' y ' in s.lower() or partir_altura(s)[1])
    return s, tiene_numero


def _cortar_despues_de_la_altura(s):
    """Corta lo que viene después de la altura: «Guardias Nacionales 1380
    Descargar por atrás» → «Guardias Nacionales 1380»; «Losino 503 entre A y B»
    → «Losino 503». La altura es el primer número que viene después de un
    nombre de verdad (en «Calle 9 650» el 9 es el nombre y la altura es 650)."""
    tokens = list(re.finditer(r'\S+', s))
    hubo_nombre = False
    for t in tokens:
        palabra = _sin_acentos(t.group()).lower().strip('.,')
        if palabra.isdigit():
            if hubo_nombre:
                return s[:t.end()].strip(' .,-')
            hubo_nombre = True        # «Calle 9 …»: el 9 es parte del nombre
        elif palabra and palabra not in GENERICAS and palabra != 'km':
            hubo_nombre = True
    return s


ABREVIATURAS = [
    (r'(?i)\bav(da|enida)?\.?\s+', 'Avenida '),
    (r'(?i)\b(bv|bvar|bvard|bvd|blvd|boulevard|bulevar)\.?\s+', 'Bulevar '),
    (r'(?i)\b(pje|psje|pasaje)\.?\s+', 'Pasaje '),
    (r'(?i)\bgral\.?\s+', 'General '),
    (r'(?i)\bcnel\.?\s+', 'Coronel '),
    (r'(?i)\bdr\.?\s+', 'Doctor '),
    (r'(?i)\bpte\.?\s+', 'Presidente '),
    (r'(?i)\bsta\.?\s+', 'Santa '),
]
PREFIJOS = r'(?i)^(avenida|bulevar|pasaje|calle)\s+'


def candidatos(street):
    """Variantes a probar, de la más parecida a lo cargado a la más simple."""
    limpia, _num = limpiar(street)
    expandida = limpia
    for pat, rep in ABREVIATURAS:
        expandida = re.sub(pat, rep, expandida)
    sin_prefijo = re.sub(PREFIJOS, '', expandida)
    vistos, out = set(), []
    for c in (limpia, expandida, sin_prefijo):
        k = c.lower()
        if c and k not in vistos:
            vistos.add(k)
            out.append(c)
    return out


GENERICAS = {'calle', 'avenida', 'av', 'avda', 'bulevar', 'boulevard', 'bv', 'pasaje', 'pje',
             'general', 'gral', 'doctor', 'dr', 'presidente', 'pte', 'coronel', 'cnel', 'ingeniero',
             'ing', 'santa', 'san', 'de', 'del', 'la', 'las', 'los', 'el', 'y', 'ruta', 'nacional',
             'provincial', 'cordoba', 'rio', 'cuarto', 'argentina'}


def partir_altura(texto):
    """(palabras del nombre, altura o None). La altura es el número del final
    solo si antes queda un nombre de verdad: en «Calle 24» el 24 es el nombre;
    en «Calle 9 650» la altura es 650 y la calle «9»."""
    t = _sin_acentos(texto or '').lower().split(',')[0]
    palabras = re.findall(r'[a-z]+|\d+', t)
    if len(palabras) > 1 and palabras[-1].isdigit() \
            and any(p not in GENERICAS for p in palabras[:-1]):
        return palabras[:-1], palabras[-1]
    return palabras, None


def nombre_calle(texto):
    """Solo el nombre propio de la calle, para comparar: sin altura, sin
    palabras genéricas, sin acentos, en minúscula. «Av. Gral. Paz 1000» → «paz»."""
    palabras, _altura = partir_altura(texto)
    return ' '.join(p for p in palabras if p not in GENERICAS)


def misma_calle(buscada, encontrada):
    """True si la calle encontrada es la que se buscó (tolera errores de tipeo:
    «Velez Sarfield» = «Vélez Sarsfield»). «Calle 9» NO es «9 de Julio».
    Intersecciones («A y B»): alcanza con que coincida una de las dos."""
    import difflib
    partes = [p for p in re.split(r'(?i)\s+y\s+', buscada or '') if p.strip()] or [buscada or '']
    enc = nombre_calle(encontrada)
    if not enc:
        return False
    for parte in partes:
        b = nombre_calle(parte)
        if not b:
            continue
        if b == enc or difflib.SequenceMatcher(None, b, enc).ratio() >= 0.8:
            return True
        corto, largo = sorted((b, enc), key=len)
        if corto in largo and len(corto) >= 0.7 * len(largo):
            return True
        # «Sobremonte» vs «Rafael de Sobremonte»: todas las palabras buscadas están, y no es solo un número
        pb, pe = set(b.split()), set(enc.split())
        if pb <= pe and any(not w.isdigit() for w in pb):
            return True
        # «Manuel Belgrano» vs «Belgrano»: el mapa la nombra más corta (con un apellido de verdad)
        if pe <= pb and any(len(w) >= 5 and not w.isdigit() for w in pe):
            return True
    return False


def _nominatim(direccion, localidad, provincia):
    """(lat, lon, exacto, etiqueta) o None. exacto = encontró el número de casa."""
    espera = PAUSA_NOMINATIM - (time.time() - _ultima_nominatim[0])
    if espera > 0:
        time.sleep(espera)
    try:
        resp = requests.get(NOMINATIM_URL, params={
            'q': '%s, %s, %s, Argentina' % (direccion, localidad, provincia),
            'format': 'json', 'limit': 1, 'countrycodes': 'ar', 'addressdetails': 1,
        }, headers={'User-Agent': USER_AGENT}, timeout=TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
    finally:
        _ultima_nominatim[0] = time.time()
    if not data:
        return None
    r = data[0]
    a = r.get('address') or {}
    exacto = bool(a.get('house_number')) or r.get('addresstype') in ('building', 'house')
    calle = a.get('road') or a.get('pedestrian') or a.get('footway') or ''
    ciudad = a.get('city') or a.get('town') or a.get('village') or a.get('municipality') or ''
    return float(r['lat']), float(r['lon']), exacto, calle, ciudad, r.get('display_name', '')[:120]


def misma_ciudad(buscada, encontrada):
    import difflib
    b = _sin_acentos(buscada or '').lower().strip()
    e = _sin_acentos(encontrada or '').lower().strip()
    if not e:
        return True   # OpenStreetMap a veces no trae ciudad: no se descarta por eso
    return b == e or b in e or e in b or difflib.SequenceMatcher(None, b, e).ratio() >= 0.8


def buscar(partner):
    """Busca la ubicación de un cliente. Devuelve un dict:
        {'lat', 'lon', 'estado': 'ok'|'review'|'failed'|'no_address', 'mensaje'}
    lat/lon pueden faltar si no se encontró nada. Nunca lanza excepciones.
    Un resultado solo cuenta si la calle encontrada es la buscada (misma_calle)
    y, en OpenStreetMap, si es de la misma ciudad."""
    street = (partner.street or '').strip()
    if not street:
        return {'estado': 'no_address', 'mensaje': "Sin dirección cargada."}
    localidad = localidad_real(partner.city)
    provincia = (partner.state_id.name or 'Córdoba').strip()
    tiene_numero = limpiar(street)[1]
    geo_g = geo_n = None
    aprox = None
    descartes = []
    for cand in candidatos(street):
        try:
            if not geo_g:
                r = partner._georef_lookup(cand, localidad, provincia)
                if r and misma_calle(cand, r[2] or ''):
                    geo_g = (r[0], r[1], r[2] or cand)
                elif r:
                    descartes.append("georef dio «%s»" % r[2])
        except Exception as e:  # noqa: BLE001
            _logger.warning("Reparto geo: georef falló para %r: %s", cand, e)
        try:
            if not geo_n:
                r = _nominatim(cand, localidad, provincia)
                if r and not (misma_calle(cand, r[3]) and misma_ciudad(localidad, r[4])):
                    descartes.append("OpenStreetMap dio «%s, %s»" % (r[3], r[4]))
                elif r and r[2]:
                    geo_n = (r[0], r[1], "%s, %s" % (r[3], r[4]))
                elif r and not aprox:
                    aprox = (r[0], r[1], "calle encontrada, sin la altura: %s, %s" % (r[3], r[4]))
        except Exception as e:  # noqa: BLE001
            _logger.warning("Reparto geo: OpenStreetMap falló para %r: %s", cand, e)
        if geo_g and geo_n:
            break
    if not tiene_numero:
        mejor = geo_g or geo_n or aprox
        if mejor:
            return {'lat': mejor[0], 'lon': mejor[1], 'estado': 'review',
                    'mensaje': "La dirección no tiene número: ubicación aproximada (%s)." % mejor[2]}
        return {'estado': 'failed', 'mensaje': "No se encontró la dirección (y no tiene número)."}
    if geo_g and geo_n:
        d = distancia_m(geo_g, geo_n)
        if d <= COINCIDEN_M:
            return {'lat': geo_g[0], 'lon': geo_g[1], 'estado': 'ok',
                    'mensaje': "Ubicado: georef y OpenStreetMap coinciden (%d m). %s" % (d, geo_g[2])}
        return {'lat': geo_g[0], 'lon': geo_g[1], 'estado': 'review',
                'mensaje': "Revisar: georef y OpenStreetMap no coinciden (%d m de diferencia)." % d}
    if geo_g or geo_n:
        g = geo_g or geo_n
        fuente = 'georef' if geo_g else 'OpenStreetMap'
        # Un solo mapa NO alcanza (control contra Google Maps, 11/12/2026: de 5 ubicados con
        # un solo mapa, uno estaba a 3 km). Se usa para ordenar, pero queda «Revisar»
        # hasta que el GPS del reparto lo confirme en la primera entrega.
        return {'lat': g[0], 'lon': g[1], 'estado': 'review',
                'mensaje': "Revisar: lo encontró un solo mapa (%s); lo confirma el GPS en la primera entrega. %s"
                           % (fuente, g[2])}
    if aprox:
        return {'lat': aprox[0], 'lon': aprox[1], 'estado': 'review', 'mensaje': "Revisar: " + aprox[2]}
    detalle = (" Descartado por no ser la misma calle: " + "; ".join(descartes[:2]) + ".") if descartes else ""
    return {"estado": "failed", "mensaje": "No se encontró la dirección. Revisá calle, altura y ciudad." + detalle}
