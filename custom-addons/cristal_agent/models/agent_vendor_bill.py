# -*- coding: utf-8 -*-
"""
v1.104 — Facturas de proveedor que llegan por mail (o que alguien sube con una foto).

Sergio (2/12/2026): «primero lo nativo de Odoo, después el agente de Odoo por código, recién al
final una tarea por fuera». Hasta hoy los borradores de factura de proveedor que entran por
facturas@ (o que carga Guillermo con una foto) los completaba una tarea externa leyendo el
adjunto. Esto lo pasa adentro:

1. Busca los borradores de factura de proveedor de Crilim (diarios 20 «Facturas de proveedores»
   y 31 «Compras X») que tienen un adjunto y ningún renglón.
2. Le pasa el adjunto (PDF o foto) al modelo y recibe los datos del comprobante.
3. Busca al proveedor por CUIT, controla que no esté ya cargada, y arma los renglones:
   - con orden de compra abierta: un renglón por cada renglón de la factura, atado al renglón de
     la orden, con la cantidad y el precio DE LA FACTURA;
   - sin orden (servicios: luz, internet, gas, seguros): copia el renglón de la última factura
     confirmada de ese proveedor con el importe nuevo.
4. Carga solo si el total que da Odoo coincide con el total del comprobante (hasta $ 1). Es todo
   o nada: si no cierra, no deja renglones y anota por qué.
5. Deja escrito «total comprobante: $X» en las notas. Con eso, la regla de la base «[Compras]
   Control de factura contra orden y recepción» (acción 1693) hace su control de siempre y es
   ella, no este código, la que decide si se confirma.

Este código nunca confirma una factura, nunca crea un proveedor, nunca paga y nunca le escribe a
nadie de afuera.

LLAVE ``qc.facturasmail.modo`` (docs/reglas-establecidas.md, punto 1: todo nace en prueba):
- ``prueba``: lee, arma todo dentro de un savepoint, lo deshace y deja una nota en el borrador
  con lo que leyó y lo que habría hecho. No cambia la factura.
- ``activo``: carga. Lo que no puede cargar queda con la cabecera, la nota y una actividad.
- ``apagado``: no hace nada.
"""
import base64
import logging
from datetime import timedelta

from markupsafe import Markup

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import html_escape

from ..services import vendor_bill_reader as lector

_logger = logging.getLogger(__name__)

PARAM_MODO = 'qc.facturasmail.modo'
COMPANY_ID = 1                  # Crilim S.A.S.
JOURNAL_FISCAL = 20             # Facturas de proveedores (A, B, C)
JOURNAL_X = 31                  # Compras X (comprobantes no fiscales)
ACTIVITY_TODO = 4
ACTIVITY_USER = 2               # las actividades de administración van al usuario de Sergio
MARCA = '[Agente facturas]'
MAX_POR_CORRIDA = 5
DIAS_HACIA_ATRAS = 15
MAX_PDF_BYTES = 20 * 1024 * 1024
MAX_IMG_BYTES = 4 * 1024 * 1024
MIMES_IMAGEN = ('image/jpeg', 'image/jpg', 'image/png', 'image/webp', 'image/gif')
TOLERANCIA_TOTAL = 1.0
TOLERANCIA_TASA = 0.03          # puntos porcentuales para reconocer una percepción


class _Deshacer(Exception):
    """Para salir de un savepoint deshaciendo lo que se probó."""


class _Transitorio(Exception):
    """El modelo no contestó (red, saturación): se reintenta en la próxima corrida."""


def _plata(importe):
    txt = f"{importe or 0.0:,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')
    return f"$ {txt}"


