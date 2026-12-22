# -*- coding: utf-8 -*-
"""SEO de la web Cristal Mayorista: títulos, descripciones, direcciones canónicas, datos
estructurados (schema.org), sitemap y robots.

Nada de esto cambia cómo se compra. Los textos de base están en seo_textos.py; lo que se
escriba a mano en Odoo gana."""
import json
import re
import time
from urllib.parse import urlsplit

from markupsafe import Markup

from odoo import api, fields, models

from . import seo_textos as T
from .web_service import money

ORG_ID = '#negocio'


def jsonld(data):
    """JSON seguro dentro de <script>: un nombre con "</script>" no puede cerrar la etiqueta."""
    txt = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    return Markup(txt.replace('&', '\\u0026').replace('<', '\\u003c').replace('>', '\\u003e'))


def cut(text, limit=158):
    """Corta en palabra entera (Google muestra unos 155-160 caracteres)."""
    text = re.sub(r'\s+', ' ', text or '').strip()
    if len(text) <= limit:
        return text
    return text[:limit - 1].rsplit(' ', 1)[0].rstrip(' ,.;:') + '…'


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    cwm_seo_title = fields.Char(
        "Título en Google (web mayorista)",
        help="Vacío = se arma solo con el nombre del producto. Ideal: hasta 60 letras.")
    cwm_seo_description = fields.Char(
        "Descripción en Google (web mayorista)",
        help="Vacío = se arma sola. Ideal: hasta 155 letras.")
    cwm_texto = fields.Text(
        "Texto en la ficha (web mayorista)",
        help="Para qué sirve el producto. Vacío = se usa el texto de base según el tipo.")


