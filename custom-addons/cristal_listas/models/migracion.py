# -*- coding: utf-8 -*-
"""Paso de las listas viejas a la estructura nueva, en una sola operación.

    env['cristal.listas.migracion'].correr(aplicar=False)   → hace todo, arma el informe
                                                              y lo deshace (ensayo)
    env['cristal.listas.migracion'].correr(aplicar=True)    → lo deja hecho

Qué hace (Sergio, 28 y 29/12/2026):
  1. Respaldo de precios, reglas y listas de cada ficha (adjunto en la lista base).
  2. Lista base (L.C 1): todos los precios y márgenes × (1 + recargo). Los productos por
     20 litros: precio mayorista de hoy × (1 + recargo). Pasa a llamarse «Precio de lista».
  3. L1 (ex L.C 2) = lista −10 %; L2 (ex L.E 2) = lista −20 %; las dos sin descuento por
     tipo de pago y con los productos por 20 litros al mismo precio que la lista.
  4. Fichas: conserva el tipo de cliente (etiqueta Mayorista, tipo «negocio»); L2 a quien
     tenía canasta, L1 a los elegidos, el resto al precio de lista.
  5. Archiva las listas que no van más y las saca de las cajas.
  6. Medios de pago de la caja: efectivo, transferencia y QR con su descuento.
  7. Parámetros del control de precios y llave de la estructura nueva.

Parámetros (cristal_listas.*):
  migracion_recargo        % sobre la lista base (10)
  migracion_mayorista_id   lista mayorista de hoy (6)
  migracion_archivar       ids de listas a archivar, además de las canastas
  migracion_l1             ids de las fichas (empresa) que arrancan con L1
  migracion_20l            ids de producto por 20 litros; vacío = por nombre
  migracion_20l_excluir    ids de producto que NO son «por 20 litros» aunque el nombre lo diga
  migracion_hecha          fecha en que se aplicó (no se corre dos veces)
"""
import base64
import json
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

P = 'cristal_listas.'
PATRON_20L = re.compile(r'(x|por)\s*20\s*(lts?|l|litros)\b', re.IGNORECASE)


class _Ensayo(Exception):
    """Se usa para deshacer el ensayo."""