class CristalAgentVendorBill(models.AbstractModel):
    _name = 'cristal.agent.vendor.bill'
    _description = 'Cristal Agent — facturas de proveedor que llegan por mail'

    # ── Entradas ────────────────────────────────────────────────────────────

    @api.model
    def cron_cargar_facturas(self):
        """Cron: completa los borradores de factura de proveedor que llegaron con adjunto."""
        if not self.env.su and not self.env.user.has_group('base.group_system'):
            raise AccessError("Solo el cron o un administrador pueden correr esto.")
        modo = self._modo()
        if modo not in ('prueba', 'activo'):
            return True
        for bill in self._candidatos(modo):
            try:
                with self.env.cr.savepoint():
                    self._procesar(bill, modo)
            except _Transitorio as e:
                _logger.warning("Facturas por mail: borrador %s, se reintenta: %s", bill.id, e)
            except Exception as e:  # una factura rota no frena a las demás
                _logger.exception("Facturas por mail: no se pudo procesar el borrador %s", bill.id)
                try:
                    with self.env.cr.savepoint():
                        self._anotar(bill, modo, ['No se pudo leer ni cargar: %s' % str(e)[:400]])
                except Exception:
                    _logger.exception("Facturas por mail: tampoco se pudo anotar en %s", bill.id)
        return True

    @api.model
    def ensayo(self, bill_id):
        """Lee UN borrador y devuelve lo que haría, sin dejar nada escrito (ni la nota).

        Para probar desde afuera: ``env['cristal.agent.vendor.bill'].ensayo(ID)``.
        """
        if not self.env.user.has_group('base.group_system'):
            raise AccessError("Solo un administrador puede correr el ensayo.")
        bill = self.env['account.move'].sudo().browse(int(bill_id)).exists()
        if not bill:
            raise UserError("No existe el comprobante %s." % bill_id)
        informe = []
        try:
            with self.env.cr.savepoint():
                informe = self._procesar(bill, 'prueba', anotar=False)
                raise _Deshacer()
        except _Deshacer:
            pass
        return '\n'.join(informe)

    # ── Qué borradores ──────────────────────────────────────────────────────

    @api.model
    def _modo(self):
        modo = self.env['ir.config_parameter'].sudo().get_param(PARAM_MODO, 'prueba')
        return (modo or 'prueba').strip().lower()

    @api.model
    def _candidatos(self, modo):
        Move = self.env['account.move'].sudo()
        desde = fields.Datetime.now() - timedelta(days=DIAS_HACIA_ATRAS)
        borradores = Move.search([
            ('move_type', '=', 'in_invoice'), ('state', '=', 'draft'),
            ('company_id', '=', COMPANY_ID), ('journal_id', 'in', (JOURNAL_FISCAL, JOURNAL_X)),
            ('create_date', '>=', desde),
        ], order='id asc')
        borradores = borradores.filtered(
            lambda b: not b.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
            and 'provisoria' not in ((b.narration or '') + ' ' + (b.ref or '')).lower())
        if not borradores:
            return borradores
        # Lo ya leído no se vuelve a leer: en prueba, nada que tenga una nota del agente; en
        # activo, nada que ya tenga la nota del modo activo (lo leído en prueba sí se retoma).
        notas = self.env['mail.message'].sudo().search([
            ('model', '=', 'account.move'), ('res_id', 'in', borradores.ids),
            ('body', 'ilike', MARCA)])
        leidos = set()
        for nota in notas:
            if modo == 'prueba' or ('%s modo activo' % MARCA) in (nota.body or ''):
                leidos.add(nota.res_id)
        res = Move
        for bill in borradores:
            if bill.id in leidos or not self._adjunto(bill):
                continue
            res |= bill
            if len(res) >= MAX_POR_CORRIDA:
                break
        return res

    @api.model
    def _adjunto(self, bill):
        """El PDF o la foto del comprobante: el adjunto principal o el primero que sirva."""
        def sirve(att):
            return att and (att.mimetype == 'application/pdf' or att.mimetype in MIMES_IMAGEN)
        principal = bill.message_main_attachment_id
        if sirve(principal):
            return principal
        adjuntos = self.env['ir.attachment'].sudo().search([
            ('res_model', '=', 'account.move'), ('res_id', '=', bill.id)], order='id asc')
        for att in adjuntos:
            if sirve(att):
                return att
        return self.env['ir.attachment']

    # ── Modelo ──────────────────────────────────────────────────────────────

    @api.model
    def _bloque_adjunto(self, att):
        datos = att.raw or b''
        if not datos:
            raise UserError("El adjunto %s está vacío." % (att.name or att.id))
        if att.mimetype == 'application/pdf':
            if len(datos) > MAX_PDF_BYTES:
                raise UserError("El PDF pesa demasiado para leerlo (%s MB)." % (len(datos) // 1048576))
            return {"type": "document", "source": {
                "type": "base64", "media_type": "application/pdf",
                "data": base64.b64encode(datos).decode()}}
        mime = 'image/jpeg' if att.mimetype == 'image/jpg' else att.mimetype
        if len(datos) > MAX_IMG_BYTES:
            # Foto de celular: se achica antes de mandarla.
            from odoo.tools.image import image_process
            datos = image_process(datos, size=(2400, 2400), quality=85, output_format='JPEG')
            mime = 'image/jpeg'
            if len(datos) > MAX_IMG_BYTES:
                raise UserError("La foto pesa demasiado aun achicada.")
        return {"type": "image", "source": {
            "type": "base64", "media_type": mime, "data": base64.b64encode(datos).decode()}}

    @api.model
    def _preguntar(self, contenido, max_tokens=4000):
        """Una llamada simple al modelo (sin herramientas). Devuelve el texto."""
        import requests
        from ..services.claude_client import _is_modern_model
        config = self.env['cristal.agent.config'].sudo().search([], limit=1)
        api_key = config.get_api_key() if config else False
        if not config or not api_key:
            raise UserError("Cristal Agent no tiene configurada la clave del modelo.")
        modelo = config.anthropic_model_complex or config.anthropic_model
        headers = {
            "x-api-key": api_key,
            "anthropic-version": config.anthropic_version,
            "content-type": "application/json",
        }
        body = {
            "model": modelo,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": contenido}],
        }
        if _is_modern_model(modelo):
            body["output_config"] = {"effort": "medium"}
        else:
            body["temperature"] = 0
        try:
            resp = requests.post(config.anthropic_api_url, headers=headers, json=body, timeout=180)
        except requests.RequestException as e:
            raise _Transitorio("sin respuesta del modelo: %s" % str(e)[:200])
        if resp.status_code == 429 or resp.status_code >= 500:
            raise _Transitorio("el modelo respondió %s" % resp.status_code)
        if resp.status_code >= 400:
            raise UserError("El modelo respondió %s: %s" % (resp.status_code, resp.text[:300]))
        texto = ''
        for bloque in resp.json().get('content', []):
            if bloque.get('type') == 'text':
                texto += bloque.get('text', '')
        return texto

    @api.model
    def _leer(self, att):
        texto = self._preguntar([self._bloque_adjunto(att),
                                 {"type": "text", "text": lector.PROMPT_LECTURA}])
        crudo = lector.extraer_json(texto)
        if crudo is None:
            raise UserError("El modelo no devolvió los datos del comprobante.")
        return lector.normalizar(crudo)

    # ── Búsquedas ───────────────────────────────────────────────────────────

    @api.model
    def _proveedor(self, cuit):
        """El contacto principal con ese CUIT, o (vacío, motivo)."""
        Partner = self.env['res.partner'].sudo()
        if len(cuit) != 11:
            return Partner, 'no se pudo leer el CUIT del emisor'
        encontrados = Partner.search([('vat', 'in', [cuit, lector.cuit_con_guiones(cuit)])])
        principales = encontrados.mapped('commercial_partner_id')
        if not principales:
            return Partner, 'no hay ningún contacto con el CUIT %s' % lector.cuit_con_guiones(cuit)
        if len(principales) > 1:
            proveedores = principales.filtered(lambda p: p.supplier_rank > 0)
            if len(proveedores) == 1:
                return proveedores, ''
            return Partner, 'hay %s contactos con el CUIT %s: %s' % (
                len(principales), lector.cuit_con_guiones(cuit), ', '.join(principales.mapped('name')))
        return principales, ''

    @api.model
    def _ya_cargada(self, bill, partner, numero):
        if not numero:
            return self.env['account.move']
        return self.env['account.move'].sudo().search([
            ('id', '!=', bill.id), ('move_type', 'in', ('in_invoice', 'in_refund')),
            ('company_id', '=', COMPANY_ID), ('state', '!=', 'cancel'),
            ('commercial_partner_id', '=', partner.id),
            '|', ('name', 'ilike', numero), ('ref', 'ilike', numero)], limit=1)

    @api.model
    def _renglones_de_orden(self, partner):
        ordenes = self.env['purchase.order'].sudo().search([
            ('partner_id', 'child_of', partner.id), ('state', '=', 'purchase'),
            ('invoice_status', '!=', 'invoiced'), ('company_id', '=', COMPANY_ID)],
            order='date_approve desc')
        return ordenes.order_line.filtered(
            lambda l: not l.display_type and l.product_id and (l.product_qty - l.qty_invoiced) > 0.0001)

    @api.model
    def _mapear(self, datos, renglones_orden):
        """{índice del renglón de la factura: renglón de orden}, o None si no cierra entero."""
        factura = '\n'.join('%s | %s | %s | %s | %s' % (
            i, r['codigo'], r['descripcion'], r['cantidad'], lector.precio_del_renglon(r))
            for i, r in enumerate(datos['renglones']))
        orden = '\n'.join('%s | %s | %s | %s | %s' % (
            l.id, l.order_id.name, l.product_id.display_name,
            l.product_qty - l.qty_invoiced, l.price_unit) for l in renglones_orden)
        texto = self._preguntar([{"type": "text", "text": lector.PROMPT_MAPA % {
            'factura': factura, 'orden': orden}}], max_tokens=2000)
        mapa = lector.validar_mapa(lector.extraer_json(texto), len(datos['renglones']),
                                   renglones_orden.ids)
        if mapa is None:
            return None
        por_id = {l.id: l for l in renglones_orden}
        return {idx: por_id[pl_id] for idx, pl_id in mapa.items()}

    # ── Armado ──────────────────────────────────────────────────────────────

    @api.model
    def _renglones_desde_orden(self, bill, datos, mapa):
        vals = []
        for idx, renglon in enumerate(datos['renglones']):
            v = mapa[idx]._prepare_account_move_line(bill)
            v.update({'quantity': renglon['cantidad'],
                      'price_unit': lector.precio_del_renglon(renglon),
                      'discount': 0.0})
            vals.append(v)
        return vals

    @api.model
    def _renglon_de_servicio(self, partner, journal_id, importe):
        """Copia el renglón único de la última factura confirmada del proveedor."""
        desde = fields.Date.context_today(self) - timedelta(days=180)
        ultima = self.env['account.move'].sudo().search([
            ('move_type', '=', 'in_invoice'), ('state', '=', 'posted'),
            ('company_id', '=', COMPANY_ID), ('journal_id', '=', journal_id),
            ('commercial_partner_id', '=', partner.id), ('invoice_date', '>=', desde)],
            order='invoice_date desc, id desc', limit=1)
        lineas = ultima.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
        if len(lineas) != 1:
            return None, ultima
        linea = lineas
        return [{
            'product_id': linea.product_id.id or False,
            'name': linea.name,
            'account_id': linea.account_id.id,
            'quantity': 1.0,
            'price_unit': importe,
            'tax_ids': [Command.set(linea.tax_ids.ids)],
            'analytic_distribution': linea.analytic_distribution or False,
        }], ultima

    @api.model
    def _impuestos_de_percepcion(self, datos):
        """Los impuestos de compra que corresponden a las percepciones del comprobante, por su
        porcentaje sobre el neto. Devuelve None si alguna no se reconoce sin dudas."""
        Tax = self.env['account.tax'].sudo()
        if not datos['percepciones']:
            return Tax
        if not datos['neto']:
            return None
        candidatos = Tax.search([
            ('type_tax_use', '=', 'purchase'), ('company_id', '=', COMPANY_ID),
            ('amount_type', '=', 'percent'), ('name', 'ilike', 'perc')])
        elegidos = Tax
        for perc in datos['percepciones']:
            tasa = lector.tasa_percepcion(perc['importe'], datos['neto'])
            iguales = candidatos.filtered(lambda t: abs(t.amount - tasa) <= TOLERANCIA_TASA)
            palabra = 'iva' if 'iva' in perc['nombre'].lower() else ''
            if len(iguales) > 1 and palabra:
                iguales = iguales.filtered(lambda t: palabra in (t.name or '').lower())
            if len(iguales) != 1 or iguales in elegidos:
                return None
            elegidos |= iguales
        return elegidos

    @api.model
    def _cabecera(self, bill, partner, datos, journal_id, tipo_doc):
        """Escribe proveedor, diario, fechas, tipo y número. Devuelve la lista de lo escrito."""
        vals = {'partner_id': partner.id}
        if bill.journal_id.id != journal_id:
            vals['journal_id'] = journal_id
        if datos['fecha']:
            vals['invoice_date'] = datos['fecha']
        bill.write(vals)
        if datos['vencimiento'] and datos['fecha'] and datos['vencimiento'] >= datos['fecha']:
            bill.write({'invoice_date_due': datos['vencimiento']})
        if journal_id == JOURNAL_FISCAL and tipo_doc:
            if bill.l10n_latam_document_type_id != tipo_doc:
                bill.write({'l10n_latam_document_type_id': tipo_doc.id})
            if datos['numero_documento']:
                bill.write({'l10n_latam_document_number': datos['numero_documento']})
        elif datos['numero_documento'] and not bill.ref:
            bill.write({'ref': datos['numero_documento']})

    @api.model
    def _total_virtual(self, bill, partner, journal_id, datos, vals):
        """Total que daría Odoo con esos renglones, calculado en un comprobante que no se
        guarda: no escribe nada ni dispara las reglas de la base."""
        virtual = self.env['account.move'].sudo().new({
            'move_type': 'in_invoice',
            'company_id': bill.company_id.id,
            'journal_id': journal_id,
            'partner_id': partner.id,
            'currency_id': bill.company_id.currency_id.id,
            'invoice_date': datos['fecha'] or fields.Date.context_today(self),
            'invoice_line_ids': [Command.create(dict(v)) for v in vals],
        })
        # En un comprobante sin guardar los renglones de impuesto no existen todavía: el total
        # sale del resumen de impuestos, que se calcula desde los renglones de producto.
        resumen = virtual.tax_totals or {}
        total = resumen.get('total_amount_currency', resumen.get('amount_total'))
        return virtual.amount_total if total is None else total

    @api.model
    def _con_impuestos(self, vals, impuestos):
        """Los mismos renglones con esos impuestos sumados a los que ya traían."""
        res = []
        for v in vals:
            v = dict(v)
            actuales = []
            for comando in (v.get('tax_ids') or []):
                if comando[0] == 6:
                    actuales = list(comando[2])
            v['tax_ids'] = [Command.set(actuales + [t.id for t in impuestos if t.id not in actuales])]
            res.append(v)
        return res

    @api.model
    def _probar_renglones(self, bill, partner, journal_id, datos, vals):
        """(cierra, total, renglones a cargar). Si el total no cierra prueba sumando las
        percepciones del comprobante. No escribe nada."""
        total = self._total_virtual(bill, partner, journal_id, datos, vals)
        if lector.totales_coinciden(total, datos['total'], TOLERANCIA_TOTAL):
            return True, total, vals
        percepciones = self._impuestos_de_percepcion(datos)
        if percepciones:
            con_perc = self._con_impuestos(vals, percepciones)
            total_perc = self._total_virtual(bill, partner, journal_id, datos, con_perc)
            if lector.totales_coinciden(total_perc, datos['total'], TOLERANCIA_TOTAL):
                return True, total_perc, con_perc
        return False, total, vals

    # ── El trabajo ──────────────────────────────────────────────────────────

    @api.model
    def _procesar(self, bill, modo, anotar=True):
        """Lee un borrador y, según el modo, lo carga o cuenta qué haría. Devuelve el informe."""
        informe = []
        att = self._adjunto(bill)
        if not att:
            return ['No tiene un PDF ni una foto para leer.']
        datos = self._leer(att)
        informe.append('Leído de «%s»: %s %s %s de %s (CUIT %s), fecha %s, total %s%s.' % (
            att.name or 'adjunto', datos['tipo'], datos['letra'] or 'sin letra',
            datos['numero_documento'] or 'sin número', datos['emisor_nombre'] or '?',
            lector.cuit_con_guiones(datos['emisor_cuit']) or '?', datos['fecha'] or '?',
            _plata(datos['total']), ' en dólares' if datos['moneda'] == 'USD' else ''))
        if datos['dudas']:
            informe.append('Dudas de la lectura: %s' % datos['dudas'][:300])

        motivo = self._motivo_para_no_cargar(bill, datos)
        partner = self.env['res.partner']
        if not motivo:
            partner, motivo = self._proveedor(datos['emisor_cuit'])
        repetida = self.env['account.move']
        if not motivo:
            repetida = self._ya_cargada(bill, partner, datos['numero_documento'])
            if repetida:
                motivo = 'ya está cargada: %s (%s, id %s)' % (
                    repetida.name or repetida.ref or 'borrador', repetida.state, repetida.id)
        if motivo:
            informe.append('NO se carga: %s.' % motivo)
            if modo == 'activo' and repetida and repetida.state == 'posted' \
                    and '[Agente: duplicado de' not in (bill.narration or ''):
                # La regla de la base (acción 1540) descarta sola los repetidos que vinieron del Drive.
                bill.write({'narration': Markup('%s<p>[Agente: duplicado de %s]</p>') % (
                    bill.narration or '', repetida.id)})
            if anotar:
                self._anotar(bill, modo, informe, actividad=(modo == 'activo' and not repetida))
            return informe

        tipo_doc = self.env['l10n_latam.document.type']
        codigo = lector.codigo_tipo(datos['tipo'], datos['letra'])
        journal_id = JOURNAL_FISCAL if codigo else JOURNAL_X
        if codigo:
            tipo_doc = tipo_doc.sudo().search([('code', '=', codigo), ('country_id.code', '=', 'AR')], limit=1)
        informe.append('Proveedor: %s. Diario: %s.' % (
            partner.name, 'Facturas de proveedores' if codigo else 'Compras X (no es comprobante fiscal)'))

        # Renglones: con orden abierta, atados a la orden; sin orden, como servicio.
        opciones = []
        renglones_orden = self._renglones_de_orden(partner)
        if renglones_orden and datos['renglones']:
            mapa = self._mapear(datos, renglones_orden)
            if mapa:
                opciones.append(('orden %s' % ', '.join(sorted(set(
                    l.order_id.name for l in mapa.values()))),
                    self._renglones_desde_orden(bill, datos, mapa)))
            else:
                informe.append('Tiene órdenes abiertas (%s) pero no todos los renglones de la '
                               'factura están en ellas.' % ', '.join(
                                   sorted(set(renglones_orden.mapped('order_id.name')))))
        elif not renglones_orden:
            base_neta = datos['neto'] or (datos['total'] - datos['iva'] - datos['percepciones_total']
                                          - datos['otros_impuestos'])
            for etiqueta, importe in (('servicio, sobre el neto', base_neta),
                                      ('servicio, sobre el total', datos['total'])):
                vals, ultima = self._renglon_de_servicio(partner, journal_id, importe)
                if vals:
                    opciones.append(('%s, como %s' % (etiqueta, ultima.name), vals))
            if not opciones:
                informe.append('No tiene orden de compra abierta ni una factura anterior de un '
                               'solo renglón para copiar.')

        elegida = None
        for etiqueta, vals in opciones:
            cierra, total, finales = self._probar_renglones(bill, partner, journal_id, datos, vals)
            informe.append('Prueba con %s: Odoo da %s y el comprobante dice %s → %s.' % (
                etiqueta, _plata(total), _plata(datos['total']),
                'cierra' if cierra else 'NO cierra (diferencia %s)' % _plata(total - datos['total'])))
            if cierra:
                elegida = (etiqueta, finales)
                break

        if modo == 'activo':
            self._cabecera(bill, partner, datos, journal_id, tipo_doc)
            if elegida:
                # El total va escrito ANTES que los renglones: la acción 1693 corre al cargarlos.
                bill.write({'narration': Markup('%s<p>%s total comprobante: $%.2f</p>') % (
                    bill.narration or '', MARCA, datos['total'])})
                bill.write({'invoice_line_ids': [Command.create(dict(v)) for v in elegida[1]]})
                informe.append('CARGADA con %s. El control contra la orden y la recepción '
                               '(acción 1693) decide si se confirma.' % elegida[0])
            else:
                informe.append('Quedó cargada solo la cabecera (proveedor, fecha y número): '
                               'los renglones hay que cargarlos a mano.')
        elif elegida:
            informe.append('Con la regla activa quedaba cargada con %s y pasaba al control '
                           'contra la orden.' % elegida[0])
        else:
            informe.append('Con la regla activa quedaba solo la cabecera; los renglones, a mano.')
        if anotar:
            self._anotar(bill, modo, informe, actividad=(modo == 'activo' and not elegida))
        return informe

    @api.model
    def _motivo_para_no_cargar(self, bill, datos):
        if not datos['es_comprobante']:
            return 'el adjunto no es un comprobante de compra'
        if not datos['legible'] or not datos['total']:
            return 'no se alcanza a leer bien (sin total)'
        if datos['tipo'] == 'remito':
            return 'es un remito, no una factura'
        if datos['tipo'] in ('nota_credito', 'nota_debito'):
            return 'es una %s: se carga a mano' % datos['tipo'].replace('_', ' de ')
        if datos['moneda'] != 'ARS':
            return 'está en %s: se carga a mano' % datos['moneda']
        if datos['letra'] == 'M':
            return 'es un comprobante M: se carga a mano'
        cuit_empresa = lector.solo_digitos(bill.company_id.vat)
        if datos['receptor_cuit'] and cuit_empresa and datos['receptor_cuit'] != cuit_empresa:
            return 'está a nombre de otro CUIT (%s %s), no de %s' % (
                lector.cuit_con_guiones(datos['receptor_cuit']), datos['receptor_nombre'],
                bill.company_id.name)
        return ''

    @api.model
    def _anotar(self, bill, modo, informe, actividad=False):
        cuerpo = Markup('<p><b>%s modo %s</b></p><p>%s</p>') % (
            MARCA, modo, Markup('<br/>').join(html_escape(linea) for linea in informe))
        bill.message_post(body=cuerpo, message_type='comment', subtype_xmlid='mail.mt_note')
        if actividad:
            bill.activity_schedule(
                activity_type_id=ACTIVITY_TODO, user_id=ACTIVITY_USER,
                summary='Factura por mail sin completar',
                note=Markup('<p>%s</p>') % Markup('<br/>').join(
                    html_escape(linea) for linea in informe[-3:]))
