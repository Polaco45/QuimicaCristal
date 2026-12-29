"""Datos del tablero. Una llamada por pantalla; se refresca solo cada minuto."""
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

from .pieza import ESTADOS, FORMATOS, PUBLICOS
from .registros import Corrida

META_DIA = {'reel': 1, 'feed': 1, 'historia': 2}  # mínimo diario
VIVAS = ('idea', 'produccion', 'aprobar', 'cambios', 'aprobada', 'programada', 'publicada', 'error')
LISTAS = ('aprobada', 'programada', 'publicada')


class Panel(models.AbstractModel):
    _name = 'cristal.contenido.panel'
    _description = 'Contenidos — Tablero'

    def _permiso(self):
        if not self.env.user.has_group('cristal_contenidos.group_contenidos'):
            raise AccessError(_("No tenés acceso al centro de contenidos."))
        return self.with_context(tz='America/Argentina/Buenos_Aires').sudo()

    def _hoy(self):
        return fields.Date.context_today(self.with_context(tz='America/Argentina/Buenos_Aires'))

    def _dt(self, valor):
        if not valor:
            return ''
        return fields.Datetime.context_timestamp(self, valor).strftime('%d/%m %H:%M')

    def _pieza(self, p, completa=False):
        archivos = p._archivos()
        fotos = [a for a in archivos if a.mimetype != 'video/mp4']
        portada = p.portada_id or (fotos and fotos[0])
        d = {'id': p.id, 'name': p.name, 'canal': p.canal, 'publico': p.publico, 'formato': p.formato,
             'dia': str(p.dia), 'hora': p.hora, 'estado': p.estado, 'puntaje': p.puntaje,
             'mini': p._url_media(portada) if portada else (p.miniatura_url or ''),
             'media': [{'url': p._url_media(a), 'video': a.mimetype == 'video/mp4'} for a in archivos]}
        if completa:
            d.update({
                'texto': p.texto or '', 'titulo': p.titulo or '', 'fuente': p.fuente or '', 'prueba': p.prueba or '',
                'control': p.control or '', 'datos': p.datos_verificados or '', 'cambio': p.cambio_pedido or '',
                'gasto_dia': p.presupuesto_dia, 'enlace': p.enlace or '', 'error': p.error or '',
                'ig': p.en_instagram, 'fb': p.en_facebook,
                'aprobo': _("Salió sola, con el control aprobado") if p.salio_sola else p.aprobado_por.name or '',
                'opinion': p.opinion or '', 'alcance': p.alcance, 'vistas': p.vistas,
                'me_gusta': p.me_gusta, 'comentarios': p.comentarios, 'guardados': p.guardados,
                'compartidos': p.compartidos, 'medido': bool(p.medido_el)})
        return d

    def _pauta_total(self, desde, hasta):
        r = self.env['cristal.contenido.anuncio.dia']._read_group(
            [('dia', '>=', desde), ('dia', '<=', hasta)], [], ['gasto:sum', 'conversaciones:sum'])[0]
        gasto, conv = r[0] or 0, r[1] or 0
        return {'gasto': gasto, 'conv': conv, 'costo': gasto / conv if conv else None}

    def _ventas(self, desde):
        """Contactos nuevos que llegaron por una publicidad y lo que compraron."""
        Partner = self.env['res.partner']
        if 'agent_origin_code' not in Partner._fields:
            return None
        nuevos = Partner.with_context(active_test=False).search(
            [('agent_origin_code', 'not in', (False, '', 'ORGANICO')), ('create_date', '>=', desde)])
        ventas = self.env['sale.order'].search(
            [('partner_id', 'child_of', nuevos.ids), ('state', 'in', ('sale', 'done'))]) if nuevos else []
        return {'contactos': len(nuevos), 'pedidos': len(ventas),
                'compraron': len(ventas.mapped('partner_id.commercial_partner_id')) if ventas else 0,
                'monto': sum(ventas.mapped('amount_untaxed')) if ventas else 0}

    @api.model
    def get_base(self):
        s = self._permiso()
        con = s.env['cristal.contenido.conexion']._get()
        P = s.env['cristal.contenido.pieza']
        return {
            'hoy': str(s._hoy()), 'publicos': PUBLICOS, 'formatos': FORMATOS, 'estados': ESTADOS,
            'agentes': Corrida.AGENTES, 'meta_dia': META_DIA,
            'por_aprobar': P.search_count(s._espera_a_joaco(con)),
            'conexion': {'pauta_ok': s._dt(con.pauta_ok), 'pauta_error': con.pauta_error or '',
                         'organico_ok': s._dt(con.organico_ok), 'organico_error': con.organico_error or '',
                         'publicar_solo': con.publicar_solo, 'salida_sola': con.salida_sola, 'token': bool(con.token), 'id': con.id}}

    @staticmethod
    def _espera_a_joaco(con):
        dom = [('estado', '=', 'aprobar')]
        return dom + [('canal', '=', 'pauta'), ('presupuesto_dia', '>', 0)] if con.salida_sola else dom

    @api.model
    def get_hoy(self):
        s = self._permiso()
        hoy, P = s._hoy(), s.env['cristal.contenido.pieza']
        semana = s._pauta_total(hoy - timedelta(days=7), hoy - timedelta(days=1))
        antes = s._pauta_total(hoy - timedelta(days=14), hoy - timedelta(days=8))
        dias = {d: (g or 0, c or 0) for d, g, c in s.env['cristal.contenido.anuncio.dia']._read_group(
            [('dia', '>=', hoy - timedelta(days=27))], ['dia:day'], ['gasto:sum', 'conversaciones:sum'])}
        dias = {fields.Date.to_date(k): v for k, v in dias.items()}
        serie = []
        for i in range(27, -1, -1):
            d = hoy - timedelta(days=i)
            g, c = dias.get(d, (0, 0))
            serie.append({'dia': str(d), 'gasto': g, 'conv': c})
        prox = P.search([('dia', '>=', hoy), ('dia', '<=', hoy + timedelta(days=14)), ('canal', '=', 'organico'),
                         ('estado', 'in', VIVAS)])
        cobertura = []
        for i in range(14):
            d = hoy + timedelta(days=i)
            cobertura.append(dict(s._cubierto(prox.filtered(lambda p: p.dia == d)), dia=str(d)))
        cubiertos = next((i for i, c in enumerate(cobertura) if not c['completo']), len(cobertura))
        return {
            'semana': semana, 'antes': antes, 'serie': serie, 'cobertura': cobertura, 'dias_cubiertos': cubiertos,
            'ventas': s._ventas(hoy - timedelta(days=28)),
            'salen_hoy': [s._pieza(p) for p in prox.filtered(lambda p: p.dia == hoy)],
            'siguientes': [s._pieza(p) for p in prox.filtered(lambda p: p.dia > hoy)[:12]],
            'pasos': s._pasos(hoy, prox, cobertura), 'equipo': s._equipo()}

    @staticmethod
    def _cubierto(piezas):
        n = {'reel': 0, 'feed': 0, 'historia': 0}
        listas = dict(n)
        for p in piezas:
            k = p.formato if p.formato in ('reel', 'historia') else 'feed'
            n[k] += 1
            listas[k] += p.estado in LISTAS
        return {'hay': n, 'listas': listas, 'completo': all(listas[k] >= v for k, v in META_DIA.items())}

    def _pasos(self, hoy, prox, cobertura):
        """Próximos pasos en orden de urgencia. quien: vos | equipo."""
        P, pasos = self.env['cristal.contenido.pieza'], []
        errores = P.search_count([('estado', '=', 'error')])
        if errores:
            pasos.append({'quien': 'vos', 'texto': _("Revisar lo que no se pudo publicar: %s", errores), 'ir': 'calendario'})
        con = self.env['cristal.contenido.conexion']._get()
        aprobar = P.search(self._espera_a_joaco(con), order='dia, hora')
        if aprobar:
            pasos.append({'quien': 'vos', 'ir': 'aprobar', 'texto': _("Decidir anuncios con gasto nuevo: %(n)s. El primero sale el %(d)s a las %(h)s" if con.salida_sola else "Aprobar piezas: %(n)s. La primera sale el %(d)s a las %(h)s",
                          n=len(aprobar), d=aprobar[0].dia.strftime('%d/%m'), h=aprobar[0].hora)})
        cambios = P.search_count(['|', ('estado', '=', 'cambios'), '&', ('estado', '=', 'programada'), ('cambio_pedido', '!=', False)])
        if cambios:
            pasos.append({'quien': 'equipo', 'texto': _("Corregir lo que pediste cambiar: %s", cambios), 'ir': 'calendario'})
        aprobadas = P.search_count([('estado', '=', 'aprobada'), ('canal', '=', 'organico')])
        if aprobadas:
            pasos.append({'quien': 'equipo', 'texto': _("Publicar lo aprobado, cada pieza a su hora: %s", aprobadas), 'ir': 'calendario'})
        producir = len(prox.filtered(lambda p: p.estado in ('idea', 'produccion')))
        if producir:
            pasos.append({'quien': 'equipo', 'texto': _("Producir lo planificado: %s", producir), 'ir': 'calendario'})
        flojo = next((c for c in cobertura if any(c['hay'][k] < v for k, v in META_DIA.items())), None)
        if flojo:
            pasos.append({'quien': 'equipo', 'ir': 'calendario', 'texto': _("Completar el %s: falta contenido para el ritmo diario",
                          fields.Date.to_date(flojo['dia']).strftime('%d/%m'))})
        nuevos = self.env['cristal.contenido.material'].search_count([('estado', '=', 'nuevo')])
        if nuevos:
            pasos.append({'quien': 'equipo', 'texto': _("Editar tu material nuevo: %s", nuevos), 'ir': 'material'})
        return pasos

    def _equipo(self):
        res = []
        for clave, nombre in Corrida.AGENTES:
            c = self.env['cristal.contenido.corrida'].search([('agente', '=', clave)], limit=1)
            estado = c.estado or 'sin'
            if estado == 'curso' and c.inicio < fields.Datetime.now() - timedelta(hours=6):
                estado = 'traba'
            res.append({'clave': clave, 'nombre': nombre, 'estado': estado, 'que': c.name or '',
                        'cuando': self._dt(c.fin or c.inicio) if c else '', 'resultado': c.resultado or ''})
        return res

    @api.model
    def get_calendario(self, desde, hasta):
        s = self._permiso()
        piezas = s.env['cristal.contenido.pieza'].search(
            [('dia', '>=', desde), ('dia', '<=', hasta), ('estado', 'in', VIVAS)], limit=600)
        return [s._pieza(p) for p in piezas]

    @api.model
    def get_pieza(self, pieza_id):
        s = self._permiso()
        return s._pieza(s.env['cristal.contenido.pieza'].browse(int(pieza_id)).exists(), completa=True)

    @api.model
    def get_aprobar(self):
        s = self._permiso()
        dom = [('estado', 'in', ('aprobar', 'error'))]
        if s.env['cristal.contenido.conexion']._get().salida_sola:
            dom = ['|'] + dom + ['&', ('estado', 'in', ('aprobada', 'programada', 'cambios')), ('dia', '>=', s._hoy())]
        piezas = s.env['cristal.contenido.pieza'].search(dom, order='dia, hora', limit=80)
        return [s._pieza(p, completa=True) for p in piezas]

    @api.model
    def get_ideas(self):
        s = self._permiso()
        return [{'id': i.id, 'name': i.name, 'publico': i.publico, 'formato': i.formato or '', 'problema': i.problema or '',
                 'prueba': i.prueba or '', 'fuente': i.fuente or '', 'puntaje': i.puntaje, 'origen': i.origen, 'estado': i.estado}
                for i in s.env['cristal.contenido.idea'].search([('estado', '!=', 'descartada')], order='estado, puntaje desc, id desc', limit=120)]

    @api.model
    def get_pauta(self, dias=7):
        s = self._permiso()
        dias = min(max(int(dias), 1), 60)
        desde = s._hoy() - timedelta(days=dias - 1)
        sumas = {a.id: (g or 0, c or 0, i or 0, k or 0) for a, g, c, i, k in s.env['cristal.contenido.anuncio.dia']._read_group(
            [('dia', '>=', desde)], ['anuncio_id'], ['gasto:sum', 'conversaciones:sum', 'impresiones:sum', 'clics:sum'])}
        filas = []
        for a in s.env['cristal.contenido.anuncio'].search(['|', ('activo', '=', True), ('id', 'in', list(sumas))]):
            g, c, i, k = sumas.get(a.id, (0, 0, 0, 0))
            filas.append({'id': a.id, 'name': a.name, 'campana': a.campana or '', 'activo': a.activo, 'mini': a.miniatura or '',
                          'gasto': g, 'conv': c, 'costo': g / c if c else None, 'ctr': 100.0 * k / i if i else None})
        # Con menos de 5 conversaciones el costo es ruido: va después y se marca.
        for f in filas:
            f['pocos'] = f['conv'] < 5
        filas.sort(key=lambda f: (not f['activo'], f['pocos'], f['costo'] if not f['pocos'] else -f['gasto']))
        propuestas = s.env['cristal.contenido.pieza'].search([('canal', '=', 'pauta'), ('estado', 'in', ('aprobar', 'aprobada'))])
        return {'filas': filas, 'total': s._pauta_total(desde, s._hoy()), 'propuestas': [s._pieza(p, completa=True) for p in propuestas]}

    @api.model
    def get_analisis(self):
        s = self._permiso()
        piezas = s.env['cristal.contenido.pieza'].search(
            [('medido_el', '!=', False), ('dia', '>=', s._hoy() - timedelta(days=90)), ('canal', '=', 'organico')])

        def grupo(clave, etiquetas):
            res = []
            for k, nombre in etiquetas:
                g = piezas.filtered(lambda p: clave(p) == k)
                if g:
                    res.append({'nombre': nombre, 'n': len(g), 'alcance': sum(g.mapped('alcance')) / len(g),
                                'inter': sum(p.me_gusta + p.comentarios + p.guardados + p.compartidos for p in g) / len(g)})
            return res
        horas = [('m', 'Mañana (hasta 12)'), ('t', 'Tarde (12 a 19)'), ('n', 'Noche (desde 19)')]
        franja = lambda p: 'm' if p.hora < '12:00' else 't' if p.hora < '19:00' else 'n'  # noqa: E731
        mejores = piezas.sorted(lambda p: (p.guardados * 3 + p.compartidos * 3 + p.comentarios * 2 + p.me_gusta, p.alcance), reverse=True)[:8]
        regs = s.env['cristal.contenido.aprendizaje'].search([], limit=60)
        est = dict(s.env['cristal.contenido.aprendizaje']._fields['estado'].selection)
        return {'formato': grupo(lambda p: p.formato, FORMATOS), 'publico': grupo(lambda p: p.publico, PUBLICOS),
                'franja': grupo(franja, horas), 'mejores': [s._pieza(p, completa=True) for p in mejores], 'medidas': len(piezas),
                'registros': [{'id': r.id, 'tipo': r.tipo, 'name': r.name, 'medido': r.medido or '', 'confirma': r.confirma or '',
                               'estado': r.estado, 'estado_txt': est.get(r.estado, ''),
                               'fecha': r.fecha.strftime('%d/%m') if r.fecha else ''} for r in regs]}

    @api.model
    def get_material(self):
        s = self._permiso()
        return [{'id': m.id, 'name': m.name, 'nota': m.nota or '', 'estado': m.estado,
                 'video': (m.adjunto_id.mimetype or '').startswith('video'), 'fecha': s._dt(m.create_date),
                 'url': '/contenidos/material/%s/%s' % (m.adjunto_id.id, m.adjunto_id.access_token)}
                for m in s.env['cristal.contenido.material'].search([('adjunto_id', '!=', False)], limit=60)]

    @api.model
    def get_equipo(self):
        s = self._permiso()
        est = dict(s.env['cristal.contenido.corrida']._fields['estado'].selection)
        nom = dict(Corrida.AGENTES)
        return {'equipo': s._equipo(), 'historial': [
            {'id': c.id, 'agente': nom[c.agente], 'que': c.name, 'cuando': s._dt(c.inicio), 'estado': c.estado,
             'estado_txt': est[c.estado], 'resultado': c.resultado or ''}
            for c in s.env['cristal.contenido.corrida'].search([], limit=40)]}
