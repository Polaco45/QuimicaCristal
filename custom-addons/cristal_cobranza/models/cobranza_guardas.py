# -*- coding: utf-8 -*-
"""
Guardas de cobranza: las reglas por las que a un cliente NO le sale un aviso.

Funciones PURAS (sin Odoo), para que la decisión esté en un solo lugar y se
pueda probar con Python suelto (ver tests/test_cobranza_guardas.py). Los datos
los junta res.partner._cobranza_guardas(); acá solo se decide.

Reglas (Sergio, 2/12/2026; cristal_agent/docs/reglas-establecidas.md, punto 3):
  - sábados, domingos y feriados no se avisa;
  - clientes excluidos a mano (cobranza_exclude) se respetan;
  - con un recibo provisorio pendiente no sale ningún aviso;
  - cliente de contado que no pagó: no se le avisa hasta que Sergio decida un
    plazo o marque «cobrar ya»;
  - por debajo del mínimo no hay aviso de deuda (el saldo viaja con la próxima
    factura).

ESTADO: las reglas están escritas desde el archivo de reglas y desde los campos
que existen en la base. Falta compararlas renglón por renglón con el código de
las acciones de servidor que hoy las aplican en la base (1494, 1862 y 1840).
Los puntos a confirmar están marcados con «A CONFIRMAR».
"""

# Tipos de aviso. El mínimo y la guarda de contado son del RECLAMO de deuda; el
# aviso del día del vencimiento y el resumen del día 1 son informativos (el
# resumen del día 1 es justamente para los saldos por debajo del mínimo).
RECLAMO = 'reclamo'            # cadencia 0/5/10/15/20
VENCIMIENTO = 'vencimiento'    # aviso del día del vencimiento
RESUMEN = 'resumen'            # resumen de cuenta del día 1
TIPOS = (RECLAMO, VENCIMIENTO, RESUMEN)

# Códigos de motivo (estables: se pueden usar en filtros e informes).
FIN_DE_SEMANA = 'fin_de_semana'
FERIADO = 'feriado'
EXCLUIDO = 'excluido'
PROVISORIO = 'provisorio'
CONTADO = 'contado'
MINIMO = 'minimo'


def motivo_dia(hoy, feriado=None):
    """(código, texto) si HOY no se manda ningún aviso; None si es día hábil.

    hoy:     fecha de hoy en Argentina.
    feriado: motivo del feriado o día cerrado de hoy (texto), o None.
    """
    if hoy.weekday() >= 5:
        return FIN_DE_SEMANA, "es %s: los avisos salen solo en días hábiles" % (
            'sábado' if hoy.weekday() == 5 else 'domingo')
    if feriado:
        return FERIADO, "hoy es %s: los avisos salen solo en días hábiles" % feriado
    return None


def motivo_cliente(tipo=RECLAMO, excluido=False, provisorios_pendientes=0,
                   total_vencido=0.0, vencido_contado_retenido=0.0, minimo=0.0):
    """(código, texto) si a ESTE cliente no le sale el aviso; None si le sale.

    tipo:                     RECLAMO, VENCIMIENTO o RESUMEN.
    excluido:                 cobranza_exclude de la ficha.
    provisorios_pendientes:   cantidad de recibos provisorios sin validar.
    total_vencido:            total vencido del cliente (ya neto de pagos a cuenta).
    vencido_contado_retenido: parte de ese vencido que es de facturas de contado
                              sin «cobrar ya» (Sergio todavía no decidió).
    minimo:                   mínimo de cobranza (0 = se gestiona todo).
    """
    if tipo not in TIPOS:
        raise ValueError("tipo de aviso desconocido: %r" % (tipo,))
    if excluido:
        return EXCLUIDO, "el cliente está excluido de la cobranza automática"
    if provisorios_pendientes:
        return PROVISORIO, ("tiene %s recibo(s) provisorio(s) sin validar: no sale ningún aviso "
                            "hasta que se validen" % provisorios_pendientes)
    if tipo != RECLAMO:
        return None

    retenido = max(0.0, min(vencido_contado_retenido or 0.0, total_vencido or 0.0))
    reclamable = (total_vencido or 0.0) - retenido
    # Todo lo vencido es de contado sin decisión: no se avisa nada.
    if retenido > 0 and reclamable <= 0.005:
        return CONTADO, ("lo vencido es de contado y Sergio todavía no decidió plazo ni "
                         "«cobrar ya»")
    # Misma comparación que el motor (_cobranza_decide_stage): estrictamente menor.
    # A CONFIRMAR contra la base si «hasta el mínimo» incluye el importe exacto.
    if reclamable < (minimo or 0.0):
        if retenido > 0:
            return MINIMO, ("sin contar lo de contado que espera decisión, lo vencido (%.2f) "
                            "no llega al mínimo de cobranza (%.2f)" % (reclamable, minimo))
        return MINIMO, ("lo vencido (%.2f) no llega al mínimo de cobranza (%.2f): viaja con "
                        "la próxima factura" % (reclamable, minimo))
    return None


def motivo_no_avisar(hoy, feriado=None, **cliente):
    """Todas las guardas juntas, en orden: primero el día, después el cliente.

    Devuelve (código, texto) o None. Los argumentos de cliente son los de
    motivo_cliente().
    """
    return motivo_dia(hoy, feriado) or motivo_cliente(**cliente)
