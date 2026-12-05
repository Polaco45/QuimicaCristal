# -*- coding: utf-8 -*-
"""
Cierre de recepciones (diseño de Administración, 5/12/2026).

Pasa adentro de Odoo lo que hoy hace por fuera la tarea programada «Contabilidad ·
Facturas de proveedores y cierre de recepciones del día» (lunes a viernes 17:13), salvo
el control de las facturas, que ya hace el agente (agent_facturas_mail.py):

  1. Precio de proveedor desde la factura confirmada (criterios
     compras_factura_actualiza_orden_y_proveedor y precio_proveedor_vs_costo_real).
  2. Flete de Cuarto de Milla: factura en Compras X por recepción y costo en destino
     (criterios fletes_cuarto_de_milla y compras_flete_sobre_factura_proveedor).
  3. Recepciones sin factura del proveedor a los 3 días, para el parte diario.

Parámetros de sistema:
  qc.cierre.modo            prueba (no escribe nada en Odoo, solo arma el resumen) | activo
  qc.cierre.dias            cuántos días para atrás mira facturas confirmadas (10)
  qc.cierre.sin_flete_ids   ids de proveedores que nunca llevan flete, separados por coma
                            (Makro, Superimperio, Ed Servicios)
  qc.cierre.ultima_corrida  lo escribe el flujo: cuándo corrió y qué hizo o hubiera hecho

El cron nace INACTIVO y el modo nace en «prueba». No le escribe a nadie, no paga, no
confirma compras, no toca recepciones ni costos de ficha y no borra nada.
Reglas y de dónde sale cada una: docs/cierre-recepciones.md.
"""
import json
import logging
import threading
from datetime import datetime, timedelta

import pytz
from markupsafe import Markup

from odoo import Command, api, fields, models
from odoo.tools import html2plaintext

from ..services import cierre_recepciones_reglas as reglas
from ..services import precios_venta_reglas as pv

_logger = logging.getLogger(__name__)

PARAM_MODO = 'qc.cierre.modo'
PARAM_DIAS = 'qc.cierre.dias'
PARAM_SIN_FLETE = 'qc.cierre.sin_flete_ids'
PARAM_ULTIMA = 'qc.cierre.ultima_corrida'

COMPANY_ID = 1
JOURNAL_COMPRAS_X = 31
PARTNER_CUARTO_DE_MILLA = 65014
PRODUCTO_TRANSPORTE = 11876
DIAS_POR_DEFECTO = 10
DIAS_RECEPCIONES = 30          # hasta dónde se buscan recepciones sin factura
TZ_ARGENTINA = 'America/Argentina/Buenos_Aires'


