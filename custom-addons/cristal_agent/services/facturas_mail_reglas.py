# -*- coding: utf-8 -*-
"""
Facturas de proveedor que llegan por mail — las reglas (decisión pura).

Este archivo NO importa Odoo: recibe datos ya leídos y devuelve qué se hace con
ellos. Así las reglas se prueban sin base de datos (tests/test_facturas_mail_reglas.py)
y se pueden leer de corrido.

Quién usa qué:
  * services/facturas_mail_lector.py  lee el comprobante (PDF o foto) y devuelve
    un diccionario «crudo»;
  * este archivo lo normaliza, lo controla y decide;
  * models/agent_facturas_mail.py     busca en Odoo, escribe el borrador y deja la nota.

De dónde sale cada regla: docs/facturas-proveedor-por-mail.md.
"""
import re
from datetime import date, datetime, timedelta

MARCA = '[Facturas por mail]'

CUIT_CRILIM = '30718551273'

# Tolerancias (las mismas que ya usan las reglas vigentes; ver el .md).
TOL_TOTAL = 1.0          # $ entre el total de Odoo y el del comprobante
TOL_PRECIO_PCT = 0.5     # % de precio unitario contra la orden (control de cuatro puntas)
TOL_RENGLON = 1.0        # $ por renglón, para no avisar diferencias de redondeo
TOL_CANTIDAD = 0.0001

# Código de comprobante de ARCA según clase y letra.
CODIGOS_AFIP = {
    ('factura', 'A'): '1', ('nota_debito', 'A'): '2', ('nota_credito', 'A'): '3',
    ('factura', 'B'): '6', ('nota_debito', 'B'): '7', ('nota_credito', 'B'): '8',
    ('factura', 'C'): '11', ('nota_debito', 'C'): '12', ('nota_credito', 'C'): '13',
    ('factura', 'M'): '51', ('nota_debito', 'M'): '52', ('nota_credito', 'M'): '53',
}
# Tique factura (controlador fiscal): si el comprobante trae impreso el código, se respeta.
CODIGOS_FACTURA = {'1', '6', '11', '51', '81', '82', '111'}
CODIGOS_NOTA_CREDITO = {'3', '8', '13', '53', '112', '113', '114'}
CODIGOS_NOTA_DEBITO = {'2', '7', '12', '52'}
LETRA_POR_CODIGO = {'1': 'A', '2': 'A', '3': 'A', '6': 'B', '7': 'B', '8': 'B',
                    '11': 'C', '12': 'C', '13': 'C', '51': 'M', '52': 'M', '53': 'M',
                    '81': 'A', '82': 'B', '111': 'C', '112': 'A', '113': 'B', '114': 'C'}
LETRAS_SIN_IVA = ('B', 'C')   # el total entero va al gasto, con «IVA No Corresponde»

# Códigos de motivo. Los que están en BLOQUEAN_LECTURA cortan antes de tocar el borrador.
ILEGIBLE = 'ilegible'
NO_ES_FACTURA = 'no_es_factura'
SIN_CUIT = 'sin_cuit'
CUIT_INVALIDO = 'cuit_invalido'
EMISOR_ES_CRILIM = 'emisor_es_crilim'
OTRO_RECEPTOR = 'otro_receptor'
SIN_NUMERO = 'sin_numero'
SIN_FECHA = 'sin_fecha'
FECHA_RARA = 'fecha_rara'
SIN_TOTAL = 'sin_total'
SIN_RENGLONES = 'sin_renglones'
NO_SUMA_RENGLONES = 'no_suma_renglones'
NO_SUMA_TOTAL = 'no_suma_total'
NOTA_CREDITO = 'nota_credito'
NOTA_DEBITO = 'nota_debito'

BLOQUEAN_LECTURA = (ILEGIBLE, NO_ES_FACTURA, SIN_CUIT, CUIT_INVALIDO, EMISOR_ES_CRILIM,
                    OTRO_RECEPTOR, NOTA_CREDITO, NOTA_DEBITO)

# Diferencias contra la orden de compra.
SIN_VINCULO = 'sin_vinculo'
CANTIDAD = 'cantidad'
PRECIO = 'precio'
SIN_FACTURAR = 'sin_facturar'      # solo informa: quedó algo de la orden sin facturar

