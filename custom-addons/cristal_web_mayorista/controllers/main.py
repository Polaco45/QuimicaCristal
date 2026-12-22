# -*- coding: utf-8 -*-
"""Pantallas y API de la web Cristal Mayorista.

Solo responden en el sitio configurado (cristal_web_mayorista.website_id). En el staging,
donde el dominio no coincide, se prueba entrando a /cwm/probar (solo en bases
neutralizadas o con un usuario interno)."""
import json
import logging
import re
from urllib.parse import quote

from werkzeug.exceptions import NotFound

from odoo import http
from odoo.http import request
from odoo.addons.website.controllers.main import Website
from odoo.addons.website_sale.controllers.main import WebsiteSale

_logger = logging.getLogger(__name__)

SESSION_COOKIE = 'cwm_s'
CART_COOKIE = 'cwm_c'
YEAR = 365 * 86400


def _shop():
    return request.env['cristal.web.shop'].sudo()


def _seo():
    return request.env['cristal.web.seo'].sudo()


def _ours():
    website = getattr(request, 'website', None)
    if request.session.get('cwm_force'):
        return True
    if not website:
        return False
    return website.id == _shop()._website().id


def _session():
    """(partner, level) de la cookie; level 'link' = verificado, 'phone' = por celular."""
    value = request.httprequest.cookies.get(SESSION_COOKIE)
    if not value:
        return request.env['res.partner'], None
    return request.env['cristal.web.auth'].sudo().read_session(value)


def _set_cookie(name, value, max_age=YEAR):
    resp = request.future_response
    resp.set_cookie(name, value, max_age=max_age, httponly=True, samesite='Lax',
                    secure=request.httprequest.scheme == 'https')


def _cart(create=False):
    token = request.httprequest.cookies.get(CART_COOKIE)
    cart = _shop().cart_get(token, create=create)
    if cart and cart.token != token:
        _set_cookie(CART_COOKIE, cart.token)
    partner, _level = _session()
    if cart and partner and cart.partner_id != partner:
        cart.partner_id = partner.id
    return cart


