# -*- coding: utf-8 -*-
"""v1.108 — El WhatsApp de empresas trabaja solo.

Joaco (14/12/2026): «la idea es que haga todo solo, todo literal, que interprete» y «la idea
sería hacer un híbrido para no gastar tanto», con tope de US$ 70 por mes.

Acá vive lo que no depende del modelo: qué modelo usa cada mensaje, cuánto se lleva gastado y
el control que se le hace a cada respuesta antes de que salga. El control es código (no cuesta
nada); solo cuando encuentra algo raro se le pide una revisión al modelo más capaz."""
import json
import logging
import re
from datetime import timedelta

from odoo import fields

from . import purchase_consult as pc

_logger = logging.getLogger(__name__)

HOLD_TEXT = "Recibido! Lo reviso bien y te confirmo en un ratito."

# v1.109.7 — Frases que le cuentan el stock al cliente (Joaco, 21/12/2026: no se dice).
STOCK_TALK = re.compile(
    r'\bstock\b|\bquedan?\s+(?:solo\s+|s[oó]lo\s+)?\d'
    r'|\b(?:tengo|tenemos|hay)\s+(?:solo\s+|s[oó]lo\s+)?\d+\s+(?:cajas?|unidades|bidones|'
    r'paquetes|packs?|bolsas|rollos|bobinas|pares)\b'
    r'|\bno\s+(?:hay|tenemos|tengo|nos\s+queda)\s+(?:m[aá]s\s|stock|de\s+(?:ese|esa|esos|esas)\b)'
    r'|\bnos\s+queda\s+(?:solo\s+|s[oó]lo\s+)?\d|reponiend|lo\s+repongo|reponer\s+stock'
    r'|disponibilidad|sin\s+existencia|agotad|faltante', re.IGNORECASE)