# Caminos.
CAMINO_ORDEN = 'orden'
CAMINO_SERVICIO = 'servicio'
CAMINO_MERCADERIA_SIN_ORDEN = 'mercaderia_sin_orden'
CAMINO_SIN_ANTECEDENTE = 'sin_antecedente'

TOPE_SERVICIO_PCT = 30.0   # la regla de servicios de la base confirma hasta +30 %


# ─────────────────────────── utilidades ───────────────────────────
def solo_digitos(texto):
    return re.sub(r'\D', '', str(texto or ''))


def cuit_valido(cuit):
    """CUIT de 11 dígitos con el dígito verificador correcto."""
    c = solo_digitos(cuit)
    if len(c) != 11:
        return False
    suma = sum(int(d) * p for d, p in zip(c[:10], (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)))
    resto = 11 - (suma % 11)
    verificador = 0 if resto == 11 else (9 if resto == 10 else resto)
    return verificador == int(c[10])


def cuit_con_guiones(cuit):
    c = solo_digitos(cuit)
    return '%s-%s-%s' % (c[:2], c[2:10], c[10:]) if len(c) == 11 else c


def a_numero(valor):
    """Número de un comprobante: acepta 1234.5, «1.234,50», «1234,50», «$ 1.234,50», «21%».
    Devuelve None si no se puede leer."""
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    t = re.sub(r'[^\d,.\-]', '', str(valor))
    if not re.search(r'\d', t):
        return None
    negativo = t.startswith('-')
    t = t.replace('-', '')
    if re.match(r'^\d{1,3}(\.\d{3})+$', t):
        # «12.500» escrito como texto es doce mil quinientos (punto de miles).
        t = t.replace('.', '')
    elif ',' in t and '.' in t:
        # El separador decimal es el que aparece último.
        if t.rfind(',') > t.rfind('.'):
            t = t.replace('.', '').replace(',', '.')
        else:
            t = t.replace(',', '')
    elif ',' in t:
        t = t.replace(',', '.') if t.count(',') == 1 else t.replace(',', '')
    elif t.count('.') > 1:
        t = t.replace('.', '')
    try:
        n = float(t)
    except ValueError:
        return None
    return -n if negativo else n


def a_fecha(valor):
    """Fecha de un comprobante: AAAA-MM-DD o DD/MM/AAAA (también con guiones o puntos)."""
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    t = str(valor or '').strip()
    m = re.match(r'^(\d{4})-(\d{1,2})-(\d{1,2})', t)
    if m:
        partes = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    else:
        m = re.match(r'^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})$', t)
        if not m:
            return None
        anio = int(m.group(3))
        partes = (anio + 2000 if anio < 100 else anio, int(m.group(2)), int(m.group(1)))
    try:
        return date(*partes)
    except ValueError:
        return None


def numero_comprobante(punto_venta, numero=None):
    """«00003-00022502». Acepta las dos partes sueltas o el número ya armado («3-22502»)."""
    if numero is None or str(numero).strip() == '':
        partes = re.findall(r'\d+', str(punto_venta or ''))
        if len(partes) != 2:
            return None
        pv, nro = partes
    else:
        pv, nro = solo_digitos(punto_venta), solo_digitos(numero)
    if not pv or not nro or len(pv) > 5 or len(nro) > 8 or int(nro) == 0:
        return None
    return '%05d-%08d' % (int(pv), int(nro))


def plata(valor, moneda='ARS'):
    """$ 1.234.567,89 (o «USD 1.234,50»)."""
    if valor is None:
        return 's/d'
    txt = ('%.2f' % abs(valor)).replace('.', ',')
    entero, decimales = txt.split(',')
    grupos = ''
    while len(entero) > 3:
        grupos = '.' + entero[-3:] + grupos
        entero = entero[:-3]
    signo = '-' if valor < -0.004 else ''
    return '%s%s %s%s,%s' % (signo, '$' if moneda in (None, '', 'ARS') else moneda,
                             entero, grupos, decimales)


def _clase(texto, codigo):
    if codigo in CODIGOS_NOTA_CREDITO:
        return 'nota_credito'
    if codigo in CODIGOS_NOTA_DEBITO:
        return 'nota_debito'
    if codigo in CODIGOS_FACTURA:
        return 'factura'
    t = str(texto or '').lower().replace('é', 'e').replace('í', 'i')
    if 'credito' in t:
        return 'nota_credito'
    if 'debito' in t:
        return 'nota_debito'
    if 'factura' in t or 'tique' in t or 'ticket' in t:
        return 'factura'
    return 'otro'


