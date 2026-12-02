# -*- coding: utf-8 -*-
"""
Lectura de la página de cotizaciones del Banco de la Nación Argentina.

Funciones PURAS: no importan Odoo ni hacen pedidos de red, así se prueban con
Python suelto (ver tests/test_bna_parser.py).

Regla de Sergio: el tipo de cambio es el dólar BILLETE VENDEDOR. Nunca divisa.
Por eso este lector es tolerante con el formato (etiquetas, clases, orden de
columnas, separadores) pero estricto con el significado: si no puede asegurar
que la tabla es la de billetes y que la columna es «Venta», no devuelve nada.
"""
import re
import unicodedata
from datetime import date

from lxml import html as lxml_html


class BnaParseError(Exception):
    """No se pudo leer la cotización con seguridad. El mensaje dice por qué."""


# Monedas que el banco publica solo en la tabla de DIVISAS. Si una tabla sin
# rótulo las trae, no es la de billetes.
SOLO_DIVISAS = ('libra', 'franco', 'yen', 'canadiense', 'corona', 'yuan', 'australiano')

_RE_FECHA = re.compile(r'(?<!\d)(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})(?!\d)')
_RE_HORA = re.compile(r'hora\s+(?:de\s+)?actualizacion\s*:?\s*(\d{1,2}[:.]\d{2})')
_RE_XML_DECL = re.compile(r'^\s*<\?xml[^>]*\?>')
_RE_NUMERO = re.compile(r'\d[\d.,]*')


def _plano(texto):
    """Minúsculas, sin acentos y con los espacios colapsados."""
    texto = unicodedata.normalize('NFKD', texto or '')
    texto = ''.join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r'\s+', ' ', texto).strip().lower()


def _clave(texto):
    """Solo letras y números: «Dolar U.S.A» → «dolarusa»."""
    return re.sub(r'[^a-z0-9]', '', _plano(texto))


def parse_amount(texto):
    """Convierte un importe escrito a la argentina o con punto decimal.

    «1640,00» → 1640.0 · «1.640,00» → 1640.0 · «1617.0000» → 1617.0 · «$ 1.640» → 1640.0
    Devuelve None si no hay un número.
    """
    encontrado = _RE_NUMERO.search(texto or '')
    if not encontrado:
        return None
    crudo = encontrado.group(0).rstrip('.,')
    if ',' in crudo and '.' in crudo:
        # El separador que aparece último es el decimal.
        if crudo.rfind(',') > crudo.rfind('.'):
            crudo = crudo.replace('.', '').replace(',', '.')
        else:
            crudo = crudo.replace(',', '')
    elif ',' in crudo:
        if crudo.count(',') == 1:
            crudo = crudo.replace(',', '.')
        else:
            crudo = crudo.replace(',', '')
    elif '.' in crudo:
        partes = crudo.split('.')
        # Varios puntos, o un solo punto seguido de 3 cifras exactas («1.640»):
        # es separador de miles. Si no, es decimal («1617.0000», «1640.5»).
        if len(partes) > 2 or (len(partes[1]) == 3 and 1 <= len(partes[0]) <= 3):
            crudo = crudo.replace('.', '')
    try:
        return float(crudo)
    except ValueError:
        return None


def parse_date(texto):
    """Primera fecha día/mes/año del texto («2/12/2026»), o None."""
    encontrado = _RE_FECHA.search(texto or '')
    if not encontrado:
        return None
    dia, mes, anio = (int(x) for x in encontrado.groups())
    try:
        return date(anio, mes, dia)
    except ValueError:
        return None


def _rotulo(tabla):
    """'billete', 'divisa' o None, según el id o la clase de la tabla o de lo que la contiene."""
    nodo = tabla
    while nodo is not None:
        marca = _plano('%s %s' % (nodo.get('id') or '', nodo.get('class') or ''))
        if 'billete' in marca:
            return 'billete'
        if 'divisa' in marca:
            return 'divisa'
        nodo = nodo.getparent()
    return None