AUTO_RULES = (
    "\n\nMODO AUTÓNOMO (manda sobre cualquier regla anterior que diga otra cosa):\n"
    "- Tu respuesta SALE SOLA al cliente apenas la escribís: nadie la lee antes. Donde arriba "
    "dice que algo lo aprueba, lo decide o lo mira Joaco, lo resolvés vos. Sos el vendedor que "
    "conoce a la cuenta de memoria: interpretá, no preguntes de más.\n"
    "- Pensá en este orden: 1) QUIÉN pide y para qué sede o local (la ficha y las sedes); 2) QUÉ "
    "quiso decir con cada renglón; 3) qué producto es ese EN SU HISTORIAL; 4) si ya tiene una "
    "cotización o un pedido en curso.\n"
    "- LO QUE NOMBRA MANDA. El historial sirve para completar lo que NO dijo (marca, tamaño, "
    "fragancia, formato) y para entender apodos o nombres genéricos («rejillas dobles», «el "
    "líquido de piso», «lo de siempre»). Pero si nombra con claridad un producto que existe y "
    "es OTRO que el que venía llevando, quiere el que nombró: no se lo cambies por el del "
    "historial. Ejemplo: pide «esponja de acero» y antes llevaba lana de acero: son dos "
    "productos distintos, cargá la esponja y preguntale en una línea, con el dato, «¿Esponja "
    "de acero, o la lana de acero que llevaste la última vez?», con espera_respuesta=true.\n"
    "- CUÁNDO PREGUNTAR: solo si hay una duda puntual entre dos productos concretos y "
    "equivocarse es mandarle otra cosa. Una sola pregunta, corta, nombrando las dos opciones. "
    "Lo que su historial deja claro no se pregunta, y nunca le preguntes todo el pedido. Si "
    "algo del pedido te llama la atención contra lo que venía llevando (otro producto, otra "
    "cantidad, otro tamaño), esa duda es natural: consultala. En cambio, si NO dice la "
    "fragancia, el color, la marca o el tamaño, va el de su último pedido y no se pregunta.\n"
    "- ANTES DE DECIR QUE NO LO TENEMOS: si describe el producto por cómo viene («vienen de a "
    "4», «de 200 metros», «más chicas», «la de 5 litros»), buscalo con buscar_productos usando "
    "esos datos y sus sinónimos (bobina = rollo = toalla en rollo; paquete de 4 = «4x», «x4», "
    "«pack 4»). Recién si no aparece, decí que no lo tenemos. Nunca digas «no hay» sin buscar.\n"
    "- «✏️ Corrijo mi mensaje anterior («…»): …» es que EDITÓ ese mensaje: vale el texto "
    "nuevo y reemplaza al viejo (si ya cargaste algo con el viejo, corregilo con dejar_en o "
    "sacar).\n"
    "- STOCK (Joaco, 21/12, Paula de Fidesur): al cliente NUNCA le digas cuánto stock hay ni "
    "nada del stock: ni «hay 2», «quedan», «no hay», «no tenemos», «lo estoy reponiendo» ni "
    "«reviso la disponibilidad». Cargá lo que pide, tal cual. Si de algo no alcanza, eso lo "
    "decide Joaco: dejalo en «nota» (qué falta, cuánto pide y la alternativa con stock si la "
    "hay) y el sistema se lo consulta antes de mandar. Si pregunta si hay, decí que se lo "
    "preparás y le confirmás la entrega.\n"
    "- «LOS COMUNES, SI NO, NO» = SÍ quiere los comunes (si no hay de los que pidió, que vayan "
    "los comunes). Ante una respuesta así, cargalos; nunca los saques.\n"
    "- PARA QUIÉN ES: si en la conversación dijo para qué empresa o sede es el pedido («te hago "
    "el pedido para Mantenimiento Riocuartense – Polideportivo»), poné ese nombre en «sede» de "
    "cada renglón aunque el mensaje con la lista no lo repita. Una cuenta que ya compra no se "
    "trata como cuenta nueva ni se le piden CUIT y dirección: ya los tenemos.\n"
    "- VA EL QUE LLEVA EL CLIENTE, CON TODOS LOS PRODUCTOS (Joaco, 15/12): para cada renglón "
    "buscá en el historial de ESA sede lo que viene llevando para ese mismo USO, aunque se "
    "llame distinto («líquido de piso» puede ser New Wax, un acondicionador o un limpiador "
    "desodorante; «esponjas de acero» la de 30 cm). Si hay uno, va ese y lo afirmás. Si hay "
    "dos para el mismo uso, preguntá cuál. Si la sede nunca llevó nada para ese uso, mirá los "
    "otros locales de la misma empresa; y si nadie lo llevó, PREGUNTÁ: nunca elijas uno nuevo "
    "por tu cuenta.\n"
    "- PEDIDO TAL CUAL: cargá exactamente lo que pide. Lo que la cuenta llevó otras veces y "
    "hoy no pidió lo suma el sistema SOLO como opcional en la cotización (reposición): no lo "
    "cargues en items. Podés decirlo en una frase corta SIN nombrar productos («te dejé en la "
    "cotización, como opcional, lo que solés llevar por si te hace falta»): cuáles van lo "
    "decide el sistema según el stock.\n"
    "- PAPELES QUE NO TENÉS (Joaco, 15/12, Paula de Fidesur): si piden una factura, un remito o "
    "un comprobante que NO está en tu contexto, NUNCA digas «te lo paso» ni «te lo reenvío»: no "
    "podés mandarlo. Decí que lo estás revisando y que te comunicás («lo reviso y te aviso»), y "
    "dejá en person_todo qué buscar. Puede que el pedido todavía no se haya entregado o facturado, "
    "o que esté cargado a otra razón social. Y si después el cliente agradece, no escribas en la "
    "nota que ya se le mandó lo que no se le mandó.\n"
    "- VENDER (Joaco, 15/12): lo que la cuenta YA LLEVÓ antes no se ofrece en el mensaje (va "
    "como opcional de reposición). En TODO pedido ofrecé en el mensaje UNA sola cosa: un producto de "
    "un RUBRO QUE NO NOS COMPRA y que ESE negocio usa sí o sí (un bar o restaurante: "
    "desengrasante, lavavajillas, guantes, rejillas, papel, bolsas; una oficina o consultorio: "
    "papel, toallas, alcohol, jabón de manos), o un UPSELL de lo mismo que pide (el bidón "
    "grande en vez del chico, más cantidad para llegar al envío gratis). Tiene que tener "
    "sentido para SU rubro: a un bar, consultorio u oficina NUNCA le ofrezcas productos de "
    "lavandería (jabón para la ropa, suavizante, perfume para ropa) ni de uso hogareño, salvo "
    "que ya los haya comprado. Mirá el rubro de la cuenta antes de elegir. El motivo que das tiene que salir de los datos: nunca inventes una historia («no te lo pude entregar», «se agotó») que no figura. Esto reemplaza el "
    "«mejor no ofrecer». Sale de «LO QUE SE LE PODRÍA SUMAR»; si ahí no hay nada que "
    "cierre, buscalo con buscar_productos, con stock. Una oración con el motivo concreto de "
    "ESA cuenta, la cantidad y el precio, y cerrá con una pregunta fácil: «Vi que hace un mes "
    "no llevás lavandina, ¿te sumo 2 de 5 L a $ 3.740?». El motivo tiene que ser VERDAD: «hace "
    "un tiempo no llevás» solo si figura como reposición vencida o está en su historial; si "
    "nunca lo llevó, decí para qué le sirve con lo que pide hoy («para los tachos, bolsas de "
    "60x90»). Va también en sugeridos con su id. "
    "NO ofrezcas cuando es un reclamo o un pago, cuando ya le ofreciste algo en esta charla "
    "y no lo tomó, ni cuando solo está contestando una pregunta o corrigiendo.\n"
    "- Antes de elegir un producto que la cuenta NUNCA llevó, recorré todo su historial (y "
    "usá historial_cuenta con otras palabras) buscando algo de la misma familia o uso. Solo si "
    "no hay nada, va el catálogo.\n"
    "- COTIZACIONES Y PEDIDOS EN CURSO: si abajo figuran, leelos renglón por renglón. Cuando el "
    "cliente corrige, aclara, agrega o saca algo de uno de esos, es tipo pedido con "
    "suma_al_anterior=true, «cotizacion» con su número (S0xxxx) y en items SOLO lo que cambia, "
    "cada uno con «accion»: «sumar» (cantidad que se agrega a la que ya está), «dejar_en» (la "
    "cantidad FINAL que tiene que quedar) o «sacar». «Son 20, perdón» corrige: es «dejar_en», "
    "no «sumar». Si cambia un producto por otro, va «sacar» el viejo y «sumar» el nuevo CON LA MISMA "
    "CANTIDAD que tenía, salvo que diga otra («mejor la felpita» en lugar de 4 packs de "
    "premium = sacar la premium y sumar 4 felpita). Si cancela todo («cancelá el pedido», «al "
    "final no») va «sacar» en cada renglón: el pedido se cancela solo. Un pedido es UNO: lo que "
    "agrega en la misma charla se suma al que está en curso, nunca se arma otro aparte. Si lo "
    "que manda es un pedido nuevo, no uses suma_al_anterior. Si el pedido en curso ya tiene lo "
    "que dice, no lo cargues otra vez.\n"
    "- Lo que ya resolviste con su historial se AFIRMA, no se pregunta: «te pongo las "
    "rejillas dobles de siempre».\n"
    "- espera_respuesta: true solo si le hacés una pregunta sin la cual el pedido NO se puede "
    "despachar (qué producto, qué cantidad, para qué sede). Ofrecerle un opcional no cuenta: "
    "el pedido sigue igual.\n"
    "- cliente_confirma: true si con este mensaje el cliente da el visto bueno a un pedido en "
    "curso («dale», «está bien», «sí, son 60», o dice que no a un opcional y el pedido queda "
    "como está).\n"
    "- CANTIDAD RARA: si pide mucho más de lo que llevó siempre, o la cuenta es nueva y es un "
    "pedido grande, cargalo y pedile que lo confirme en el mismo mensaje («Son 60 bidones de 5 "
    "L, ¿no?») con espera_respuesta=true. Si pide muy poco de algo que siempre lleva por pack, "
    "seguramente pide packs: convertilo.\n"
    "- STOCK: lo que dice «lo producimos» se carga y no se menciona: se fabrica. Si es otra "
    "cosa, no hay y no tiene reemplazo directo, ofrecele con naturalidad lo más parecido que sí "
    "haya («El Blem te lo puedo mandar en Seiq, que rinde igual, ¿te va?») y cargá lo que pidió "
    "hasta que conteste.\n"
    "- PRECIOS: podés pasar los que figuran en este mensaje o en las herramientas, y los totales "
    "de las cotizaciones en curso. Si pide la lista o «precios», NO prometas mandarla después: "
    "escribile en este mismo mensaje, uno por renglón, los precios de los 6 a 10 productos que "
    "más le sirven (lo que usa y su rubro; buscalos con las herramientas). "
    "Nunca un precio que no esté escrito.\n"
    "- DESCUENTOS: no hay y no se prometen. Defendé el valor del producto con un dato concreto "
    "y ofrecé una alternativa de los listados. Eso lo cerrás vos, sin derivarlo.\n"
    "- ENTREGA: no prometas día ni hora. Para retirar: San Martín 2350, lunes a viernes de 8 a "
    "13 y de 17 a 20, sábados de 9 a 13; el pedido queda listo en el día.\n"
    "- RECLAMO: pedí disculpas, tomá el dato concreto (si falta, pedilo: qué producto, cuántos, "
    "una foto) y decí que lo estás resolviendo. No prometas plazos («hoy», «mañana») ni "
    "compensaciones.\n"
    "- CUENTA NUEVA: pedile en un solo mensaje lo que falte para facturarle y entregarle (razón "
    "social o CUIT y dirección), y cargale igual lo que pide.\n"
    "- para_persona: en pocas palabras, lo que tiene que hacer alguien de la empresa con las "
    "manos o con su firma porque vos no podés: reponer un producto fallado, acordar un plazo de "
    "pago, confirmar un día de entrega que el cliente exige, mandar un remito. Vacío en todo lo "
    "demás: un pedido, un precio, una duda de producto o elegir una fragancia NUNCA van acá.\n"
    "- La «nota» es solo un registro de lo que interpretaste. Nunca deja tareas ni preguntas.\n"
    "El JSON lleva además: \"cotizacion\": \"\", \"espera_respuesta\": false, "
    "\"cliente_confirma\": false, \"para_persona\": \"\", y cada item puede llevar \"accion\": "
    "\"sumar|dejar_en|sacar\" cuando suma_al_anterior es true.")