def _alicuota(valor):
    """21.0, 10.5, 27.0, 0.0… o «no_gravado» / «exento». None si no vino."""
    if valor is None or valor == '':
        return None
    if isinstance(valor, str):
        t = valor.lower()
        if 'exen' in t:
            return 'exento'
        if 'grav' in t and 'no' in t:
            return 'no_gravado'
    n = a_numero(valor)
    if n is None:
        return None
    if 0 < n < 1:           # vino como 0.21
        n = n * 100
    return round(n, 2)


# ─────────────────────────── la lectura ───────────────────────────
def normalizar_lectura(cruda):
    """Pasa lo que devolvió el lector a un diccionario parejo (números, fechas, CUIT)."""
    cruda = cruda if isinstance(cruda, dict) else {}
    codigo = solo_digitos(cruda.get('codigo_afip')).lstrip('0')
    letra = str(cruda.get('letra') or '').strip().upper()[:1]
    clase = _clase(cruda.get('clase'), codigo)
    if not codigo:
        codigo = CODIGOS_AFIP.get((clase, letra), '')
    if not letra:
        letra = LETRA_POR_CODIGO.get(codigo, '')

    renglones = []
    for r in cruda.get('renglones') or []:
        if not isinstance(r, dict):
            continue
        cantidad = a_numero(r.get('cantidad'))
        subtotal = a_numero(r.get('subtotal'))
        precio = a_numero(r.get('precio_unitario'))
        if cantidad is None and subtotal is None and precio is None:
            continue
        cantidad = 1.0 if cantidad is None else cantidad
        if subtotal is None and precio is not None:
            subtotal = round(cantidad * precio * (1 - (a_numero(r.get('bonificacion')) or 0) / 100), 2)
        renglones.append({
            'codigo': str(r.get('codigo') or '').strip(),
            'descripcion': str(r.get('descripcion') or '').strip()[:250],
            'cantidad': cantidad,
            'precio_unitario': precio,
            'bonificacion': a_numero(r.get('bonificacion')) or 0.0,
            'subtotal': subtotal,
            'iva': _alicuota(r.get('iva')),
        })

    ivas = []
    for i in cruda.get('iva') or []:
        if isinstance(i, dict) and a_numero(i.get('importe')) is not None:
            ivas.append({'alicuota': _alicuota(i.get('alicuota')),
                         'importe': a_numero(i.get('importe'))})

    percepciones = []
    for p in cruda.get('percepciones') or []:
        if not isinstance(p, dict):
            continue
        importe = a_numero(p.get('importe'))
        if not importe:
            continue
        tipo = str(p.get('tipo') or '').lower()
        percepciones.append({
            'tipo': 'iibb' if ('iibb' in tipo or 'brutos' in tipo) else (
                'iva' if 'iva' in tipo else (
                    'ganancias' if 'gan' in tipo else 'otra')),
            'jurisdiccion': str(p.get('jurisdiccion') or '').strip(),
            'alicuota': a_numero(p.get('alicuota')),
            'base': a_numero(p.get('base')),
            'importe': importe,
            'descripcion': str(p.get('descripcion') or '').strip()[:120],
        })

    moneda = str(cruda.get('moneda') or 'ARS').strip().upper()
    if moneda in ('$', 'PESOS', 'PES', 'ARS', ''):
        moneda = 'ARS'
    elif moneda in ('U$S', 'US$', 'USD', 'DOL', 'DOLARES', 'DÓLARES'):
        moneda = 'USD'

    orden = re.search(r'\bP\s?0*(\d{3,6})\b', str(cruda.get('orden_compra') or ''), re.I)

    return {
        'legible': cruda.get('legible') is not False and bool(cruda),
        'es_comprobante': cruda.get('es_comprobante_fiscal') is not False,
        'clase': clase,
        'letra': letra,
        'codigo_afip': codigo,
        'numero': numero_comprobante(cruda.get('punto_venta'), cruda.get('numero')),
        'fecha': a_fecha(cruda.get('fecha')),
        'emisor_cuit': solo_digitos(cruda.get('emisor_cuit')),
        'emisor_nombre': str(cruda.get('emisor_nombre') or '').strip()[:120],
        'receptor_cuit': solo_digitos(cruda.get('receptor_cuit')),
        'moneda': moneda,
        'tipo_cambio': a_numero(cruda.get('tipo_cambio')),
        'cae': solo_digitos(cruda.get('cae')),
        'cae_vencimiento': a_fecha(cruda.get('cae_vencimiento')),
        'orden_compra': ('P%05d' % int(orden.group(1))) if orden else '',
        'remito': str(cruda.get('remito') or '').strip()[:40],
        'renglones': renglones,
        'neto_gravado': a_numero(cruda.get('neto_gravado')),
        'no_gravado': a_numero(cruda.get('no_gravado')) or 0.0,
        'exento': a_numero(cruda.get('exento')) or 0.0,
        'iva': ivas,
        'percepciones': percepciones,
        'otros_tributos': a_numero(cruda.get('otros_tributos')) or 0.0,
        'total': a_numero(cruda.get('total')),
        'observaciones': str(cruda.get('observaciones') or '').strip()[:300],
    }


