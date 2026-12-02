# -*- coding: utf-8 -*-
"""
Dólar billete vendedor del Banco Nación, cargado solo como tipo de cambio del USD.

Parámetros de sistema (Ajustes → Técnico → Parámetros del sistema):
  qc.dolar_bna.modo            prueba (lee y anota, no escribe tasas) | activo
  qc.dolar_bna.url             página de cotizaciones del banco
  qc.dolar_bna.tope_variacion  variación máxima contra el último tipo de cambio, en %
  qc.dolar_bna.ultimo_leido    lo escribe el módulo: último valor leído y qué se hizo

El cron nace INACTIVO y el modo nace en «prueba». Nada de esto escribe a nadie
por fuera de Odoo.
"""
import logging
from datetime import datetime

import pytz
import requests

from odoo import api, models

from . import bna_parser

_logger = logging.getLogger(__name__)

PARAM_MODO = 'qc.dolar_bna.modo'
PARAM_URL = 'qc.dolar_bna.url'
PARAM_TOPE = 'qc.dolar_bna.tope_variacion'
PARAM_ULTIMO = 'qc.dolar_bna.ultimo_leido'

URL_POR_DEFECTO = 'https://www.bna.com.ar/Personas'
TOPE_POR_DEFECTO = 10.0          # por ciento
COMPANY_ID = 1                   # Crilim S.A.S.
TZ_ARGENTINA = 'America/Argentina/Buenos_Aires'
TIMEOUT = (5, 15)                # segundos: conexión, lectura
USER_AGENT = 'Mozilla/5.0 (compatible; Odoo; cristal_tipo_cambio)'