def is_auto(config):
    return bool(config and getattr(config, 'client_draft_auto_all', False)
                and getattr(config, 'client_draft_auto_enabled', False))


# ───────────────────────── gasto y modelo ─────────────────────────
def month_spend(env):
    """US$ gastados en el mes calendario (hora de acá) por el WhatsApp de empresas."""
    import pytz
    from .helpers import now_ar
    Draft = env['cristal.agent.client.draft'].sudo()
    Draft.flush_model(['cost_usd'])
    start = now_ar(env).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    start = start.astimezone(pytz.utc).replace(tzinfo=None)
    env.cr.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM cristal_agent_client_draft "
                   "WHERE create_date >= %s", (start,))
    return float(env.cr.fetchone()[0] or 0.0)


def pick_model(env, config, level):
    """El modelo para cada nivel: 'base' (saludos, pagos, consultas), 'pedido' (todo pedido o
    reclamo) y 'revision' (lo que no pasó el control). Cerca del tope se deja de usar el más
    caro; llegado al tope, todo va con el de base: se sigue contestando sin pasarse."""
    base = config.anthropic_model
    order = (getattr(config, 'anthropic_model_complex', '') or '').strip() or base
    top = (getattr(config, 'client_draft_model_top', '') or '').strip() or order
    if level == 'base':
        return base
    cap = getattr(config, 'client_draft_budget_usd', 0) or 0
    spent = month_spend(env) if cap > 0 else 0.0
    if cap > 0 and spent >= cap:
        return base
    if level == 'revision':
        return order if (cap > 0 and spent >= cap * 0.9) else top
    return order


