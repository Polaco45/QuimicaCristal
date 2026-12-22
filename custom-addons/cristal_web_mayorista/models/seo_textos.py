# -*- coding: utf-8 -*-
"""Textos para Google de la web Cristal Mayorista.

Son los textos de base: lo que se escriba a mano en Odoo (Sitio web → Web Cristal
Mayorista → Secciones / Textos de productos) siempre gana.

Reglas para tocar este archivo:
- Solo datos confirmados en la base de conocimiento de Claudio. Nada de diluciones,
  rendimientos ni certificaciones que no estén ahí.
- Los montos (envío, mínimo, bidón) NO van escritos: se piden con {llaves} y salen de Odoo."""
import re

MARCA = 'Cristal Mayorista'

# Horario oficial (base de conocimiento 89). (días schema.org, abre, cierra)
HORARIOS = [
    (['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday'], '08:00', '13:00'),
    (['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday'], '17:00', '20:00'),
    (['Saturday'], '09:00', '13:00'),
]
HORARIO_TXT = "Lunes a viernes de 8 a 13 y de 17 a 20. Sábados de 9 a 13."

HOME = {
    'title': "Productos de limpieza por mayor en Río Cuarto | Cristal Mayorista",
    'description': "Fábrica de productos de limpieza en Río Cuarto. Bidones de 20 litros a "
                   "precio mayorista: detergente, lavandina, jabón y suavizante. "
                   "Pedí online.",
}