class CristalTipoCambio(models.AbstractModel):
    _name = 'cristal.tipo.cambio'
    _description = "Cristal — tipo de cambio (dólar billete vendedor BNA)"

    # ────────────────────── Entrada del cron ──────────────────────
    @api.model
    def _cron_dolar_bna(self):
        """Punto de entrada del ir.cron. Nunca lanza: lo que falla queda en el log."""
        hoy = self._hoy_argentina()
        if hoy.weekday() >= 5:
            _logger.info("Dólar BNA: %s es fin de semana, no se lee.", hoy)
            return {'ok': False, 'motivo': "fin de semana"}
        try:
            return self._actualizar_dolar_bna(hoy)
        except Exception as e:  # noqa: BLE001 — un error acá no tiene que tumbar el cron
            _logger.exception("Dólar BNA: error inesperado: %s", e)
            return self._no_cargado("error inesperado: %s" % e, self._modo())

    # ────────────────────── Lógica ──────────────────────
    @api.model
    def _actualizar_dolar_bna(self, hoy=None):
        """Lee, controla y (solo en modo activo) carga el tipo de cambio de hoy.

        Devuelve un dict: {'ok', 'modo', 'venta', 'fecha', 'cargado', 'motivo'}.
        """
        hoy = hoy or self._hoy_argentina()
        modo = self._modo()

        company = self.env['res.company'].sudo().browse(COMPANY_ID).exists()
        usd = self.env.ref('base.USD', raise_if_not_found=False)
        if not company or not usd:
            return self._no_cargado("no existe la compañía %s o la moneda USD" % COMPANY_ID, modo)
        if company.currency_id == usd:
            return self._no_cargado("la moneda de la compañía ya es el dólar", modo)

        # 1) Leer la página del banco.
        url = self._param(PARAM_URL) or URL_POR_DEFECTO
        try:
            respuesta = requests.get(url, timeout=TIMEOUT, headers={'User-Agent': USER_AGENT})
            respuesta.raise_for_status()
            cotizacion = bna_parser.parse_billete_venta(respuesta.content)
        except requests.RequestException as e:
            return self._no_cargado("no se pudo abrir %s (%s)" % (url, e), modo)
        except bna_parser.BnaParseError as e:
            return self._no_cargado("no se pudo leer la cotización: %s" % e, modo)

        # 2) Controles: fecha de hoy, número positivo, variación dentro del tope.
        ultimo = self._ultimo_valor(usd, company, hoy)
        motivo = bna_parser.revisar_cotizacion(cotizacion, hoy, ultimo, self._tope())
        if motivo:
            return self._no_cargado(motivo, modo, cotizacion)

        venta = cotizacion['venta']
        resultado = {'ok': True, 'modo': modo, 'venta': venta, 'fecha': hoy,
                     'cargado': False, 'motivo': ''}

        # 3) Modo prueba: solo se anota. Modo activo: se carga.
        if modo != 'activo':
            self._anotar("%.2f · cotización del %s · modo prueba: NO se cargó"
                         % (venta, hoy.strftime('%d/%m/%Y')))
            _logger.info("Dólar BNA (modo prueba): billete venta %.2f del %s. No se escribe "
                         "ninguna tasa.", venta, hoy)
            return resultado

        try:
            # Savepoint: si la escritura falla, no deja la transacción del cron rota.
            with self.env.cr.savepoint():
                self._cargar(usd, company, hoy, venta)
        except Exception as e:  # noqa: BLE001
            _logger.exception("Dólar BNA: no se pudo escribir el tipo de cambio")
            return self._no_cargado("no se pudo escribir el tipo de cambio (%s)" % e,
                                    modo, cotizacion)
        resultado['cargado'] = True
        self._anotar("%.2f · cotización del %s · modo activo: cargado"
                     % (venta, hoy.strftime('%d/%m/%Y')))
        _logger.info("Dólar BNA: cargado billete venta %.2f para el %s (compañía %s).",
                     venta, hoy, company.id)
        return resultado

    @api.model
    def _cargar(self, usd, company, hoy, venta):
        """Crea o actualiza el tipo de cambio del USD de hoy para la compañía.

        Sentido de la tasa: Odoo guarda en `rate` cuántos dólares vale un peso
        (1 / 1640 = 0,00061), no cuántos pesos vale un dólar. Para no hacer la
        cuenta a mano se escribe `inverse_company_rate`, que es «pesos por dólar»
        (1640), y Odoo calcula `rate` solo.
        """
        Rate = self.env['res.currency.rate'].sudo().with_company(company)
        existente = Rate.search([
            ('currency_id', '=', usd.id),
            ('company_id', '=', company.id),
            ('name', '=', hoy),
        ], limit=1)
        if existente:
            existente.write({'inverse_company_rate': venta})
            return existente
        return Rate.create({
            'name': hoy,
            'currency_id': usd.id,
            'company_id': company.id,
            'inverse_company_rate': venta,
        })

    @api.model
    def _ultimo_valor(self, usd, company, hoy):
        """Pesos por dólar del último tipo de cambio cargado antes de hoy (None si no hay)."""
        Rate = self.env['res.currency.rate'].sudo().with_company(company)
        base = [('currency_id', '=', usd.id), ('company_id', 'in', (company.id, False))]
        ultimo = (Rate.search(base + [('name', '<', hoy)], order='name desc', limit=1)
                  or Rate.search(base, order='name desc', limit=1))
        if not ultimo:
            return None
        if ultimo.inverse_company_rate:
            return ultimo.inverse_company_rate
        return (1.0 / ultimo.rate) if ultimo.rate else None

    # ────────────────────── Helpers ──────────────────────
    @api.model
    def _hoy_argentina(self):
        return datetime.now(pytz.timezone(TZ_ARGENTINA)).date()

    @api.model
    def _param(self, clave):
        return (self.env['ir.config_parameter'].sudo().get_param(clave) or '').strip()

    @api.model
    def _modo(self):
        """'activo' solo si el parámetro dice exactamente eso; cualquier otra cosa es prueba."""
        return 'activo' if self._param(PARAM_MODO).lower() == 'activo' else 'prueba'

    @api.model
    def _tope(self):
        crudo = self._param(PARAM_TOPE).replace('%', '').replace(',', '.').strip()
        try:
            tope = float(crudo)
        except ValueError:
            return TOPE_POR_DEFECTO
        return tope if tope > 0 else TOPE_POR_DEFECTO

    @api.model
    def _anotar(self, texto):
        ahora = datetime.now(pytz.timezone(TZ_ARGENTINA))
        self.env['ir.config_parameter'].sudo().set_param(
            PARAM_ULTIMO, "%s · leído el %s" % (texto, ahora.strftime('%d/%m/%Y %H:%M')))

    @api.model
    def _no_cargado(self, motivo, modo, cotizacion=None):
        """Deja el motivo en el log y, en modo activo, avisa dentro de Odoo."""
        venta = (cotizacion or {}).get('venta')
        _logger.warning("Dólar BNA: NO se cargó (%s). Valor leído: %s. Modo: %s.",
                        motivo, venta if venta is not None else 'ninguno', modo)
        try:
            self._anotar("%s · NO se cargó: %s"
                         % ('%.2f' % venta if isinstance(venta, (int, float)) else 'sin valor',
                            motivo))
        except Exception:  # noqa: BLE001
            _logger.exception("Dólar BNA: no se pudo anotar el último leído")
        if modo == 'activo':
            self._avisar("Dólar BNA: hoy no se cargó el tipo de cambio. Motivo: %s." % motivo)
        return {'ok': False, 'modo': modo, 'venta': venta, 'fecha': None,
                'cargado': False, 'motivo': motivo}

    @api.model
    def _avisar(self, mensaje):
        """Aviso dentro de Odoo, por el canal «Administración · Agente» de cristal_agent
        si ese módulo está instalado (no es dependencia). Si no está, queda solo el log."""
        if 'cristal.agent.admin' not in self.env:
            return False
        try:
            self.env['cristal.agent.admin'].sudo().notify_admin(mensaje)
            return True
        except Exception:  # noqa: BLE001 — el aviso nunca tiene que romper la carga
            _logger.exception("Dólar BNA: no se pudo avisar en el canal de administración")
            return False