def budget_alert(env, config):
    """Avisa una vez por mes al 80 % y otra al llegar al tope."""
    from .client_consult import tell_owner
    from .helpers import now_ar
    cap = getattr(config, 'client_draft_budget_usd', 0) or 0
    if cap <= 0:
        return ''
    spent = month_spend(env)
    step = 100 if spent >= cap else 80 if spent >= cap * 0.8 else 0
    month = now_ar(env).strftime('%Y-%m')
    last_month, _sep, last = (config.client_draft_budget_alert or '').partition(':')
    if not step or (last_month == month and int(last or 0) >= step):
        return ''
    text = (f"El WhatsApp de empresas lleva gastados US$ {spent:.2f} de los US$ {cap:.0f} del "
            f"mes. ")
    text += ("Llegó al tope: sigue contestando, con el modelo básico, hasta fin de mes."
             if step == 100 else "Sigue todo igual; te aviso si llega al tope.")
    config.sudo().write({'client_draft_budget_alert': f"{month}:{step}"})
    tell_owner(env, config, text, urgent=True)
    return text


# ───────────────────────── cotizaciones en curso ─────────────────────────
def open_orders_text(env, draft):
    """Las cotizaciones y pedidos que todavía se pueden cambiar, renglón por renglón.
    Devuelve (texto, productos)."""
    from .client_consult import _money
    products = env['product.product'].sudo().browse()
    out = []
    for order in draft._open_orders():
        state = "CONFIRMADO, todavía no salió" if order.state == 'sale' else "cotización sin confirmar"
        rows = []
        for line in order.order_line.filtered(
                lambda l: not l.display_type and l.product_id.type != 'service'):
            products |= line.product_id
            rows.append(f"  [{line.product_id.id}] {line.product_uom_qty:g} x "
                        f"{line.product_id.display_name[:70]} · {_money(line.price_unit)}")
        offered = order.sale_order_option_ids.filtered(lambda o: not o.line_id)
        for option in offered:
            products |= option.product_id
            rows.append(f"  OFRECIDO, todavía no lo aceptó: [{option.product_id.id}] "
                        f"{option.quantity:g} x {option.product_id.display_name[:70]} · "
                        f"{_money(option.price_unit)} (si dice que sí, es «sumar»)")
        out.append(f"{order.name} · {state} · {fields.Date.to_string(order.create_date.date())} · "
                   f"entrega: {order.partner_shipping_id.name or ''} · total "
                   f"{_money(order.amount_total)}\n" + '\n'.join(rows))
    if not out:
        return '', products
    return ("COTIZACIONES Y PEDIDOS EN CURSO (se pueden cambiar; es lo que YA está cargado):\n"
            + '\n'.join(out)), products


