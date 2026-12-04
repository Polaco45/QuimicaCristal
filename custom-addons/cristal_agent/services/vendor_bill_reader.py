# -*- coding: utf-8 -*-
"""
v1.104 — Facturas de proveedor que llegan por mail: la parte que no depende de Odoo.

Acá están los textos que se le mandan al modelo y las funciones que limpian y controlan lo
que devuelve. No importa nada de Odoo a propósito: se prueba sola con
``python3 custom-addons/cristal_agent/tests/test_vendor_bill_reader.py``.

El que usa esto es ``models/agent_vendor_bill.py``.
"""
import json
import re

# Código AFIP del tipo de comprobante según (tipo, letra). Lo que no está acá no es un
# comprobante fiscal: va al diario «Compras X».
TIPOS_DOC = {
    ('factura', 'A'): '1', ('nota_debito', 'A'): '2', ('nota_credito', 'A'): '3',
    ('factura', 'B'): '6', ('nota_debito', 'B'): '7', ('nota_credito', 'B'): '8',
    ('factura', 'C'): '11', ('nota_debito', 'C'): '12', ('nota_credito', 'C'): '13',
}

PROMPT_LECTURA = """Sos un asistente contable de una empresa argentina. Te paso un comprobante \
de un proveedor (PDF o foto). Leelo y devolvé SOLO un objeto JSON, sin texto antes ni después, \
con estas claves:

{
  "es_comprobante": true o false (false si no es un comprobante de compra: publicidad, un mail, etc.),
  "legible": true o false (false si no se alcanzan a leer bien los importes),
  "tipo": "factura" | "nota_credito" | "nota_debito" | "remito" | "presupuesto" | "otro",
  "letra": "A" | "B" | "C" | "M" | "X" | "" (la letra grande del recuadro; "X" o "" si dice \
«documento no válido como factura» o no tiene letra),
  "punto_venta": "solo dígitos",
  "numero": "solo dígitos",
  "fecha": "AAAA-MM-DD",
  "vencimiento": "AAAA-MM-DD" o null (vencimiento del PAGO; no el del CAE),
  "emisor_cuit": "solo dígitos",
  "emisor_nombre": "razón social del que emite",
  "receptor_cuit": "solo dígitos, o vacío si no figura",
  "receptor_nombre": "a quién está dirigido",
  "moneda": "ARS" | "USD",
  "neto_gravado": número,
  "no_gravado": número,
  "exento": número,
  "iva": número (suma de todo el IVA discriminado; 0 si no está discriminado),
  "percepciones": [{"nombre": "Percepción IVA / IIBB Córdoba / etc.", "importe": número}],
  "otros_impuestos": número (impuestos internos y otros que no sean IVA ni percepciones),
  "total": número (el total final a pagar),
  "orden_compra": "número de orden de compra o pedido del cliente si figura (por ejemplo P00514), o null",
  "renglones": [{"codigo": "código del artículo si figura", "descripcion": "texto del renglón",
                 "cantidad": número, "precio_unitario": número, "subtotal": número}],
  "dudas": "cualquier cosa que no se lea bien o no cierre; vacío si está todo claro"
}

Reglas:
- Los números van como números JSON con punto decimal y sin separador de miles (1234.56).
- En "renglones", "precio_unitario" y "subtotal" van SIN IVA y con la bonificación ya \
descontada cuando el comprobante discrimina el IVA (letra A). En B, C o X van como figuran.
- No inventes nada: lo que no figura va vacío, null o 0.
- Controlá que la suma cierre con el total; si no cierra, decilo en "dudas".
"""

PROMPT_MAPA = """Tengo los renglones de una factura de un proveedor y los renglones de las \
órdenes de compra abiertas con ese proveedor. Decime a qué renglón de orden corresponde cada \
renglón de la factura. Es el mismo producto aunque el proveedor lo nombre distinto (otra \
marca escrita distinto, abreviaturas, el código del proveedor). Si un renglón de la factura \
no está en ninguna orden, va null. Un renglón de orden no se usa dos veces.

Renglones de la factura (índice, código, descripción, cantidad, precio unitario):
%(factura)s

Renglones de las órdenes (id, orden, producto, cantidad pendiente de facturar, precio):
%(orden)s

Devolvé SOLO un JSON así, con un elemento por cada renglón de la factura:
{"mapa": [{"renglon": 0, "po_line_id": 123}, {"renglon": 1, "po_line_id": null}]}
"""