# slug de la sección → title, description, texto (párrafos)
SECCIONES = {
    'bidones': {
        'title': "Bidones de 20 litros de productos de limpieza por mayor",
        'description': "Detergente, lavandina, jabón líquido, suavizante y desengrasante en "
                       "bidón de 20 litros, directo de fábrica en Río Cuarto. Precio mayorista "
                       "a la vista.",
        'texto': [
            "Estos son los productos de limpieza que vendemos por mayor en bidón cerrado de "
            "20 litros: detergentes, lavandinas, jabones líquidos para ropa, suavizantes, "
            "desengrasantes, limpiadores para pisos, ceras y jabón para manos.",
            "Los compran revendedores que fraccionan, lavaderos, comercios gastronómicos, "
            "hoteles y empresas de limpieza. El precio que ves es por bidón y es el final.",
        ],
    },
    'ofertas': {
        'title': "Combos y ofertas de productos de limpieza por mayor",
        'description': "Combos mayoristas de productos de limpieza vigentes esta semana en "
                       "Cristal Mayorista, Río Cuarto. Elegí el combo y pedilo online.",
        'texto': [],
    },
    'lavanderia': {
        'title': "Jabón líquido y suavizante por mayor para ropa",
        'description': "Jabón líquido para ropa, suavizante, quitamanchas y perfume textil por "
                       "mayor. Bidones de 20 litros para revender o para lavaderos. Río Cuarto.",
        'texto': [
            "Todo para lavar la ropa a precio mayorista: jabón líquido y suavizante en bidones "
            "de 20 litros, quitamanchas para ropa blanca y de color, jabón en pan y perfume "
            "para ropa en varios aromas.",
            "Es la línea que más eligen los lavaderos y quienes fraccionan para revender.",
        ],
    },
    'cocina': {
        'title': "Detergente y desengrasante por mayor en bidón de 20 litros",
        'description': "Detergentes para vajilla y desengrasantes por mayor en bidón de 20 "
                       "litros, para gastronomía, comercios y reventa. Fábrica en Río Cuarto.",
        'texto': [
            "Detergentes para la vajilla y desengrasantes para la cocina, en bidón de 20 litros "
            "y a precio de fábrica. Hay opciones para el uso de todos los días y desengrasantes "
            "más fuertes para parrillas, hornos y campanas.",
            "Sirven para bares, restaurantes y comedores, y también para fraccionar y revender.",
        ],
    },
    'pisos-y-bano': {
        'title': "Lavandina, limpiador de pisos y ceras por mayor",
        'description': "Lavandina, limpiador desodorante para pisos, cloro y ceras por mayor. "
                       "Bidones de 20 litros y bases concentradas. Fábrica en Río Cuarto.",
        'texto': [
            "Limpiadores desodorantes para pisos en varios aromas, lavandina, cloro, ceras de "
            "autobrillo y líquidos para lampazo, a precio mayorista.",
            "El limpiador desodorante viene de dos formas: listo para usar en bidón de 20 "
            "litros, o como base concentrada 1+80 para preparar con agua.",
        ],
    },
    'higiene': {
        'title': "Jabón líquido para manos por mayor y línea hotelera",
        'description': "Jabón líquido para manos en bidón de 20 litros y jabón hotelero por "
                       "mayor, para comercios, hoteles y reventa. Cristal Mayorista, Río Cuarto.",
        'texto': [
            "Jabón líquido para manos en bidón de 20 litros para recargar dispensers o "
            "fraccionar, y jabón hotelero por caja. A precio mayorista.",
        ],
    },
    'aromas': {
        'title': "Aromatizantes por mayor: aerosoles, difusores y línea auto",
        'description': "Aromatizantes de ambiente, difusores con varillas, sahumerios, velas y "
                       "productos para el auto por mayor. Precios para revender. Río Cuarto.",
        'texto': [
            "Aromatizantes de ambiente, difusores con varillas, sahumerios y velas de Urban "
            "Fresh, además de productos para el cuidado del auto. Muchos aromas para armar "
            "surtido y sumar a tu pedido de bidones.",
        ],
    },
    'papel': {
        'title': "Papel higiénico, rollos de cocina y bolsas por mayor",
        'description': "Papel higiénico, rollos de cocina y bolsas de residuos por mayor para "
                       "comercios y revendedores. Precio mayorista a la vista. Río Cuarto.",
        'texto': [
            "Papel higiénico, rollos de cocina y bolsas negras a precio mayorista. Lo que "
            "siempre se repone en un comercio, junto con el resto de tu pedido de limpieza.",
        ],
    },
    'accesorios': {
        'title': "Artículos de limpieza por mayor: baldes, trapos, escobillones",
        'description': "Baldes, escobillones, trapos de piso, mopas, cabos y rejillas por mayor "
                       "para reventa y comercios. Precio mayorista a la vista. Río Cuarto.",
        'texto': [
            "Baldes, escobillones, trapos de piso, mopas, cabos con rosca, rejillas y broches a "
            "precio mayorista, para completar el surtido de tu negocio en un solo pedido.",
        ],
    },
    'piletas': {
        'title': "Cloro y químicos para piletas por mayor en bidón",
        'description': "Cloro, alguicida, clarificador y regulador de pH por mayor para el "
                       "mantenimiento de piletas. Bidones de 20 litros. Fábrica en Río Cuarto.",
        'texto': [
            "Productos para el mantenimiento del agua de la pileta a precio mayorista: "
            "alguicida, clarificador, tratamiento sin cloro y regulador de pH. El cloro "
            "concentrado en bidón de 20 litros está en la sección Pisos y baño.",
        ],
    },
}

PAGINAS = {
    'como-comprar': {
        'title': "Cómo comprar productos de limpieza por mayor online",
        'h1': "Cómo comprar",
        'description': "Cómo pedir productos de limpieza por mayor en Cristal Mayorista: sin "
                       "registrarte, con precio a la vista, envío o retiro en Río Cuarto.",
        'menu': "Cómo comprar",
    },
    'envios': {
        'title': "Envíos de productos de limpieza por mayor: Río Cuarto y zona",
        'h1': "Envíos y zonas",
        'description': "Envío a domicilio en Río Cuarto y Las Higueras y camión a los pueblos "
                       "del sur de Córdoba. Mirá localidades, costo y compra mínima.",
        'menu': "Envíos y zonas",
    },
    'para-revender': {
        'title': "Productos de limpieza para revender: precios de fábrica",
        'h1': "Productos de limpieza para revender",
        'description': "Comprá productos de limpieza para revender directo de fábrica en Río "
                       "Cuarto. Bidones de 20 litros, precio por litro y surtido mayorista.",
        'menu': "Para revender",
    },
}