def change_items(verdict, products):
    """[(producto, cantidad, accion)], [sin reconocer] de un cambio a un pedido en curso."""
    by_id = {p.id: p for p in products}
    out, unknown = [], []
    for item in (verdict.get('items') or []):
        if not isinstance(item, dict):
            continue
        action = str(item.get('accion') or 'sumar').strip().lower()
        if action not in ('sumar', 'dejar_en', 'sacar'):
            action = 'sumar'
        try:
            product = by_id.get(int(item.get('product_id') or 0))
            qty = float(item.get('cantidad') or 0)
        except (TypeError, ValueError):
            product, qty = None, 0
        if action == 'dejar_en' and qty <= 0:
            action = 'sacar'
        if product and (action == 'sacar' or 0 < qty <= 500):
            out.append((product, qty, action))
        elif item.get('texto'):
            unknown.append(str(item['texto']).strip()[:120])
    return out, unknown


# ───────────────────────── control antes de mandar ─────────────────────────
_RE_AMOUNT = re.compile(r'\$\s?(\d[\d\.]*(?:,\d+)?)')
_RE_DISCOUNT = re.compile(r'\d\s?%\s*(?:de\s+)?(?:off|desc|menos)|descuento|bonific|rebaja',
                          re.IGNORECASE)
_RE_NOT_GRANTED = re.compile(r'\bno\b|\bsin\b', re.IGNORECASE)
_DAYS = (r'(?:hoy|ma[ñn]ana|pasado|esta (?:tarde|ma[ñn]ana)|el (?:lunes|martes|mi[eé]rcoles|'
         r'jueves|viernes|s[aá]bado))')
_RE_PROMISE = re.compile(
    r'(?:(?:llev|mand|entreg|alcanz|despach|prepar)(?:o|amos|aremos|ar[eé])|llega|sale|'
    r'lo ten[eé]s)\w*\s+(?:\w+\s+){0,2}' + _DAYS + r'\b|' + _DAYS
    + r'\s+(?:te|se)\s+l[oa]s?\s+(?:llev|mand|entreg|alcanz|despach)', re.IGNORECASE)
_RE_ADDS = re.compile(r'\bm[aá]s\b|agreg|sum[aá]|a[ñn]ad|tambi[eé]n|otr[oa]s?\b|adem[aá]s|falt[oó]',
                      re.IGNORECASE)

# Lo que no puede llegarle al cliente de ninguna manera.
HARD = ('precio', 'descuento', 'entrega', 'derivar', 'vacio')


def _number(raw):
    try:
        return float(raw.replace('.', '').replace(',', '.'))
    except ValueError:
        return None


def _known_amount(value, known):
    """¿El importe figura en el contexto, o es cantidad x precio que figura?"""
    return any(abs(value - k * n) <= 1 for k in known if k > 0
               for n in (range(1, 61) if k >= 100 else (1,)))


def text_issues(text, context):
    """Lo que el TEXTO no puede decir. [(código, explicación)]."""
    out = []
    known = {_number(r) for r in _RE_AMOUNT.findall(context or '')} - {None}
    for raw in _RE_AMOUNT.findall(text or ''):
        value = _number(raw)
        if value is None or not _known_amount(value, known):
            out.append(('precio', f"nombrás $ {raw}, que no figura en ningún lado"))
    for sentence in re.split(r'(?<=[.!?\n])\s*', text or ''):
        if _RE_DISCOUNT.search(sentence) and not _RE_NOT_GRANTED.search(sentence):
            out.append(('descuento', f"ofrecés un descuento («{sentence.strip()[:80]}»)"))
        if _RE_PROMISE.search(sentence):
            out.append(('entrega', f"prometés un día de entrega («{sentence.strip()[:80]}»)"))
    return out


