# -*- coding: utf-8 -*-
"""
Facturas de proveedor que llegan por mail (diseño de Administración del 2/12/2026).

Hoy: el mail que llega a la casilla de facturas entra a Odoo como un borrador de
OdooBot en el diario «Facturas de proveedores» (20), vacío y con el PDF adjunto, y una
tarea programada de afuera lo completa y lo confirma. Este flujo hace esa parte adentro
del agente: lee el comprobante, completa el borrador (proveedor, número, fecha,
renglones, IVA y percepciones), lo vincula con su orden de compra y deja una nota.

Parámetros de sistema (Ajustes → Técnico → Parámetros del sistema):
  qc.facturasmail.modo           prueba (completa y deja nota; NUNCA confirma) | activo
  qc.facturasmail.tope           borradores por corrida (15 si no está)
  qc.facturasmail.solo_factura   id de un borrador, para probar con uno solo (vacío = todos)
  qc.facturasmail.modelo         modelo que lee el PDF (vacío = el avanzado del agente)
  qc.facturasmail.ultima_corrida lo escribe el flujo: cuándo corrió y qué hizo

El cron nace INACTIVO y el modo nace en «prueba». Este flujo no manda mensajes, mails,
WhatsApp ni actividades a nadie: lo único que deja es una nota interna en la factura.
No paga, no toca órdenes de compra, precios ni recepciones, y no borra nada.

Las reglas (qué se confirma sola y qué queda para Sergio) están en
services/facturas_mail_reglas.py y explicadas en docs/facturas-proveedor-por-mail.md.
"""
import logging
import threading
from datetime import datetime, timedelta

import pytz
from markupsafe import Markup

from odoo import SUPERUSER_ID, Command, api, fields, models
from odoo.tools import html2plaintext

from ..services import facturas_mail_lector as lector
from ..services import facturas_mail_reglas as reglas

_logger = logging.getLogger(__name__)

PARAM_MODO = 'qc.facturasmail.modo'
PARAM_TOPE = 'qc.facturasmail.tope'
PARAM_SOLO = 'qc.facturasmail.solo_factura'
PARAM_ULTIMA = 'qc.facturasmail.ultima_corrida'

COMPANY_ID = 1                   # Crilim S.A.S.
JOURNAL_ID = 20                  # Facturas de proveedores (donde entra el mail)
TOPE_POR_DEFECTO = 15
MINUTOS_ESPERA_FOTO = 20         # un borrador subido a mano se toma si nadie lo empezó en ese rato
CTX_FLUJO = 'qc_facturas_mail'   # la acción 1693 de la base no controla lo que escribe este flujo
DIAS_ORDENES = 180               # hasta cuándo se buscan órdenes abiertas del proveedor
TZ_ARGENTINA = 'America/Argentina/Buenos_Aires'

# Código de ARCA del grupo de impuestos de IVA (l10n_ar) según la alícuota del renglón.
IVA_POR_ALICUOTA = {21.0: '5', 10.5: '4', 27.0: '6', 0.0: '3', 5.0: '8', 2.5: '9',
                    'no_gravado': '1', 'exento': '2'}
IVA_NO_CORRESPONDE = '0'         # facturas B y C: el total entero va al gasto
TRIBUTO_POR_PERCEPCION = {'iva': '06', 'iibb': '07', 'ganancias': '09'}