def suma_renglones(lectura):
    return round(sum((r['subtotal'] or 0.0) for r in lectura['renglones']), 2)


def neto_comprobante(lectura):
    """Neto sin impuestos del comprobante (gravado + no gravado + exento)."""
    if lectura['letra'] in LETRAS_SIN_IVA:
        return lectura['total']
    if lectura['neto_gravado'] is None:
        return None
    return round(lectura['neto_gravado'] + lectura['no_gravado'] + lectura['exento'], 2)


def controlar_lectura(lectura, hoy=None):
    """Qué no cierra en lo leído. Devuelve una lista de (código, texto)."""
    hoy = hoy or date.today()
    problemas = []
    if not lectura['legible']:
        return [(ILEGIBLE, "no se pudo leer el comprobante")]
    if not lectura['es_comprobante'] or lectura['clase'] == 'otro':
        return [(NO_ES_FACTURA, "el adjunto no es una factura (remito, presupuesto, "
                                "comprobante de pago u otro papel)")]
    cuit = lectura['emisor_cuit']
    if not cuit:
        problemas.append((SIN_CUIT, "no se leyó el CUIT de quien emite"))
    elif not cuit_valido(cuit):
        problemas.append((CUIT_INVALIDO, "el CUIT leído (%s) no es válido" % cuit))
    elif cuit == CUIT_CRILIM:
        problemas.append((EMISOR_ES_CRILIM, "el CUIT leído como emisor es el de Crilim: "
                                            "es un comprobante propio o está mal leído"))
    receptor = lectura['receptor_cuit']
    if receptor and cuit_valido(receptor) and receptor != CUIT_CRILIM and receptor != cuit:
        problemas.append((OTRO_RECEPTOR, "está a nombre de otro CUIT (%s), no de Crilim"
                          % cuit_con_guiones(receptor)))
    if lectura['clase'] == 'nota_credito':
        problemas.append((NOTA_CREDITO, "es una nota de crédito: no se carga sola"))
    elif lectura['clase'] == 'nota_debito':
        problemas.append((NOTA_DEBITO, "es una nota de débito: no se carga sola"))
    if not lectura['numero']:
        problemas.append((SIN_NUMERO, "no se leyó el punto de venta y el número"))
    if not lectura['fecha']:
        problemas.append((SIN_FECHA, "no se leyó la fecha"))
    elif lectura['fecha'] > hoy or lectura['fecha'] < hoy - timedelta(days=365):
        problemas.append((FECHA_RARA, "la fecha leída (%s) es futura o de hace más de un año"
                          % lectura['fecha'].strftime('%d/%m/%Y')))
    total = lectura['total']
    if not total or total <= 0:
        problemas.append((SIN_TOTAL, "no se leyó el total"))
        return problemas
    if not lectura['renglones']:
        problemas.append((SIN_RENGLONES, "no se leyeron los renglones"))
        return problemas

    suma = suma_renglones(lectura)
    if lectura['letra'] in LETRAS_SIN_IVA:
        # B y C: los renglones ya son precio final y no hay IVA para tomar.
        esperado = round(total - sum(p['importe'] for p in lectura['percepciones'])
                         - lectura['otros_tributos'], 2)
        if abs(suma - esperado) > TOL_TOTAL:
            problemas.append((NO_SUMA_RENGLONES, "los renglones suman %s y el comprobante "
                              "dice %s" % (plata(suma), plata(esperado))))
        return problemas

    neto = neto_comprobante(lectura)
    if neto is None:
        problemas.append((NO_SUMA_TOTAL, "no se leyó el neto gravado"))
        return problemas
    if abs(suma - neto) > TOL_TOTAL:
        problemas.append((NO_SUMA_RENGLONES, "los renglones suman %s sin IVA y el neto del "
                          "comprobante es %s (descuento general, flete u otro concepto fuera "
                          "de los renglones)" % (plata(suma), plata(neto))))
    armado = round(neto + sum(i['importe'] for i in lectura['iva'])
                   + sum(p['importe'] for p in lectura['percepciones'])
                   + lectura['otros_tributos'], 2)
    if abs(armado - total) > TOL_TOTAL:
        problemas.append((NO_SUMA_TOTAL, "neto, IVA y percepciones suman %s y el total del "
                          "comprobante es %s" % (plata(armado), plata(total))))
    return problemas