def solo_digitos(valor):
    return re.sub(r'\D', '', str(valor or ''))


def a_numero(valor):
    """Número de lo que venga: 1234.56, "1.234,56", "$ 1,234.56", None."""
    if valor is None or valor == '' or isinstance(valor, bool):
        return 0.0
    if isinstance(valor, (int, float)):
        return float(valor)
    s = re.sub(r'[^\d,.\-]', '', str(valor))
    if not re.search(r'\d', s):
        return 0.0
    if ',' in s and '.' in s:
        if s.rfind(',') > s.rfind('.'):
            s = s.replace('.', '').replace(',', '.')
        else:
            s = s.replace(',', '')
    elif ',' in s:
        partes = s.split(',')
        if len(partes) == 2 and len(partes[1]) <= 2:
            s = s.replace(',', '.')
        else:
            s = s.replace(',', '')
    elif s.count('.') > 1:
        s = s.replace('.', '')
    try:
        return float(s)
    except ValueError:
        return 0.0


def extraer_json(texto):
    """Primer objeto JSON que aparece en el texto (el modelo a veces lo envuelve)."""
    if not texto:
        return None
    inicio = texto.find('{')
    if inicio < 0:
        return None
    profundidad = 0
    en_cadena = False
    escapado = False
    for i in range(inicio, len(texto)):
        ch = texto[i]
        if en_cadena:
            if escapado:
                escapado = False
            elif ch == '\\':
                escapado = True
            elif ch == '"':
                en_cadena = False
            continue
        if ch == '"':
            en_cadena = True
        elif ch == '{':
            profundidad += 1
        elif ch == '}':
            profundidad -= 1
            if profundidad == 0:
                try:
                    dato = json.loads(texto[inicio:i + 1])
                except ValueError:
                    return None
                return dato if isinstance(dato, dict) else None
    return None


def codigo_tipo(tipo, letra):
    """Código AFIP del comprobante, o None si no es fiscal (va a Compras X)."""
    return TIPOS_DOC.get(((tipo or '').strip().lower(), (letra or '').strip().upper()))


def numero_documento(punto_venta, numero):
    """«00637-00076961». Vacío si falta alguna de las dos partes."""
    pv = solo_digitos(punto_venta)
    nro = solo_digitos(numero)
    if not pv or not nro:
        return ''
    return '%s-%s' % (pv.zfill(5), nro.zfill(8))


def cuit_con_guiones(cuit):
    c = solo_digitos(cuit)
    return '%s-%s-%s' % (c[:2], c[2:10], c[10:]) if len(c) == 11 else c


def fecha_valida(texto):
    """«AAAA-MM-DD» si tiene esa forma y es una fecha posible; si no, cadena vacía."""
    t = str(texto or '').strip()[:10]
    m = re.match(r'^(\d{4})-(\d{2})-(\d{2})$', t)
    if not m:
        return ''
    anio, mes, dia = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (2000 <= anio <= 2100 and 1 <= mes <= 12 and 1 <= dia <= 31):
        return ''
    return t