# Preguntas frecuentes (se ven en la página y van como datos estructurados).
FAQ = {
    'registro': ("¿Hay que registrarse para ver los precios o comprar?",
                 "No. Los precios mayoristas están a la vista. Para hacer el pedido te pedimos "
                 "celular, nombre, email y localidad."),
    'minimo': ("¿Hay compra mínima?",
               "Si retirás en el local no hay mínimo. Para envío a domicilio en Río Cuarto y "
               "Las Higueras la compra mínima es {piso}, y para el camión a otras localidades "
               "es {minimo}."),
    'envio': ("¿Hacen envíos?",
              "Sí. En Río Cuarto y Las Higueras el envío a domicilio cuesta {envio} y es gratis "
              "desde {gratis}. A los pueblos de la ruta va nuestro camión. Si tu localidad no "
              "está, podés retirar en San Martín 2350 o mandar un comisionista."),
    'pago': ("¿Cómo se paga?", "En efectivo o por transferencia."),
    'bidon': ("¿Cómo funciona el recambio de bidones?",
              "Si nos devolvés el bidón de 20 litros vacío y con tapa, no se cobra. Si no "
              "tenés, el bidón nuevo sale {bidon}."),
    'litro': ("¿Venden por litro suelto?",
              "No. Los líquidos se venden en bidón cerrado de 20 litros. En cada producto te "
              "mostramos también cuánto sale el litro."),
    'listo': ("¿Los productos en bidón hay que diluirlos?",
              "No, vienen listos para usar. La excepción es la Base Limpiador Desodorante, que "
              "es un concentrado para preparar con agua."),
    'retiro': ("¿Dónde retiro el pedido?",
               "En San Martín 2350, Río Cuarto. Primero hacé el pedido y te avisamos por "
               "WhatsApp cuando está listo. " + HORARIO_TXT),
}
FAQ_HOME = ['registro', 'minimo', 'envio', 'bidon', 'pago']
FAQ_PAGINA = {
    'como-comprar': ['registro', 'minimo', 'pago', 'retiro', 'bidon', 'listo'],
    'envios': ['envio', 'minimo', 'retiro'],
    'para-revender': ['litro', 'listo', 'bidon', 'minimo', 'pago'],
}
FAQ_SECCION = {'bidones': ['bidon', 'litro', 'listo', 'envio']}

# Marcas de terceros que se usan como referencia de aroma/estilo en lo que fabricamos o
# fraccionamos nosotros. En Google va "tipo X": el producto es nuestro, no de esa marca.
MARCAS_REF = ['Ariel', 'Skip', 'Ala', 'Cif', 'Magistral', 'Espadol', 'Dove', 'Vivere', 'Confort']