def bloquea_lectura(problemas):
    """True si con esos problemas no se toca el borrador (solo queda la nota)."""
    return any(codigo in BLOQUEAN_LECTURA for codigo, _texto in problemas)


def precio_y_descuento(renglon):
    """Precio unitario y % de descuento del renglón, tales que cantidad × precio ×
    (1 − descuento) dé el subtotal del comprobante. Si lo impreso no cierra, se usa
    subtotal / cantidad sin descuento."""
    cantidad = renglon.get('cantidad') or 0.0
    subtotal = renglon.get('subtotal')
    precio = renglon.get('precio_unitario')
    bonif = renglon.get('bonificacion') or 0.0
    if subtotal is None:
        return (precio or 0.0), bonif
    if not cantidad:
        return subtotal, 0.0
    if precio is not None:
        calculado = cantidad * precio * (1 - bonif / 100.0)
        if abs(calculado - subtotal) <= max(0.05, abs(subtotal) * 0.0005):
            return precio, bonif
    return round(subtotal / cantidad, 6), 0.0


def precio_neto_unitario(renglon):
    cantidad = renglon.get('cantidad') or 0.0
    if cantidad and renglon.get('subtotal') is not None:
        return renglon['subtotal'] / cantidad
    precio, bonif = precio_y_descuento(renglon)
    return precio * (1 - bonif / 100.0)


def alicuota_percepcion(percepcion, neto):
    """Alícuota de una percepción: la impresa o, si no vino, importe / base."""
    if percepcion.get('alicuota'):
        return round(percepcion['alicuota'], 2)
    base = percepcion.get('base') or neto
    if not base:
        return None
    return round(percepcion['importe'] / base * 100.0, 2)


def percepcion_cierra(percepcion, alicuota_impuesto, neto):
    """True si ese impuesto (un % sobre el neto de los renglones) da el importe impreso."""
    if not neto:
        return False
    return abs(neto * alicuota_impuesto / 100.0 - percepcion['importe']) <= TOL_TOTAL


# ─────────────────────────── la orden de compra ───────────────────────────
def cantidad_esperada(linea):
    """Lo que tendría que venir facturado de ese renglón de la orden: lo recibido si ya
    se recibió algo, lo pedido si todavía no; menos lo que ya se facturó antes."""
    base = linea['recibido'] if (linea.get('recibido') or 0.0) > TOL_CANTIDAD else linea['pedido']
    return round(base - (linea.get('facturado') or 0.0), 4)


def neto_pendiente(lineas_orden):
    return round(sum(max(cantidad_esperada(l), 0.0) * (l.get('precio_neto') or 0.0)
                     for l in lineas_orden), 2)


def elegir_orden(neto_factura, candidatas, comparable=True):
    """Elige la orden entre las abiertas del proveedor.

    candidatas: [{'id', 'nombre', 'neto_pendiente'}]. Devuelve (id o None, motivo).
    Una sola: es esa. Varias: la única cuyo neto pendiente coincide con el neto de la
    factura. Si no se puede saber, no se elige ninguna."""
    if not candidatas:
        return None, "el proveedor no tiene ninguna orden de compra abierta"
    if len(candidatas) == 1:
        return candidatas[0]['id'], ''
    nombres = ', '.join(c['nombre'] for c in candidatas[:6])
    if not comparable or not neto_factura:
        return None, ("hay %s órdenes abiertas de este proveedor (%s) y no se puede saber "
                      "a cuál corresponde" % (len(candidatas), nombres))
    tolerancia = max(TOL_TOTAL, abs(neto_factura) * TOL_PRECIO_PCT / 100.0)
    iguales = [c for c in candidatas if abs(c['neto_pendiente'] - neto_factura) <= tolerancia]
    if len(iguales) == 1:
        return iguales[0]['id'], ''
    return None, ("hay %s órdenes abiertas de este proveedor (%s) y %s coincide por importe "
                  "con la factura" % (len(candidatas), nombres,
                                      'más de una' if iguales else 'ninguna'))