class CristalWebMayorista(http.Controller):

    # ───────────────────────── Comunes ─────────────────────────
    def _check(self):
        if not _ours():
            raise NotFound()

    def _ctx(self, **extra):
        shop = _shop()
        partner, level = _session()
        cart = _cart()
        cart_data = shop.cart_json(cart) if cart else {'lines': [], 'count': 0, 'total': 0,
                                                        'total_txt': '$0'}
        first = ''
        if partner and level == 'link':
            first = (partner.name or '').split(' ')[0].capitalize()
        sections = request.env['cristal.web.seccion'].sudo().search([])
        if not shop._active_offers():
            sections = sections.filtered(lambda s: s.kind != 'ofertas')
        wa = shop.whatsapp_number()
        values = {
            'json': json,
            'wa_url': lambda text: f"https://wa.me/{wa}?text={quote(text or '')}",
            'cwm_partner': partner if level == 'link' else request.env['res.partner'],
            'cwm_level': level,
            'cwm_logged': bool(partner),
            'cwm_first': first,
            'cwm_wa': shop.whatsapp_number(),
            'cwm_cart': cart_data,
            'cwm_sections': sections,
            'cwm_logo': '/cristal_web_mayorista/static/src/img/logo.png?v=2',
            'cwm_version': '1.2.0',
            # Sin 'seo' la página no se indexa (pedido, confirmar, buscar, entrar…).
            'seo': None,
            'crumbs': [],
            'faq': [],
            'cwm_menu': _seo().menu(),
            'back': False,
            'title': 'Cristal Mayorista',
        }
        values.update(extra)
        return values

    def _render(self, template, **values):
        return request.render('cristal_web_mayorista.' + template, self._ctx(**values))

    # ───────────────────────── Pantallas ─────────────────────────
    def home(self):
        shop = _shop()
        partner, level = _session()
        last = None
        if partner and level == 'link':
            orders = shop.orders_of(partner, limit=1)
            last = shop.order_dict(orders) if orders else None
        return self._render(
            'page_home', offer=shop.weekly_offer(),
            bulk=shop.cards(shop.top_templates(8, bulk=True)),
            top=shop.cards(shop.top_templates(4, bulk=False)),
            last_order=last, **_seo().home())

    @http.route('/buscar', type='http', auth='public', website=True, sitemap=False)
    def buscar(self, q='', **kw):
        self._check()
        shop = _shop()
        q = (q or '').strip()[:80]
        cards = shop.cards(shop.by_rank(shop.search_templates(q))) if q else []
        return self._render('page_search', q=q, cards=cards, back='/',
                            title=f'Buscar «{q}»' if q else 'Buscar')

    @http.route('/seccion/<string:slug>', type='http', auth='public', website=True,
                sitemap=False)
    def seccion(self, slug, **kw):
        self._check()
        section = request.env['cristal.web.seccion'].sudo().by_slug(slug)
        if not section:
            raise NotFound()
        shop = _shop()
        if section.kind == 'ofertas':
            return self._render('page_offers', section=section, offers=shop.offers(),
                                back='/', **_seo().section(section, []))
        cards = shop.cards(shop.by_rank(section.templates()))
        return self._render('page_section', section=section, cards=cards, back='/',
                            **_seo().section(section, cards))

    @http.route('/producto/<string:ref>', type='http', auth='public', website=True,
                sitemap=False)
    def producto(self, ref, **kw):
        """/producto/detergente-fluor-15689. Manda el número del final: si el nombre cambió
        o es un link viejo (/producto/15689), se redirige a la dirección actual."""
        self._check()
        match = re.search(r'(?:^|-)(\d{1,9})$', ref)
        if not match:
            raise NotFound()
        tmpl_id = int(match.group(1))
        shop = _shop()
        tmpl = request.env['product.template'].sudo().search(
            shop._catalog_domain() + [('id', '=', tmpl_id)], limit=1)
        if not tmpl:
            raise NotFound()
        detail = shop.detail(tmpl)
        if not detail:
            raise NotFound()
        path = _seo().product_path(tmpl)
        if request.httprequest.path != path:
            query = request.httprequest.query_string.decode('utf-8', 'ignore')
            return request.redirect(path + ('?' + query if query else ''), code=301)
        sections = request.env['cristal.web.seccion'].sudo().search([]).filtered(
            lambda s: s.kind != 'ofertas' and tmpl in s.templates())
        section = sections[:1]
        # Parecidos: primero los de su rubro (un detergente con los de cocina).
        near = (sections.filtered(lambda s: s.kind == 'categorias')[:1] or section)
        related = shop.cards(shop.by_rank(near.templates() - tmpl)[:3]) if near else []
        return self._render('page_product', p=detail, section=section, related=related,
                            back=f'/seccion/{section.slug}' if section else '/',
                            **_seo().product(tmpl, detail, near))

    def _info_page(self, slug, **values):
        self._check()
        return self._render('page_' + slug.replace('-', '_'), back='/',
                            **_seo().page(slug), **values)

    @http.route('/como-comprar', type='http', auth='public', website=True, sitemap=False)
    def como_comprar(self, **kw):
        return self._info_page('como-comprar')

    @http.route('/envios', type='http', auth='public', website=True, sitemap=False)
    def envios(self, **kw):
        return self._info_page('envios', routes=_seo().routes())

    @http.route('/para-revender', type='http', auth='public', website=True, sitemap=False)
    def para_revender(self, **kw):
        self._check()
        shop = _shop()
        bulk = shop.cards(shop.top_templates(6, bulk=True))
        for c in bulk:
            c['liter'] = '$' + '{:,.0f}'.format(c['price'] / 20.0).replace(',', '.')
        return self._info_page('para-revender', bulk=bulk)

    @http.route('/pedido', type='http', auth='public', website=True, sitemap=False)
    def pedido(self, **kw):
        self._check()
        return self._render('page_cart', back='/', title='Mi pedido')

    @http.route('/confirmar', type='http', auth='public', website=True, sitemap=False)
    def confirmar(self, **kw):
        self._check()
        cart = _cart()
        if not cart or not cart.line_ids:
            return request.redirect('/pedido')
        partner, level = _session()
        prefill = {'phone': '', 'name': '', 'email': '', 'street': '', 'city': ''}
        if partner and level == 'link':
            prefill.update({'phone': partner.mobile or partner.phone or '',
                            'name': partner.name or '', 'email': partner.email or '',
                            'street': partner.street or '', 'city': partner.city or ''})
        return self._render('page_confirm', back='/pedido', title='Confirmar pedido',
                            prefill=prefill, towns=_shop().towns())

    @http.route('/listo/<int:order_id>', type='http', auth='public', website=True,
                sitemap=False)
    def listo(self, order_id, t='', **kw):
        self._check()
        order = request.env['sale.order'].sudo().browse(order_id).exists()
        if not order or not t or order.access_token != t:
            raise NotFound()
        shop = _shop()
        return self._render('page_done', order=order, od=shop.order_dict(order),
                            confirmed=order.state in ('sale', 'done'),
                            pickup=order.cristal_delivery_mode == 'retiro',
                            first=(order.partner_id.name or '').split(' ')[0].capitalize(),
                            title='¡Listo!')

    @http.route('/mis-pedidos', type='http', auth='public', website=True, sitemap=False)
    def mis_pedidos(self, **kw):
        self._check()
        partner, level = _session()
        if not partner or level != 'link':
            return self._render('page_login', back='/', title='Entrar', reason='pedidos')
        shop = _shop()
        orders = [shop.order_dict(o) for o in shop.orders_of(partner, limit=12)]
        return self._render('page_orders', orders=orders, back='/', title='Mis pedidos')

    @http.route('/entrar', type='http', auth='public', website=True, sitemap=False)
    def entrar(self, **kw):
        self._check()
        return self._render('page_login', back='/', title='Entrar', reason='')

    @http.route('/salir', type='http', auth='public', website=True, sitemap=False)
    def salir(self, **kw):
        self._check()
        resp = request.redirect('/')
        resp.delete_cookie(SESSION_COOKIE)
        return resp

    @http.route('/w/<string:token>', type='http', auth='public', website=True, sitemap=False)
    def link(self, token, **kw):
        self._check()
        partner = request.env['cristal.web.auth'].sudo().partner_from_link(token)
        if not partner:
            return self._render('page_login', back='/', title='Entrar', reason='vencido')
        resp = request.redirect('/')
        value = request.env['cristal.web.auth'].sudo().session_value(partner, 'link')
        resp.set_cookie(SESSION_COOKIE, value, max_age=YEAR, httponly=True, samesite='Lax',
                        secure=request.httprequest.scheme == 'https')
        return resp

    @http.route('/cwm/img/<int:tmpl_id>', type='http', auth='public', website=True,
                sitemap=False)
    def img(self, tmpl_id, **kw):
        tmpl = request.env['product.template'].sudo().browse(tmpl_id).exists()
        if not tmpl or not tmpl.is_mayorista_catalog:
            raise NotFound()
        stream = request.env['ir.binary']._get_image_stream_from(
            tmpl, 'image_512', placeholder='product/static/img/placeholder_thumbnail.png')
        return stream.get_response(max_age=86400)

    # Prueba en staging: fuerza la tienda nueva en esta sesión del navegador.
    @http.route('/cwm/probar', type='http', auth='public', website=True, sitemap=False)
    def probar(self, **kw):
        icp = request.env['ir.config_parameter'].sudo()
        neutral = icp.get_param('database.is_neutralized') in ('True', 'true', '1')
        if not (neutral or request.env.user._is_internal()):
            raise NotFound()
        request.session['cwm_force'] = True
        return request.redirect('/')

    @http.route('/cwm/dejar', type='http', auth='public', website=True, sitemap=False)
    def dejar(self, **kw):
        request.session.pop('cwm_force', None)
        return request.redirect('/')

    # ───────────────────────── API (JSON) ─────────────────────────
    @http.route('/api/cwm/carrito', type='json', auth='public', website=True)
    def api_cart(self, **kw):
        self._check()
        cart = _cart()
        return _shop().cart_json(cart) if cart else _shop().cart_json(
            request.env['cristal.web.carrito'])

    @http.route('/api/cwm/poner', type='json', auth='public', website=True)
    def api_set(self, product_id=None, qty=0, **kw):
        self._check()
        cart = _cart(create=True)
        _shop().cart_set(cart, product_id, qty)
        return _shop().cart_json(cart)

    @http.route('/api/cwm/oferta', type='json', auth='public', website=True)
    def api_offer(self, offer_id=None, qty=0, choices=None, **kw):
        self._check()
        cart = _cart(create=True)
        _shop().cart_offer(cart, offer_id, qty, choices or {})
        return _shop().cart_json(cart)

    @http.route('/api/cwm/repetir', type='json', auth='public', website=True)
    def api_repeat(self, order_id=None, **kw):
        self._check()
        partner, level = _session()
        if not partner or level != 'link':
            return {'error': 'Entrá con tu link para repetir un pedido.'}
        order = _shop().orders_of(partner, limit=50).filtered(lambda o: o.id == int(order_id or 0))
        if not order:
            return {'error': 'No encontramos ese pedido.'}
        cart = _cart(create=True)
        added, missing = _shop().cart_repeat(cart, order)
        data = _shop().cart_json(cart)
        data.update({'added': added, 'missing': missing})
        return data

    @http.route('/api/cwm/entrega', type='json', auth='public', website=True)
    def api_delivery(self, city='', **kw):
        self._check()
        return _shop().delivery_info(city)

    @http.route('/api/cwm/calcular', type='json', auth='public', website=True)
    def api_preview(self, city=None, delivery_mode='envio', bidones_nuevos=None, **kw):
        self._check()
        cart = _cart()
        if not cart or not cart.line_ids:
            return {'blocked': 'Tu pedido está vacío.', 'lines': [], 'extras': []}
        partner, level = _session()
        try:
            bid = int(bidones_nuevos) if bidones_nuevos not in (None, '', -1, '-1') else None
        except (TypeError, ValueError):
            bid = None
        return _shop().preview(cart, partner, city=city,
                               delivery_mode='retiro' if delivery_mode == 'retiro' else 'envio',
                               bidones_nuevos=bid)

    @http.route('/api/cwm/celular', type='json', auth='public', website=True)
    def api_phone(self, phone='', **kw):
        """Paso 1 de confirmar: si el celular es de un cliente, se le arma el pedido a su
        nombre (sin mostrarle sus datos)."""
        self._check()
        partner, level = _session()
        if partner and level == 'link':
            return {'known': True, 'verified': True}
        found = request.env['cristal.web.auth'].sudo().partner_from_phone(phone)
        if found:
            _set_cookie(SESSION_COOKIE,
                        request.env['cristal.web.auth'].sudo().session_value(found, 'phone'))
            cart = _cart()
            if cart:
                cart.partner_id = found.id
        return {'known': bool(found), 'verified': False}

    @http.route('/api/cwm/hacer', type='json', auth='public', website=True)
    def api_place(self, **form):
        self._check()
        cart = _cart()
        if not cart or not cart.line_ids:
            return {'ok': False, 'message': 'Tu pedido está vacío.'}
        partner, level = _session()
        res = _shop().place(cart, partner, level, form)
        if res.get('partner_id') and res.get('level'):
            p = request.env['res.partner'].sudo().browse(res['partner_id'])
            # Quien hizo un pedido con su celular queda "por celular" (no verificado), salvo
            # que ya tuviera link o sea un cliente nuevo que se acaba de registrar.
            lvl = 'link' if res['level'] == 'link' else 'phone'
            _set_cookie(SESSION_COOKIE,
                        request.env['cristal.web.auth'].sudo().session_value(p, lvl))
        if res.get('ok'):
            res['redirect'] = f"/listo/{res['order_id']}?t={res['token']}"
            request.future_response.set_cookie(CART_COOKIE, '', max_age=0, path='/')
        res.pop('partner_id', None)
        res.pop('level', None)
        res.pop('token', None)
        return res


