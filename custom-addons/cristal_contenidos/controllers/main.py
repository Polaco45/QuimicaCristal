import hmac
import io
import uuid

from PIL import Image, ImageOps

from odoo import http
from odoo.exceptions import UserError
from odoo.http import request

MAX_BYTES = 90 * 1024 * 1024
IMAGENES = ('image/jpeg', 'image/png', 'image/webp')
VIDEOS = ('video/mp4', 'video/quicktime')


def _tipo(datos):
    """Tipo real por los primeros bytes: no se confía en lo que dice quien sube."""
    if datos[:3] == b'\xff\xd8\xff':
        return 'image/jpeg'
    if datos[:8] == b'\x89PNG\r\n\x1a\n':
        return 'image/png'
    if datos[:4] == b'RIFF' and datos[8:12] == b'WEBP':
        return 'image/webp'
    if datos[4:8] == b'ftyp':
        return 'video/quicktime' if datos[8:10] == b'qt' else 'video/mp4'
    return None


def _jpeg(datos):
    """Instagram solo acepta JPG."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(datos)))
    if img.mode != 'RGB':
        fondo = Image.new('RGB', img.size, 'white')
        rgba = img.convert('RGBA')
        fondo.paste(rgba, mask=rgba.split()[-1])
        img = fondo
    out = io.BytesIO()
    img.save(out, 'JPEG', quality=92)
    return out.getvalue()


class Contenidos(http.Controller):

    @http.route('/contenidos/subir/<int:pieza_id>/<string:clave>', type='http', auth='public',
                methods=['POST'], csrf=False, save_session=False)
    def subir(self, pieza_id, clave, archivo=None, orden='1', portada='', **kw):
        pieza = request.env['cristal.contenido.pieza'].sudo().browse(pieza_id).exists()
        if not pieza or not hmac.compare_digest(pieza.clave_subida or '', clave):
            return request.make_json_response({'error': 'enlace inválido'}, status=404)
        if archivo is None:
            return request.make_json_response({'error': 'falta el archivo'}, status=400)
        datos = archivo.read(MAX_BYTES + 1)
        tipo = _tipo(datos)
        if len(datos) > MAX_BYTES or tipo not in IMAGENES + ('video/mp4',):
            return request.make_json_response({'error': 'tiene que ser JPG, PNG, WEBP o MP4 de hasta 90 MB'},
                                              status=400)
        if tipo in IMAGENES:
            datos, tipo = _jpeg(datos), 'image/jpeg'
        try:
            num = int(orden)
        except ValueError:
            num = 1
        ext = 'mp4' if tipo == 'video/mp4' else 'jpg'
        nombre = 'portada.jpg' if portada else 'p%s-%02d.%s' % (pieza.id, num, ext)
        try:
            att = pieza._agregar_archivo(nombre, datos, tipo, portada=bool(portada))
        except UserError as exc:
            return request.make_json_response({'error': str(exc)}, status=409)
        return request.make_json_response({'ok': True, 'archivo': att.name, 'bytes': len(datos)})

    def _adjunto(self, att_id, clave, modelo):
        att = request.env['ir.attachment'].sudo().browse(att_id).exists()
        if not att or att.res_model != modelo or not att.access_token \
                or not hmac.compare_digest(att.access_token, clave):
            return None
        return att

    @http.route('/contenidos/media/<int:att_id>/<string:clave>/<string:nombre>', type='http', auth='public',
                methods=['GET', 'HEAD'], save_session=False)
    def media(self, att_id, clave, nombre, **kw):
        att = self._adjunto(att_id, clave, 'cristal.contenido.pieza')
        if not att:
            return request.not_found()
        return request.env['ir.binary']._get_stream_from(att).get_response(as_attachment=False)

    @http.route('/contenidos/material/<int:att_id>/<string:clave>', type='http', auth='public',
                methods=['GET', 'HEAD'], save_session=False)
    def material(self, att_id, clave, **kw):
        att = self._adjunto(att_id, clave, 'cristal.contenido.material')
        if not att:
            return request.not_found()
        return request.env['ir.binary']._get_stream_from(att).get_response(as_attachment=False)

    @http.route('/contenidos/material/subir', type='http', auth='user', methods=['POST'])
    def subir_material(self, archivo=None, nota='', **kw):
        if not request.env.user.has_group('cristal_contenidos.group_contenidos'):
            return request.make_json_response({'error': 'sin permiso'}, status=403)
        datos = archivo.read(MAX_BYTES + 1) if archivo else b''
        tipo = _tipo(datos)
        if not datos or len(datos) > MAX_BYTES or tipo not in IMAGENES + VIDEOS:
            return request.make_json_response({'error': 'Tiene que ser una foto o un video de hasta 90 MB.'},
                                              status=400)
        rec = request.env['cristal.contenido.material'].create({'name': archivo.filename or 'Material',
                                                                'nota': nota})
        att = request.env['ir.attachment'].sudo().create({
            'name': archivo.filename or 'material', 'raw': datos, 'mimetype': tipo,
            'res_model': rec._name, 'res_id': rec.id, 'access_token': uuid.uuid4().hex})
        rec.adjunto_id = att
        return request.make_json_response({'ok': True, 'id': rec.id})