class CristalAgentCierreRecepciones(models.AbstractModel):
    _name = 'cristal.agent.cierre.recepciones'
    _description = "Cristal Agent — cierre de recepciones (precio de proveedor y flete)"

    # ───────────────────────── entrada ─────────────────────────
    @api.model
    def _cron_cierre_recepciones(self):
        try:
            return self.procesar()
        except Exception as e:  # noqa: BLE001 — un error no tiene que tumbar el cron
            _logger.exception("Cierre de recepciones: error inesperado: %s", e)
            return {'ok': False, 'motivo': str(e)}

    @api.model
    def procesar(self, move_ids=None):
        """Recorre las facturas de mercadería confirmadas de los últimos días que todavía
        no se cerraron (sin nota «[Cierre de recepciones]») o las de ``move_ids``.

        Devuelve {'ok', 'modo', 'facturas', 'precios': [...], 'fletes': [...],
        'para_sergio': [...], 'sin_factura': [...]}. En modo prueba no escribe nada en
        Odoo salvo el parámetro de la última corrida.
        """
        modo = self._modo()
        resumen = {'ok': True, 'modo': modo, 'facturas': 0, 'precios': [], 'fletes': [],
                   'para_sergio': [], 'sin_factura': []}
        for move in self._facturas(move_ids):
            try:
                with self.env.cr.savepoint():
                    self._cerrar_factura(move, modo, resumen)
                resumen['facturas'] += 1
            except Exception as e:  # noqa: BLE001 — una que falla no frena a las demás
                _logger.exception("Cierre de recepciones: falló la factura %s", move.id)
                resumen['para_sergio'].append({
                    'factura': move.name, 'que': "no se pudo cerrar: %s" % str(e)[:200]})
            self._commit()
        resumen['sin_factura'] = self._recepciones_sin_factura()
        self._anotar_corrida(resumen)
        return resumen

    # ───────────────────────── qué facturas ─────────────────────────
    @api.model
    def _facturas(self, move_ids=None):
        Move = self.env['account.move'].sudo().with_company(COMPANY_ID)
        dominio = [('move_type', '=', 'in_invoice'), ('state', '=', 'posted'),
                   ('company_id', '=', COMPANY_ID),
                   ('invoice_line_ids.purchase_line_id', '!=', False)]
        if move_ids:
            return Move.search(dominio + [('id', 'in', list(move_ids))], order='id')
        desde = self._hoy_argentina() - timedelta(days=self._dias())
        moves = Move.search(dominio + [('invoice_date', '>=', desde)], order='id')
        return moves.filtered(lambda m: not self._ya_cerrada(m))

    @api.model
    def _ya_cerrada(self, move):
        return bool(self.env['mail.message'].sudo().search_count([
            ('model', '=', 'account.move'), ('res_id', '=', move.id),
            ('body', 'ilike', reglas.MARCA)], limit=1))

    # ───────────────────────── una factura ─────────────────────────
    @api.model
    def _cerrar_factura(self, move, modo, resumen):
        hecho = []
        for linea in move.invoice_line_ids.filtered(
                lambda l: l.display_type == 'product' and l.product_id and l.purchase_line_id):
            hecho += self._precio_proveedor(move, linea, modo, resumen)
        hecho += self._flete(move, modo, resumen)
        if modo == 'activo':
            texto = [reglas.MARCA + ' ' + (move.ref or move.name)] + (
                ['- ' + h for h in hecho] or ["- nada que cambiar"])
            move._message_log(body=Markup('<p>%s</p>') % Markup('<br/>').join(texto))

    # ───────────────────────── 1. precio de proveedor ─────────────────────────
    @api.model
    def _precio_proveedor(self, move, linea, modo, resumen):
        producto = linea.product_id
        plantilla = producto.product_tmpl_id
        proveedor = move.partner_id.commercial_partner_id
        uom_compra = plantilla.uom_po_id or plantilla.uom_id
        precio = linea.price_unit
        if linea.product_uom_id and uom_compra and linea.product_uom_id != uom_compra:
            precio = linea.product_uom_id._compute_price(precio, uom_compra)
        nuevo = reglas.neto(precio, linea.discount)
        ficha = self._renglon_proveedor(producto, proveedor)
        actual = reglas.neto(ficha.price, ficha.discount) if ficha else None
        misma_moneda = not ficha or ficha.currency_id == move.currency_id
        decision = reglas.decidir_precio_proveedor(
            actual, nuevo, con_lista=bool(proveedor.qc_compra_con_lista),
            misma_moneda=misma_moneda)
        item = {'factura': move.ref or move.name, 'proveedor': proveedor.display_name,
                'producto': producto.display_name, 'antes': actual, 'despues': nuevo,
                'accion': decision['accion'], 'motivo': decision['motivo']}
        if decision['accion'] == reglas.IGUAL:
            return []
        if decision['accion'] == reglas.CONSULTAR:
            resumen['para_sergio'].append(dict(item, que="precio de proveedor: %s"
                                                % decision['motivo']))
            return ["precio de %s no se tocó: %s" % (producto.display_name, decision['motivo'])]
        resumen['precios'].append(item)
        texto = "precio de proveedor de %s: %s → $ %s (%s)" % (
            producto.display_name,
            ('$ %s' % reglas.pesos(actual)) if actual is not None else 'sin precio',
            reglas.pesos(nuevo), decision['motivo'])
        venta = self._precio_venta(move, producto, proveedor, ficha, nuevo, modo, resumen)
        if modo != 'activo':
            return [texto] + venta
        if ficha:
            ficha.write({'price': precio, 'discount': linea.discount})
        else:
            self.env['product.supplierinfo'].sudo().create({
                'partner_id': proveedor.id, 'product_tmpl_id': plantilla.id,
                'product_id': producto.id if plantilla.product_variant_count > 1 else False,
                'price': precio, 'discount': linea.discount, 'min_qty': 0,
                'currency_id': move.currency_id.id, 'company_id': COMPANY_ID})
        plantilla._message_log(body=Markup('<p>%s %s · %s</p>') % (
            reglas.MARCA, texto, move.ref or move.name))
        return [texto] + venta

    @api.model
    def _renglon_proveedor(self, producto, proveedor):
        """El renglón de precio de ese proveedor (de la variante o de la plantilla), sin
        ofertas con fecha. Si hay varios, el primero por secuencia, como el proveedor
        principal de la skill de precios."""
        Info = self.env['product.supplierinfo'].sudo()
        renglones = Info.search([
            ('partner_id', 'child_of', proveedor.id),
            ('product_tmpl_id', '=', producto.product_tmpl_id.id),
            '|', ('product_id', '=', False), ('product_id', '=', producto.id),
            ('date_start', '=', False), ('date_end', '=', False),
            '|', ('company_id', '=', False), ('company_id', '=', COMPANY_ID)],
            order='sequence, min_qty desc, price, id')
        propios = renglones.filtered(lambda r: r.product_id == producto)
        return (propios or renglones)[:1]

    # ───────────────────────── 1 bis. precio de venta ─────────────────────────
    @api.model
    def _precio_venta(self, move, producto, proveedor, ficha, nuevo_neto, modo, resumen):
        """Precio de venta en L.C 1 con el costo de reposición nuevo (skill de precios,
        «se aplica en el momento», punto 3). Solo productos comprados (sin lista de
        materiales) y solo si este proveedor es el principal. Lo fabricado con este
        producto queda para el día de actualización y se informa."""
        hecho = []
        principal = self._proveedor_principal(producto)
        if principal and principal.partner_id.commercial_partner_id != proveedor:
            return hecho
        Bom = self.env.get('mrp.bom')
        if Bom is not None:
            usos = self.env['mrp.bom.line'].sudo().search_count([
                ('product_id', '=', producto.id), ('bom_id.active', '=', True)])
            if usos:
                resumen.setdefault('fabricados', []).append({
                    'producto': producto.display_name, 'usado_en': usos,
                    'que': "cambió su costo: lo fabricado con este componente se recalcula "
                           "el día de actualización"})
            if Bom.sudo().search_count([
                    ('product_tmpl_id', '=', producto.product_tmpl_id.id),
                    ('type', '=', 'normal')], limit=1):
                return hecho
        if not producto.sale_ok:
            return hecho
        factor = self._factor(producto)
        if factor is None:
            resumen['para_sergio'].append({
                'producto': producto.display_name,
                'que': "precio de venta: la categoría no tiene margen en L.C 1"})
            return hecho
        cotizacion = 1.0
        moneda = (ficha.currency_id if ficha else move.currency_id)
        if moneda and moneda != self.env.company.currency_id and moneda.name == 'USD':
            cotizacion = moneda._get_conversion_rate(
                moneda, self.env.ref('base.ARS'), self.env['res.company'].browse(COMPANY_ID),
                fields.Date.context_today(self))
        categorias = [int(x) for x in (producto.categ_id.parent_path or '').split('/') if x]
        mp = reglas.es_materia_prima(categorias, producto.product_tmpl_id.id)
        flete = pv.pct_flete(reglas.tipo_flete(
            proveedor.qc_flete, proveedor.city or '', proveedor.state_id.name or '',
            proveedor_sin_flete=proveedor.id in self._sin_flete_ids()), mp)
        cr = pv.costo_reposicion(nuevo_neto, flete, cotizacion)
        calculado = pv.precio_calculado(cr, factor)
        renglon = self._renglon_lc1(producto)
        actual = renglon.fixed_price if renglon else None
        a_mano = bool(renglon) and self._lc1_a_mano(renglon)
        decision = pv.decidir(actual, calculado, a_mano)
        item = {'producto': producto.display_name, 'antes': actual, 'despues': calculado,
                'costo_reposicion': round(cr, 2), 'flete_pct': flete,
                'motivo': "compra %s" % (move.ref or move.name), 'accion': decision['accion']}
        if decision['accion'] in (pv.IGUAL,):
            return hecho
        if decision['accion'] in (pv.A_MANO, pv.CONSULTAR):
            resumen['para_sergio'].append(dict(item, que="precio de venta: %s"
                                                % decision['motivo']))
            return ["precio de venta de %s no se tocó: %s" % (producto.display_name,
                                                              decision['motivo'])]
        resumen.setdefault('precios_venta', []).append(item)
        texto = "precio de venta L.C 1 de %s: %s → $ %s" % (
            producto.display_name,
            ('$ %s' % reglas.pesos(actual)) if actual is not None else 'sin precio',
            reglas.pesos(calculado))
        hecho.append(texto)
        if modo == 'activo':
            self._aplicar_lc1(producto, renglon, calculado, move)
            hecho += self._aplicar_piso(producto, cr, move)
        return hecho

    @api.model
    def _proveedor_principal(self, producto):
        Info = self.env['product.supplierinfo'].sudo()
        return Info.search([
            ('product_tmpl_id', '=', producto.product_tmpl_id.id),
            '|', ('product_id', '=', False), ('product_id', '=', producto.id),
            ('date_start', '=', False), ('date_end', '=', False)],
            order='sequence, min_qty desc, price, id', limit=1)

    @api.model
    def _factor(self, producto):
        """Margen de la categoría en L.C 1. Productos con regla propia por plantilla
        (Tratamiento sin cloro, ECOMAX) no se calculan acá: devuelve None."""
        Item = self.env['product.pricelist.item'].sudo()
        if Item.search_count([('pricelist_id', '=', pv.LC1), ('applied_on', '=', '1_product'),
                              ('product_tmpl_id', '=', producto.product_tmpl_id.id),
                              ('compute_price', '!=', 'fixed')], limit=1):
            return None
        reglas_categ = Item.search([('pricelist_id', '=', pv.LC1),
                                    ('applied_on', '=', '2_product_category')])
        descuentos = {r.categ_id.id: r.price_discount for r in reglas_categ if r.categ_id}
        categorias = [int(x) for x in (producto.categ_id.parent_path or '').split('/') if x]
        return pv.factor_categoria(categorias, descuentos)

    @api.model
    def _renglon_lc1(self, producto, cantidad=0.0):
        return self.env['product.pricelist.item'].sudo().search([
            ('pricelist_id', '=', pv.LC1), ('applied_on', '=', '0_product_variant'),
            ('product_id', '=', producto.id), ('compute_price', '=', 'fixed'),
            ('min_quantity', '<=', cantidad)], order='min_quantity desc, id', limit=1)

    @api.model
    def _lc1_a_mano(self, renglon):
        """Skill de precios, paso 5 (notas «[Agente precios] Aplicado» de L.C 1)."""
        aplicados = self.env.context.get('qc_aplicados')
        if aplicados is None:
            aplicados = {}
            notas = self.env['mail.message'].sudo().search([
                ('model', '=', 'product.pricelist'), ('res_id', '=', pv.LC1),
                '|', ('subject', 'ilike', '[Agente precios] Aplicado'),
                ('body', 'ilike', '[Agente precios] Aplicado')], order='id asc')
            for nota in notas:
                aplicados.update(pv.parsear_nota_aplicado(html2plaintext(nota.body or '')))
        return pv.es_a_mano(fields.Datetime.to_string(renglon.write_date),
                            renglon.fixed_price, aplicados.get(renglon.id))

    @api.model
    def _aplicar_lc1(self, producto, renglon, precio, move):
        Lista = self.env['product.pricelist'].sudo().browse(pv.LC1)
        if renglon:
            renglon.write({'fixed_price': precio})
        else:
            renglon = self.env['product.pricelist.item'].sudo().create({
                'pricelist_id': pv.LC1, 'applied_on': '0_product_variant',
                'product_id': producto.id, 'product_tmpl_id': producto.product_tmpl_id.id,
                'compute_price': 'fixed', 'fixed_price': precio})
        hoy = fields.Date.context_today(self).isoformat()
        Lista.message_post(
            subject="[Agente precios] Aplicado %s" % hoy,
            body=Markup("<p>[Agente precios] Aplicado %s (cierre de recepciones)<br/>%s:%s"
                        "<br/>%s · %s</p>") % (hoy, renglon.id, '%.2f' % precio,
                                               producto.display_name, move.ref or move.name),
            message_type='comment', subtype_xmlid='mail.mt_note')

    @api.model
    def _aplicar_piso(self, producto, cr, move):
        """Piso de 25 % en L.E 2, Mayorista y L.C 2 (skill de precios, paso 7 bis)."""
        Item = self.env['product.pricelist.item'].sudo()
        tramos = [(r.min_quantity, r.fixed_price) for r in Item.search([
            ('pricelist_id', '=', pv.LC1), ('applied_on', '=', '0_product_variant'),
            ('product_id', '=', producto.id), ('compute_price', '=', 'fixed')],
            order='min_quantity')]
        hecho = []
        for lista_id in pv.LISTAS_CON_PISO:
            general = Item.search([('pricelist_id', '=', lista_id), ('applied_on', '=', '3_global'),
                                   ('base', '=', 'pricelist'), ('base_pricelist_id', '=', pv.LC1)],
                                  limit=1)
            if not general:
                continue
            cambios = []
            for cantidad, fijo in pv.renglones_piso(tramos, cr, general.price_discount,
                                                    general.price_round):
                propio = Item.search([('pricelist_id', '=', lista_id),
                                      ('applied_on', '=', '0_product_variant'),
                                      ('product_id', '=', producto.id),
                                      ('min_quantity', '=', cantidad)], limit=1)
                if fijo is not None:
                    valores = {'compute_price': 'fixed', 'fixed_price': fijo}
                    if propio:
                        if propio.compute_price != 'fixed' or abs(propio.fixed_price - fijo) > 0.5:
                            propio.write(valores)
                            cambios.append('%s:%s' % (propio.id, '%.2f' % fijo))
                    else:
                        nuevo = Item.create(dict(valores, pricelist_id=lista_id,
                                                 applied_on='0_product_variant',
                                                 product_id=producto.id,
                                                 product_tmpl_id=producto.product_tmpl_id.id,
                                                 min_quantity=cantidad))
                        cambios.append('%s:%s' % (nuevo.id, '%.2f' % fijo))
                elif propio and propio.compute_price == 'fixed':
                    propio.write({'compute_price': 'formula', 'base': 'pricelist',
                                  'base_pricelist_id': pv.LC1,
                                  'price_discount': general.price_discount,
                                  'price_round': general.price_round})
                    cambios.append('%s:formula' % propio.id)
            if cambios:
                hoy = fields.Date.context_today(self).isoformat()
                self.env['product.pricelist'].sudo().browse(lista_id).message_post(
                    subject="[Agente precios] Aplicado %s" % hoy,
                    body=Markup("<p>[Agente precios] Aplicado %s (piso 25 %%)<br/>%s<br/>%s"
                                "</p>") % (hoy, ' '.join(cambios), producto.display_name),
                    message_type='comment', subtype_xmlid='mail.mt_note')
                hecho.append("piso de 25 %% en la lista %s: %s" % (lista_id, ' '.join(cambios)))
        return hecho

    # ───────────────────────── 2. flete ─────────────────────────
    @api.model
    def _flete(self, move, modo, resumen):
        proveedor = move.partner_id.commercial_partner_id
        tipo = reglas.tipo_flete(
            proveedor.qc_flete, proveedor.city or '', proveedor.state_id.name or '',
            proveedor_sin_flete=proveedor.id in self._sin_flete_ids())
        if tipo == reglas.SIN_FLETE:
            return []
        por_recepcion = self._neto_por_recepcion(move)
        if not por_recepcion:
            return []
        if tipo == reglas.DESCONOCIDO:
            resumen['para_sergio'].append({
                'factura': move.ref or move.name, 'proveedor': proveedor.display_name,
                'que': "no se sabe si lo trajo Cuarto de Milla: completar «Flete» en la "
                       "ficha del proveedor"})
            return ["flete sin cargar: falta el dato «Flete» en la ficha del proveedor"]
        hecho = []
        for recepcion, renglones in por_recepcion.items():
            if self._flete_existe(recepcion):
                continue
            calculo = reglas.calcular_flete(renglones)
            if not calculo['importe']:
                continue
            nombre = reglas.nombre_flete(proveedor.display_name, move.ref or move.name,
                                         calculo['neto'], calculo['porcentaje'], recepcion.name)
            item = {'factura': move.ref or move.name, 'recepcion': recepcion.name,
                    'importe': calculo['importe'], 'renglon': nombre}
            resumen['fletes'].append(item)
            texto = "flete %s: $ %s" % (recepcion.name, reglas.pesos(calculo['importe']))
            if modo == 'activo':
                factura_flete = self._crear_factura_flete(recepcion, nombre, calculo['importe'])
                costo = self._crear_costo_en_destino(recepcion, factura_flete, nombre,
                                                     calculo['importe'])
                texto += " (%s%s)" % (factura_flete.name,
                                      ', costo en destino %s' % costo.name if costo else
                                      ', SIN costo en destino: revisar')
                if not costo:
                    resumen['para_sergio'].append(dict(
                        item, que="flete cargado sin costo en destino: revisar"))
            hecho.append(texto)
        return hecho

    @api.model
    def _neto_por_recepcion(self, move):
        """{recepción: [(neto, es_materia_prima), ...]} con lo recibido de esta factura."""
        salida = {}
        for linea in move.invoice_line_ids.filtered(
                lambda l: l.display_type == 'product' and l.purchase_line_id):
            movimientos = linea.purchase_line_id.move_ids.filtered(
                lambda m: m.state == 'done' and m.picking_id
                and m.picking_id.picking_type_code == 'incoming')
            cantidades = {}
            for m in movimientos.sorted('date'):
                cantidades[m.picking_id] = cantidades.get(m.picking_id, 0.0) + m.quantity
            neto_linea = linea.price_subtotal
            if linea.currency_id != linea.company_currency_id:
                neto_linea = abs(linea.balance)
            reparto = reglas.repartir_neto(neto_linea, linea.quantity, cantidades)
            producto = linea.product_id
            categorias = [int(x) for x in (producto.categ_id.parent_path or '').split('/') if x]
            mp = reglas.es_materia_prima(categorias, producto.product_tmpl_id.id)
            for recepcion, neto_recepcion in reparto.items():
                salida.setdefault(recepcion, []).append((neto_recepcion, mp))
        return salida

    @api.model
    def _flete_existe(self, recepcion):
        return bool(self.env['account.move'].sudo().search_count([
            ('company_id', '=', COMPANY_ID), ('state', '!=', 'cancel'),
            ('ref', '=', reglas.referencia_flete(recepcion.name))], limit=1))

    @api.model
    def _crear_factura_flete(self, recepcion, nombre, importe):
        factura = self.env['account.move'].sudo().with_company(COMPANY_ID).create({
            'move_type': 'in_invoice', 'journal_id': JOURNAL_COMPRAS_X,
            'partner_id': PARTNER_CUARTO_DE_MILLA,
            'invoice_date': fields.Date.context_today(self),
            'ref': reglas.referencia_flete(recepcion.name),
            'invoice_line_ids': [Command.create({
                'product_id': PRODUCTO_TRANSPORTE, 'name': nombre, 'quantity': 1,
                'price_unit': importe, 'tax_ids': [Command.clear()]})],
        })
        factura.action_post()
        return factura

    @api.model
    def _crear_costo_en_destino(self, recepcion, factura, nombre, importe):
        """Costo en destino nativo (stock_landed_costs) sobre la recepción, repartido por
        costo y validado. Si el módulo no está o Odoo no deja validar, devuelve False y el
        flete queda para revisar."""
        LandedCost = self.env.get('stock.landed.cost')
        if LandedCost is None:
            return False
        try:
            with self.env.cr.savepoint():
                costo = LandedCost.sudo().with_company(COMPANY_ID).create({
                    'picking_ids': [Command.set(recepcion.ids)],
                    'vendor_bill_id': factura.id,
                    'cost_lines': [Command.create({
                        'product_id': PRODUCTO_TRANSPORTE, 'name': nombre,
                        'price_unit': importe, 'split_method': 'by_current_cost_price'})],
                })
                costo.compute_landed_cost()
                costo.button_validate()
                return costo
        except Exception as e:  # noqa: BLE001
            _logger.warning("Cierre de recepciones: costo en destino de %s: %s",
                            recepcion.name, e)
            return False

    # ───────────────────────── 3. recepciones sin factura ─────────────────────────
    @api.model
    def _recepciones_sin_factura(self):
        hoy = self._hoy_argentina()
        desde = fields.Datetime.now() - timedelta(days=DIAS_RECEPCIONES)
        recepciones = self.env['stock.picking'].sudo().search([
            ('picking_type_code', '=', 'incoming'), ('state', '=', 'done'),
            ('company_id', '=', COMPANY_ID), ('date_done', '>=', desde),
            ('purchase_id', '!=', False)], order='date_done')
        datos = []
        for p in recepciones:
            orden = p.purchase_id
            facturada = all(l.qty_invoiced >= l.qty_received - 0.0001
                            for l in orden.order_line if l.product_id.type != 'service')
            datos.append({'nombre': p.name, 'orden': orden.name,
                          'proveedor': p.partner_id.commercial_partner_id.display_name,
                          'fecha': self._fecha_argentina(p.date_done), 'facturada': facturada})
        salida = reglas.recepciones_sin_factura(datos, hoy)
        for item in salida:
            item['fecha'] = item['fecha'].isoformat()
        return salida

    # ───────────────────────── para el parte diario ─────────────────────────
    @api.model
    def resumen_para_parte(self):
        """Lo que dejó la última corrida, para la acción 1884 (parte diario). Solo lee."""
        crudo = self._param(PARAM_ULTIMA)
        try:
            return json.loads(crudo) if crudo.startswith('{') else {}
        except ValueError:
            return {}

    @api.model
    def proponer_flete_proveedores(self):
        """Para cargar una vez el campo «Flete» de las fichas: los proveedores con fletes
        de Cuarto de Milla ya cargados (renglón «Flete <proveedor> …»). Solo lee y
        devuelve la lista; no escribe."""
        lineas = self.env['account.move.line'].sudo().search([
            ('move_id.partner_id', '=', PARTNER_CUARTO_DE_MILLA),
            ('move_id.state', '=', 'posted'), ('product_id', '=', PRODUCTO_TRANSPORTE),
            ('name', '=like', 'Flete %')])
        nombres = {}
        for l in lineas:
            nombre = l.name[len('Flete '):].split(' FA-')[0].split(' FC-')[0].strip()
            nombres[nombre] = nombres.get(nombre, 0) + 1
        return sorted(nombres.items(), key=lambda x: -x[1])

    # ───────────────────────── helpers ─────────────────────────
    @api.model
    def _crear_parametros(self):
        ICP = self.env['ir.config_parameter'].sudo()
        for clave, valor in ((PARAM_MODO, 'prueba'), (PARAM_DIAS, str(DIAS_POR_DEFECTO)),
                             (PARAM_SIN_FLETE, '')):
            if not ICP.search_count([('key', '=', clave)], limit=1):
                ICP.set_param(clave, valor)
        return True

    @api.model
    def _param(self, clave):
        return (self.env['ir.config_parameter'].sudo().get_param(clave) or '').strip()

    @api.model
    def _modo(self):
        return 'activo' if self._param(PARAM_MODO).lower() == 'activo' else 'prueba'

    @api.model
    def _dias(self):
        crudo = self._param(PARAM_DIAS)
        return int(crudo) if crudo.isdigit() and int(crudo) > 0 else DIAS_POR_DEFECTO

    @api.model
    def _sin_flete_ids(self):
        return {int(x) for x in self._param(PARAM_SIN_FLETE).replace(' ', '').split(',')
                if x.isdigit()}

    @api.model
    def _hoy_argentina(self):
        return datetime.now(pytz.timezone(TZ_ARGENTINA)).date()

    @api.model
    def _fecha_argentina(self, momento):
        return pytz.utc.localize(momento).astimezone(pytz.timezone(TZ_ARGENTINA)).date()

    @api.model
    def _commit(self):
        if getattr(threading.current_thread(), 'testing', False):
            return
        self.env.cr.commit()

    @api.model
    def _anotar_corrida(self, resumen):
        resumen = dict(resumen)
        resumen['cuando'] = datetime.now(pytz.timezone(TZ_ARGENTINA)).strftime('%d/%m/%Y %H:%M')
        for clave in ('precios', 'precios_venta', 'fabricados', 'fletes', 'para_sergio',
                      'sin_factura'):
            resumen[clave] = resumen.get(clave, [])[:60]
        try:
            self.env['ir.config_parameter'].sudo().set_param(
                PARAM_ULTIMA, json.dumps(resumen, ensure_ascii=False, default=str))
        except Exception:  # noqa: BLE001
            _logger.exception("Cierre de recepciones: no pude anotar la última corrida")
