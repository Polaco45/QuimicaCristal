# -*- coding: utf-8 -*-
"""Ficha completa del cliente: nombre y apellido + email (v1.109.0).

Joaco (16/12/2026): "la idea es que a los clientes les pida un nombre completo y un email
para poder completar la ficha, no puede ser que haya uno que se llame javierelcomerciante,
otro m.birolo. O sea hace falta fuerza".

Antes la ficha quedaba con el nombre de perfil de WhatsApp ("javierelcomerciante",
"M. Birolo", "Maria 🎀", "Martins..") y el 86 % de los mayoristas no tenía email.

- create_sale_order cotiza igual y avisa qué falta (v1.109.2: "que no demore ventas").
- confirm_order NO confirma sin nombre y apellido + email (salvo que el cliente diga dos veces que no tiene).
- Empresas (contacto de una empresa): el nombre de la empresa alcanza; se pide el email.
"""
import re

_EMAIL_RE = re.compile(r'^[^@\s,;<>]+@[^@\s,;<>]+\.[a-z]{2,}$', re.I)
_WORD_RE = re.compile(r"[a-záéíóúñü]{2,}", re.I)
# Palabras que no son ni nombre ni apellido.
_NOT_NAMES = {'cliente', 'clienta', 'comerciante', 'mayorista', 'whatsapp', 'wpp', 'local',
              'negocio', 'kiosco', 'almacen', 'almacén', 'despensa', 'sin', 'nombre', 'zz'}


def valid_email(email):
    return bool(email and _EMAIL_RE.match(email.strip()))


def _is_company(partner):
    cp = partner.commercial_partner_id
    return bool(cp and cp.is_company)


def name_problem(name):
    """None si parece 'Nombre Apellido'; si no, el motivo en castellano."""
    name = (name or '').strip()
    if not name:
        return "no tiene nombre"
    if re.search(r'\d', name):
        return f"el nombre '{name}' tiene números"
    if re.search(r'[@_]|https?:', name):
        return f"'{name}' es un usuario, no un nombre"
    plain = re.sub(r"[^\w\s.,'´`\-]", ' ', name)  # emojis y símbolos afuera
    words = [w for w in re.split(r'[\s,]+', plain)
             if _WORD_RE.fullmatch(re.sub(r"[.'´`\-]", '', w) or '')
             and re.sub(r'[^a-záéíóúñü]', '', w.lower()) not in _NOT_NAMES]
    if len(words) < 2:
        return f"'{name}' no es nombre y apellido"
    return None


def identity_problems(partner, need_name=True, need_email=True):
    """Lista de faltantes de la ficha. Vacía si está completa."""
    problems = []
    if not partner:
        return problems
    if partner.env.context.get('cristal_skip_identity'):  # autotest (casos viejos)
        return problems
    if 'cristal_customer_type' in partner._fields and partner.cristal_customer_type == 'cf':
        return problems  # consumidor final: va a la web / el local
    if need_name and not _is_company(partner):
        prob = name_problem(partner.name)
        if prob:
            problems.append(f"falta el NOMBRE Y APELLIDO del cliente ({prob})")
    if need_email:
        emails = [partner.email, partner.commercial_partner_id.email]
        if not any(valid_email(e) for e in emails):
            problems.append("falta el EMAIL del cliente")
    return problems


def identity_guidance(problems):
    want = []
    if any('NOMBRE' in p for p in problems):
        want.append("nombre y apellido")
    if any('EMAIL' in p for p in problems):
        want.append("un email")
    what = ' y '.join(want)
    return (
        f"Pedile al cliente {what} para completar su ficha: es OBLIGATORIO para confirmar (la factura sale a su nombre y por mail le llega el comprobante). Ej: \"Para dejarle "
        f"la ficha completa, ¿me pasa {what}?\". Guardalo con update_partner(name='Nombre "
        f"Apellido', email=...) y volvé a llamar esta tool. NO uses el nombre de perfil de "
        f"WhatsApp ni inventes datos.")