def _mismo_codigo(a, b):
    a, b = str(a or '').strip().upper(), str(b or '').strip().upper()
    return bool(a) and a == b


def vincular_por_reglas(renglones, lineas_orden):
    """Une renglones de la factura con renglones de la orden sin ayuda del modelo.

    1) por código (el del proveedor o el interno), si es único de los dos lados;
    2) por cantidad esperada y precio neto iguales, si es único de los dos lados.
    Devuelve {índice del renglón: id del renglón de la orden}."""
    vinculos = {}
    libres = {l['id']: l for l in lineas_orden}

    def unir(candidatos_de):
        pares = {}
        for i, r in enumerate(renglones):
            if i in vinculos:
                continue
            ids = [lid for lid, l in libres.items() if candidatos_de(r, l)]
            if len(ids) == 1:
                pares.setdefault(ids[0], []).append(i)
        for lid, indices in pares.items():
            if len(indices) == 1:
                vinculos[indices[0]] = lid
                libres.pop(lid, None)

    unir(lambda r, l: _mismo_codigo(r.get('codigo'), l.get('codigo_proveedor'))
         or _mismo_codigo(r.get('codigo'), l.get('codigo_interno')))
    unir(lambda r, l: abs((r.get('cantidad') or 0.0) - cantidad_esperada(l)) <= TOL_CANTIDAD
         and _precio_igual(precio_neto_unitario(r), l.get('precio_neto') or 0.0,
                           r.get('cantidad') or 0.0))
    return vinculos


def _precio_igual(facturado, pedido, cantidad):
    if pedido <= 0:
        return facturado <= 0
    pct = abs(facturado - pedido) / pedido * 100.0
    return pct < TOL_PRECIO_PCT or abs((facturado - pedido) * cantidad) <= TOL_RENGLON


def controlar_contra_orden(renglones, vinculos, lineas_orden, comparar_precio=True):
    """Diferencias entre la factura y la orden. Lista de dicts:
    {'codigo', 'texto', 'importe', 'bloquea'}. «bloquea» = con eso no se confirma sola."""
    por_id = {l['id']: l for l in lineas_orden}
    diferencias = []
    facturado = {}     # id del renglón de la orden → [cantidad, neto]
    for i, r in enumerate(renglones):
        linea = por_id.get(vinculos.get(i))
        if not linea:
            diferencias.append({
                'codigo': SIN_VINCULO, 'bloquea': True, 'importe': abs(r.get('subtotal') or 0.0),
                'texto': "«%s» (%s) vino facturado y no está en la orden"
                         % ((r.get('descripcion') or 's/d')[:60], plata(r.get('subtotal')))})
            continue
        acumulado = facturado.setdefault(linea['id'], [0.0, 0.0])
        acumulado[0] += r.get('cantidad') or 0.0
        acumulado[1] += r.get('subtotal') or 0.0
    for lid, (cantidad, neto) in facturado.items():
        linea = por_id[lid]
        nombre = (linea.get('descripcion') or 's/d')[:60]
        esperada = cantidad_esperada(linea)
        if abs(cantidad - esperada) > TOL_CANTIDAD:
            diferencias.append({
                'codigo': CANTIDAD, 'bloquea': True,
                'importe': abs(cantidad - esperada) * (linea.get('precio_neto') or 0.0),
                'texto': "%s: facturado %s y se esperaba %s (pedido %s, recibido %s, "
                         "ya facturado %s)" % (nombre, _cant(cantidad), _cant(esperada),
                                               _cant(linea['pedido']), _cant(linea.get('recibido')),
                                               _cant(linea.get('facturado')))})
        if not comparar_precio or not cantidad:
            continue
        pedido = linea.get('precio_neto') or 0.0
        unitario = neto / cantidad
        if not _precio_igual(unitario, pedido, cantidad):
            pct = ((unitario - pedido) / pedido * 100.0) if pedido else 0.0
            diferencias.append({
                'codigo': PRECIO, 'bloquea': True, 'importe': abs((unitario - pedido) * cantidad),
                'texto': "%s: pedido a %s y facturado a %s sin IVA (%s %%): %s"
                         % (nombre, plata(pedido), plata(unitario), porcentaje(pct, 1),
                            'aumento de precio' if pct > 0 else 'vino más barato')})
    for linea in lineas_orden:
        if linea['id'] not in facturado and cantidad_esperada(linea) > TOL_CANTIDAD:
            diferencias.append({
                'codigo': SIN_FACTURAR, 'bloquea': False, 'importe': 0.0,
                'texto': "%s: queda sin facturar (%s)"
                         % ((linea.get('descripcion') or 's/d')[:60],
                            _cant(cantidad_esperada(linea)))})
    return diferencias