_I = re.I
# Abreviaturas del nombre de Odoo → cómo lo busca la gente. En orden.
NOMBRES = [(re.compile(a, _I), b) for a, b in [
    (r'\bAcond\.?\s+De\s+Pisos\b', 'Acondicionador de pisos'),
    (r'\bJabon\s+B/E\b', 'Jabón líquido para ropa'),
    (r'c/Desmanchador\s+y\s+sauv\b', 'con desmanchador y suavizante'),
    (r'\bBlanq\s+Optico\s+c/suav\b', 'con blanqueador óptico y suavizante'),
    (r'\bJabon\s+P/Manos\b', 'Jabón líquido para manos'),
    (r'\bJab\s+Pan\b', 'jabón en pan'),
    (r'\bAntibac\b', 'antibacterial'),
    (r'\bJabon\b', 'Jabón'),
    (r'\bDesod\.', 'Desodorante'),
    (r'\bDoble\s+Rend\b', 'Doble Rendimiento'),
    (r'15%\s*mat\s+Activa', '15% materia activa'),
    (r'\bLiq\.\s*P/Lampazo\b', 'Líquido para lampazo'),
    (r'\bPerf\b', 'Perfumado'),
    (r'\bPapel\s+(?:Hig\.|Higenico|Higienico)', 'Papel higiénico'),
    (r'\bCono\s+Ch\b', 'cono chico'),
    (r'\bp/ropa\b', 'para ropa'),
    (r'\bs/cabo\b', 'sin cabo'),
    (r'\bc/\s*', 'con '),
    (r'\bEscobillon\b', 'Escobillón'),
    (r'\bCaustico\b', 'cáustico'),
    (r'\bClinico\s*\(', 'Clínico ('),
    (r'\bLimon\b', 'Limón'),
    (r'\bPlastico\b', 'plástico'),
    (r'\bx\s*(\d+)\s*(?:un?\.?|u\.)(?=\s|$)', r'x \1 unidades'),
    (r'\b(\d+)\s*U\.\s*X\b', r'\1 unidades x'),
    (r'\b(\d+)\s*(?:lts?|ltrs)\b\.?', r'\1 litros'),
    (r'\b1 litros', '1 litro'),
    (r'\bPh\b', 'pH'),
    (r'\s+(De|Con|Para|En|Y)\s+', lambda m: ' %s ' % m.group(1).lower()),
    (r'\bX\s+(?=\d)', 'x '),
    (r'\s{2,}', ' '),
]]

