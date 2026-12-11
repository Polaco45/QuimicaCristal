# -*- coding: utf-8 -*-
"""Recibe la posición del celular de reparto (app Traccar Client).

Dirección a cargar en la app:  https://<odoo>/cristal_reparto/gps/<clave>
La clave es el parámetro cristal_reparto.gps_token; sin clave cargada, no recibe.
Acepta el formato OsmAnd (parámetros id, lat, lon, timestamp, speed, accuracy)
y el JSON de la app nueva ({"device_id", "location": {"timestamp", "coords": {...}}}).
"""
import datetime
import json
import logging

from odoo import fields, http
from odoo.http import request
from odoo.tools import consteq

_logger = logging.getLogger(__name__)

NUDOS_A_KMH = 1.852
MS_A_KMH = 3.6


def _fecha(valor):
    """timestamp en segundos, milisegundos o ISO 8601 → datetime UTC sin zona."""
    if valor in (None, ''):
        return fields.Datetime.now()
    try:
        n = float(valor)
        if n > 1e11:
            n = n / 1000.0
        return datetime.datetime.utcfromtimestamp(n)
    except (TypeError, ValueError):
        pass
    try:
        d = datetime.datetime.fromisoformat(str(valor).replace('Z', '+00:00'))
        if d.tzinfo:
            d = d.astimezone(datetime.timezone.utc).replace(tzinfo=None)
        return d
    except ValueError:
        return fields.Datetime.now()


def _leer(params, cuerpo):
    """Devuelve (identificador, lat, lon, fecha, km/h, precisión) o None."""
    if cuerpo and isinstance(cuerpo, dict) and cuerpo.get('location'):
        loc = cuerpo.get('location') or {}
        c = loc.get('coords') or {}
        vel = c.get('speed')
        return (cuerpo.get('device_id'), c.get('latitude'), c.get('longitude'),
                _fecha(loc.get('timestamp')),
                (float(vel) * MS_A_KMH) if vel not in (None, '') and float(vel) >= 0 else 0.0,
                c.get('accuracy') or 0.0)
    vel = params.get('speed')
    return (params.get('id') or params.get('deviceid'), params.get('lat'), params.get('lon'),
            _fecha(params.get('timestamp')),
            (float(vel) * NUDOS_A_KMH) if vel not in (None, '') else 0.0,
            params.get('accuracy') or 0.0)


class RepartoGps(http.Controller):

    @http.route('/cristal_reparto/gps/<string:clave>', type='http', auth='public',
                methods=['GET', 'POST'], csrf=False, save_session=False)
    def gps(self, clave, **params):
        token = request.env['ir.config_parameter'].sudo().get_param('cristal_reparto.gps_token')
        if not token or not consteq(token, clave):
            return request.not_found()
        cuerpo = None
        if request.httprequest.method == 'POST' and request.httprequest.data:
            try:
                cuerpo = json.loads(request.httprequest.data.decode('utf-8'))
            except (ValueError, UnicodeDecodeError):
                cuerpo = None
        try:
            ident, lat, lon, fecha, kmh, precision = _leer(params, cuerpo)
            lat, lon = float(lat), float(lon)
        except (TypeError, ValueError):
            return request.make_response('datos incompletos', status=400)
        if not ident or not (-90 <= lat <= 90) or not (-180 <= lon <= 180) or (lat == 0 and lon == 0):
            return request.make_response('datos incompletos', status=400)
        Celular = request.env['cristal.reparto.celular'].sudo().with_context(active_test=False)
        celular = Celular.search([('identificador', '=', str(ident))], limit=1)
        if celular and not celular.active:
            return request.not_found()          # celular dado de baja: no se recibe
        if not celular:
            # Celular nuevo con la clave correcta: se da de alta solo, «pendiente
            # de asignar», y se le avisa a quien controla el reparto.
            celular = Celular._registrar_nuevo(str(ident))
        celular.ultima_senal = fields.Datetime.now()
        if not celular.user_id:
            return request.make_response('pendiente de asignar', status=202)
        recorrido = request.env['cristal.reparto.recorrido'].sudo().search([
            ('chofer_id', '=', celular.user_id.id), ('state', '=', 'en_curso'),
        ], order='inicio desc', limit=1)
        request.env['cristal.reparto.punto'].sudo().create({
            'celular_id': celular.id,
            'user_id': celular.user_id.id,
            'recorrido_id': recorrido.id or False,
            'fecha': fecha, 'lat': lat, 'lon': lon,
            'velocidad': kmh, 'precision': float(precision or 0.0),
        })
        celular.ultima_senal = fields.Datetime.now()
        return request.make_response('ok')