def _cant(valor):
    texto = '%.2f' % (valor or 0.0)
    return texto[:-3] if texto.endswith('.00') else texto.replace('.', ',')


def porcentaje(valor, decimales=0):
    """+11,1 / -3 (con signo y coma decimal)."""
    texto = ('%.' + str(decimales) + 'f') % valor
    return ('+' if valor > 0 else '') + texto.replace('.', ',')


def variacion_pct(actual, anterior):
    if not anterior or not actual:
        return None
    return (actual - anterior) / anterior * 100.0


# ─────────────────────────── la decisión ───────────────────────────
def decidir(hechos):
    """Con todo lo que se sabe, ¿se puede confirmar sola? Devuelve
    {'confirmar': bool, 'motivos': [texto]} (los motivos dicen por qué NO, o qué mirar).

    Solo se confirma sola la factura de mercadería que cierra entera contra UNA orden
    de compra del proveedor. Todo lo demás queda en borrador:
      - los servicios sin pedido los confirma (o no) la regla de servicios que ya
        corre en la base: acá solo se completan;
      - proveedor nuevo, diferencia contra la orden, aumento de precio y factura sin
        orden son decisión de Sergio.
    """
    motivos = [texto for _codigo, texto in hechos.get('problemas_lectura') or []]
    camino = hechos.get('camino')
    if hechos.get('proveedor') == 'nuevo':
        motivos.append("proveedor nuevo: no hay ningún contacto con ese CUIT")
    elif hechos.get('proveedor') == 'ambiguo':
        motivos.append("hay más de un contacto con ese CUIT")
    if hechos.get('duplicada'):
        motivos.append("ya está cargada: %s" % hechos['duplicada'])
    if hechos.get('tipo_documento_ok') is False:
        motivos.append("el tipo de comprobante no está disponible para ese proveedor "
                       "(revisar su condición de IVA en la ficha)")
    for p in hechos.get('percepciones_sin_impuesto') or []:
        motivos.append("percepción de %s (%s) sin un impuesto cargado que dé ese importe"
                       % (plata(p.get('importe')), p.get('descripcion') or p.get('tipo') or 's/d'))
    if hechos.get('moneda_factura') and hechos['moneda_factura'] != 'ARS':
        motivos.append("factura en %s: se completa y el tipo de cambio lo revisa una persona"
                       % hechos['moneda_factura'])
    if camino == CAMINO_ORDEN:
        if hechos.get('moneda_orden') and hechos.get('moneda_factura') \
                and hechos['moneda_orden'] != hechos['moneda_factura']:
            motivos.append("la orden está en %s y la factura en %s: el precio no se puede "
                           "comparar solo" % (hechos['moneda_orden'], hechos['moneda_factura']))
        motivos += [d['texto'] for d in hechos.get('diferencias_orden') or [] if d['bloquea']]
    elif camino == CAMINO_SERVICIO:
        variacion = hechos.get('variacion_servicio')
        if variacion is not None and variacion > TOPE_SERVICIO_PCT:
            motivos.append("servicio sin pedido con aumento de %s %% contra la anterior "
                           "(más de 30 %%): decide Sergio" % porcentaje(variacion))
        else:
            motivos.append("servicio sin pedido: no la confirma este flujo; la confirma la "
                           "regla de servicios de la base si el proveedor tiene antecedente "
                           "y no aumentó más de 30 %")
        if hechos.get('cuenta_ambigua'):
            motivos.append("la factura anterior de este proveedor usa más de una cuenta: "
                           "los renglones quedaron sin cuenta de antecedente")
    elif camino == CAMINO_MERCADERIA_SIN_ORDEN:
        motivos.append("factura de mercadería sin orden de compra: %s"
                       % (hechos.get('motivo_orden') or 'no se encontró la orden'))
    elif camino == CAMINO_SIN_ANTECEDENTE:
        motivos.append("sin orden de compra y sin facturas anteriores de este proveedor: "
                       "no hay antecedente para saber a qué cuenta va")
    total_odoo, total = hechos.get('total_odoo'), hechos.get('total_comprobante')
    if total_odoo is not None and total is not None and abs(total_odoo - total) > TOL_TOTAL:
        motivos.append("el total en Odoo (%s) no coincide con el del comprobante (%s)"
                       % (plata(total_odoo), plata(total)))
    confirmar = camino == CAMINO_ORDEN and not motivos and total_odoo is not None
    return {'confirmar': confirmar, 'motivos': motivos}