class CristalAgentFacturasMail(models.AbstractModel):
    _name = 'cristal.agent.facturas.mail'
    _description = "Cristal Agent — facturas de proveedor que llegan por mail"

    # ───────────────────────── entrada ─────────────────────────
    @api.model
    def _cron_facturas_mail(self):
        """Punto de entrada del ir.cron. Nunca lanza: lo que falla queda en el log."""
        try:
            return self.procesar_borradores()
        except Exception as e:  # noqa: BLE001 — un error acá no tiene que tumbar el cron
            _logger.exception("Facturas por mail: error inesperado: %s", e)
            return {'ok': False, 'motivo': str(e)}

    @api.model
    def procesar_borradores(self, move_ids=None):
        """Procesa los borradores del mail que todavía no se miraron.

        ``move_ids`` (o el parámetro qc.facturasmail.solo_factura) limita la corrida a
        esos borradores y los vuelve a mirar aunque ya tengan nota.
        Devuelve un resumen: {'ok', 'modo', 'vistos', 'completadas', 'confirmadas',
        'repetidas' (borradores cancelados), 'para_sergio', 'sin_leer', 'detalle': [...]}.
        """
        modo = self._modo()
        resumen = {'ok': True, 'modo': modo, 'vistos': 0, 'completadas': 0, 'confirmadas': 0,
                   'repetidas': 0, 'para_sergio': 0, 'sin_leer': 0, 'detalle': []}
        config = self.env['cristal.agent.config'].sudo().get_active()
        if self.env.context.get(lector.TEST_CTX) is None and not config.get_api_key():
            _logger.warning("Facturas por mail: sin API key de Anthropic, no se lee nada.")
            resumen.update(ok=False, motivo="sin API key de Anthropic")
            self._anotar_corrida(resumen)
            return resumen
        borradores = self._borradores(move_ids)
        for move in borradores[:self._tope()]:
            try:
                resultado = self._procesar_uno(move, modo, config)
            except Exception as e:  # noqa: BLE001 — uno que falla no frena a los demás
                _logger.exception("Facturas por mail: falló el borrador %s", move.id)
                self._commit(deshacer=True)
                resultado = {'estado': 'sin_leer', 'confirmada': False,
                             'decision': {'confirmar': False, 'motivos': [str(e)[:200]]}}
            resumen['vistos'] += 1
            if resultado['estado'] == 'sin_leer':
                resumen['sin_leer'] += 1
            elif resultado.get('confirmada'):
                resumen['confirmadas'] += 1
            elif resultado.get('descartada'):
                resumen['repetidas'] += 1
            else:
                resumen['para_sergio'] += 1
            if resultado['estado'] == 'completada':
                resumen['completadas'] += 1
            resumen['detalle'].append({
                'id': move.id, 'estado': resultado['estado'],
                'confirmada': bool(resultado.get('confirmada')),
                'motivos': list(resultado['decision']['motivos'])})
            self._commit()
        if len(borradores) > self._tope():
            resumen['quedan'] = len(borradores) - self._tope()
        self._anotar_corrida(resumen)
        _logger.info("Facturas por mail (%s): %s", modo,
                     {k: v for k, v in resumen.items() if k != 'detalle'})
        return resumen

    # ───────────────────────── qué borradores ─────────────────────────
    @api.model
    def _borradores(self, move_ids=None):
        """Borradores que dejó el mail y que nadie empezó a trabajar."""
        dominio = [('move_type', '=', 'in_invoice'), ('state', '=', 'draft'),
                   ('journal_id', '=', JOURNAL_ID), ('company_id', '=', COMPANY_ID)]
        solo = self._param(PARAM_SOLO)
        forzar = False
        if move_ids:
            dominio.append(('id', 'in', list(move_ids)))
            forzar = True
        elif solo.isdigit():
            dominio.append(('id', '=', int(solo)))
            forzar = True
        moves = self.env['account.move'].sudo().with_company(COMPANY_ID).search(
            dominio, order='id')
        return moves.filtered(lambda m: self._es_borrador_del_mail(m, forzar))

    @api.model
    def _es_borrador_del_mail(self, move, forzar=False):
        if '[Provisoria' in (move.ref or ''):
            return False          # provisorias del cierre de mes: no se tocan
        if '[Agente:' in html2plaintext(move.narration or ''):
            return False          # lo está cargando una persona o Claudio con las marcas viejas
        if move.invoice_line_ids.filtered(lambda l: l.display_type == 'product'):
            return False          # alguien ya empezó a completarlo
        if forzar:
            return True           # lo eligió una persona (por id): se mira aunque ya tenga nota
        del_mail = bool('invoice_source_email' in move._fields and move.invoice_source_email)
        if not del_mail and move.create_uid.id != SUPERUSER_ID:
            # Lo creó una persona. Se toma solo si es una foto o un PDF subido y nada más
            # (sin proveedor ni referencia) y pasaron 20 minutos sin que nadie lo empiece:
            # así sube Guillermo las facturas desde el celular (4/12/2026).
            reciente = (fields.Datetime.now() - move.create_date) < timedelta(minutes=MINUTOS_ESPERA_FOTO)
            if move.partner_id or move.ref or reciente:
                return False
        return not self._ya_mirado(move)

    @api.model
    def _ya_mirado(self, move):
        return bool(self.env['mail.message'].sudo().search_count([
            ('model', '=', 'account.move'), ('res_id', '=', move.id),
            ('body', 'ilike', reglas.MARCA)], limit=1))

    @api.model
    def _adjunto(self, move):
        """El comprobante: el adjunto principal si se puede leer; si no, el primer PDF
        (o imagen) del borrador. Devuelve (adjunto, cuántos otros legibles hay)."""
        adjuntos = self.env['ir.attachment'].sudo().search([
            ('res_model', '=', 'account.move'), ('res_id', '=', move.id)], order='id')
        # Lo que entra por mail a veces queda colgado solo del mensaje, sin res_model ni
        # res_id (visto en producción el 4/12/2026 con el borrador 158315): se suma el
        # adjunto principal y los de los mensajes del borrador.
        adjuntos |= move.sudo().message_main_attachment_id
        adjuntos |= move.sudo().message_ids.attachment_ids
        legibles = adjuntos.filtered(lector.adjunto_legible)
        if not legibles:
            return adjuntos.browse(), 0
        principal = move.message_main_attachment_id
        if principal and principal in legibles:
            elegido = principal
        else:
            pdfs = legibles.filtered(lambda a: (a.mimetype or '').lower() == 'application/pdf')
            elegido = (pdfs or legibles)[0]
        return elegido, len(legibles) - 1

    # ───────────────────────── un borrador ─────────────────────────
    @api.model
    def _procesar_uno(self, move, modo, config):
        resultado = {'estado': 'sin_tocar', 'lectura': {}, 'hecho': [], 'informa': [],
                     'decision': {'confirmar': False, 'motivos': []},
                     'confirmada': False, 'costo': 0.0}
        # La regla de la base «[Compras] Control de factura contra orden y recepción»
        # (automatización 100, acción 1693) corre cada vez que cambian los renglones de un
        # borrador y hace el mismo control que este flujo, con actividades a personas. Con
        # esta marca en el contexto la 1693 se saltea lo que escribe el flujo: una sola
        # automatización sobre cada factura. Lo que carga una persona lo sigue controlando ella.
        move = move.with_context(**{CTX_FLUJO: True})
        adjunto, otros = self._adjunto(move)
        if not adjunto:
            resultado['decision']['motivos'].append(
                "el borrador no tiene un PDF o una imagen que se pueda leer (hasta 4,5 MB)")
            self._dejar_nota(move, modo, resultado)
            return resultado
        try:
            cruda, costo = lector.leer_comprobante(self.env, config, adjunto)
        except Exception as e:  # noqa: BLE001
            # Sin nota a propósito: el borrador queda igual y se vuelve a intentar.
            _logger.warning("Facturas por mail: no pude leer el adjunto %s del borrador %s: %s",
                            adjunto.id, move.id, e)
            resultado['estado'] = 'sin_leer'
            resultado['decision']['motivos'].append("no se pudo leer el comprobante: %s" % e)
            return resultado
        resultado['costo'] = costo
        resultado['lectura'] = reglas.normalizar_lectura(cruda)
        if otros:
            resultado['informa'].append(
                "el borrador tiene %s adjunto(s) más; se leyó «%s»" % (otros, adjunto.name))
        try:
            # Savepoint: si algo falla al escribir, el borrador queda como estaba.
            with self.env.cr.savepoint():
                self._completar(move, resultado['lectura'], config, resultado)
        except Exception as e:  # noqa: BLE001
            _logger.exception("Facturas por mail: no pude completar el borrador %s", move.id)
            resultado.update(estado='error', error=str(e)[:300], hecho=[], orden_nombre=False,
                             proveedor_nombre=False, con_renglones=False,
                             decision={'confirmar': False, 'motivos': [
                                 "falló al escribir el borrador: quedó como llegó"]})
        if modo == 'activo' and resultado['estado'] != 'error':
            if resultado.get('duplicada_id'):
                self._descartar_duplicado(move, adjunto, resultado)
            elif resultado['estado'] == 'completada' and resultado['decision']['confirmar']:
                self._confirmar(move, resultado)
        self._dejar_nota(move, modo, resultado)
        return resultado

    @api.model
    def _completar(self, move, lectura, config, resultado):
        """Completa el borrador con lo leído y arma la decisión. No confirma."""
        problemas = reglas.controlar_lectura(lectura, self._hoy_argentina())
        hechos = {'problemas_lectura': problemas, 'total_comprobante': lectura['total'],
                  'moneda_factura': lectura['moneda']}
        if reglas.bloquea_lectura(problemas):
            resultado['decision'] = reglas.decidir(dict(hechos, moneda_factura=None))
            return
        proveedor, estado = self._proveedor(lectura['emisor_cuit'])
        hechos['proveedor'] = estado
        if estado != 'ok':
            resultado['decision'] = reglas.decidir(hechos)
            if estado == 'nuevo':
                resultado['informa'].append(
                    "para cargarla hay que dar de alta al proveedor (%s, CUIT %s); después se "
                    "vuelve a correr sobre este borrador"
                    % (lectura['emisor_nombre'] or 's/d',
                       reglas.cuit_con_guiones(lectura['emisor_cuit'])))
            return
        resultado['proveedor_nombre'] = proveedor.display_name
        original = self._duplicada(move, proveedor, lectura)
        if original:
            hechos['duplicada'] = "%s (id %s)" % (original.name, original.id)
            resultado['duplicada_id'] = original.id
            resultado['decision'] = reglas.decidir(hechos)
            return

        # Desde acá se escribe el borrador.
        resultado['estado'] = 'completada'
        hechos['tipo_documento_ok'] = self._escribir_cabecera(
            move, proveedor, lectura, problemas, resultado)
        percepciones, sin_impuesto = self._impuestos_percepcion(lectura)
        hechos['percepciones_sin_impuesto'] = sin_impuesto

        orden, lineas_orden, motivo_orden = self._orden(proveedor, lectura)
        renglones = lectura['renglones']
        if orden:
            hechos['camino'] = reglas.CAMINO_ORDEN
            hechos['moneda_orden'] = orden.currency_id.name
            resultado['orden_nombre'] = orden.name
            vinculos = reglas.vincular_por_reglas(renglones, lineas_orden)
            pendientes = [i for i in range(len(renglones)) if i not in vinculos]
            if pendientes:
                try:
                    mas, costo = lector.vincular_renglones(
                        self.env, config, renglones, lineas_orden, pendientes)
                    vinculos.update(mas)
                    resultado['costo'] += costo
                except Exception as e:  # noqa: BLE001 — sin vínculo, queda para Sergio
                    _logger.warning("Facturas por mail: no pude vincular renglones del "
                                    "borrador %s: %s", move.id, e)
            self._escribir_renglones(move, lectura, percepciones, orden=orden, vinculos=vinculos)
            hechos['diferencias_orden'] = reglas.controlar_contra_orden(
                renglones, vinculos, lineas_orden,
                comparar_precio=orden.currency_id.name == lectura['moneda'])
            resultado['informa'] += [d['texto'] for d in hechos['diferencias_orden']
                                     if not d['bloquea']]
            resultado['hecho'].append(
                "renglones cargados y vinculados a %s (%s de %s)"
                % (orden.name, len(vinculos), len(renglones)))
        else:
            anterior = self._antecedente(proveedor, move)
            if anterior and self._es_de_mercaderia(anterior):
                hechos['camino'] = reglas.CAMINO_MERCADERIA_SIN_ORDEN
                hechos['motivo_orden'] = motivo_orden
            elif anterior:
                hechos['camino'] = reglas.CAMINO_SERVICIO
                hechos['variacion_servicio'] = reglas.variacion_pct(
                    lectura['total'], anterior.amount_total)
                cuentas = anterior.invoice_line_ids.filtered(
                    lambda l: l.display_type == 'product').mapped('account_id')
                if len(cuentas) == 1:
                    self._escribir_renglones(move, lectura, percepciones, cuenta=cuentas)
                    resultado['hecho'].append(
                        "renglones cargados a la cuenta %s, la misma de la factura anterior "
                        "(%s)" % (cuentas.display_name, anterior.name))
                else:
                    hechos['cuenta_ambigua'] = True
                if hechos['variacion_servicio'] is not None:
                    resultado['informa'].append(
                        "la anterior de este proveedor (%s) fue por %s: %s %%" % (
                            anterior.name, reglas.plata(anterior.amount_total),
                            reglas.porcentaje(hechos['variacion_servicio'])))
            else:
                hechos['camino'] = reglas.CAMINO_SIN_ANTECEDENTE
        resultado['camino'] = hechos['camino']
        if move.invoice_line_ids.filtered(lambda l: l.display_type == 'product'):
            resultado['con_renglones'] = True
            hechos['total_odoo'] = move.amount_total
        resultado['decision'] = reglas.decidir(hechos)

    # ───────────────────────── búsquedas ─────────────────────────
    @api.model
    def _proveedor(self, cuit):
        """Contacto con ese CUIT. Devuelve (partner, 'ok' | 'nuevo' | 'ambiguo').
        Nunca crea un contacto: proveedor nuevo es decisión de Sergio."""
        Partner = self.env['res.partner'].sudo()
        candidatos = Partner.search([
            ('vat', 'in', [cuit, reglas.cuit_con_guiones(cuit)]),
            ('company_id', 'in', [False, COMPANY_ID])])
        comerciales = candidatos.mapped('commercial_partner_id')
        if not comerciales:
            return Partner.browse(), 'nuevo'
        if len(comerciales) > 1:
            comerciales = comerciales.filtered(lambda p: p.supplier_rank > 0)
            if len(comerciales) != 1:
                return Partner.browse(), 'ambiguo'
        return comerciales, 'ok'

    @api.model
    def _duplicada(self, move, proveedor, lectura):
        """Factura ya confirmada del mismo proveedor, tipo y número."""
        Move = self.env['account.move'].sudo()
        if not lectura['numero']:
            return Move.browse()
        candidatas = Move.search([
            ('id', '!=', move.id), ('state', '=', 'posted'),
            ('move_type', 'in', ('in_invoice', 'in_refund')),
            ('company_id', '=', COMPANY_ID),
            ('commercial_partner_id', '=', proveedor.id),
            '|', ('name', 'ilike', lectura['numero']), ('ref', '=', lectura['numero'])])
        if 'l10n_latam_document_type_id' in Move._fields and lectura['codigo_afip']:
            candidatas = candidatas.filtered(
                lambda m: not m.l10n_latam_document_type_id
                or m.l10n_latam_document_type_id.code == lectura['codigo_afip'])
        return candidatas[:1]

    @api.model
    def _orden(self, proveedor, lectura):
        """Orden de compra de esa factura. Devuelve (orden, renglones, motivo si no hay)."""
        if 'purchase.order' not in self.env:
            return None, [], "el módulo de Compras no está instalado"
        Orden = self.env['purchase.order'].sudo()
        base = [('partner_id', 'child_of', proveedor.id), ('company_id', '=', COMPANY_ID),
                ('state', 'in', ('purchase', 'done'))]
        if lectura['orden_compra']:
            nombrada = Orden.search(base + [('name', '=', lectura['orden_compra'])], limit=1)
            if nombrada:
                return nombrada, self._lineas_orden(nombrada, proveedor), ''
        desde = fields.Datetime.now() - timedelta(days=DIAS_ORDENES)
        candidatas, lineas_de = [], {}
        for orden in Orden.search(base + [('date_order', '>=', desde)], order='date_order desc'):
            lineas = self._lineas_orden(orden, proveedor)
            if any(reglas.cantidad_esperada(l) > reglas.TOL_CANTIDAD for l in lineas):
                lineas_de[orden.id] = lineas
                candidatas.append({'id': orden.id, 'nombre': orden.name,
                                   'moneda': orden.currency_id.name,
                                   'neto_pendiente': reglas.neto_pendiente(lineas)})
        comparable = all(c['moneda'] == lectura['moneda'] for c in candidatas)
        neto = reglas.neto_comprobante(lectura) or reglas.suma_renglones(lectura)
        elegida, motivo = reglas.elegir_orden(neto, candidatas, comparable)
        if not elegida:
            return None, [], motivo
        return Orden.browse(elegida), lineas_de[elegida], ''

    @api.model
    def _lineas_orden(self, orden, proveedor):
        lineas = []
        for l in orden.order_line:
            if l.display_type or not l.product_id:
                continue
            ficha = l.product_id.seller_ids.filtered(
                lambda s: s.partner_id.commercial_partner_id == proveedor and s.product_code)[:1]
            if l.product_qty:
                neto = l.price_subtotal / l.product_qty
            else:
                neto = l.price_unit * (1 - (l.discount or 0.0) / 100.0)
            lineas.append({
                'id': l.id, 'descripcion': l.product_id.display_name or l.name,
                'codigo_interno': l.product_id.default_code or '',
                'codigo_proveedor': ficha.product_code or '',
                'pedido': l.product_qty, 'recibido': l.qty_received,
                'facturado': l.qty_invoiced, 'precio_neto': neto})
        return lineas

    @api.model
    def _antecedente(self, proveedor, move):
        """Última factura confirmada de ese proveedor (la misma que mira el parte diario)."""
        return self.env['account.move'].sudo().search([
            ('move_type', '=', 'in_invoice'), ('state', '=', 'posted'),
            ('company_id', '=', COMPANY_ID),
            ('commercial_partner_id', '=', proveedor.id), ('id', '!=', move.id)],
            order='invoice_date desc, id desc', limit=1)

    @api.model
    def _es_de_mercaderia(self, factura):
        Linea = self.env['account.move.line']
        return bool('purchase_line_id' in Linea._fields
                    and factura.invoice_line_ids.filtered('purchase_line_id'))

    # ───────────────────────── impuestos ─────────────────────────
    @api.model
    def _impuesto_iva(self, alicuota, letra):
        """Impuesto de compra de IVA para esa alícuota (vacío si no se encuentra)."""
        Tax = self.env['account.tax'].sudo()
        if 'l10n_ar_vat_afip_code' not in self.env['account.tax.group']._fields:
            return Tax.browse()
        if letra in reglas.LETRAS_SIN_IVA:
            codigo = IVA_NO_CORRESPONDE
        else:
            codigo = IVA_POR_ALICUOTA.get(alicuota)
        if not codigo:
            return Tax.browse()
        return Tax.search([
            ('type_tax_use', '=', 'purchase'), ('company_id', '=', COMPANY_ID),
            ('tax_group_id.l10n_ar_vat_afip_code', '=', codigo)], order='sequence, id', limit=1)

    @api.model
    def _impuestos_percepcion(self, lectura):
        """Impuestos de percepción ya cargados en Odoo que dan el importe del comprobante.

        Solo se usa un impuesto que exista, sea un porcentaje y aplicado al neto de los
        renglones dé el importe impreso (± $ 1). Si no hay, la percepción NO se inventa:
        vuelve en la segunda lista y la factura no se confirma sola."""
        Tax = self.env['account.tax'].sudo()
        encontrados, sin_impuesto = Tax.browse(), []
        neto = reglas.suma_renglones(lectura)
        con_tributo = 'l10n_ar_tribute_afip_code' in self.env['account.tax.group']._fields
        for p in lectura['percepciones']:
            codigo = TRIBUTO_POR_PERCEPCION.get(p['tipo'])
            alicuota = reglas.alicuota_percepcion(p, neto)
            elegido = Tax.browse()
            if codigo and alicuota and con_tributo:
                candidatos = Tax.search([
                    ('type_tax_use', '=', 'purchase'), ('company_id', '=', COMPANY_ID),
                    ('amount_type', '=', 'percent'),
                    ('tax_group_id.l10n_ar_tribute_afip_code', '=', codigo)], order='id')
                candidatos = candidatos.filtered(
                    lambda t: abs(t.amount - alicuota) <= 0.011
                    and reglas.percepcion_cierra(p, t.amount, neto))
                if p['tipo'] == 'iibb':
                    provincia = _sin_acentos(p['jurisdiccion'])
                    candidatos = candidatos.filtered(
                        lambda t: provincia and provincia in _sin_acentos(t.name))
                elegido = candidatos[:1]
            if elegido:
                encontrados |= elegido
            else:
                sin_impuesto.append(p)
        return encontrados, sin_impuesto

    # ───────────────────────── escritura ─────────────────────────
    @api.model
    def _escribir_cabecera(self, move, proveedor, lectura, problemas, resultado):
        """Proveedor, fecha, número, tipo de comprobante, moneda y CAE.
        Devuelve True/False si el tipo de comprobante se pudo poner (None si no aplica)."""
        codigos = {codigo for codigo, _texto in problemas}
        move.write({'partner_id': proveedor.id})   # primero: de él dependen los tipos disponibles
        cargado = ["proveedor"]
        vals = {}
        if lectura['fecha'] and reglas.FECHA_RARA not in codigos:
            vals['invoice_date'] = lectura['fecha']
            cargado.append("fecha")
        if lectura['numero']:
            vals['ref'] = lectura['numero']
        if lectura['moneda'] == 'USD':
            usd = self.env.ref('base.USD', raise_if_not_found=False)
            if usd and usd.active and move.currency_id != usd:
                vals['currency_id'] = usd.id
                if lectura['tipo_cambio']:
                    resultado['informa'].append(
                        "factura en dólares; tipo de cambio impreso: %s (no se cargó: "
                        "revisarlo antes de confirmar)" % reglas.plata(lectura['tipo_cambio']))
        if vals:
            move.write(vals)
        tipo_ok = None
        if 'l10n_latam_document_type_id' in move._fields and lectura['codigo_afip']:
            tipo = self.env['l10n_latam.document.type'].sudo().search([
                ('code', '=', lectura['codigo_afip']), ('country_id.code', '=', 'AR')], limit=1)
            tipo_ok = bool(tipo) and tipo in move.l10n_latam_available_document_type_ids
            if tipo_ok:
                move.write({'l10n_latam_document_type_id': tipo.id})
                cargado.append("tipo de comprobante")
                if lectura['numero']:
                    move.write({'l10n_latam_document_number': lectura['numero']})
                    cargado.append("número")
        if len(lectura['cae']) == 14 and 'l10n_ar_afip_auth_code' in move._fields:
            cae = {'l10n_ar_afip_auth_code': lectura['cae']}
            if 'l10n_ar_afip_auth_mode' in move._fields:
                cae['l10n_ar_afip_auth_mode'] = 'CAE'
            if lectura['cae_vencimiento'] and 'l10n_ar_afip_auth_code_due' in move._fields:
                cae['l10n_ar_afip_auth_code_due'] = lectura['cae_vencimiento']
            move.write(cae)
            cargado.append("CAE")
        resultado['hecho'].append("cabecera cargada: " + ", ".join(cargado))
        return tipo_ok

    @api.model
    def _escribir_renglones(self, move, lectura, percepciones, orden=None, vinculos=None,
                            cuenta=None):
        """Crea los renglones como el comprobante: cantidad, precio, descuento, IVA y
        percepciones. Con orden, cada renglón unido lleva su renglón de la orden."""
        Linea = self.env['purchase.order.line'].sudo() if orden else None
        unico_iva = lectura['iva'][0]['alicuota'] if len(lectura['iva']) == 1 else None
        comandos = []
        for i, renglon in enumerate(lectura['renglones']):
            precio, descuento = reglas.precio_y_descuento(renglon)
            alicuota = renglon['iva'] if renglon['iva'] is not None else unico_iva
            iva = self._impuesto_iva(alicuota, lectura['letra'])
            linea_orden = Linea.browse((vinculos or {}).get(i)).exists() if orden else None
            if linea_orden:
                vals = linea_orden._prepare_account_move_line(move)
                if iva:
                    vals['tax_ids'] = [Command.set((iva | percepciones).ids)]
                elif percepciones:
                    vals['tax_ids'] = [Command.set((linea_orden.taxes_id | percepciones).ids)]
            else:
                vals = {'name': renglon['descripcion'] or "Renglón sin descripción",
                        'tax_ids': [Command.set((iva | percepciones).ids)]}
                if cuenta:
                    vals['account_id'] = cuenta.id
            vals.update(quantity=renglon['cantidad'], price_unit=precio, discount=descuento)
            comandos.append(Command.create(vals))
        valores = {'invoice_line_ids': comandos}
        if orden:
            valores['invoice_origin'] = orden.name
        move.write(valores)

    @api.model
    def _confirmar(self, move, resultado):
        """Solo en modo activo y solo cuando las reglas dijeron que cierra todo."""
        try:
            with self.env.cr.savepoint():
                move.action_post()
            resultado['confirmada'] = True
            resultado['hecho'].append("factura confirmada")
        except Exception as e:  # noqa: BLE001
            _logger.warning("Facturas por mail: Odoo no dejó confirmar %s: %s", move.id, e)
            resultado['decision'] = {'confirmar': False, 'motivos': [
                "cerraba todo, pero Odoo no la dejó confirmar: %s" % str(e)[:200]]}

    @api.model
    def _descartar_duplicado(self, move, adjunto, resultado):
        """Borrador repetido de una factura ya confirmada: se le pasa el PDF a la
        confirmada si no tiene ninguno y el borrador se cancela. No se borra nada."""
        try:
            with self.env.cr.savepoint():
                original = self.env['account.move'].sudo().browse(resultado['duplicada_id'])
                tiene = self.env['ir.attachment'].sudo().search_count([
                    ('res_model', '=', 'account.move'), ('res_id', '=', original.id)], limit=1)
                if not tiene:
                    adjunto.sudo().copy({'res_model': 'account.move', 'res_id': original.id})
                    resultado['hecho'].append("PDF pasado a %s, que no tenía adjunto"
                                              % original.name)
                move.button_cancel()
            resultado['descartada'] = True
        except Exception as e:  # noqa: BLE001
            _logger.warning("Facturas por mail: no pude cancelar el repetido %s: %s", move.id, e)
            resultado['decision']['motivos'].append(
                "no se pudo cancelar el borrador repetido: %s" % str(e)[:200])

    @api.model
    def _dejar_nota(self, move, modo, resultado):
        """Nota interna en la factura. No notifica a nadie (``_message_log``)."""
        lineas = reglas.texto_nota(modo, resultado)
        if resultado.get('costo'):
            lineas.append("Costo de la lectura: US$ %.4f." % resultado['costo'])
        move._message_log(body=Markup('<p>%s</p>') % Markup('<br/>').join(lineas))

    # ───────────────────────── para el parte diario ─────────────────────────
    @api.model
    def resumen_pendientes(self):
        """Borradores del diario 20 que este flujo ya miró y siguen sin confirmar, un
        renglón por factura, para sumarlos a la lista del día. Solo lee."""
        Mensaje = self.env['mail.message'].sudo()
        renglones = []
        for move in self.env['account.move'].sudo().search([
                ('move_type', '=', 'in_invoice'), ('state', '=', 'draft'),
                ('journal_id', '=', JOURNAL_ID), ('company_id', '=', COMPANY_ID)], order='id'):
            nota = Mensaje.search([
                ('model', '=', 'account.move'), ('res_id', '=', move.id),
                ('body', 'ilike', reglas.MARCA)], order='id desc', limit=1)
            if not nota:
                continue
            texto = [t.strip() for t in html2plaintext(nota.body or '').split('\n') if t.strip()]
            motivos = [t[2:] for t in texto if t.startswith('- ')]
            renglones.append({
                'id': move.id,
                'proveedor': move.partner_id.display_name or '',
                'numero': move.ref or '',
                'total': move.amount_total,
                'titulo': texto[0] if texto else '',
                'motivos': motivos})
        return renglones

    # ───────────────────────── helpers ─────────────────────────
    @api.model
    def _crear_parametros(self):
        """Crea los parámetros si no existen (no pisa un valor ya cargado). Lo llama
        data/facturas_mail.xml en cada actualización del módulo."""
        ICP = self.env['ir.config_parameter'].sudo()
        for clave, valor in ((PARAM_MODO, 'prueba'), (PARAM_TOPE, str(TOPE_POR_DEFECTO))):
            if not ICP.search_count([('key', '=', clave)], limit=1):
                ICP.set_param(clave, valor)
        return True

    @api.model
    def _param(self, clave):
        return (self.env['ir.config_parameter'].sudo().get_param(clave) or '').strip()

    @api.model
    def _modo(self):
        """'activo' solo si el parámetro dice exactamente eso; cualquier otra cosa es prueba."""
        return 'activo' if self._param(PARAM_MODO).lower() == 'activo' else 'prueba'

    @api.model
    def _tope(self):
        crudo = self._param(PARAM_TOPE)
        return int(crudo) if crudo.isdigit() and int(crudo) > 0 else TOPE_POR_DEFECTO

    @api.model
    def _hoy_argentina(self):
        return datetime.now(pytz.timezone(TZ_ARGENTINA)).date()

    @api.model
    def _commit(self, deshacer=False):
        """Cada borrador se guarda apenas termina: una lectura ya pagada no se pierde si
        el siguiente falla (y el que falla se deshace solo). En tests no se toca la
        transacción."""
        if getattr(threading.current_thread(), 'testing', False) \
                or self.env.context.get(lector.TEST_CTX) is not None:
            return
        if deshacer:
            self.env.cr.rollback()
        else:
            self.env.cr.commit()

    @api.model
    def _anotar_corrida(self, resumen):
        ahora = datetime.now(pytz.timezone(TZ_ARGENTINA))
        texto = ("%s · modo %s · vistos %s · completadas %s · confirmadas %s · repetidas "
                 "canceladas %s · para Sergio %s · sin leer %s%s%s" % (
                     ahora.strftime('%d/%m/%Y %H:%M'), resumen['modo'], resumen['vistos'],
                     resumen['completadas'], resumen['confirmadas'], resumen['repetidas'],
                     resumen['para_sergio'], resumen['sin_leer'],
                     (" · quedan %s para la próxima" % resumen['quedan'])
                     if resumen.get('quedan') else '',
                     (" · NO corrió: %s" % resumen['motivo']) if resumen.get('motivo') else ''))
        try:
            self.env['ir.config_parameter'].sudo().set_param(PARAM_ULTIMA, texto)
        except Exception:  # noqa: BLE001
            _logger.exception("Facturas por mail: no pude anotar la última corrida")


def _sin_acentos(texto):
    texto = (texto or '').lower()
    for con, sin in (('á', 'a'), ('é', 'e'), ('í', 'i'), ('ó', 'o'), ('ú', 'u')):
        texto = texto.replace(con, sin)
    return texto.strip()