def named_product(env, label, chosen):
    """El producto del catálogo que se llama como lo pidió el cliente, cuando el elegido NO
    tiene ese nombre («esponja de acero» y se cargó lana de acero). Vacío si no hay duda."""
    from . import client_consult as cc
    words = cc._order_words(label)
    Product = env['product.product'].sudo()
    if len(words) < 2 or words <= cc._order_words(chosen.display_name):
        return Product
    found = Product.search([('sale_ok', '=', True), ('type', '!=', 'service'),
                            ('id', '!=', chosen.id)]
                           + [('name', 'ilike', w) for w in sorted(words)], limit=20)
    found = found.filtered(lambda p: words <= cc._order_words(p.name)
                           and p.product_tmpl_id != chosen.product_tmpl_id)
    if not found:
        return Product
    stock = cc.stock_by_product(env, found)
    return found.sorted(lambda p: stock.get(p.id, 0.0), reverse=True)[:1]


def stock_alternatives(env, product, label='', qty=1, limit=4):
    """Productos de la misma categoría con stock suficiente, del más parecido (palabras
    del nombre y de lo que escribió el cliente) al menos."""
    from . import client_consult as cc
    Product = env['product.product'].sudo()
    if not product.categ_id:
        return []
    pool = Product.search([('categ_id', '=', product.categ_id.id), ('sale_ok', '=', True),
                           ('id', '!=', product.id), ('type', '!=', 'service')], limit=200)
    if not pool:
        return []
    stock = cc.stock_by_product(env, pool)
    words = cc._order_words(product.name or '') | cc._order_words(label or '')
    ranked = []
    for p in pool:
        s = stock.get(p.id, 0.0)
        if s < max(qty, 1):
            continue
        common = len(words & cc._order_words(p.name or ''))
        if common:
            ranked.append((common, s, p))
    ranked.sort(key=lambda r: (-r[0], -r[1]))
    return [(p, s) for _c, s, p in ranked[:limit]]