def _punto(texto):
    texto = (texto or '').rstrip()
    return texto if texto.endswith(('.', ':', '?', '!')) else texto + '.'


def texto_nota(modo, resultado):
    """Renglones de la nota que queda en la factura (texto plano, uno por línea).

    resultado: {'estado', 'lectura', 'proveedor_nombre', 'orden_nombre', 'camino',
                'con_renglones': bool, 'duplicada_id', 'descartada': bool,
                'hecho': [..], 'informa': [..],
                'decision': {'confirmar', 'motivos'}, 'confirmada': bool, 'error': str}"""
    prueba = modo != 'activo'
    lectura = resultado.get('lectura') or {}
    decision = resultado.get('decision') or {'confirmar': False, 'motivos': []}
    estado = resultado.get('estado')
    if resultado.get('confirmada'):
        titulo = "confirmada sola"
    elif estado == 'error':
        titulo = "no se pudo completar"
    elif resultado.get('descartada'):
        titulo = "repetida de una factura ya cargada: borrador cancelado (no se borró)"
    elif resultado.get('duplicada_id'):
        titulo = "repetida de una factura ya cargada" + (
            ": en modo activo se cancelaba el borrador" if prueba
            else " · queda en borrador para Sergio")
    elif estado == 'sin_tocar':
        titulo = "no se completó · queda en borrador para Sergio"
    elif decision['confirmar'] and prueba:
        titulo = "completada · cierra todo: en modo activo se confirmaba sola"
    elif not resultado.get('con_renglones'):
        titulo = "solo la cabecera · queda en borrador para Sergio"
    elif resultado.get('camino') == CAMINO_SERVICIO:
        titulo = "completada · servicio sin pedido: queda en borrador"
    else:
        titulo = "completada · queda en borrador para Sergio"
    lineas = ['%s%s %s' % (MARCA, ' PRUEBA ·' if prueba else '', titulo)]
    if lectura.get('numero') or lectura.get('emisor_nombre'):
        lineas.append("Leído del comprobante: %s %s de %s (CUIT %s), fecha %s, total %s." % (
            {'factura': 'factura', 'nota_credito': 'nota de crédito',
             'nota_debito': 'nota de débito'}.get(lectura.get('clase'), 'comprobante'),
            ('%s %s' % (lectura.get('letra') or '', lectura.get('numero') or 's/n')).strip(),
            lectura.get('emisor_nombre') or 's/d',
            cuit_con_guiones(lectura.get('emisor_cuit')) or 's/d',
            lectura['fecha'].strftime('%d/%m/%Y') if lectura.get('fecha') else 's/d',
            plata(lectura.get('total'), lectura.get('moneda'))))
    if resultado.get('proveedor_nombre'):
        lineas.append(_punto("Proveedor en Odoo: %s" % resultado['proveedor_nombre']))
    if resultado.get('orden_nombre'):
        lineas.append(_punto("Orden de compra: %s" % resultado['orden_nombre']))
    for texto in resultado.get('hecho') or []:
        lineas.append(_punto("Hecho: %s" % texto))
    if resultado.get('error'):
        lineas.append(_punto("Error: %s" % resultado['error']))
    motivos = decision.get('motivos') or []
    if motivos and not resultado.get('confirmada'):
        lineas.append("Por qué no se confirma sola:")
        lineas += ["- %s" % m for m in motivos]
    for texto in resultado.get('informa') or []:
        lineas.append(_punto("Para saber: %s" % texto))
    return lineas
