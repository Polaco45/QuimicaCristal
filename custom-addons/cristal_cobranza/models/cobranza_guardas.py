# -*- coding: utf-8 -*-
"""
Guardas de cobranza: las reglas por las que a un cliente NO le sale un aviso.

Funciones PURAS (sin Odoo), para que la decisión esté en un solo lugar y se
pueda probar con Python suelto (ver tests/test_cobranza_guardas.py). Los datos
los junta res.partner._cobranza_guardas(); acá solo se decide.

Portadas el 2/12/2026 de las acciones de servidor que hoy las aplican en la
base (1494 «Cadencia diaria», 1862 «Aviso del día del vencimiento» y 1840
«Resumen de cuenta del día 1»), tal como estaban escritas ese día. Reglas de
Sergio: cristal_agent/docs/reglas-establecidas.md, punto 3.

Tres tipos de aviso, con sus diferencias (iguales a las de la base):

  guarda        cadencia              vencimiento                resumen
  ------------  --------------------  -------------------------  -------------------
  excluido      sí                    sí (y el contacto propio)  sí
  mínimo        total VENCIDO, siempre  SALDO ABIERTO, según modo  no (es para los chicos)
  contado       según modo            no (no toma contado)       según modo
  provisorio    siempre               según modo                 según modo

«Según modo»: la guarda frena solo si su parámetro de sistema vale exactamente
'activo'; con cualquier otro valor está en prueba: se informa pero el aviso sale.
  qc.cobranza.minimo.modo · qc.contado.avisos.modo · qc.provisorio.excluye.modo
"""

CADENCIA = 'cadencia'          # reclamo de deuda 0/5/10/15/20
VENCIMIENTO = 'vencimiento'    # aviso del día del vencimiento
RESUMEN = 'resumen'            # resumen de cuenta del día 1
TIPOS = (CADENCIA, VENCIMIENTO, RESUMEN)

# Códigos de motivo (estables: se pueden usar en filtros e informes).
FIN_DE_SEMANA = 'fin_de_semana'
FERIADO = 'feriado'
EXCLUIDO = 'excluido'
MINIMO = 'minimo'
CONTADO = 'contado'
PROVISORIO = 'provisorio'

# Plazo de pago «Contado» de la base (account.payment.term 1), igual que en las acciones.
PLAZO_CONTADO_ID = 1


def parse_feriados(texto):
    """Parámetro qc.cobranza.feriados → conjunto de 'AAAA-MM-DD' (separadas por coma)."""
    return {f for f in (texto or '').replace(' ', '').split(',') if f}


def motivo_dia(fecha, feriados=()):
    """(código, texto) si ese día no se manda ningún aviso; None si es día hábil.

    feriados: conjunto de 'AAAA-MM-DD' (ver parse_feriados).
    """
    if fecha.weekday() >= 5:
        return FIN_DE_SEMANA, "es %s: los avisos salen solo en días hábiles" % (
            'sábado' if fecha.weekday() == 5 else 'domingo')
    if fecha.strftime('%Y-%m-%d') in feriados:
        return FERIADO, "el %s es feriado: los avisos salen solo en días hábiles" % (
            fecha.strftime('%d/%m/%Y'))
    return None


def contado_retenido(plazo_ficha_id, facturas):
    """True si lo que debe el cliente es de CONTADO y Sergio todavía no decidió.

    plazo_ficha_id: id del plazo de pago de la ficha (None o 0 = sin plazo).
    facturas:       lista de (plazo_id o None, cobrar_ya) de las facturas que
                    entrarían en el aviso (vencidas en la cadencia; las del
                    resumen en el resumen).

    Igual que la base: solo se evalúa si la ficha no tiene plazo o tiene
    «Contado». Alcanza con una factura con «cobrar ya» o con un plazo distinto
    de Contado para que el cliente siga el circuito normal.
    """
    if plazo_ficha_id and plazo_ficha_id != PLAZO_CONTADO_ID:
        return False
    if not facturas:
        return False
    for plazo_id, cobrar_ya in facturas:
        if cobrar_ya or (plazo_id and plazo_id != PLAZO_CONTADO_ID):
            return False
    return True


def evaluar_cliente(tipo, excluido=False, total_vencido=0.0, saldo_abierto=0.0, minimo=0.0,
                    minimo_activo=False, es_contado_retenido=False, contado_activo=False,
                    provisorios=0, provisorio_activo=False):
    """Evalúa las guardas del cliente, en el orden de la base.

    Devuelve {'frena': (código, texto) o None, 'prueba': [(código, texto), ...]}.
    'frena' es la primera guarda que impide el aviso. 'prueba' son las guardas
    que se cumplen pero están en modo prueba: se informan y el aviso sale igual.

    tipo:                CADENCIA, VENCIMIENTO o RESUMEN.
    excluido:            cobranza_exclude (o cliente que nunca recibe avisos).
    total_vencido:       total vencido (cadencia).
    saldo_abierto:       saldo abierto total del cliente (vencimiento).
    minimo:              mínimo de cobranza (0 = se gestiona todo).
    es_contado_retenido: resultado de contado_retenido().
    provisorios:         recibos provisorios «Por validar» del cliente.
    *_activo:            modo de cada guarda (ver el cuadro del módulo).
    """
    if tipo not in TIPOS:
        raise ValueError("tipo de aviso desconocido: %r" % (tipo,))
    minimo = minimo or 0.0
    resultado = {'frena': None, 'prueba': []}

    def aplica(codigo, texto, activo):
        """Registra la guarda; True si frena."""
        if activo:
            resultado['frena'] = (codigo, texto)
            return True
        resultado['prueba'].append((codigo, texto + " (modo prueba: el aviso sale igual)"))
        return False

    if excluido:
        aplica(EXCLUIDO, "el cliente está excluido de la cobranza automática", True)
        return resultado

    # 1) Mínimo. Menor estricto: el importe exacto igual al mínimo SÍ recibe aviso.
    if tipo == CADENCIA and (total_vencido or 0.0) < minimo:
        aplica(MINIMO, "lo vencido (%.2f) no llega al mínimo de cobranza (%.2f): viaja con la "
                       "próxima factura" % (total_vencido or 0.0, minimo), True)
        return resultado
    if tipo == VENCIMIENTO and minimo and (saldo_abierto or 0.0) < minimo:
        if aplica(MINIMO, "el saldo abierto del cliente (%.2f) no llega al mínimo de cobranza "
                          "(%.2f)" % (saldo_abierto or 0.0, minimo), minimo_activo):
            return resultado

    # 2) Contado sin cobrar: hasta que Sergio decida plazo o «cobrar ya».
    if tipo in (CADENCIA, RESUMEN) and es_contado_retenido:
        if aplica(CONTADO, "es de contado sin cobrar y Sergio todavía no decidió plazo ni "
                           "«cobrar ya»", contado_activo):
            return resultado

    # 3) Recibo provisorio «Por validar»: la plata la tiene el reparto.
    if provisorios:
        activo = True if tipo == CADENCIA else provisorio_activo
        if aplica(PROVISORIO, "tiene %s recibo(s) provisorio(s) por validar" % provisorios,
                  activo):
            return resultado
    return resultado


def es_resto_de_cobro(estado_pago, saldo, total, tope=0.05):
    """True si la factura quedó con el resto chico de un cobro (retención): pago
    parcial y saldo de hasta el 5 % del total. Ese resto no se avisa."""
    return estado_pago == 'partial' and (saldo or 0.0) <= (total or 0.0) * tope