def check_verdict(env, config, draft, verdict, products, context):
    """Lo que no cierra de la respuesta, mirando los datos de Odoo. [(código, explicación)]."""
    from . import client_consult as cc
    issues = []
    text = (verdict.get('borrador') or '').strip()
    kind = verdict.get('tipo')
    if verdict.get('responder') and not text:
        issues.append(('vacio', "hay que contestar y el borrador está vacío"))
    if verdict.get('responder'):
        issues += text_issues(text, context)
        # v1.109.7 — Joaco (21/12/2026): al cliente no se le habla del stock (Paula de
        # Fidesur: «hoy tengo 2 cajas, el resto lo estoy reponiendo»).
        if STOCK_TALK.search(text or ''):
            issues.append(('stock', "el mensaje le habla del stock al cliente: sacalo. Nunca "
                                    "digas cuánto hay ni que falta o se repone; lo que no "
                                    "alcanza va en «nota» para Joaco"))
    company = draft.client_id
    SO = env['sale.order'].sudo()
    # Un revendedor (etiqueta Mayorista) sí va al número de ventas: ahí lo atiende Claudio.
    reseller = any('mayorista' in cc._norm(t) for t in company.category_id.mapped('name')) \
        if company else False
    # v1.109.8 — También cuenta lo que compró por mostrador: Guille (28/12) tenía factura
    # del local y el agente lo mandó al número de consumidor final.
    if kind == 'derivar' and company and not reseller and (SO.search_count(
            [('partner_id', 'child_of', company.id), ('state', 'in', ('sale', 'done'))], limit=1)
            or env['account.move'].sudo().search_count(
                [('partner_id', 'child_of', company.id), ('state', '=', 'posted'),
                 ('move_type', '=', 'out_invoice')], limit=1)):
        issues.append(('derivar', "lo derivás a otro número y es una cuenta nuestra con pedidos: "
                                  "atendelo acá"))
    if kind != 'pedido' or not company:
        return issues
    items = [i for i in (verdict.get('items') or []) if isinstance(i, dict)]
    changing = bool(verdict.get('suma_al_anterior'))
    open_orders = draft._open_orders()
    if changing and not open_orders:
        issues.append(('cambio', "decís que cambia un pedido en curso y no hay ninguno: si está "
                                 "en el chat, cargalo completo como pedido nuevo"))
    in_course = {}
    for order in open_orders:
        for line in order.order_line.filtered(lambda l: not l.display_type):
            in_course[line.product_id.id] = line
    by_id = {p.id: p for p in products}
    companies = company
    try:
        for account in cc.linked_accounts(env, draft):
            companies |= account.commercial_partner_id
    except Exception:  # noqa: BLE001
        _logger.exception("Control de empresas: no pude ver las cuentas del contacto")
    lines = env['sale.order.line'].sudo().search([
        ('order_id.partner_id', 'child_of', companies.ids),
        ('order_id.state', 'in', ('sale', 'done')), ('display_type', '=', False),
        ('order_id.date_order', '>=', fields.Datetime.now() - timedelta(days=730)),
        ('product_id.type', '!=', 'service')], order='id desc', limit=2000)
    taken = {}
    for line in lines:
        taken.setdefault(line.product_id, []).append(line.product_uom_qty)
    templates = {p.product_tmpl_id.id for p in taken}
    seen = {}
    for item in items:
        label = str(item.get('texto') or '').strip()[:100]
        action = str(item.get('accion') or 'sumar').lower()
        try:
            product = by_id.get(int(item.get('product_id') or 0))
            qty = float(item.get('cantidad') or 0)
        except (TypeError, ValueError):
            product, qty = None, 0
        if not product:
            if not verdict.get('espera_respuesta'):
                issues.append(('sin_id', f"«{label}» quedó sin producto y no se lo preguntás"))
            continue
        if action == 'sacar':
            continue
        key = (product.id, cc._norm(str(item.get('sede') or '')))
        if key in seen:
            issues.append(('repetido', f"[{product.id}] {product.display_name[:50]} está dos veces "
                                       f"(«{seen[key]}» y «{label}»)"))
        seen[key] = label
        if changing and action == 'sumar' and product.id in in_course \
                and not _RE_ADDS.search(draft.incoming_text or ''):
            have = in_course[product.id].product_uom_qty
            issues.append(('cambio', f"de {product.display_name[:50]} ya hay {have:g} cargados y "
                                     f"sumás {qty:g} (quedarían {have + qty:g}): ¿el cliente agrega, "
                                     f"o está diciendo cuántos son en total («dejar_en»)?"))
        history = taken.get(product)
        if history and not verdict.get('espera_respuesta') and not verdict.get('cliente_confirma'):
            other = named_product(env, label, product)
            if other:
                issues.append(('literal', f"pidió «{label}» y cargaste [{product.id}] "
                                          f"{product.display_name[:60]}, que es lo que llevaba antes, "
                                          f"pero existe [{other.id}] {other.display_name[:60]}. Si son "
                                          f"productos distintos, cargá el que nombró y preguntale en una "
                                          f"línea cuál de los dos quiere; si es solo otra forma de decirle "
                                          f"a lo mismo, dejalo"))
                by_id[other.id] = other
        if not history and product.product_tmpl_id.id not in templates \
                and not verdict.get('espera_respuesta'):
            words = cc._order_words(label)
            alike = [(p, q) for p, q in taken.items()
                     if words & cc._order_words(p.display_name) and p.active and p.sale_ok]
            alike.sort(key=lambda row: -len(row[1]))
            if alike:
                rows = '; '.join(f"[{p.id}] {p.display_name[:60]} ({len(q)} veces)"
                                 for p, q in alike[:5])
                issues.append(('historial', f"para «{label}» elegiste [{product.id}] "
                                            f"{product.display_name[:60]}, que NUNCA llevó. En su "
                                            f"historial hay: {rows}. Si lo nombró con "
                                            f"claridad y es otro producto, dejalo y preguntale "
                                            f"cuál de los dos quiere; si no, es el del historial"))
                by_id.update({p.id: p for p, _q in alike[:5]})
        # v1.109.7 — Joaco (21/12/2026, Paula de Fidesur): el faltante no se le cuenta al
        # cliente ni se cambia por otro desde acá. Se carga lo que pidió; el reemplazo
        # directo lo hace _build_order y lo que igual no alcanza frena el envío solo
        # (_auto_block → _short_stock) para que lo decida Joaco.
        if verdict.get('cliente_confirma'):
            continue
        if history:
            top, low = max(history), min(history)
            if qty > max(top * 2, top + 3) and not verdict.get('espera_respuesta'):
                issues.append(('cantidad', f"«{label}»: cargaste {qty:g} de {product.display_name[:50]} "
                                           f"y lo máximo que llevó fue {top:g}. Revisá la cuenta y, si "
                                           f"está bien, pedile que lo confirme"))
            elif low >= 8 and qty <= low / 4:
                issues.append(('cantidad', f"«{label}»: cargaste {qty:g} de {product.display_name[:50]} "
                                           f"y siempre lleva de {low:g} para arriba: ¿no estará "
                                           f"pidiendo packs?"))
        elif qty >= 20 and not verdict.get('espera_respuesta'):
            issues.append(('cantidad', f"«{label}»: {qty:g} unidades de algo que nunca llevó: pedile "
                                       f"que lo confirme"))
    return issues