def _leer_tabla(tabla):
    """Datos de una tabla de cotizaciones, o None si no tiene columna «Venta» y fila del dólar."""
    filas = []
    for fila in tabla.iter('tr'):
        celdas = [c.text_content() for c in fila if c.tag in ('th', 'td')]
        if celdas:
            filas.append(celdas)

    col_venta = col_compra = None
    fecha = None
    for celdas in filas:
        claves = [_clave(c) for c in celdas]
        if 'venta' in claves:
            col_venta = claves.index('venta')
            col_compra = claves.index('compra') if 'compra' in claves else None
            fecha = parse_date(' '.join(celdas))
            break
    if col_venta is None:
        return None
    if fecha is None:
        # La fecha puede estar en un título de la tabla, fuera de la fila de encabezado.
        fecha = parse_date(tabla.text_content())

    monedas = [_clave(celdas[0]) for celdas in filas]
    dolar = None
    for celdas in filas:
        nombre = _clave(celdas[0])
        if nombre.startswith('dolar') and 'canad' not in nombre and 'austral' not in nombre:
            dolar = celdas
            break
    if dolar is None or len(dolar) <= col_venta:
        return None

    return {
        'rotulo': _rotulo(tabla),
        'monedas': monedas,
        'fecha': fecha,
        'venta': parse_amount(dolar[col_venta]),
        'compra': (parse_amount(dolar[col_compra])
                   if col_compra is not None and len(dolar) > col_compra else None),
    }


def parse_billete_venta(contenido):
    """Lee «Dolar U.S.A · billete · venta» del HTML de la página del banco.

    contenido: bytes o str con el HTML.
    Devuelve {'venta': float, 'compra': float|None, 'fecha': date|None,
              'hora': 'HH:MM'|None, 'identificada_por': 'rotulo'|'monedas'}.
    Lanza BnaParseError si no puede asegurar que es billete vendedor.
    """
    if not contenido or not contenido.strip():
        raise BnaParseError("la página vino vacía")
    if isinstance(contenido, bytes):
        # Se decodifica acá para no depender de que lxml adivine la codificación.
        try:
            contenido = contenido.decode('utf-8')
        except UnicodeDecodeError:
            contenido = contenido.decode('latin-1')
    contenido = _RE_XML_DECL.sub('', contenido)
    try:
        documento = lxml_html.fromstring(contenido)
    except Exception as e:  # noqa: BLE001 — lxml lanza varios tipos según el contenido
        raise BnaParseError("no se pudo interpretar el HTML (%s)" % e)

    tablas = [t for t in (_leer_tabla(tabla) for tabla in documento.iter('table')) if t]
    if not tablas:
        raise BnaParseError(
            "no hay ninguna tabla con columna «Venta» y fila del dólar (¿cambió la página?)")

    candidatas = [t for t in tablas if t['rotulo'] == 'billete']
    como = 'rotulo'
    if not candidatas:
        # Sin rótulo de billetes: se acepta una tabla sin rótulo de divisas y que
        # no traiga ninguna moneda de las que solo se publican como divisa.
        candidatas = [
            t for t in tablas
            if t['rotulo'] is None
            and not any(marca in moneda for moneda in t['monedas'] for marca in SOLO_DIVISAS)
        ]
        como = 'monedas'
    if not candidatas:
        raise BnaParseError("solo se encontró la tabla de divisas; no se carga divisa")
    if len(candidatas) > 1:
        raise BnaParseError(
            "hay %s tablas que podrían ser la de billetes; no se puede asegurar cuál es"
            % len(candidatas))

    tabla = candidatas[0]
    if tabla['venta'] is None:
        raise BnaParseError("la celda de venta del dólar billete no tiene un número")

    hora = _RE_HORA.search(_plano(documento.text_content()))
    return {
        'venta': tabla['venta'],
        'compra': tabla['compra'],
        'fecha': tabla['fecha'],
        'hora': hora.group(1).replace('.', ':') if hora else None,
        'identificada_por': como,
    }


def revisar_cotizacion(cotizacion, hoy, ultimo_valor=None, tope_pct=10.0):
    """Controles antes de cargar. Devuelve '' si pasa, o el motivo por el que no.

    cotizacion:   lo que devuelve parse_billete_venta().
    hoy:          fecha de hoy en Argentina.
    ultimo_valor: pesos por dólar del último tipo de cambio cargado (None = no hay).
    tope_pct:     variación máxima permitida contra ultimo_valor, en por ciento.
    """
    venta = cotizacion.get('venta')
    if not isinstance(venta, (int, float)) or venta != venta or venta <= 0:
        return "el valor leído no es un número positivo (%r)" % (venta,)
    fecha = cotizacion.get('fecha')
    if fecha is None:
        return "no se pudo leer la fecha de la cotización"
    if fecha != hoy:
        return ("la cotización publicada es del %s y hoy es %s (feriado o página sin actualizar)"
                % (fecha.strftime('%d/%m/%Y'), hoy.strftime('%d/%m/%Y')))
    if ultimo_valor and ultimo_valor > 0:
        variacion = abs(venta - ultimo_valor) / ultimo_valor * 100.0
        if variacion > tope_pct:
            return ("varía %.2f %% contra el último tipo de cambio cargado (%.2f → %.2f) y el "
                    "tope es %.2f %%" % (variacion, ultimo_valor, venta, tope_pct))
    return ''
