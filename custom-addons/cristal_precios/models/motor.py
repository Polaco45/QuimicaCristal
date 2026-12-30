# -*- coding: utf-8 -*-
"""Motor de precios dentro de Odoo.

Tres momentos (diseño aprobado por Sergio Ramello el 18/12/2026):

  · En el momento: cambia un precio de compra → se recalcula ese producto y los
    fabricados que lo usan (ver supplierinfo.py).
  · Todas las noches: repasa todos los productos a la venta con el dólar del día
    y controla el piso de las listas derivadas.
  · A mitad de mes: suma la inflación al precio de venta de lo que no tuvo
    lista ni compra.

Llave ``cristal_precios.modo``: ``prueba`` (calcula y muestra, no cambia ningún
precio) | ``activo``. Nace en prueba y con el cron apagado.

Parámetros de sistema (todos con valor por defecto en data/parametros.xml):
  cristal_precios.modo                 prueba | activo
  cristal_precios.lista_base_id        lista base (L.C 1)
  cristal_precios.listas_derivadas     id:descuento:redondeo separados por coma
  cristal_precios.tope_suba            % de suba que se toma como error de carga (100)
  cristal_precios.flete_general        % de flete general (4)
  cristal_precios.flete_materia_prima  % de flete de materia prima (2,5)
  cristal_precios.categ_materia_prima_id / .categ_envases_id
  cristal_precios.tmpl_flete_mp        plantillas con flete de materia prima
  cristal_precios.proveedores_sin_flete  palabras del nombre, separadas por coma
  cristal_precios.ciudad_sin_flete     ciudad cuyos proveedores no llevan flete
  cristal_precios.productos_costo_cero ids de producto que no suman costo
  cristal_precios.productos_precio_a_mano  ids de producto cuyo precio pone Sergio
  cristal_precios.dia_inflacion        día del mes desde el que se aplica (15)
  cristal_precios.ipc                  AAAA-MM:porcentaje del mes a aplicar
  cristal_precios.ipc_aplicado         lo escribe el módulo: último período aplicado
  cristal_precios.ultima_inflacion     lo escribe el módulo: fecha de esa aplicación
"""
import logging
from datetime import timedelta

from odoo import _, api, fields, models

from ..services import calculo

_logger = logging.getLogger(__name__)

P = 'cristal_precios.'
DIAS_DOLAR_VIEJO = 5
LOTE_NOTA = 110