class CristalWebSeo(models.AbstractModel):
    _name = 'cristal.web.seo'
    _description = 'SEO de la web Cristal Mayorista'

    _sitemap_cache = {}

    # ───────────────────────── Direcciones ─────────────────────────
    @api.model
    def _shop(self):
        return self.env['cristal.web.shop'].sudo()

    @api.model
    def base_url(self):
        """Dominio oficial, siempre https y sin barra final (también desde staging)."""
        domain = (self._shop()._website().domain or 'https://www.cristalmayorista.com.ar').strip()
        host = urlsplit(domain if '//' in domain else '//' + domain).netloc
        return 'https://' + host

    @api.model
    def absolute(self, path):
        return self.base_url() + (path if path.startswith('/') else '/' + path)

    @api.model
    def product_path(self, tmpl):
        slug = self.env['ir.http']._slugify(self.product_name(tmpl), max_length=70).strip('-')
        return f'/producto/{slug}-{tmpl.id}' if slug else f'/producto/{tmpl.id}'

    # ───────────────────────── Productos ─────────────────────────
    @api.model
    def _own_make(self, tmpl):
        """Lo fabricamos o fraccionamos nosotros (no es de una marca de terceros)."""
        return bool(re.match(r'\s*(Fabricaci[oó]n|Fraccionado)', tmpl.categ_id.complete_name or '',
                             re.I))

    @api.model
    def product_name(self, tmpl):
        """Nombre completo, como lo busca la gente: sin abreviaturas."""
        name = self._shop().clean_name(tmpl.name)
        for rx, repl in T.NOMBRES:
            name = rx.sub(repl, name)
        if self._own_make(tmpl):
            for brand in T.MARCAS_REF:
                name = re.sub(r'(?<!tipo )\b%s\b' % brand, 'tipo ' + brand, name)
        name = name.strip()
        return name[:1].upper() + name[1:]

    @api.model
    def _plain(self, text):
        return self.env['ir.http']._slugify(text or '').replace('-', ' ')

    @api.model
    def product_use(self, tmpl):
        if tmpl.cwm_texto:
            return tmpl.cwm_texto.strip()
        key = self._key(tmpl)
        for rx, text in T.USOS:
            if rx.search(key):
                return text
        return ''

    @api.model
    def _key(self, tmpl):
        import unicodedata
        txt = unicodedata.normalize('NFKD', self.product_name(tmpl).lower())
        return ''.join(c for c in txt if not unicodedata.combining(c))

    @api.model
    def product_texts(self, tmpl, detail):
        """Párrafos de la ficha. El precio por litro sale del precio del bidón."""
        out = []
        use = self.product_use(tmpl)
        if use:
            out.append(use)
        if detail.get('is_bidon20'):
            ready = '' if T.SIN_LISTO.search(self._key(tmpl)) else ', listo para usar'
            line = f"Viene en bidón cerrado de 20 litros{ready}."
            price = self._main_price(detail)
            if price:
                line += f" A este precio, el litro te sale {money(price / 20.0)}."
            out.append(line)
        return out

    @api.model
    def _main_price(self, detail):
        variants = detail.get('variant_list') or []
        return variants[0]['price'] if variants else detail.get('price')

    @api.model
    def product_meta(self, tmpl, detail):
        name = self.product_name(tmpl)
        unit = ' x 20 litros' if detail.get('is_bidon20') else ''
        title = tmpl.cwm_seo_title
        if not title:
            title = f"{name}{unit} por mayor"
            if len(title) > 70:  # Google lo cortaría: queda lo que identifica al producto
                title = f"{name} por mayor" if len(name) <= 60 else cut(name, 70)
            if len(title) + len(T.MARCA) + 3 <= 65:
                title += ' | ' + T.MARCA
        desc = tmpl.cwm_seo_description
        if not desc:
            use = self.product_use(tmpl).split('. ')[0].rstrip('.')
            desc = cut(f"{name}{unit} a precio mayorista. {use + '. ' if use else ''}"
                       "Pedí online con envío o retiro en Río Cuarto.")
        return {'title': title, 'description': desc}

    # ───────────────────────── Datos del negocio ─────────────────────────
    @api.model
    def facts(self):
        """Montos vigentes, para que ningún texto quede con un precio viejo."""
        shop = self._shop()
        config = shop._config()
        free_from, ship = shop._free_shipping()
        # El mismo piso que aplica la web al confirmar un envío (ver web_service._build).
        tool = shop._tool('create_sale_order')
        return {
            'piso': money(getattr(tool, 'COMPRA_PISO', 0) or 39990),
            'envio': money(ship), 'gratis': money(free_from),
            'bidon': money(config.bidon_price if config else 3500),
            'minimo': money(config.route_min_order if config else 75000),
        }

    @api.model
    def faq(self, keys):
        facts = self.facts()
        return [{'q': T.FAQ[k][0], 'a': T.FAQ[k][1].format(**facts)} for k in keys or []]

    @api.model
    def routes(self):
        """Circuitos con camión activo: [{name, date, towns}]."""
        config = self._shop()._config()
        if not config or not config.enable_truck_route:
            return []
        out = []
        for circuit in self.env['cristal.agent.circuit'].sudo().search([('paused', '=', False)]):
            towns = sorted(t for t in circuit.town_ids.mapped('name') if t)
            if not towns:
                continue
            dep = circuit.get_next_departure()
            out.append({'name': circuit.name, 'towns': towns,
                        'date': dep.date.strftime('%d/%m') if dep and dep.date else ''})
        return out

    # ───────────────────────── Datos estructurados ─────────────────────────
    @api.model
    def ld_business(self):
        shop = self._shop()
        website = shop._website()
        company = shop._company()
        base = self.base_url()
        towns = ['Río Cuarto', 'Las Higueras'] + [t for r in self.routes() for t in r['towns']]
        return {
            '@type': 'Store', '@id': base + '/' + ORG_ID,
            'name': T.MARCA, 'alternateName': 'Química Cristal', 'legalName': company.name,
            'description': T.HOME['description'], 'url': base + '/',
            'logo': base + '/cristal_web_mayorista/static/src/img/logo.png',
            'image': base + '/cristal_web_mayorista/static/src/img/og.png',
            'telephone': '+' + shop.whatsapp_number(),
            'currenciesAccepted': 'ARS', 'paymentAccepted': 'Efectivo, transferencia bancaria',
            'address': {
                '@type': 'PostalAddress', 'streetAddress': 'San Martín 2350',
                'addressLocality': 'Río Cuarto', 'addressRegion': 'Córdoba',
                'postalCode': '5800', 'addressCountry': 'AR'},
            'openingHoursSpecification': [
                {'@type': 'OpeningHoursSpecification', 'dayOfWeek': days, 'opens': o, 'closes': c}
                for days, o, c in T.HORARIOS],
            'areaServed': [{'@type': 'City', 'name': t} for t in dict.fromkeys(towns)],
            'sameAs': [u for u in (website.social_instagram, website.social_facebook) if u],
        }

    @api.model
    def ld_crumbs(self, crumbs):
        return {'@type': 'BreadcrumbList', 'itemListElement': [
            {'@type': 'ListItem', 'position': i, 'name': name, 'item': self.absolute(path)}
            for i, (name, path) in enumerate(crumbs, 1)]}

    @api.model
    def ld_faq(self, faq):
        return {'@type': 'FAQPage', 'mainEntity': [
            {'@type': 'Question', 'name': f['q'],
             'acceptedAnswer': {'@type': 'Answer', 'text': f['a']}} for f in faq]}

    @api.model
    def ld_list(self, cards):
        return {'@type': 'ItemList', 'numberOfItems': len(cards), 'itemListElement': [
            {'@type': 'ListItem', 'position': i, 'url': self.absolute(c['url'])}
            for i, c in enumerate(cards, 1)]}

    @api.model
    def ld_product(self, tmpl, detail):
        url = self.absolute(self.product_path(tmpl))
        variants = detail.get('variant_list') or []
        base = {
            'priceCurrency': 'ARS', 'url': url,
            'availability': 'https://schema.org/' + (
                'InStock' if detail.get('available') else 'OutOfStock'),
            'seller': {'@id': self.base_url() + '/' + ORG_ID},
        }
        prices = [v['price'] for v in variants] or [detail['price']]
        if len({round(p, 2) for p in prices}) > 1:
            offer = dict(base, **{'@type': 'AggregateOffer', 'lowPrice': '%.2f' % min(prices),
                                  'highPrice': '%.2f' % max(prices), 'offerCount': len(prices)})
        else:
            offer = dict(base, **{'@type': 'Offer', 'price': '%.2f' % prices[0],
                                  'itemCondition': 'https://schema.org/NewCondition'})
        data = {
            '@type': 'Product', '@id': url + '#producto', 'name': self.product_name(tmpl)
            + (' x 20 litros' if detail.get('is_bidon20') else ''),
            'description': self.product_use(tmpl) or self.product_meta(tmpl, detail)['description'],
            'url': url, 'category': (tmpl.categ_id.name or ''), 'offers': offer,
        }
        # El "sku" es el código interno solo si el producto no tiene variantes.
        if len(variants) == 1 and tmpl.default_code:
            data['sku'] = tmpl.default_code
        if self._own_make(tmpl):
            data['brand'] = {'@type': 'Brand', 'name': 'Química Cristal'}
        if tmpl.image_128:
            data['image'] = self.absolute(f'/cwm/img/{tmpl.id}')
        return data

    # ───────────────────────── Armado por página ─────────────────────────
    @api.model
    def build(self, path, title, description, graph=None, image=None, og_type='website'):
        graph = [g for g in (graph or []) if g]
        return {
            'title': title, 'description': description, 'canonical': self.absolute(path),
            'image': self.absolute(image or '/cristal_web_mayorista/static/src/img/og.png'),
            'image_big': not image, 'type': og_type, 'site': T.MARCA,
            'verify': self._shop()._param('google_verificacion', ''),
            'ld': jsonld({'@context': 'https://schema.org', '@graph': graph}) if graph else '',
        }

    @api.model
    def home(self):
        faq = self.faq(T.FAQ_HOME)
        base = self.base_url()
        site = {'@type': 'WebSite', '@id': base + '/#sitio', 'url': base + '/',
                'name': T.MARCA, 'inLanguage': 'es-AR',
                'publisher': {'@id': base + '/' + ORG_ID}}
        seo = self.build('/', T.HOME['title'], T.HOME['description'],
                         [self.ld_business(), site, self.ld_faq(faq)])
        return {'seo': seo, 'faq': faq}

    @api.model
    def section(self, section, cards):
        base = T.SECCIONES.get(section.slug, {})
        title = section.seo_title or base.get('title') or f"{section.name} por mayor"
        if len(title) + len(T.MARCA) + 3 <= 65:
            title += ' | ' + T.MARCA
        desc = section.seo_description or base.get('description') or cut(
            f"{section.name} por mayor en Río Cuarto. {section.subtitle or ''}")
        text = [p.strip() for p in (section.seo_text or '').split('\n') if p.strip()] \
            or base.get('texto') or []
        faq = self.faq(T.FAQ_SECCION.get(section.slug))
        path = f'/seccion/{section.slug}'
        crumbs = [('Inicio', '/'), (section.name, path)]
        seo = self.build(path, title, desc, [
            self.ld_crumbs(crumbs), self.ld_list(cards) if cards else None,
            self.ld_faq(faq) if faq else None])
        return {'seo': seo, 'faq': faq, 'seo_text': text, 'crumbs': crumbs}

    @api.model
    def product(self, tmpl, detail, section):
        meta = self.product_meta(tmpl, detail)
        path = self.product_path(tmpl)
        crumbs = [('Inicio', '/')]
        if section:
            crumbs.append((section.name, f'/seccion/{section.slug}'))
        crumbs.append((detail['name'], path))
        seo = self.build(path, meta['title'], meta['description'],
                         [self.ld_business(), self.ld_product(tmpl, detail), self.ld_crumbs(crumbs)],
                         image=f'/cwm/img/{tmpl.id}' if tmpl.image_128 else None,
                         og_type='product')
        return {'seo': seo, 'crumbs': crumbs, 'alt': self.product_name(tmpl),
                'texts': self.product_texts(tmpl, detail)}

    @api.model
    def page(self, slug):
        data = T.PAGINAS[slug]
        faq = self.faq(T.FAQ_PAGINA.get(slug))
        crumbs = [('Inicio', '/'), (data['menu'], '/' + slug)]
        title = data['title']
        if len(title) + len(T.MARCA) + 3 <= 65:
            title += ' | ' + T.MARCA
        seo = self.build('/' + slug, title, data['description'],
                         [self.ld_business(), self.ld_crumbs(crumbs), self.ld_faq(faq)])
        return {'seo': seo, 'faq': faq, 'crumbs': crumbs, 'h1': data['h1'],
                'facts': self.facts(), 'horario': T.HORARIO_TXT}

    @api.model
    def menu(self):
        return [(d['menu'], '/' + slug) for slug, d in T.PAGINAS.items()]

    # ───────────────────────── Tienda vieja ─────────────────────────
    @api.model
    def old_category_path(self, name):
        """Sección nueva que corresponde a una categoría de la tienda vieja."""
        key = self._plain(name)
        for rx, slug in (
                (r'lavander|ropa|suaviz', 'lavanderia'), (r'pilet|piscin', 'piletas'),
                (r'deterg|desengras|cocina', 'cocina'), (r'papel|bolsa|servillet', 'papel'),
                (r'piso|lavandina|cloro|cera|desinf|bano', 'pisos-y-bano'),
                (r'mano|higiene|perfumer', 'higiene'), (r'aroma|aerosol|auto', 'aromas'),
                (r'balde|trapo|escob|mopa|cabo|accesor|bazar', 'accesorios')):
            if re.search(rx, key) and self.env['cristal.web.seccion'].sudo().by_slug(slug):
                return f'/seccion/{slug}'
        return '/'

    # ───────────────────────── Sitemap y robots ─────────────────────────
    @api.model
    def sitemap(self):
        """[{loc, lastmod, image}] de lo que se puede encontrar en Google (cache 1 hora)."""
        key = self.env.cr.dbname
        hit = self._sitemap_cache.get(key)
        if hit and hit[0] > time.time():
            return hit[1]
        shop = self._shop()
        out = [{'loc': self.absolute('/')}]
        has_offers = bool(shop._active_offers())
        for s in self.env['cristal.web.seccion'].sudo().search([]):
            if s.kind == 'ofertas' and not has_offers:
                continue
            if s.kind != 'ofertas' and not s.templates(limit=1):
                continue
            out.append({'loc': self.absolute(f'/seccion/{s.slug}')})
        out += [{'loc': self.absolute(path)} for _n, path in self.menu()]
        for t in self.env['product.template'].sudo().search(shop._catalog_domain(), order='id'):
            if not any(shop.price(v) > 0 for v in shop._variants(t)):
                continue  # sin precio la ficha no existe
            item = {'loc': self.absolute(self.product_path(t)),
                    'lastmod': t.write_date.strftime('%Y-%m-%d')}
            if t.image_128:
                item['image'] = self.absolute(f'/cwm/img/{t.id}')
            out.append(item)
        self._sitemap_cache[key] = (time.time() + 3600, out)
        return out

    @api.model
    def robots(self, host):
        """Solo el dominio oficial se puede indexar: staging y *.odoo.com, no."""
        base = self.base_url()
        if (host or '').split(':')[0].lower() != urlsplit(base).netloc.lower():
            return "User-agent: *\nDisallow: /\n"
        return ("User-agent: *\n"
                "Disallow: /api/\nDisallow: /w/\nDisallow: /cwm/probar\nDisallow: /cwm/dejar\n"
                "Disallow: /listo/\nDisallow: /web/login\nDisallow: /web/signup\n"
                "Disallow: /my/\nDisallow: /odoo\n"
                "Allow: /\n\n"
                f"Sitemap: {base}/sitemap.xml\n")