class CristalListasMigracion(models.AbstractModel):
    _name = 'cristal.listas.migracion'
    _description = 'Paso a la estructura nueva de listas'

    # ───────────────────────── utilidades ─────────────────────────
    @api.model
    def _param_ids(self, clave):
        valor = self.env['cristal.listas']._p(clave)
        return [int(x) for x in re.split(r'[,\s]+', valor) if x.strip().isdigit()]

    @api.model
    def _redondear(self, precio, original):
        """A $10, salvo los precios que ya venían con centavos (tramos de ECOMAX)."""
        if original and abs(original - round(original)) > 0.004:
            return round(precio, 2)
        return float(round(precio / 10.0) * 10)

    @api.model
    def _productos_20l(self, items_base):
        fijos = self._param_ids('migracion_20l')
        excluir = set(self._param_ids('migracion_20l_excluir'))
        productos = items_base.mapped('product_id')
        if fijos:
            return productos.filtered(lambda p: p.id in fijos and p.id not in excluir)
        return productos.filtered(lambda p: p.id not in excluir and PATRON_20L.search(
            '%s %s' % (p.name or '', p.display_name or '')))

    # ───────────────────────── migración ─────────────────────────
    @api.model
    def correr(self, aplicar=False):
        if not self.env.is_admin():
            raise UserError(_("Solo un administrador puede correr el paso a las listas nuevas."))
        Listas = self.env['cristal.listas'].sudo()
        if Listas._p('migracion_hecha'):
            raise UserError(_("El paso a las listas nuevas ya se aplicó el %s.")
                            % Listas._p('migracion_hecha'))
        informe = []
        try:
            with self.env.cr.savepoint():
                self.sudo()._migrar(informe)
                if not aplicar:
                    raise _Ensayo()
        except _Ensayo:
            self.env.invalidate_all()
            informe.insert(0, "ENSAYO: no quedó nada cambiado.")
        else:
            informe.insert(0, "APLICADO.")
        return '\n'.join(informe)

    @api.model
    def _migrar(self, informe):
        env = self.env
        Listas = env['cristal.listas'].sudo()
        Item = env['product.pricelist.item'].sudo()
        Pricelist = env['product.pricelist'].sudo().with_context(active_test=False)
        # Sin seguimiento de cambios en las fichas: son miles y el aviso de cada una hace
        # que la operación tarde varios minutos. El detalle queda en el respaldo.
        Partner = env['res.partner'].sudo().with_context(
            active_test=False, tracking_disable=True, mail_notrack=True, mail_create_nosubscribe=True)
        param = env['ir.config_parameter'].sudo()

        abiertas = env['pos.session'].sudo().search([('state', '!=', 'closed')])
        if abiertas:
            raise UserError(_("Hay cajas abiertas (%s). Cerralas antes de pasar a las listas nuevas.")
                            % ', '.join(abiertas.mapped('config_id.name')))
        base, l1, l2 = Listas._lista_por('lista_id'), Listas._lista_por('l1_id'), Listas._lista_por('l2_id')
        mayorista = Pricelist.browse(self._param_ids('migracion_mayorista_id')[:1]).exists()
        if not (base and l1 and l2 and mayorista):
            raise UserError(_("Faltan listas: base, L1, L2 o mayorista (parámetros cristal_listas.*)."))
        recargo = Listas._p_num('migracion_recargo', 10.0) / 100.0
        canastas = Pricelist.search([('cristal_canasta_partner_id', '!=', False)]) \
            if 'cristal_canasta_partner_id' in Pricelist._fields else Pricelist
        archivar = (Pricelist.browse(self._param_ids('migracion_archivar')).exists() | canastas) - base - l1 - l2

        # 1 ── respaldo ─────────────────────────────────────────────
        campos_item = ['pricelist_id', 'applied_on', 'product_id', 'product_tmpl_id', 'categ_id',
                       'min_quantity', 'compute_price', 'fixed_price', 'base', 'base_pricelist_id',
                       'price_discount', 'price_round', 'percent_price', 'date_start', 'date_end']
        items_respaldo = Item.search([('pricelist_id', 'in', (base | l1 | l2).ids)])
        con_lista = Partner.search([('specific_property_product_pricelist', '!=', False)])
        respaldo = {
            'fecha': fields.Datetime.to_string(fields.Datetime.now()),
            'listas': {str(l.id): {'name': l.name, 'active': l.active}
                       for l in (base | l1 | l2 | archivar)},
            'items': [{k: (v[0] if isinstance(v, (list, tuple)) else v) for k, v in r.items()}
                      for r in items_respaldo.read(campos_item)],
            'fichas': {str(p.id): p.specific_property_product_pricelist.id for p in con_lista},
            'cajas': {str(c.id): {'pricelist_id': c.pricelist_id.id,
                                  'available': c.available_pricelist_ids.ids}
                      for c in env['pos.config'].sudo().search([])},
        }
        env['ir.attachment'].sudo().create({
            'name': 'respaldo_listas_antes_del_cambio_%s.json' % fields.Date.today(),
            'res_model': 'product.pricelist', 'res_id': base.id, 'type': 'binary',
            'datas': base64.b64encode(json.dumps(respaldo, default=str).encode()),
            'mimetype': 'application/json'})
        informe.append("Respaldo: %d renglones de lista y %d fichas." % (
            len(items_respaldo), len(con_lista)))

        # 2 ── lista base ───────────────────────────────────────────
        items_base = Item.search([('pricelist_id', '=', base.id)])
        fijos = items_base.filtered(lambda i: i.compute_price == 'fixed')
        de_variante = fijos.filtered(lambda i: i.applied_on == '0_product_variant' and i.product_id)
        productos_20l = self._productos_20l(de_variante)
        ejemplos = []
        n20 = 0
        for item in fijos:
            antes = item.fixed_price
            if not antes:
                continue
            if item.product_id in productos_20l and item.applied_on == '0_product_variant':
                may = mayorista._get_product_price(item.product_id, item.min_quantity or 1.0)
                nuevo = self._redondear(may * (1.0 + recargo), antes)
                n20 += 1
                if len(ejemplos) < 6 and (item.min_quantity or 0) <= 1:
                    ejemplos.append("%s: lista %s, mayorista %s → %s" % (
                        item.product_id.display_name, int(antes), int(may), int(nuevo)))
            else:
                nuevo = self._redondear(antes * (1.0 + recargo), antes)
            item.fixed_price = nuevo
        # márgenes (reglas por fórmula que no salen de otra lista): factor × (1 + recargo)
        reglas = items_base.filtered(lambda i: i.compute_price == 'formula' and i.base != 'pricelist')
        for regla in reglas:
            regla.price_discount = round(100.0 - (1.0 + recargo) * (100.0 - regla.price_discount), 4)
        base.name = 'Precio de lista'
        informe.append("Precio de lista: %d precios con %s %% más; %d renglones de %d productos por "
                       "20 litros desde el precio mayorista; %d reglas de margen ajustadas." % (
                           len(fijos) - n20, round(recargo * 100, 2), n20, len(productos_20l), len(reglas)))
        informe.extend("   · " + e for e in ejemplos)

        # 3 ── L1 y L2 ──────────────────────────────────────────────
        for lista, nombre, descuento in ((l1, 'L1', 10.0), (l2, 'L2', 20.0)):
            propios = Item.search([('pricelist_id', '=', lista.id)])
            general = propios.filtered(lambda i: i.applied_on == '3_global')[:1]
            (propios - general).unlink()
            vals = {'compute_price': 'formula', 'base': 'pricelist', 'base_pricelist_id': base.id,
                    'price_discount': descuento, 'price_round': 10.0, 'min_quantity': 0}
            if general:
                general.write(vals)
            else:
                Item.create(dict(vals, pricelist_id=lista.id, applied_on='3_global'))
            Item.create([{
                'pricelist_id': lista.id, 'applied_on': '0_product_variant', 'product_id': p.id,
                'compute_price': 'formula', 'base': 'pricelist', 'base_pricelist_id': base.id,
                'price_discount': 0.0, 'min_quantity': 0} for p in productos_20l])
            lista.write({'name': nombre, 'cristal_sin_desc_pago': True, 'active': True})
            if 'website_id' in lista._fields:
                # L1 y L2 no se muestran ni se eligen en las páginas web
                lista.write({'website_id': False, 'selectable': False})
        informe.append("L1 = lista −10 %% y L2 = lista −20 %%, sin descuento por tipo de pago; "
                       "%d productos por 20 litros al mismo precio que la lista." % len(productos_20l))

        # 4 ── fichas ───────────────────────────────────────────────
        viejas = archivar | l1 | l2
        afectados = Partner.search([('specific_property_product_pricelist', 'in', viejas.ids)])
        comerciales = afectados.mapped('commercial_partner_id')
        etiqueta = env['res.partner.category'].sudo().search([('name', '=', 'Mayorista')], limit=1)
        de_mayorista = afectados.filtered(
            lambda p: p.specific_property_product_pricelist == mayorista).mapped('commercial_partner_id')
        if etiqueta:
            sin = de_mayorista.filtered(lambda p: etiqueta not in p.category_id)
            sin.write({'category_id': [(4, etiqueta.id)]})
            informe.append("Etiqueta Mayorista agregada a %d fichas que solo se reconocían por la lista." % len(sin))
        if 'cristal_customer_type_manual' in Partner._fields:
            negocios = comerciales.filtered(
                lambda p: not p.cristal_customer_type_manual and p.cristal_customer_type == 'negocio'
                and p.specific_property_product_pricelist not in (l1 | base))
            negocios.write({'cristal_customer_type_manual': 'negocio'})
            informe.append("Tipo «negocio» fijado en %d fichas para que no pasen a consumidor final." % len(negocios))

        para_l2 = afectados.filtered(lambda p: p.specific_property_product_pricelist in canastas)
        para_l2 |= Partner.search([('id', 'child_of', para_l2.mapped('commercial_partner_id').ids),
                                   ('specific_property_product_pricelist', 'in', viejas.ids)])
        elegidos_l1 = Partner.browse(self._param_ids('migracion_l1')).exists()
        para_l1 = (Partner.search([('id', 'child_of', elegidos_l1.ids)]) if elegidos_l1 else Partner)
        para_l1 = (para_l1.filtered(lambda p: p in elegidos_l1
                                    or p.specific_property_product_pricelist) - para_l2)
        resto = afectados - para_l2 - para_l1
        para_l2.write({'property_product_pricelist': l2.id})
        para_l1.write({'property_product_pricelist': l1.id})
        resto.write({'property_product_pricelist': base.id})
        informe.append("Fichas: %d con L2 (%d clientes), %d con L1 (%d clientes), %d pasan al precio de lista." % (
            len(para_l2), len(para_l2.mapped('commercial_partner_id')),
            len(para_l1), len(para_l1.mapped('commercial_partner_id')), len(resto)))

        # 5 ── listas que no van más ────────────────────────────────
        # Las listas que quedan y salían de una que se archiva pasan a salir de la base.
        colgadas = Item.search([('base_pricelist_id', 'in', archivar.ids),
                                ('pricelist_id', 'not in', archivar.ids)])
        colgadas.write({'base_pricelist_id': base.id})
        for caja in env['pos.config'].sudo().search([]):
            sobran = caja.available_pricelist_ids & archivar
            vals = {}
            if caja.pricelist_id in archivar:
                vals['pricelist_id'] = base.id
            if sobran or vals:
                vals['available_pricelist_ids'] = [(6, 0, ((caja.available_pricelist_ids - archivar) | base | l1 | l2).ids)]
                caja.write(vals)
        archivar.write({'active': False})
        informe.append("Archivadas %d listas: %s." % (len(archivar), ', '.join(archivar.mapped('name')[:6])
                                                     + ('…' if len(archivar) > 6 else '')))

        # 5 bis ── páginas web: el precio de lista vale en todas ──
        if 'website_id' in base._fields:
            base.write({'website_id': False, 'selectable': True})
            informe.append("Páginas web: todas muestran el Precio de lista.")

        # 6 ── medios de pago de la caja ────────────────────────────
        medios = env['pos.payment.method'].sudo().search([])
        de = Listas._p_num('desc_efectivo')
        dt = Listas._p_num('desc_transferencia')
        hechos = []
        for medio in medios:
            if medio.type == 'cash':
                medio.cristal_desc_pago = de
                hechos.append("%s %s %%" % (medio.name, int(de)))
            elif ('transfer' in (medio.name or '').lower()
                  or (medio.name or '').strip().lower().split()[:1] == ['qr']):
                # el QR (Mercado Pago) lleva lo mismo que la transferencia (Sergio, 2/1/2027)
                medio.cristal_desc_pago = dt
                hechos.append("%s %s %%" % (medio.name, int(dt)))
        informe.append("Caja: " + ', '.join(hechos) + "; el resto sin descuento.")

        # 6 bis ── recibo provisorio del repartidor ────────────────
        recibo = env['cristal.listas.cobro'].preparar_recibo()
        if recibo:
            informe.append("Recibo provisorio: " + ', '.join(recibo) + ".")

        # 7 ── parámetros ───────────────────────────────────────────
        param.set_param('cristal_precios.listas_derivadas', '-')
        param.set_param('cristal_precios.factor_sin_descuento', '0.8')
        param.set_param('cristal_precios.modo_empresas', 'apagado')
        param.set_param(P + 'activo', 'si')
        param.set_param(P + 'migracion_hecha', fields.Date.to_string(fields.Date.today()))
        cron = env.ref('cristal_listas.cron_facturar_sin_cobro', raise_if_not_found=False)
        if cron:
            cron.sudo().active = True
        base.message_post(body=_("[Listas nuevas] %s") % ' | '.join(informe),
                          subtype_xmlid='mail.mt_note')