# Para qué sirve cada tipo de producto. Gana la primera regla que coincide con el nombre
# ya "traducido" (en minúsculas y sin acentos).
USOS = [(re.compile(a), b) for a, b in [
    (r'desengrasante caustico', "Desengrasante fuerte para grasa pegada en parrillas, hornos, planchas y campanas. "
                                "Es un producto cáustico: usalo con guantes y no lo mezcles con otros productos."),
    (r'desengrasante.*cremoso', "Limpiador cremoso para sacar grasa y suciedad en cocina, mesadas y artefactos."),
    (r'desengrasante multiuso', "Desengrasante para la limpieza diaria de cocina, mesadas, azulejos y superficies lavables."),
    (r'desengrasante', "Desengrasante para cocinas y trabajos donde hay grasa difícil, en casas, comercios y gastronomía."),
    (r'detergente neutro', "Detergente neutro con 15% de materia activa, para vajilla y limpieza general."),
    (r'detergente', "Detergente para lavar platos, vasos, ollas y utensilios, en casa o en un comercio gastronómico."),
    (r'lavandina gel', "Lavandina en gel para baños, inodoros y azulejos. No la mezcles con detergentes, ácidos ni otros productos."),
    (r'lavandina', "Lavandina para blanquear y para la limpieza de baños, pisos y cocinas. No la mezcles con detergentes, "
                   "ácidos ni otros productos."),
    (r'pileta sin cloro', "Tratamiento para mantener el agua de la pileta sin usar cloro."),
    (r'cloro', "Cloro concentrado para el mantenimiento del agua de la pileta. No lo mezcles con otros productos."),
    (r'quita sarro', "Para sacar el sarro de inodoros, bachas, griferías y azulejos. No lo mezcles con lavandina."),
    (r'vidrios', "Para limpiar vidrios, espejos y vidrieras."),
    (r'quitamanchas ropa blanca', "Quitamanchas para sumar al lavado de la ropa blanca."),
    (r'quitamanchas', "Quitamanchas para sumar al lavado de la ropa de color."),
    (r'jabon liquido para ropa', "Jabón líquido para lavar la ropa, para lavaderos, familias y revendedores que fraccionan."),
    (r'jabon liquido para manos', "Jabón líquido para manos, para recargar dispensers en baños y cocinas o para fraccionar."),
    (r'hotelero', "Jabón individual para hoteles, cabañas y alojamientos, en caja de 240 unidades."),
    (r'jabon en pan', "Jabón en pan para lavar la ropa a mano."),
    (r'suavizante', "Suavizante para dejar la ropa suave y perfumada después del lavado."),
    (r'perfume para ropa', "Perfume para rociar sobre la ropa y los textiles. Viene listo para usar y en varios aromas."),
    (r'base desinfectante', "Base concentrada de desinfectante (1+80), para preparar con agua."),
    (r'base limpiador', "Base concentrada de limpiador desodorante para pisos: se prepara con agua, 1 parte de base "
                        "cada 80 de agua como máximo. Con menos agua queda más concentrado."),
    (r'k-otrina', "Insecticida concentrado: el frasco de 500 cm³ se diluye en hasta 25 litros de agua. Leé la etiqueta "
                  "antes de usarlo y guardalo lejos de chicos y mascotas."),
    (r'limpiador desodorante', "Limpiador desodorante para pisos y superficies lavables. Limpia y deja perfume."),
    (r'acondicionador de pisos', "Acondicionador para el mantenimiento diario de los pisos."),
    (r'cera autobrillo', "Cera de autobrillo para proteger y dar brillo a los pisos."),
    (r'lampazo', "Líquido para pasar con lampazo en el mantenimiento diario de los pisos."),
    (r'alguicida', "Alguicida para prevenir y controlar las algas en el agua de la pileta."),
    (r'clarificador', "Clarificador para recuperar el agua turbia de la pileta."),
    (r'regulador de ph', "Para corregir el pH del agua de la pileta."),
    (r'alcohol', "Alcohol 96% para limpieza."),
    (r'difusor', "Difusor con varillas para perfumar living, baños, oficinas y locales."),
    (r'sahumerio', "Sahumerios para perfumar ambientes, en varios aromas."),
    (r'vela aromatizante', "Vela perfumada en vaso, para ambientar o para regalar."),
    (r'vela', "Velas para tener siempre a mano, en casa o en el negocio."),
    (r'mochila inodoro', "Bloque para la mochila del inodoro."),
    (r'^auto |pino aromatizante|vent stick', "Aromatizante para el auto. Producto chico y de compra repetida, ideal para el mostrador."),
    (r'sobre aromatizador', "Sobre perfumado para placares, cajones y bolsos."),
    (r'aromatizante', "Aromatizante de ambiente en muchos aromas, para el hogar, oficinas y comercios."),
    (r'banda negra', "Para renovar el negro de las cubiertas del auto."),
    (r'shampoo auto', "Shampoo siliconado para lavar el auto."),
    (r'silicona', "Silicona perfumada para el interior del auto."),
    (r'microfibra', "Paño de microfibra para secar y repasar el auto."),
    (r'balde con escurridor|mopa plana', "Conjunto para lavar y escurrir sin agacharse."),
    (r'balde', "Balde para la limpieza de todos los días, en casa o en el trabajo."),
    (r'mopa', "Mopa para lavar pisos."),
    (r'escobillon', "Escobillón para barrer interiores."),
    (r'cabo ', "Cabo de madera con rosca para escobillones, mopas y secadores."),
    (r'trapo de piso', "Trapo de piso para la limpieza diaria de casas, comercios y edificios."),
    (r'rejilla', "Rejilla para la cocina."),
    (r'broches', "Broches para colgar la ropa."),
    (r'embudo', "Embudo para fraccionar y trasvasar líquidos."),
    (r'jarra', "Jarra graduada para medir líquidos."),
    (r'bolsa', "Bolsas negras de residuos, en varias medidas."),
    (r'rollo cocina', "Rollo de cocina en pack de 3 unidades."),
    (r'papel higienico', "Papel higiénico para el hogar, comercios y baños de uso intenso."),
]]
# Tipos en los que NO se dice "listo para usar" (concentrados y químicos de pileta).
SIN_LISTO = re.compile(r'base |k-otrina|cloro|alguicida|clarificador|pileta|caustico')