class CristalPrecios(models.AbstractModel):
    _name = 'cristal.precios'
    _description = 'Cristal — motor de precios'

    # ───────────────────────── parámetros ─────────────────────────
    @api.model
    def _p(self, clave, defecto=''):
        return (self.env['ir.config_parameter'].sudo().get_param(P + clave) or defecto).strip()

    @api.model
    def _p_num(self, clave, defecto):
        try:
            return float(self._p(clave, str(defecto)).replace(',', '.'))
        except ValueError:
            return float(defecto)

    @api.model
    def _p_ids(self, clave):
        return [int(x) for x in self._p(clave).replace(';', ',').split(',') if x.strip().isdigit()]

    @api.model
    def _modo_activo(self):
        return self._p('modo', 'prueba').lower() == 'activo'

    @api.model
    def _lista_base(self):
        ids = self._p_ids('lista_base_id')
        return self.env['product.pricelist'].sudo().browse(ids[:1]).exists()

    @api.model
    def _listas_derivadas(self):
        """[(lista, descuento %, redondeo)] de las listas que salen de la base."""
        res = []
        for tramo in self._p('listas_derivadas').split(','):
            partes = tramo.strip().split(':')
            if len(partes) != 3:
                continue
            try:
                lista = self.env['product.pricelist'].sudo().browse(int(partes[0])).exists()
                if lista:
                    res.append((lista, float(partes[1]), float(partes[2])))
            except ValueError:
                continue
        return res

    # ───────────────────────── margen ─────────────────────────
    @api.model
    def _factores_categoria(self, lista):
        """{categ_id: factor} según las reglas por categoría de la lista base."""
        reglas = self.env['product.pricelist.item'].sudo().search([
            ('pricelist_id', '=', lista.id), ('applied_on', '=', '2_product_category')])
        return {r.categ_id.id: 1.0 - (r.price_discount or 0.0) / 100.0 for r in reglas if r.categ_id}

    @api.model
    def _factor(self, producto, factores):
        categ = producto.categ_id
        while categ:
            if categ.id in factores:
                return factores[categ.id]
            categ = categ.parent_id
        return 0.0

    @api.model
    def _factores_plantilla(self, lista):
        """{product_tmpl_id: factor} de los productos con margen propio en la lista base.

        Vale la regla por unidad (cantidad 0 o 1) que lleva un margen sobre el costo.
        Las que son solo por cantidad (ECOMAX) no cambian el margen por unidad: usa el
        de la categoría y sus tramos se mueven en proporción.
        (Sergio, 30/12/2026: si cambia el costo, el precio se ajusta en todos.)
        """
        reglas = self.env['product.pricelist.item'].sudo().search([
            ('pricelist_id', '=', lista.id), ('applied_on', '=', '1_product'),
            ('min_quantity', '<=', 1)])
        return {r.product_tmpl_id.id: 1.0 - r.price_discount / 100.0
                for r in reglas if r.product_tmpl_id and (r.price_discount or 0.0) < 0}

    # ───────────────────────── costo de reposición ─────────────────────────
    @api.model
    def _proveedor_principal(self, producto):
        """Primer renglón vigente del proveedor: por secuencia. Las ofertas (con fecha) no cuentan."""
        vendedores = producto.product_tmpl_id.seller_ids.filtered(
            lambda s: s.partner_id.active and not s.date_start and not s.date_end
            and (not s.product_id or s.product_id == producto)
            and (not s.company_id or s.company_id == self.env.company))
        return vendedores.sorted(lambda s: (s.sequence, -s.min_qty, s.price, s.id))[:1]

    @api.model
    def _en_categoria(self, producto, categ_id):
        categ = producto.categ_id
        while categ and categ_id:
            if categ.id == categ_id:
                return True
            categ = categ.parent_id
        return False

    @api.model
    def _flete(self, producto, vendedor, ctx):
        socio = vendedor.partner_id
        nombre = (socio.name or '').lower()
        ciudad = (socio.city or '').lower()
        for a, b in (('á', 'a'), ('é', 'e'), ('í', 'i'), ('ó', 'o'), ('ú', 'u')):
            ciudad = ciudad.replace(a, b)
        if ctx['ciudad_sin_flete'] and ctx['ciudad_sin_flete'] in ciudad:
            return 0.0
        if any(pal in nombre for pal in ctx['sin_flete']):
            return 0.0
        if (self._en_categoria(producto, ctx['categ_mp'])
                or producto.product_tmpl_id.id in ctx['tmpl_flete_mp']):
            return ctx['flete_mp']
        return ctx['flete_general']

    @api.model
    def _contexto_costos(self):
        usd = self.env.ref('base.USD', raise_if_not_found=False)
        hoy = fields.Date.context_today(self)
        dolar_viejo = False
        if usd:
            ultima = self.env['res.currency.rate'].sudo().search([
                ('currency_id', '=', usd.id), ('company_id', 'in', [self.env.company.id, False])],
                order='name desc', limit=1)
            dolar_viejo = not ultima or (hoy - ultima.name).days > DIAS_DOLAR_VIEJO
        mp = self._p_ids('categ_materia_prima_id')
        env = self._p_ids('categ_envases_id')
        return {
            'memo': {}, 'hoy': hoy, 'usd': usd, 'dolar_viejo': dolar_viejo,
            'flete_general': self._p_num('flete_general', 4.0) / 100.0,
            'flete_mp': self._p_num('flete_materia_prima', 2.5) / 100.0,
            'categ_mp': mp[0] if mp else 0, 'categ_envases': env[0] if env else 0,
            'tmpl_flete_mp': set(self._p_ids('tmpl_flete_mp')),
            'sin_flete': [x.strip().lower() for x in self._p('proveedores_sin_flete').split(',') if x.strip()],
            'ciudad_sin_flete': self._p('ciudad_sin_flete').lower(),
            'costo_cero': set(self._p_ids('productos_costo_cero')),
        }

    @api.model
    def _costo(self, producto, ctx, nivel=0):
        """Costo de reposición sin IVA, en pesos y en la unidad del producto.

        Devuelve un dict: valor, fabricado, dolar, proveedor, precio_compra,
        moneda, problema (texto si el costo no es confiable).
        """
        if producto.id in ctx['memo']:
            return ctx['memo'][producto.id]
        res = {'valor': 0.0, 'fabricado': False, 'dolar': False, 'proveedor': False,
               'precio_compra': 0.0, 'moneda': False, 'problema': False}
        ctx['memo'][producto.id] = res
        if producto.id in ctx['costo_cero']:
            return res
        vendedor = self._proveedor_principal(producto)
        ldm = False
        # El envase se costea siempre a su precio de compra (su lista de
        # materiales es la del lavado: bidón = tapa nueva).
        usa_ldm = not (vendedor and self._en_categoria(producto, ctx['categ_envases']))
        if usa_ldm and nivel < 8:
            ldm = self.env['mrp.bom'].sudo()._bom_find(
                producto, company_id=self.env.company.id, bom_type='normal')[producto]
        if ldm:
            res['fabricado'] = True
            total = 0.0
            for linea in ldm.bom_line_ids:
                comp = linea.product_id
                if (comp.name or '').strip().lower().startswith('tapa'):
                    continue
                if linea.bom_product_template_attribute_value_ids and linea._skip_bom_line(producto):
                    continue
                sub = self._costo(comp, ctx, nivel + 1)
                if sub['problema'] and not res['problema']:
                    res['problema'] = sub['problema']
                res['dolar'] = res['dolar'] or sub['dolar']
                cant = linea.product_uom_id._compute_quantity(linea.product_qty, comp.uom_id, round=False)
                total += cant * sub['valor']
            salida = ldm.product_uom_id._compute_quantity(ldm.product_qty, producto.uom_id, round=False)
            res['valor'] = total / salida if salida else 0.0
            if not total and not res['problema']:
                res['problema'] = _("La fórmula de «%s» da costo cero") % producto.display_name
            return res
        if vendedor:
            neto = vendedor.price * (1.0 - (vendedor.discount or 0.0) / 100.0)
            res.update(proveedor=vendedor.partner_id.id, precio_compra=neto, moneda=vendedor.currency_id.id)
            pesos = neto
            if vendedor.currency_id and vendedor.currency_id != self.env.company.currency_id:
                res['dolar'] = True
                if ctx['dolar_viejo']:
                    res['problema'] = _("El dólar cargado en Odoo es viejo")
                pesos = vendedor.currency_id._convert(
                    neto, self.env.company.currency_id, self.env.company, ctx['hoy'], round=False)
            unidad = vendedor.product_uom or producto.uom_po_id or producto.uom_id
            if unidad != producto.uom_id:
                pesos = unidad._compute_price(pesos, producto.uom_id)
            res['valor'] = pesos * (1.0 + self._flete(producto, vendedor, ctx))
            if res['valor'] <= 0 and not res['problema']:
                res['problema'] = _("Precio de compra en cero: «%s»") % producto.display_name
            return res
        res['problema'] = _("Sin precio de compra: «%s»") % producto.display_name
        return res

    # ───────────────────────── lista base ─────────────────────────
    @api.model
    def _renglones_base(self, lista, productos):
        """{product_id: (renglón base, tramos por cantidad)} de la lista base."""
        items = self.env['product.pricelist.item'].sudo().search([
            ('pricelist_id', '=', lista.id), ('applied_on', '=', '0_product_variant'),
            ('product_id', 'in', productos.ids), ('compute_price', '=', 'fixed'),
            ('date_start', '=', False), ('date_end', '=', False)])
        res = {}
        for it in items:
            base, tramos = res.get(it.product_id.id, (False, self.env['product.pricelist.item']))
            if it.min_quantity <= 1:
                if not base or it.min_quantity < base.min_quantity:
                    base = it
            else:
                tramos |= it
            res[it.product_id.id] = (base, tramos)
        return res

    @api.model
    def _nota_lista(self, lista, motivo, pares):
        """Nota «[Agente precios] Aplicado…» con item_id:precio, como las de la
        tarea de afuera, para que un precio puesto por Odoo no se confunda con
        uno puesto a mano."""
        hoy = fields.Date.context_today(self)
        for i in range(0, len(pares), LOTE_NOTA):
            lote = pares[i:i + LOTE_NOTA]
            lista.sudo().message_post(
                subject="[Agente precios] Aplicado %s (%s)" % (hoy, motivo),
                body="[Agente precios] Aplicado %s (%s, desde Odoo). %s" % (
                    hoy, motivo, ', '.join('%s:%s' % (i_id, ('%.2f' % p).rstrip('0').rstrip('.'))
                                           for i_id, p in lote)),
                message_type='comment', subtype_xmlid='mail.mt_note')

    @api.model
    def _aplicar_precio(self, control, precio, motivo, detalle='', forzar=False, notas=None):
        """Escribe el precio en la lista base (solo en modo activo) y deja historial.

        Nunca baja un precio. Devuelve True si el precio quedó cambiado.
        """
        anterior = control.precio_venta
        if anterior and precio <= anterior:
            return False
        activo = self._modo_activo()
        # Una aprobación a mano se aplica siempre: es una decisión de una persona.
        aplicar = activo or forzar
        Historial = self.env['cristal.precios.historial'].sudo()
        if not aplicar:
            ultimo = Historial.search([('control_id', '=', control.id)], limit=1)
            if not (ultimo and not ultimo.aplicado and ultimo.motivo == motivo
                    and abs(ultimo.precio_nuevo - precio) < 0.01
                    and abs(ultimo.precio_anterior - anterior) < 0.01):
                Historial.create({'control_id': control.id, 'precio_anterior': anterior,
                                  'precio_nuevo': precio, 'motivo': motivo, 'aplicado': False,
                                  'detalle': (detalle or '') + _(" · modo prueba: el precio no cambió")})
            return False
        lista = self._lista_base()
        producto = control.product_id
        base, tramos = self._renglones_base(lista, producto).get(
            producto.id, (False, self.env['product.pricelist.item']))
        pares = []
        Item = self.env['product.pricelist.item'].sudo()
        if base:
            base.write({'fixed_price': precio})
        else:
            base = Item.create({'pricelist_id': lista.id, 'applied_on': '0_product_variant',
                                'product_id': producto.id, 'compute_price': 'fixed',
                                'fixed_price': precio})
        pares.append((base.id, precio))
        for tramo in tramos:
            if anterior and tramo.fixed_price:
                nuevo_tramo = max(calculo.escalar_tramo(tramo.fixed_price, anterior, precio),
                                  tramo.fixed_price)
                if nuevo_tramo != tramo.fixed_price:
                    tramo.write({'fixed_price': nuevo_tramo})
                    pares.append((tramo.id, nuevo_tramo))
        Historial.create({'control_id': control.id, 'precio_anterior': anterior, 'precio_nuevo': precio,
                          'motivo': motivo, 'aplicado': True, 'detalle': detalle or ''})
        control.write({'precio_venta': precio, 'ultimo_cambio': fields.Datetime.now(),
                       'ultimo_motivo': motivo, 'precio_propuesto': 0.0})
        if notas is not None:
            notas.setdefault(motivo, []).extend(pares)
        else:
            self._nota_lista(lista, dict(self.env['cristal.precios.control']._fields[
                'ultimo_motivo'].selection).get(motivo, motivo), pares)
        return True

    # ───────────────────────── revisión ─────────────────────────
    @api.model
    def _controles(self, productos):
        Control = self.env['cristal.precios.control'].sudo()
        existentes = {c.product_id.id: c for c in Control.search([('product_id', 'in', productos.ids)])}
        faltan = [{'product_id': p.id} for p in productos if p.id not in existentes]
        if faltan:
            for c in Control.create(faltan):
                existentes[c.product_id.id] = c
        return existentes

    @api.model
    def _revisar(self, productos, motivo='piso', ctx=None, notas=None, costo_cambio=False):
        """Compara cada producto con su costo más margen y actúa según el criterio."""
        lista = self._lista_base()
        if not lista or not productos:
            return {'revisados': 0}
        productos = productos.sudo().filtered(lambda p: p.active and p.sale_ok)
        ctx = ctx or self._contexto_costos()
        propias = notas is None
        notas = {} if propias else notas
        factores = self._factores_categoria(lista)
        propios_margen = self._factores_plantilla(lista)
        renglones = self._renglones_base(lista, productos)
        controles = self._controles(productos)
        tope = self._p_num('tope_suba', 100.0)
        a_mano = set(self._p_ids('productos_precio_a_mano'))
        ahora = fields.Datetime.now()
        cuenta = {'revisados': 0, 'subieron': 0, 'esperan': 0, 'a_revisar': 0}
        for producto in productos:
            control = controles[producto.id]
            costo = self._costo(producto, ctx)
            factor = propios_margen.get(producto.product_tmpl_id.id) or self._factor(producto, factores)
            base = renglones.get(producto.id, (False, False))[0]
            precio = base.fixed_price if base else 0.0
            piso = calculo.precio_piso(costo['valor'], factor)
            vals = {
                'es_fabricado': costo['fabricado'], 'atado_al_dolar': costo['dolar'],
                'proveedor_id': costo['proveedor'], 'precio_compra': costo['precio_compra'],
                'moneda_compra_id': costo['moneda'], 'costo_reposicion': costo['valor'],
                'factor': factor, 'precio_piso': piso, 'precio_venta': precio,
                'diferencia_pct': calculo.diferencia_pct(precio, piso) if piso else 0.0,
                'revisado': ahora, 'motivo_revisar': False,
            }
            if costo_cambio or not control.fecha_costo:
                vals['fecha_costo'] = ahora if costo_cambio else False
            problema = costo['problema']
            if not problema and not factor:
                problema = _("La categoría no tiene margen cargado en la lista base")
            if not problema and producto.id in a_mano:
                problema = _("Precio puesto a mano por Sergio: no se toca")
            if problema:
                vals.update(estado=calculo.ESTADO_REVISAR, motivo_revisar=problema, precio_propuesto=0.0)
                if not precio:
                    vals['motivo_revisar'] = problema + _(" · sin precio en la lista base")
                control.write(vals)
                cuenta['a_revisar'] += 1
                cuenta['revisados'] += 1
                continue
            estado, nuevo = calculo.decidir(precio, piso, tope)
            vals['estado'] = estado
            vals['precio_propuesto'] = nuevo or 0.0
            control.write(vals)
            if estado == calculo.ESTADO_ESPERA and control.piso_rechazado and nuevo <= control.piso_rechazado:
                # Ya se rechazó esta misma suba: no se vuelve a pedir hasta que el costo suba más.
                control.write({'estado': calculo.ESTADO_BAJO, 'precio_propuesto': 0.0,
                               'motivo_revisar': _("Suba a %s rechazada") % control.piso_rechazado})
            elif estado == calculo.ESTADO_ESPERA:
                cuenta['esperan'] += 1
            elif estado == calculo.ESTADO_BAJO and nuevo and not (
                    control.piso_rechazado and nuevo <= control.piso_rechazado):
                motivo_real = 'dolar' if (motivo == 'piso' and costo['dolar']) else motivo
                if self._aplicar_precio(control, nuevo, motivo_real, notas=notas,
                                        detalle=_("Costo %.2f × %.2f") % (costo['valor'], factor)):
                    cuenta['subieron'] += 1
                    control.write({'estado': calculo.ESTADO_OK, 'diferencia_pct': 0.0})
            cuenta['revisados'] += 1
        if propias:
            self._volcar_notas(lista, notas)
        return cuenta

    @api.model
    def _volcar_notas(self, lista, notas):
        nombres = dict(self.env['cristal.precios.control']._fields['ultimo_motivo'].selection)
        for motivo, pares in notas.items():
            if pares:
                self._nota_lista(lista, nombres.get(motivo, motivo), pares)

    @api.model
    def _fabricados_que_usan(self, productos):
        """Productos cuya fórmula usa alguno de estos, hacia arriba."""
        todos = self.env['product.product']
        nivel = productos
        for _i in range(8):
            lineas = self.env['mrp.bom.line'].sudo().search([('product_id', 'in', nivel.ids)])
            padres = self.env['product.product']
            for ldm in lineas.mapped('bom_id'):
                padres |= ldm.product_id or ldm.product_tmpl_id.product_variant_ids
            padres -= (todos | productos)
            if not padres:
                break
            todos |= padres
            nivel = padres
        return todos

    @api.model
    def _costo_cambio(self, productos):
        """En el momento: cambió el precio de compra de estos productos."""
        self._revisar(productos, motivo='lista', costo_cambio=True)
        arriba = self._fabricados_que_usan(productos)
        if arriba:
            self._revisar(arriba, motivo='lista')
        # Las listas con descuento se corrigen en el momento, no a la noche.
        self._controlar_derivadas(self.env['cristal.precios.control'].sudo().search(
            [('product_id', 'in', (productos | arriba).ids)]))
        return True

    # ───────────────────────── piso de las listas derivadas ─────────────────────────
    @api.model
    def _controlar_derivadas(self, controles):
        """Piso de 25 % en las listas que salen de la base, por unidad y por tramo de cantidad.

        Si la fórmula no llega al piso → renglón propio fijo en el piso.
        Si un renglón fijo de piso ya quedó por debajo de la fórmula → vuelve a fórmula.
        """
        if not self._modo_activo():
            return 0
        lista_base = self._lista_base()
        Item = self.env['product.pricelist.item'].sudo()
        tocados = 0
        controles = controles.filtered(
            lambda c: c.estado != calculo.ESTADO_REVISAR and c.costo_reposicion > 0
            and c.precio_venta > 0)
        por_producto = {c.product_id.id: c for c in controles}
        renglones = self._renglones_base(lista_base, controles.mapped('product_id'))
        for lista, descuento, redondeo in self._listas_derivadas():
            propios = Item.search([
                ('pricelist_id', '=', lista.id), ('applied_on', '=', '0_product_variant'),
                ('product_id', 'in', list(por_producto)), ('min_quantity', '<=', 1),
                ('date_start', '=', False), ('date_end', '=', False)])
            por_item = {i.product_id.id: i for i in propios}
            pares = []
            for pid, c in por_producto.items():
                piso = calculo.piso_lista_derivada(c.costo_reposicion)
                formula = calculo.precio_lista_derivada(c.precio_venta, descuento, redondeo)
                item = por_item.get(pid)
                if formula < piso:
                    if item and item.compute_price == 'fixed':
                        if item.fixed_price < piso:
                            item.write({'fixed_price': piso})
                            pares.append((item.id, piso))
                    elif item:
                        item.write({'compute_price': 'fixed', 'fixed_price': piso})
                        pares.append((item.id, piso))
                    else:
                        item = Item.create({
                            'pricelist_id': lista.id, 'applied_on': '0_product_variant',
                            'product_id': pid, 'compute_price': 'fixed', 'fixed_price': piso,
                            'min_quantity': 0})
                        pares.append((item.id, piso))
                elif item and item.compute_price == 'fixed' and item.fixed_price < formula:
                    item.write({'compute_price': 'formula', 'base': 'pricelist',
                                'base_pricelist_id': lista_base.id, 'price_discount': descuento,
                                'price_round': redondeo})
                    pares.append((item.id, formula))
            pares += self._piso_por_cantidad(lista, descuento, redondeo, por_producto, renglones)
            if pares:
                self._nota_lista(lista, 'piso 25 %', pares)
                tocados += len(pares)
        return tocados

    @api.model
    def _piso_por_cantidad(self, lista, descuento, redondeo, por_producto, renglones):
        """El mismo piso para los tramos por cantidad. Solo sube, nunca baja.

        Caso que lo motivó (30/12/2026): Harpic 500 ml quedó a $ 3.750 desde 3 unidades en
        L.C 2 con un costo de $ 4.830 con IVA.
        """
        Item = self.env['product.pricelist.item'].sudo()
        propios = Item.search([
            ('pricelist_id', '=', lista.id), ('applied_on', '=', '0_product_variant'),
            ('product_id', 'in', list(por_producto)),
            ('date_start', '=', False), ('date_end', '=', False)])
        fijo_unidad = {i.product_id.id for i in propios
                       if i.min_quantity <= 1 and i.compute_price == 'fixed'}
        por_tramo = {(i.product_id.id, i.min_quantity): i for i in propios if i.min_quantity > 1}
        base_tramo = {(pid, t.min_quantity): t.fixed_price
                      for pid, (_base, tramos) in renglones.items() for t in tramos}
        pares = []
        for clave in sorted(set(por_tramo) | set(base_tramo)):
            pid, cantidad = clave
            c = por_producto.get(pid)
            if not c:
                continue
            piso = calculo.piso_lista_derivada(c.costo_reposicion)
            item = por_tramo.get(clave)
            es_fijo = bool(item and item.compute_price == 'fixed')
            # Un tramo fijo que no existe en la lista base es un precio puesto a propósito:
            # ahí solo se cuida el piso.
            de_base = base_tramo.get(clave) or (0.0 if es_fijo else c.precio_venta)
            formula = calculo.precio_lista_derivada(de_base, descuento, redondeo)
            nuevo = calculo.precio_tramo_derivado(
                item.fixed_price if es_fijo else None, formula, piso)
            if nuevo is None or (not item and pid in fijo_unidad):
                continue
            if item:
                item.write({'compute_price': 'fixed', 'fixed_price': nuevo})
            else:
                item = Item.create({
                    'pricelist_id': lista.id, 'applied_on': '0_product_variant', 'product_id': pid,
                    'compute_price': 'fixed', 'fixed_price': nuevo, 'min_quantity': cantidad})
            pares.append((item.id, nuevo))
        return pares

    # ───────────────────────── inflación ─────────────────────────
    @api.model
    def _tuvo_compra(self, productos, desde):
        """ids de productos con una compra confirmada desde esa fecha."""
        if not desde:
            return set()
        lineas = self.env['purchase.order.line'].sudo().search([
            ('product_id', 'in', productos.ids), ('order_id.state', 'in', ('purchase', 'done')),
            ('order_id.date_approve', '>=', desde)])
        return set(lineas.mapped('product_id').ids)

    @api.model
    def _aplicar_inflacion(self, controles, notas):
        """Suma el IPC del mes al precio de venta de lo que no tuvo lista ni compra."""
        ipc = calculo.leer_ipc(self._p('ipc'))
        hoy = fields.Date.context_today(self)
        if not ipc or hoy.day < int(self._p_num('dia_inflacion', 15)):
            return 0
        periodo, pct = ipc
        if periodo == self._p('ipc_aplicado') or not pct:
            return 0
        # El IPC que se aplica es el del mes anterior (o más viejo): nunca uno futuro.
        if periodo >= hoy.strftime('%Y-%m'):
            return 0
        param = self.env['ir.config_parameter'].sudo()
        desde_txt = self._p('ultima_inflacion')
        desde = fields.Datetime.to_datetime(desde_txt) if desde_txt else (
            fields.Datetime.now() - timedelta(days=31))
        compraron = self._tuvo_compra(controles.mapped('product_id'), desde)
        subieron = 0
        for c in controles:
            if c.estado == calculo.ESTADO_REVISAR and not c.precio_venta:
                continue
            tuvo = c.product_id.id in compraron or bool(c.fecha_costo and c.fecha_costo >= desde)
            if not calculo.corresponde_inflacion(tuvo, c.atado_al_dolar, c.es_fabricado):
                continue
            nuevo = calculo.precio_con_inflacion(c.precio_venta, pct, 0.0)
            if nuevo > c.precio_venta and self._aplicar_precio(
                    c, nuevo, 'inflacion', notas=notas,
                    detalle=_("IPC %s: %s %%") % (periodo, ('%.1f' % pct).replace('.', ','))):
                subieron += 1
        if self._modo_activo():
            param.set_param(P + 'ipc_aplicado', periodo)
            param.set_param(P + 'ultima_inflacion', fields.Datetime.to_string(fields.Datetime.now()))
        return subieron

    # ───────────────────────── entrada del cron ─────────────────────────
    @api.model
    def _cron_nocturno(self):
        """Repaso de todas las noches. Nunca lanza: lo que falla queda en el log."""
        try:
            return self._repaso_completo()
        except Exception as e:  # noqa: BLE001 — un error acá no tiene que tumbar el cron
            _logger.exception("Control de precios: error en el repaso nocturno: %s", e)
            return {'ok': False, 'motivo': str(e)}

    @api.model
    def _repaso_completo(self):
        lista = self._lista_base()
        if not lista:
            _logger.warning("Control de precios: falta el parámetro %slista_base_id", P)
            return {'ok': False, 'motivo': 'sin lista base'}
        productos = self.env['product.product'].sudo().search([('sale_ok', '=', True)])
        ctx = self._contexto_costos()
        notas = {}
        cuenta = self._revisar(productos, motivo='piso', ctx=ctx, notas=notas)
        controles = self.env['cristal.precios.control'].sudo().search([('product_id', 'in', productos.ids)])
        cuenta['inflacion'] = self._aplicar_inflacion(controles, notas)
        if cuenta['inflacion']:
            # Tras la inflación se vuelve a comparar con el piso para dejar el estado al día.
            self._revisar(productos, motivo='piso', ctx=ctx, notas=notas)
        self._volcar_notas(lista, notas)
        cuenta['derivadas'] = self._controlar_derivadas(controles)
        try:
            with self.env.cr.savepoint():
                cuenta['empresas'] = self.env['cristal.precios.empresas']._repaso()
        except Exception as e:  # noqa: BLE001 — las listas de empresa no frenan el repaso de precios
            _logger.exception("Control de precios: error en las listas de empresa: %s", e)
            cuenta['empresas'] = {'ok': False, 'motivo': str(e)}
        # Renglones de productos que ya no se venden: fuera de la pantalla.
        self.env['cristal.precios.control'].sudo().search(
            [('product_id', 'not in', productos.ids)]).unlink()
        cuenta.update(ok=True, modo='activo' if self._modo_activo() else 'prueba')
        _logger.info("Control de precios: %s", cuenta)
        return cuenta

    @api.model
    def action_repasar_ahora(self):
        cuenta = self._repaso_completo()
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'title': _("Control de precios"), 'sticky': False, 'type': 'success',
                       'message': _("Revisados %(r)s · subieron %(s)s · esperan aprobación %(e)s · a revisar %(a)s (modo %(m)s)") % {
                           'r': cuenta.get('revisados', 0), 's': cuenta.get('subieron', 0),
                           'e': cuenta.get('esperan', 0), 'a': cuenta.get('a_revisar', 0),
                           'm': cuenta.get('modo', '')},
                       'next': {'type': 'ir.actions.client', 'tag': 'reload'}},
        }
