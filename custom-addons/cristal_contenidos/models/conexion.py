"""Conexión con Meta: trae pauta y resultados, y (si se prende) publica lo aprobado.

- La pauta se lee con el permiso del Tablero de ganancia (solo lectura).
- Resultados orgánicos y publicación necesitan un permiso propio, que carga una persona acá.
- "Publicar solo" nace apagado. Únicamente toma piezas en estado "Aprobada".
"""
import json
import logging
import re
import time
from datetime import timedelta

import requests

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)
GRAPH = 'https://graph.facebook.com'
TIMEOUT = 40
CONVERSACION = ('onsite_conversion.messaging_conversation_started_7d',
                'onsite_conversion.total_messaging_connection')
VENTANA_HORAS = 6  # una pieza atrasada más que esto no sale sola: se avisa


class Conexion(models.Model):
    _name = 'cristal.contenido.conexion'
    _description = 'Contenidos — Conexión con Meta'

    name = fields.Char(required=True)
    page_id = fields.Char(string="Página de Facebook")
    ig_id = fields.Char(string="Cuenta de Instagram")
    token = fields.Char(string="Permiso (token) de publicación",
                        groups='cristal_contenidos.group_contenidos,base.group_system',
                        help="Usuario del sistema con: pages_read_engagement, pages_manage_posts, "
                             "instagram_basic, instagram_manage_insights, instagram_content_publish.")
    api_version = fields.Char(default='v23.0')
    publicar_solo = fields.Boolean(string="Publicar solo lo aprobado, a su hora",
                                   help="Apagado: las piezas aprobadas las programa el agente en Business Suite.")
    salida_sola = fields.Boolean(string="Salir sin mi aprobación",
                                 help="Prendido: sale lo que el control puntúa con 8 o más. Los anuncios que "
                                      "suman gasto siguen esperando a una persona.")
    salida_sola_por = fields.Many2one('res.users', string="Lo decidió", readonly=True)
    pauta_ok = fields.Datetime(string="Pauta: última lectura", readonly=True)
    pauta_error = fields.Text(readonly=True)
    organico_ok = fields.Datetime(string="Orgánico: última lectura", readonly=True)
    organico_error = fields.Text(readonly=True)

    @api.model
    def _get(self):
        return self.sudo().search([], limit=1)

    def write(self, vals):
        if 'salida_sola' in vals:
            if not self.env.user.has_group('cristal_contenidos.group_contenidos'):
                raise UserError(_("No tenés permiso para decidir sobre los contenidos."))
            vals = dict(vals, salida_sola_por=self.env.uid if vals['salida_sola'] else False)
        res = super().write(vals)
        if vals.get('salida_sola'):
            self.env['cristal.contenido.pieza'].search([('estado', '=', 'aprobar')])._aprobar_solas()
        return res

    # ------------------------------------------------------------------ llamadas
    def _limpiar(self, texto):
        texto = re.sub(r'(access_token=)[^&\s\'"]+', r'\1***', str(texto or ''))
        for secreto in (self.token, self._token_pauta()):
            if secreto and len(secreto) > 8:
                texto = texto.replace(secreto, '***')
        return texto[:1500]

    def _token_pauta(self):
        fuente = self.env['cristal.tablero.fuente'].sudo().search([('code', '=', 'meta_ads')], limit=1)
        return fuente.token

    def _graph(self, metodo, ruta, token, **params):
        url = ruta if ruta.startswith('http') else '%s/%s/%s' % (GRAPH, self.api_version or 'v23.0', ruta)
        params['access_token'] = token
        kw = {'params': params} if metodo == 'get' else {'data': params}
        resp = requests.request(metodo, url, timeout=TIMEOUT, **kw)
        try:
            data = resp.json()
        except ValueError:
            data = {}
        if resp.status_code >= 400 or 'error' in data:
            err = data.get('error') or {}
            raise UserError(err.get('error_user_msg') or err.get('message') or 'Meta respondió %s' % resp.status_code)
        return data

    def _paginas(self, ruta, token, **params):
        data = self._graph('get', ruta, token, **params)
        while True:
            yield from data.get('data', [])
            sig = (data.get('paging') or {}).get('next')
            if not sig:
                return
            data = self._graph('get', sig, token)

    # ------------------------------------------------------------------ traer datos
    @api.model
    def _cron_sync(self):
        rec = self._get()
        if rec:
            rec._traer()

    def accion_traer(self):
        self._get()._traer()
        return True

    def _traer(self):
        ahora = fields.Datetime.now()
        for campo, metodo in (('pauta', self._traer_pauta), ('organico', self._traer_organico)):
            try:
                with self.env.cr.savepoint():
                    metodo()
                self.write({campo + '_ok': ahora, campo + '_error': False})
            except Exception as exc:  # noqa: BLE001 — se muestra en el tablero
                msg = self._limpiar(exc)
                _logger.warning("Contenidos: %s: %s", campo, msg)
                self.write({campo + '_error': msg})

    def _traer_pauta(self):
        fuente = self.env['cristal.tablero.fuente'].sudo().search([('code', '=', 'meta_ads')], limit=1)
        if not fuente.token or not fuente.account_ref:
            raise UserError(_("Falta el permiso de lectura de Meta Ads en Tablero → Conexiones."))
        cuenta = 'act_%s' % fuente.account_ref.strip().replace('act_', '')
        Anuncio = self.env['cristal.contenido.anuncio'].sudo()
        Dia = self.env['cristal.contenido.anuncio.dia'].sudo()
        hoy = fields.Date.context_today(self.with_context(tz='America/Argentina/Buenos_Aires'))
        desde = hoy - timedelta(days=59 if not Dia.search_count([], limit=1) else 7)
        filas = list(self._paginas(
            cuenta + '/insights', fuente.token, level='ad', time_increment=1, limit=300,
            fields='ad_id,ad_name,campaign_name,spend,actions,impressions,clicks,reach',
            time_range=json.dumps({'since': str(desde), 'until': str(hoy)})))
        activos = {a['id']: a for a in self._paginas(
            cuenta + '/ads', fuente.token, limit=100,
            fields='id,name,effective_status,campaign{name},creative{thumbnail_url}',
            thumbnail_width=400, thumbnail_height=400,
            effective_status=json.dumps(['ACTIVE']))}
        por_ref = {a.ref: a for a in Anuncio.search([])}

        def anuncio(ref, nombre, campana):
            if ref not in por_ref:
                por_ref[ref] = Anuncio.create({'ref': ref, 'name': nombre or ref, 'campana': campana})
            return por_ref[ref]

        for ref, a in activos.items():
            anuncio(ref, a.get('name'), (a.get('campaign') or {}).get('name')).write({
                'name': a.get('name') or ref, 'campana': (a.get('campaign') or {}).get('name'), 'activo': True,
                'estado_meta': a.get('effective_status'),
                'miniatura': (a.get('creative') or {}).get('thumbnail_url')})
        (Anuncio.search([('activo', '=', True)]).filtered(lambda x: x.ref not in activos)).write(
            {'activo': False, 'estado_meta': 'PAUSED'})
        Dia.search([('dia', '>=', desde)]).unlink()
        nuevos = []
        for f in filas:
            conv = 0
            for accion in f.get('actions') or []:
                if accion.get('action_type') in CONVERSACION:
                    conv = max(conv, int(float(accion.get('value') or 0)))
            nuevos.append({
                'anuncio_id': anuncio(f['ad_id'], f.get('ad_name'), f.get('campaign_name')).id,
                'dia': f['date_start'], 'gasto': float(f.get('spend') or 0), 'conversaciones': conv,
                'impresiones': int(f.get('impressions') or 0), 'clics': int(f.get('clicks') or 0),
                'alcance': int(f.get('reach') or 0)})
        Dia.create(nuevos)

    def _traer_organico(self):
        if not self.token or not self.ig_id:
            raise UserError(_("Falta el permiso de Instagram y Facebook."))
        Pieza = self.env['cristal.contenido.pieza'].sudo()
        medios = self._graph('get', self.ig_id + '/media', self.token, limit=60,
                             fields='id,caption,media_type,media_product_type,permalink,thumbnail_url,'
                                    'media_url,timestamp,like_count,comments_count').get('data', [])
        for m in medios:
            cuando = fields.Datetime.to_datetime(m['timestamp'][:19].replace('T', ' '))
            formato = ('reel' if m.get('media_product_type') == 'REELS' else
                       'carrusel' if m.get('media_type') == 'CAROUSEL_ALBUM' else 'placa')
            pieza = Pieza.search([('ig_id', '=', m['id'])], limit=1)
            if not pieza:
                pieza = Pieza.search([
                    ('canal', '=', 'organico'), ('ig_id', '=', False), ('formato', '=', formato),
                    ('estado', '=', 'programada'), ('publicar_el', '>=', cuando - timedelta(hours=1)),
                    ('publicar_el', '<=', cuando + timedelta(hours=1))], limit=1)
            local = fields.Datetime.context_timestamp(
                self.with_context(tz='America/Argentina/Buenos_Aires'), cuando)
            vals = {'ig_id': m['id'], 'enlace': m.get('permalink'), 'estado': 'publicada',
                    'miniatura_url': m.get('thumbnail_url') or m.get('media_url'),
                    'me_gusta': m.get('like_count') or 0, 'comentarios': m.get('comments_count') or 0,
                    'medido_el': fields.Datetime.now()}
            if fields.Datetime.now() - cuando < timedelta(days=30):
                vals.update(self._medir(m['id']))
            if pieza:
                pieza.write(vals)
            else:
                texto = m.get('caption') or ''
                Pieza.create(dict(vals, name=(texto.strip().split('\n')[0] or 'Publicación')[:90], texto=texto,
                                  formato=formato, dia=local.date(), hora=local.strftime('%H:%M'),
                                  publico='marca', fuente='Publicación anterior al sistema'))

    def _medir(self, media_id):
        try:
            data = self._graph('get', media_id + '/insights', self.token, metric='reach,views,saved,shares')
        except UserError as exc:
            _logger.info("Contenidos: sin métricas de %s: %s", media_id, self._limpiar(exc))
            return {}
        campos = {'reach': 'alcance', 'views': 'vistas', 'saved': 'guardados', 'shares': 'compartidos'}
        return {campos[d['name']]: int((d.get('values') or [{}])[0].get('value') or 0)
                for d in data.get('data', []) if d.get('name') in campos}

    # ------------------------------------------------------------------ publicar
    @api.model
    def _cron_publicar(self):
        rec = self._get()
        if not rec or not rec.publicar_solo or not rec.token:
            return
        ahora = fields.Datetime.now()
        piezas = self.env['cristal.contenido.pieza'].sudo().search([
            ('estado', '=', 'aprobada'), ('canal', '=', 'organico'), ('aprobado_por', '!=', False),
            ('publicar_el', '<=', ahora), ('publicar_el', '>', ahora - timedelta(hours=VENTANA_HORAS))], limit=5)
        for pieza in piezas:
            # Se marca y confirma antes de hablar con Meta: si algo se corta, no se publica dos veces.
            pieza.write({'estado': 'error', 'error': _("Se estaba publicando y se cortó: mirar en Meta si salió.")})
            self.env.cr.commit()
            try:
                if pieza.en_instagram and not pieza.ig_id:
                    pieza.ig_id = rec._publicar_ig(pieza)
                    self.env.cr.commit()
                if pieza.en_facebook and not pieza.fb_id:
                    pieza.fb_id = rec._publicar_fb(pieza)
                pieza.write({'estado': 'publicada', 'error': False})
            except Exception as exc:  # noqa: BLE001
                self.env.cr.rollback()
                pieza.write({'error': rec._limpiar(exc)})
                _logger.warning("Contenidos: no se publicó %s: %s", pieza.id, rec._limpiar(exc))
            self.env.cr.commit()

    def _esperar(self, contenedor, token):
        for _i in range(24):
            st = self._graph('get', contenedor, token, fields='status_code,status')
            if st.get('status_code') == 'FINISHED':
                return
            if st.get('status_code') in ('ERROR', 'EXPIRED'):
                raise UserError(_("Instagram rechazó el archivo: %s", st.get('status')))
            time.sleep(5)
        raise UserError(_("Instagram tardó demasiado en procesar el video."))

    def _publicar_ig(self, pieza):
        archivos = pieza._archivos()
        if not archivos:
            raise UserError(_("La pieza no tiene archivos."))
        ruta = self.ig_id + '/media'
        texto = pieza.texto or ''

        def campos(att):
            clave = 'video_url' if att.mimetype == 'video/mp4' else 'image_url'
            return {clave: pieza._url_media(att, publica=True)}

        if pieza.formato == 'historia':
            c = self._graph('post', ruta, self.token, media_type='STORIES', **campos(archivos[0]))['id']
        elif pieza.formato == 'reel':
            extra = {'cover_url': pieza._url_media(pieza.portada_id, publica=True)} if pieza.portada_id else {}
            c = self._graph('post', ruta, self.token, media_type='REELS', share_to_feed='true', caption=texto,
                            **campos(archivos[0]), **extra)['id']
        elif len(archivos) > 1:
            hijos = []
            for att in archivos[:10]:
                h = self._graph('post', ruta, self.token, is_carousel_item='true', **campos(att))['id']
                self._esperar(h, self.token)
                hijos.append(h)
            c = self._graph('post', ruta, self.token, media_type='CAROUSEL', caption=texto,
                            children=','.join(hijos))['id']
        else:
            c = self._graph('post', ruta, self.token, caption=texto, **campos(archivos[0]))['id']
        pieza.ig_contenedor = c
        self._esperar(c, self.token)
        return self._graph('post', self.ig_id + '/media_publish', self.token, creation_id=c)['id']

    def _publicar_fb(self, pieza):
        token = self._graph('get', self.page_id, self.token, fields='access_token').get('access_token')
        if not token:
            raise UserError(_("El permiso no alcanza para publicar en la página de Facebook."))
        archivos, texto = pieza._archivos(), pieza.texto or ''
        if archivos[0].mimetype == 'video/mp4':
            tipo = 'video_stories' if pieza.formato == 'historia' else 'video_reels'
            ini = self._graph('post', '%s/%s' % (self.page_id, tipo), token, upload_phase='start')
            subida = requests.post(ini['upload_url'], timeout=TIMEOUT * 3, headers={
                'Authorization': 'OAuth %s' % token, 'file_url': pieza._url_media(archivos[0], publica=True)})
            if subida.status_code >= 400:
                raise UserError(_("Facebook no pudo tomar el video."))
            extra = {} if pieza.formato == 'historia' else {'video_state': 'PUBLISHED', 'description': texto}
            self._graph('post', '%s/%s' % (self.page_id, tipo), token, upload_phase='finish',
                        video_id=ini['video_id'], **extra)
            return ini['video_id']
        if pieza.formato != 'historia' and len(archivos) == 1:
            r = self._graph('post', self.page_id + '/photos', token, message=texto,
                            url=pieza._url_media(archivos[0], publica=True))
            return r.get('post_id') or r['id']
        fotos = [self._graph('post', self.page_id + '/photos', token, published='false',
                             url=pieza._url_media(a, publica=True))['id'] for a in archivos]
        if pieza.formato == 'historia':
            r = self._graph('post', self.page_id + '/photo_stories', token, photo_id=fotos[0])
            return r.get('post_id') or fotos[0]
        adj = {'attached_media[%s]' % i: json.dumps({'media_fbid': f}) for i, f in enumerate(fotos)}
        return self._graph('post', self.page_id + '/feed', token, message=texto, **adj)['id']