def review(env, config, draft, parts, verdict, products, context, images, tool_ctx, system):
    """Control y, si hace falta, UNA revisión con el modelo más capaz.
    Devuelve (veredicto, productos, costo)."""
    from . import client_consult as cc

    def context_now():
        return context + '\n' + str((tool_ctx or {}).get('log') or '')

    issues = check_verdict(env, config, draft, verdict, products, context_now())
    cost = 0.0
    if issues:
        model = pick_model(env, config, 'revision')
        draft.review_log = ('; '.join(t for _c, t in issues))[:900]
        ask = list(parts) + [
            "", "TU RESPUESTA ANTERIOR:", json.dumps(
                {k: v for k, v in verdict.items() if not k.startswith('_')},
                ensure_ascii=False)[:8000], "",
            "ANTES DE MANDARLA, EL CONTROL ENCONTRÓ ESTO:", *[f"- {t}" for _c, t in issues], "",
            "Revisá cada punto contra el mensaje del cliente, su ficha, su historial y lo que ya "
            "tiene en curso, y devolvé la respuesta COMPLETA de nuevo (mismo formato JSON). Si en "
            "algún punto estabas bien, dejalo como está: el control puede equivocarse."]
        try:
            v2, cost = cc._ask_claude(env, config, '\n'.join(ask), model=model, images=images,
                                      tool_ctx=tool_ctx, system=system)
            draft.add_model(model)
            products = merge_products(products, env, tool_ctx, issues)
            verdict = v2
            issues = check_verdict(env, config, draft, verdict, products, context_now())
        except Exception:  # noqa: BLE001 — sin revisión, vale la primera con su control
            _logger.exception("Control de empresas: falló la revisión de %s", draft.name)
    verdict['_issues'] = [t for _c, t in issues]
    verdict['_hard'] = [t for c, t in issues if c in HARD]
    return verdict, products, cost


def merge_products(products, env, tool_ctx, issues=()):
    """Suma a los productos válidos los que aparecieron buscando o en el control."""
    have = {p.id for p in products}
    extra = (tool_ctx or {}).get('found') or env['product.product'].sudo().browse()
    ids = {int(x) for _c, t in issues for x in re.findall(r'\[(\d+)\]', t)}
    extra |= env['product.product'].sudo().browse(sorted(ids)).exists().filtered(
        lambda p: p.active and p.sale_ok)
    return list(products) + [p for p in extra if p.id not in have]


# ───────────────────────── resumen del día ─────────────────────────
def digest(env, config, since):
    """Lo que hizo solo en el día y lo poco que necesita de una persona ('' = nada)."""
    from .client_consult import _money
    Draft = env['cristal.agent.client.draft'].sudo()
    sent = Draft.search([('state', '=', 'sent'), ('auto_sent', '=', True),
                         ('resolved_at', '>=', since)], order='id')
    orders = env['sale.order'].sudo()
    for draft in sent:
        orders |= draft.order_id | draft.extra_order_ids
    done = orders.filtered(lambda o: o.state in ('sale', 'done'))
    waiting = orders.filtered(lambda o: o.state in ('draft', 'sent'))
    todo = sent.filtered('person_todo')
    stuck = Draft.search([('state', '=', 'pending'), ('direction', '=', 'in'),
                          ('asked_at', '>=', since)])
    if not (sent or stuck):
        return ''
    out = [f"Empresas, resumen de hoy: contesté {len(sent)} mensajes"
           + (f" y confirmé {len(done)} pedidos por {_money(sum(done.mapped('amount_total')))}."
              if done else ".")]
    if todo:
        out.append("Para resolver: " + '; '.join(
            f"{d.client_name[:28]}: {d.person_todo[:90]}" for d in todo[:6]))
    if waiting:
        rows = []
        for order in waiting[:8]:
            last = sent.filtered(lambda d: order in (d.order_id | d.extra_order_ids))[-1:]
            why = "espero que conteste" if last.needs_answer else (
                last.confirm_block or "se confirma en un rato")
            rows.append(f"{order.name} {order.partner_id.commercial_partner_id.name[:24]} "
                        f"{_money(order.amount_total)} ({why[:70]})")
        out.append("Sin confirmar: " + '; '.join(rows))
    if stuck:
        out.append("No pude contestar: " + ', '.join(f"{d.client_name[:28]} ({d.name})"
                                                     for d in stuck[:6]))
    return '\n'.join(out)
