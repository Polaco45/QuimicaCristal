# -*- coding: utf-8 -*-
"""Secciones de la tienda (las "góndolas" de la portada).

Cada sección junta productos del catálogo mayorista (is_mayorista_catalog) por categoría
interna, más los que se agreguen a mano. Dos secciones son especiales: "bidones" (todo lo
que se vende en bidón de 20 L) y "ofertas" (las promos vigentes de Claudio)."""
from odoo import api, fields, models


class CristalWebSeccion(models.Model):
    _name = 'cristal.web.seccion'
    _description = 'Sección de la web Cristal Mayorista'
    _order = 'sequence, id'

    name = fields.Char("Nombre", required=True, translate=False)
    slug = fields.Char("Dirección", required=True, help="Lo que va en /seccion/<dirección>.")
    subtitle = fields.Char("Bajada", help="Una línea corta debajo del nombre.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    kind = fields.Selection([
        ('categorias', 'Por categorías'),
        ('bidones', 'Todos los bidones de 20 L'),
        ('ofertas', 'Combos y ofertas vigentes'),
    ], string="Tipo", default='categorias', required=True)
    icon = fields.Selection([
        ('bidon', 'Bidón'), ('botella', 'Botella'), ('rollo', 'Rollo de papel'),
        ('aerosol', 'Aerosol'), ('trio', 'Combo'), ('balde', 'Balde'),
        ('escoba', 'Escoba'), ('pileta', 'Pileta'), ('manos', 'Manos'), ('ropa', 'Ropa'),
    ], string="Dibujo", default='botella', required=True)
    tint = fields.Char("Color", default='#E8F0FE', help="Color de fondo de la tarjeta (hex).")
    categ_ids = fields.Many2many('product.category', string="Categorías",
                                 help="Se incluyen también sus subcategorías.")
    template_ids = fields.Many2many('product.template', string="Productos sumados a mano")
    seo_title = fields.Char("Título en Google",
                            help="Vacío = se usa el texto de base. Ideal: hasta 60 letras.")
    seo_description = fields.Char("Descripción en Google",
                                  help="Vacío = se usa el texto de base. Ideal: hasta 155 letras.")
    seo_text = fields.Text("Texto al pie de la sección",
                           help="Vacío = se usa el texto de base. Cada renglón es un párrafo.")

    _sql_constraints = [('slug_uniq', 'unique(slug)', 'La dirección de la sección ya existe.')]

    def _product_domain(self):
        self.ensure_one()
        Shop = self.env['cristal.web.shop']
        base = Shop._catalog_domain()
        if self.kind == 'bidones':
            return base + [('name', 'ilike', 'x 20 l')]
        if self.kind == 'ofertas':
            return [('id', '=', 0)]
        leaves = []
        if self.categ_ids:
            leaves.append([('categ_id', 'child_of', self.categ_ids.ids)])
        if self.template_ids:
            leaves.append([('id', 'in', self.template_ids.ids)])
        if not leaves:
            return [('id', '=', 0)]
        dom = leaves[0] if len(leaves) == 1 else ['|'] + leaves[0] + leaves[1]
        return base + dom

    def templates(self, limit=None):
        self.ensure_one()
        return self.env['product.template'].sudo().search(
            self._product_domain(), order='mayorista_priority desc, name asc', limit=limit)

    @api.model
    def by_slug(self, slug):
        return self.sudo().search([('slug', '=', slug)], limit=1)
