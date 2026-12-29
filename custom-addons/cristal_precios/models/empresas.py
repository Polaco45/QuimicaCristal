# -*- coding: utf-8 -*-
"""Listas de empresa: quién tiene la de grandes clientes y sus canastas.

Definido por Sergio Ramello el 21 y 22/12/2026:

  · L.E 1 es la lista de toda empresa (mismo precio que la lista base).
  · L.E 2 es solo para grandes clientes: promedian 300.000 pesos o más por mes.
    Una empresa nueva puede arrancar con L.E 2; si a los tres meses no llega,
    pasa sola a L.E 1. Subir a L.E 2 no es automático: se le avisa a Sergio.
  · Cada gran cliente tiene su canasta: los productos que suman el 65 % de lo
    que compra llevan el descuento de su categoría en L.E 2; el resto paga la
    lista base. Si el cliente reclama por un producto, se agrega a su canasta.
  · La canasta se achica: una vez por mes su precio sube 3 % en total hasta
    alcanzar la lista base. Si la lista ya subió ese mes, se suma solo la
    diferencia; si subió más de 3 % (aumento real), se toma todo.

Llave ``cristal_precios.modo_empresas``: ``prueba`` (calcula y deja el informe,
no cambia nada) | ``activo``. Nace en prueba.

Parámetros:
  cristal_precios.modo_empresas        prueba | activo
  cristal_precios.lista_empresa_id     lista común de empresas (L.E 1)
  cristal_precios.lista_grandes_id     lista de grandes clientes (L.E 2)
  cristal_precios.grandes_minimo       promedio mensual con IVA para ser grande (300000)
  cristal_precios.grandes_dias         días que se promedian y de gracia (90)
  cristal_precios.grandes_excluidos    ids de cliente que no se revisan (compra pública)
  cristal_precios.grandes_tope_cambios más bajas que estas en una corrida: no se aplica ninguna (15)
  cristal_precios.canasta_cobertura    % de la compra que cubre la canasta (65)
  cristal_precios.canasta_suba         % que sube la canasta por mes (3)
  cristal_precios.aviso_user_id        usuario que recibe el aviso de la revisión
  cristal_precios.revision_empresas    lo escribe el módulo: último mes revisado
  cristal_precios.canasta_aplicada     lo escribe el módulo: último mes con suba
"""
import logging
from datetime import timedelta

from odoo import _, api, fields, models

from ..services import calculo
from .motor import P

_logger = logging.getLogger(__name__)

PREFIJO_CANASTA = 'L.E 2 · Canasta · '


class ProductPricelist(models.Model):
    _inherit = 'product.pricelist'

    cristal_canasta_partner_id = fields.Many2one(
        'res.partner', string="Canasta del cliente", index=True, copy=False,
        help="Gran cliente dueño de esta lista de canasta.")


class ProductPricelistItem(models.Model):
    _inherit = 'product.pricelist.item'

    cristal_canasta_ref = fields.Float(
        string="Precio de canasta de referencia", copy=False,
        help="Precio que tenía este producto de la canasta en la última suba mensual.")
    cristal_canasta_frenado = fields.Boolean(
        string="Canasta frenada", copy=False,
        help="Tildado: este producto no recibe la suba mensual de la canasta.")


class ResPartner(models.Model):
    _inherit = 'res.partner'

    cristal_grande_desde = fields.Date(
        string="Gran cliente desde", copy=False,
        help="Desde cuándo tiene la lista de grandes clientes. De acá se cuentan los tres meses.")