def normalizar(datos):
    """Deja lo que devolvió el modelo en una forma fija y con números de verdad."""
    d = datos if isinstance(datos, dict) else {}
    renglones = []
    for r in (d.get('renglones') or []):
        if not isinstance(r, dict):
            continue
        cantidad = a_numero(r.get('cantidad'))
        precio = a_numero(r.get('precio_unitario'))
        subtotal = a_numero(r.get('subtotal'))
        if not subtotal and cantidad and precio:
            subtotal = round(cantidad * precio, 2)
        if not cantidad and not subtotal:
            continue
        renglones.append({
            'codigo': str(r.get('codigo') or '').strip(),
            'descripcion': str(r.get('descripcion') or '').strip(),
            'cantidad': cantidad or 1.0,
            'precio_unitario': precio,
            'subtotal': subtotal,
        })
    percepciones = []
    for p in (d.get('percepciones') or []):
        if isinstance(p, dict) and a_numero(p.get('importe')) > 0.004:
            percepciones.append({'nombre': str(p.get('nombre') or '').strip(),
                                 'importe': a_numero(p.get('importe'))})
    neto_gravado = a_numero(d.get('neto_gravado'))
    no_gravado = a_numero(d.get('no_gravado'))
    exento = a_numero(d.get('exento'))
    return {
        'es_comprobante': d.get('es_comprobante') is not False,
        'legible': d.get('legible') is not False,
        'tipo': str(d.get('tipo') or 'otro').strip().lower(),
        'letra': str(d.get('letra') or '').strip().upper(),
        'punto_venta': solo_digitos(d.get('punto_venta')),
        'numero': solo_digitos(d.get('numero')),
        'numero_documento': numero_documento(d.get('punto_venta'), d.get('numero')),
        'fecha': fecha_valida(d.get('fecha')),
        'vencimiento': fecha_valida(d.get('vencimiento')),
        'emisor_cuit': solo_digitos(d.get('emisor_cuit')),
        'emisor_nombre': str(d.get('emisor_nombre') or '').strip(),
        'receptor_cuit': solo_digitos(d.get('receptor_cuit')),
        'receptor_nombre': str(d.get('receptor_nombre') or '').strip(),
        'moneda': (str(d.get('moneda') or 'ARS').strip().upper() or 'ARS'),
        'neto_gravado': neto_gravado,
        'no_gravado': no_gravado,
        'exento': exento,
        'neto': round(neto_gravado + no_gravado + exento, 2),
        'iva': a_numero(d.get('iva')),
        'percepciones': percepciones,
        'percepciones_total': round(sum(p['importe'] for p in percepciones), 2),
        'otros_impuestos': a_numero(d.get('otros_impuestos')),
        'total': a_numero(d.get('total')),
        'orden_compra': str(d.get('orden_compra') or '').strip(),
        'renglones': renglones,
        'dudas': str(d.get('dudas') or '').strip(),
    }


def precio_del_renglon(renglon):
    """Precio unitario a cargar: el subtotal dividido la cantidad manda sobre el precio
    escrito, porque ya trae la bonificación."""
    cantidad = renglon.get('cantidad') or 0.0
    subtotal = renglon.get('subtotal') or 0.0
    if cantidad and subtotal:
        return round(subtotal / cantidad, 6)
    return renglon.get('precio_unitario') or 0.0


def totales_coinciden(a, b, tolerancia=1.0):
    return abs((a or 0.0) - (b or 0.0)) <= tolerancia


def tasa_percepcion(importe, base):
    """Porcentaje que representa una percepción sobre la base (0 si no hay base)."""
    if not base:
        return 0.0
    return round(importe / base * 100.0, 4)


def validar_mapa(respuesta, cantidad_renglones, ids_validos):
    """De la respuesta del modelo a {índice de renglón: id de renglón de orden}.

    Devuelve None si el mapa no sirve: falta un renglón, hay uno sin orden, un id que no
    estaba entre los candidatos o un renglón de orden usado dos veces. Es todo o nada:
    una factura cargada a medias es peor que una sin cargar.
    """
    d = respuesta if isinstance(respuesta, dict) else {}
    validos = set(ids_validos or [])
    mapa = {}
    usados = set()
    for item in (d.get('mapa') or []):
        if not isinstance(item, dict):
            return None
        try:
            idx = int(item.get('renglon'))
            pl = int(item.get('po_line_id')) if item.get('po_line_id') is not None else None
        except (TypeError, ValueError):
            return None
        if pl is None or pl not in validos or pl in usados or idx in mapa:
            return None
        if idx < 0 or idx >= cantidad_renglones:
            return None
        mapa[idx] = pl
        usados.add(pl)
    if len(mapa) != cantidad_renglones or not cantidad_renglones:
        return None
    return mapa