class CristalWebsite(Website):

    @http.route()
    def robots(self, **kwargs):
        if _ours():
            return request.make_response(_seo().robots(request.httprequest.host),
                                         headers=[('Content-Type', 'text/plain; charset=utf-8')])
        return super().robots(**kwargs)

    @http.route()
    def sitemap_xml_index(self, **kwargs):
        if _ours():
            content = request.env['ir.ui.view'].sudo()._render_template(
                'cristal_web_mayorista.sitemap', {'items': _seo().sitemap()})
            return request.make_response(
                '<?xml version="1.0" encoding="UTF-8"?>\n' + str(content).strip(),
                headers=[('Content-Type', 'application/xml; charset=utf-8')])
        return super().sitemap_xml_index(**kwargs)

    @http.route()
    def index(self, **kw):
        if _ours():
            return CristalWebMayorista().home()
        return super().index(**kw)


class CristalWebsiteSale(WebsiteSale):

    @http.route()
    def shop(self, page=0, category=None, search='', min_price=0.0, max_price=0.0, ppg=False,
             **post):
        if _ours():
            if search:
                return request.redirect('/buscar?q=' + quote(search), code=301)
            # Los links viejos que ya están en Google pasan a la sección que corresponde.
            return request.redirect(
                _seo().old_category_path(category.sudo().name) if category else '/', code=301)
        return super().shop(page=page, category=category, search=search, min_price=min_price,
                            max_price=max_price, ppg=ppg, **post)

    @http.route()
    def cart(self, access_token=None, revive='', **post):
        if _ours():
            return request.redirect('/pedido')
        return super().cart(access_token=access_token, revive=revive, **post)

    @http.route()
    def product(self, product, category='', search='', **kwargs):
        if _ours():
            tmpl = request.env['product.template'].sudo().search(
                _shop()._catalog_domain() + [('id', '=', product.id)], limit=1)
            return request.redirect(_seo().product_path(tmpl) if tmpl else '/', code=301)
        return super().product(product, category=category, search=search, **kwargs)