class CristalPreciosEmpresas(models.AbstractModel):
    _name = 'cristal.precios.empresas'
    _description = 'Cristal — listas de empresa y canastas'

    # ───────────────────────── parámetros ─────────────────────────
    @api.model
    def _motor(self):
        return self.env['cristal.precios']

    @api.model
    def _activo(self):
        return self._motor()._p('modo_empresas', 'prueba').lower() == 'activo'

    @api.model
    def _lista(self, clave):
        ids = self._motor()._p_ids(clave)
        return self.env['product.pricelist'].sudo().browse(ids[:1]).exists()

    @api.model
    def _canastas(self):
        return self.env['product.pricelist'].sudo().search([('cristal_canasta_partner_id', '!=', False)])

    # ───────────────────────── descuentos y precios ─────────────────────────
    @api.model
    def _descuentos_grandes(self, lista):
        """(por categoría, general) según las reglas de la lista de grandes clientes."""
        reglas = self.env['product.pricelist.item'].sudo().search([
            ('pricelist_id', '=', lista.id), ('compute_price', '=', 'formula'),
            ('applied_on', 'in', ('2_product_category', '3_global')), ('min_quantity', '<=', 1)])
        por_categ, general = {}, 0.0
        for r in reglas:
            if r.applied_on == '3_global':
                general = r.price_discount or 0.0
            elif r.categ_id:
                por_categ[r.categ_id.id] = r.price_discount or 0.0
        return por_categ, general

    @api.model
    def _descuento_producto(self, producto, descuentos):
        por_categ, general = descuentos
        categ = producto.categ_id
        while categ:
            if categ.id in por_categ:
                return por_categ[categ.id]
            categ = categ.parent_id
        return general

    @api.model
    def _precios_base(self, productos):
        """{product_id: precio por unidad en la lista base}."""
        base = self._motor()._lista_base()
        renglones = self._motor()._renglones_base(base, productos)
        res = {}
        for p in productos:
            item = renglones.get(p.id, (False, False))[0]
            res[p.id] = item.fixed_price if item else p.lst_price
        return res

    # ───────────────────────── clientes de una lista ─────────────────────────
    @api.model
    def _clientes_con_lista(self, listas):
        """Clientes (ficha principal) que tienen asignada alguna de esas listas.

        No se busca por ``property_product_pricelist``: es un campo calculado y
        el filtro devuelve a todos. Se busca por la lista cargada en la ficha y
        se vuelve a comprobar la que realmente le queda a cada uno.
        """
        if not listas:
            return self.env['res.partner']
        clientes = self.env['res.partner'].sudo().search([
            ('parent_id', '=', False), ('specific_property_product_pricelist', 'in', listas.ids)])
        return clientes.filtered(lambda c: c.property_product_pricelist in listas)

    # ───────────────────────── ventas por cliente ─────────────────────────
    @api.model
    def _ventas(self, comerciales, dias):
        """{id de cliente: total con IVA de pedidos confirmados en esos días}."""
        if not comerciales:
            return {}
        desde = fields.Datetime.now() - timedelta(days=dias)
        grupos = self.env['sale.order'].sudo()._read_group(
            [('partner_id.commercial_partner_id', 'in', comerciales.ids),
             ('state', 'in', ('sale', 'done')), ('date_order', '>=', desde)],
            ['partner_id'], ['amount_total:sum'])
        res = {}
        for partner, total in grupos:
            cid = partner.commercial_partner_id.id
            res[cid] = res.get(cid, 0.0) + (total or 0.0)
        return res

    @api.model
    def _primer_pedido(self, comercial):
        pedido = self.env['sale.order'].sudo().search(
            [('partner_id.commercial_partner_id', '=', comercial.id), ('state', 'in', ('sale', 'done'))],
            order='date_order asc', limit=1)
        return pedido.date_order.date() if pedido else False

    @api.model
    def _ventas_por_producto(self, comercial, dias):
        desde = fields.Datetime.now() - timedelta(days=dias)
        grupos = self.env['sale.order.line'].sudo()._read_group(
            [('order_id.partner_id.commercial_partner_id', '=', comercial.id),
             ('order_id.state', 'in', ('sale', 'done')), ('order_id.date_order', '>=', desde),
             ('display_type', '=', False), ('product_id.type', '!=', 'service')],
            ['product_id'], ['price_subtotal:sum'])
        return {producto.id: total or 0.0 for producto, total in grupos if producto}

    # ───────────────────────── canastas ─────────────────────────
    @api.model
    def _registrar_canastas(self):
        """Reconoce las listas de canasta y deja cada renglón listo para la suba.

        Un renglón de canasta es una fórmula sobre la lista base con el descuento
        del producto. Los que todavía apuntan a la lista de grandes clientes se
        pasan a esa forma con el mismo precio, y se anota el precio de referencia.
        Vincular la lista con su cliente se hace siempre; los renglones solo se
        tocan en modo activo.
        """
        Lista = self.env['product.pricelist'].sudo()
        grandes = self._lista('lista_grandes_id')
        base = self._motor()._lista_base()
        if not grandes or not base:
            return 0
        for lista in Lista.search([('name', '=like', PREFIJO_CANASTA + '%'),
                                   ('cristal_canasta_partner_id', '=', False)]):
            clientes = self._clientes_con_lista(lista)
            if len(clientes) == 1:
                lista.cristal_canasta_partner_id = clientes.id
        if not self._activo():
            return 0
        descuentos = self._descuentos_grandes(grandes)
        items = self.env['product.pricelist.item'].sudo().search([
            ('pricelist_id', 'in', self._canastas().ids), ('applied_on', '=', '0_product_variant'),
            ('compute_price', '=', 'formula'), ('cristal_canasta_ref', '=', 0)])
        precios = self._precios_base(items.mapped('product_id'))
        listos = 0
        for it in items:
            if it.base_pricelist_id == grandes:
                descuento = self._descuento_producto(it.product_id, descuentos)
            elif it.base_pricelist_id == base:
                descuento = it.price_discount or 0.0
            else:
                continue
            precio, descuento = calculo.precio_canasta_mes(0.0, precios.get(it.product_id.id), descuento)
            if not precio:
                continue
            it.write({'base': 'pricelist', 'base_pricelist_id': base.id, 'price_discount': descuento,
                      'price_round': 10.0, 'cristal_canasta_ref': precio})
            listos += 1
        return listos

    @api.model
    def _crear_canasta(self, comercial):
        """Arma la lista de canasta de un gran cliente y se la asigna."""
        motor = self._motor()
        grandes = self._lista('lista_grandes_id')
        base = motor._lista_base()
        dias = int(motor._p_num('grandes_dias', 90))
        ids = calculo.armar_canasta(self._ventas_por_producto(comercial, dias),
                                    motor._p_num('canasta_cobertura', 65))
        if not ids:
            return self.env['product.pricelist']
        productos = self.env['product.product'].sudo().browse(ids)
        descuentos = self._descuentos_grandes(grandes)
        precios = self._precios_base(productos)
        renglones = []
        for p in productos:
            precio, descuento = calculo.precio_canasta_mes(
                0.0, precios.get(p.id), self._descuento_producto(p, descuentos))
            renglones.append((0, 0, {
                'applied_on': '0_product_variant', 'product_id': p.id, 'compute_price': 'formula',
                'base': 'pricelist', 'base_pricelist_id': base.id, 'price_discount': descuento,
                'price_round': 10.0, 'min_quantity': 0, 'cristal_canasta_ref': precio}))
        renglones.append((0, 0, {
            'applied_on': '3_global', 'compute_price': 'formula', 'base': 'pricelist',
            'base_pricelist_id': base.id, 'price_discount': 0.0, 'min_quantity': 0}))
        valores = {
            'name': PREFIJO_CANASTA + (comercial.name or '').strip()[:60],
            'sequence': 60, 'currency_id': grandes.currency_id.id, 'company_id': grandes.company_id.id,
            'cristal_canasta_partner_id': comercial.id, 'item_ids': renglones,
        }
        if 'website_id' in grandes._fields:
            valores.update(website_id=grandes.website_id.id, selectable=False)
        lista = self.env['product.pricelist'].sudo().create(valores)
        comercial.sudo().write({'property_product_pricelist': lista.id})
        lista.message_post(
            body=_("[Agente precios] Canasta creada por la revisión mensual: %(n)s productos que suman "
                   "el %(c)s %% de la compra de los últimos %(d)s días. Lista anterior: %(l)s.") % {
                       'n': len(ids), 'c': int(motor._p_num('canasta_cobertura', 65)), 'd': dias,
                       'l': grandes.display_name},
            message_type='comment', subtype_xmlid='mail.mt_note')
        return lista

    @api.model
    def _subir_canastas(self):
        """Suba mensual de las canastas. Devuelve [(renglón, precio antes, precio nuevo)]."""
        suba = self._motor()._p_num('canasta_suba', 3)
        items = self.env['product.pricelist.item'].sudo().search([
            ('pricelist_id', 'in', self._canastas().ids), ('applied_on', '=', '0_product_variant'),
            ('compute_price', '=', 'formula'), ('cristal_canasta_ref', '>', 0),
            ('cristal_canasta_frenado', '=', False), ('price_discount', '>', 0)])
        precios = self._precios_base(items.mapped('product_id'))
        cambios = []
        for it in items:
            precio, descuento = calculo.precio_canasta_mes(
                it.cristal_canasta_ref, precios.get(it.product_id.id), it.price_discount, suba)
            if not precio or precio == it.cristal_canasta_ref:
                continue
            cambios.append((it, it.cristal_canasta_ref, precio))
            if self._activo():
                it.write({'price_discount': descuento, 'cristal_canasta_ref': precio})
        if cambios and self._activo():
            for lista in {c[0].pricelist_id for c in cambios}:
                self._motor()._nota_lista(lista, 'suba mensual de canasta %s %%' % ('%g' % suba), [
                    (it.id, nuevo) for it, _antes, nuevo in cambios if it.pricelist_id == lista])
        return cambios

    # ───────────────────────── quién tiene la lista de grandes ─────────────────────────
    @api.model
    def _revisar_empresas(self):
        """Aplica la regla de los 300.000 por mes. Devuelve el informe en texto."""
        motor = self._motor()
        grandes = self._lista('lista_grandes_id')
        empresa = self._lista('lista_empresa_id')
        if not grandes or not empresa:
            return _("Faltan los parámetros de las listas de empresa.")
        hoy = fields.Date.context_today(self)
        dias = int(motor._p_num('grandes_dias', 90))
        minimo = motor._p_num('grandes_minimo', 300000)
        excluidos = set(motor._p_ids('grandes_excluidos'))
        canastas = self._canastas()
        con_grandes = self._clientes_con_lista(grandes | canastas).filtered(
            lambda p: p.id not in excluidos)
        ventas = self._ventas(con_grandes, dias)
        decisiones = []
        for cliente in con_grandes:
            desde = cliente.cristal_grande_desde or self._primer_pedido(cliente) or hoy
            promedio = calculo.promedio_mensual(ventas.get(cliente.id, 0.0), dias)
            decisiones.append((cliente, desde, promedio, calculo.decidir_lista_empresa(
                promedio, minimo, (hoy - desde).days, dias)))
        # Freno: si de golpe hay que bajar a muchos, algo está mal. No se toca nada y se avisa.
        tope = int(motor._p_num('grandes_tope_cambios', 15))
        a_bajar = len([d for d in decisiones if d[3] == 'empresa'])
        frenado = a_bajar > tope
        aplicar = self._activo() and not frenado
        bajan, canasta_nueva, esperan, siguen = [], [], [], []
        for cliente, desde, promedio, decision in decisiones:
            if aplicar and not cliente.cristal_grande_desde:
                cliente.cristal_grande_desde = desde
            monto = '{:,.0f}'.format(promedio).replace(',', '.')
            fila = "%s (%s por mes)" % (cliente.name, monto)
            if decision == 'esperar':
                esperan.append(fila)
            elif decision == 'empresa':
                bajan.append(fila)
                if aplicar:
                    anterior = cliente.property_product_pricelist.display_name
                    cliente.write({'property_product_pricelist': empresa.id, 'cristal_grande_desde': False})
                    cliente.message_post(
                        body=_("[Agente precios] Pasa de %(a)s a %(b)s: promedió %(p)s por mes en los "
                               "últimos %(d)s días, menos que el mínimo de grandes clientes.") % {
                                   'a': anterior, 'b': empresa.display_name, 'd': dias, 'p': monto},
                        message_type='comment', subtype_xmlid='mail.mt_note')
            elif cliente.property_product_pricelist == grandes:
                canasta_nueva.append(fila)
                if aplicar:
                    self._crear_canasta(cliente)
            else:
                siguen.append(fila)
        # Empresas con la lista común que ya compran como un gran cliente: solo aviso.
        comunes = self._clientes_con_lista(empresa)
        ventas_comunes = self._ventas(comunes, dias)
        suben = ["%s (%s por mes)" % (c.name, '{:,.0f}'.format(
            calculo.promedio_mensual(ventas_comunes[c.id], dias)).replace(',', '.'))
            for c in comunes
            if calculo.promedio_mensual(ventas_comunes.get(c.id, 0.0), dias) >= minimo]
        partes = [_("FRENADO: %s clientes para bajar de lista, más que el tope de %s. No se cambió "
                    "ninguno; revisar.") % (a_bajar, tope)] if frenado else []
        partes += [
            _("Pasan a %s: %s") % (empresa.display_name, '; '.join(bajan) or _("ninguno")),
            _("Grandes clientes con canasta nueva: %s") % ('; '.join(canasta_nueva) or _("ninguno")),
            _("En sus primeros %s días: %s") % (dias, '; '.join(esperan) or _("ninguno")),
            _("Siguen como grandes clientes: %s") % len(siguen),
            _("Con %s y ya compran como grandes (decide Sergio): %s") % (
                empresa.display_name, '; '.join(suben) or _("ninguno")),
        ]
        return ' | '.join(partes)

    # ───────────────────────── entrada mensual ─────────────────────────
    @api.model
    def _corresponde_suba(self, hoy):
        """La suba de canastas va después de la inflación del mes, una vez por mes."""
        motor = self._motor()
        if hoy.day < int(motor._p_num('dia_inflacion', 15)):
            return False
        if motor._p('canasta_aplicada') == hoy.strftime('%Y-%m'):
            return False
        mes_anterior = (hoy.replace(day=1) - timedelta(days=1)).strftime('%Y-%m')
        return motor._p('ipc_aplicado') == mes_anterior

    @api.model
    def _repaso(self, forzar=False):
        """Paso de las listas de empresa dentro del repaso nocturno."""
        motor = self._motor()
        param = self.env['ir.config_parameter'].sudo()
        hoy = fields.Date.context_today(self)
        mes = hoy.strftime('%Y-%m')
        if motor._p('modo_empresas', 'prueba').lower() == 'apagado':
            # Estructura nueva de listas (29/12/2026): ya no hay canastas ni revisión mensual.
            return {'modo_empresas': 'apagado'}
        cuenta = {'modo_empresas': 'activo' if self._activo() else 'prueba'}
        grandes = self._lista('lista_grandes_id')
        if not grandes:
            return cuenta
        cuenta['canastas_registradas'] = self._registrar_canastas()
        informe = []
        if forzar or motor._p('revision_empresas') != mes:
            informe.append(self._revisar_empresas())
            if self._activo():
                param.set_param(P + 'revision_empresas', mes)
        if forzar or self._corresponde_suba(hoy):
            cambios = self._subir_canastas()
            cuenta['canasta_suben'] = len(cambios)
            informe.append(_("Suba mensual de canastas: %s precios") % len(cambios))
            if self._activo():
                param.set_param(P + 'canasta_aplicada', mes)
        if informe:
            texto = "[Agente precios] Listas de empresa %s (%s). %s" % (
                hoy, cuenta['modo_empresas'], ' | '.join(informe))
            grandes.message_post(body=texto, message_type='comment', subtype_xmlid='mail.mt_note')
            usuario = motor._p_ids('aviso_user_id')
            if usuario and self._activo():
                grandes.activity_schedule(
                    'mail.mail_activity_data_todo', user_id=usuario[0],
                    summary=_("Listas de empresa: revisión del mes"), note=texto)
            cuenta['informe'] = texto
        return cuenta
