# CHANGELOG — Cristal Agent

Todas las novedades del módulo se documentan en este archivo.

El formato sigue [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) y el módulo
adhiere a [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [18.0.1.108.1] — 2026-12-15

### Added — Envío sin cargo siempre por acuerdo

- Casilla «Envío sin cargo siempre (acuerdo)» en la empresa (pestaña del agente). Con ella el renglón de envío va en $ 0 sin importar el monto y el agente no menciona costo de envío.
- La migración la marca en Coop Sur Cordobés (su ficha lo dice desde el 02/11/2026).
- Retiro en planta, igual que Claudio: si el cliente dice que lo busca («¿pueden buscar eso?»), el pedido queda «Retira en planta», sin envío y con el método «Retirar en el Local» (caso Rochester S08138).
- La cotización le llega al cliente como PDF adjunto en el WhatsApp, no como link (Joaco 15/12). Si el PDF falla, va el link como antes. Los seguimientos por plantilla siguen con link (las plantillas no llevan adjuntos).

## [18.0.1.108.0] — 2026-12-14

### Added — El WhatsApp de empresas trabaja solo, con tope de US$ 70 por mes
Joaco (14/12): «la idea es que haga todo solo, todo literal, que interprete».
- Híbrido: saludos, pagos y consultas con el modelo básico; TODO pedido con el avanzado (aunque no
  diga «pedido» ni «lts»); Opus 5.5 solo si el control encuentra algo raro.
- Ve lo que el cliente tiene en curso renglón por renglón y lo cambia (sumar, dejar en, sacar).
- Control sin modelo antes de mandar: historial, cantidades, precios, descuentos y entregas.
- Cuenta nueva: la cotización se arma con los datos de su ficha.
- Confirma solo lo que pasa el control; con un opcional ofrecido espera una hora.
- A Joaco le llega solo lo que tiene que hacer una persona y un resumen al cierre del día.

### Fixed
- «Son 20, perdón» se sumaba a lo ya cargado (S08007). Los mensajes que entraban mientras una
  persona escribía quedaban sin respuesta si esa persona no seguía.

## [18.0.1.106.1] — 2026-12-14

### Fixed — El aviso de los seguimientos de la mañana podía no llegar
- Con la ventana de 24 h cerrada, la plantilla se frenaba si había salido otra hacía menos de 24 h
  (aunque fuera de ayer), y al contestar Joaco los seguimientos no se le mandaban nunca.
- Si el resumen pasa el largo de WhatsApp, va en más de un mensaje.

## [18.0.1.106.0] — 2026-12-14

### Changed — Seguimientos de empresas: otro mensaje antes de la llamada
Joaco (14/12): «otro mensaje, no llamada de una, esto ya debería estar estipulado». El bot ahora
sigue la cadena de avisos del módulo institucional (editable): para quien se atrasa, mensaje, a los
5 días un segundo mensaje y a los 6 la llamada; después de la primera compra, la llamada va a los 4.
- El segundo mensaje es más corto, con otro ángulo, y no dice que no contestó.
- Cuentan también los mensajes que se asentaron a mano. Si el cliente contesta o compra, se corta.

## [18.0.1.105.1] — 2026-12-14

### Fixed — Seguimientos de empresas (vistas previas en producción)
- Las compras en el local (caja) entran en lo que ve el modelo: Punta del Agua y Czer Clima
  figuraban como «nunca compró» y el mensaje salía genérico. También frenan el seguimiento si son
  de los últimos 7 días.
- El mismo lugar cargado aparte como contacto suelto («Sinergym» y la dirección «Gimnasio
  SinerGym» de Indesal) cuenta como charla reciente.
- Un contacto duplicado con el mismo celular y sin pedidos no cuenta como otra cuenta: ya no se le
  pregunta al cliente «¿para Tradicion Alimentos o Tradicion Cafeteria?».
- La vista previa dice por qué no conviene escribirle a una cuenta.

## [18.0.1.105.0] — 2026-12-14

### Changed — Seguimientos de recompra del WhatsApp de empresas, con el tono de Joaco
Joaco (14/12): «parece que lo estamos retando», «no aclaremos cosas obvias», «siempre que podamos
decir el nombre de la persona genial». Siguen apagados hasta que él decida cómo los prende.
- Mensaje nuevo: corto, se presenta, un motivo concreto de la cuenta (pendiente del chat,
  cotización enviada, saldo a favor, reposición) y una pregunta fácil. Lo escribe el modelo
  avanzado. Si suena a reto, repite el saludo o es muy largo, se reescribe una vez; si insiste,
  queda avisado en la nota.
- El primer mensaje ya no lleva cotización ni chiche, salvo que el cliente hubiera pedido precio.
- Se le escribe a la persona que pide (o decide), no a la empresa. El nombre que lee el modelo
  solo vale si figura en la ficha, las notas o el chat.
- No se escribe a quien está en «No contactar», descartado, pospuesto o sacado de la lista, con
  más de $1.000 vencidos, o con charla reciente en cualquiera de los contactos de la empresa.
- Respeta la política de plantillas (antes la salteaba) y la lista «No contactar».
- Si Meta rechaza la plantilla después de aceptarla, el seguimiento pasa a error y se avisa.
- `preview_outbound_list`: a quiénes les escribiría hoy, sin armar nada.

### Added — Toda gestión deja su próximo paso (Joaco, 14/12)
- Seguimiento enviado: si no contesta, «llamar a <nombre> al <número>» a los 3 días, en día hábil
  y hasta 5 cuentas por día.
- Cuando el cliente contesta, el próximo paso y la fecha salen de lo que dijo («me fijo y te
  aviso», «todavía tengo stock», «nos estamos mudando»). Si pidió, el paso es cerrar la cotización.

### Fixed — Pedido de Tradición (B624) y consultas ya atendidas (B622)
- El saludo automático del teléfono del cliente («Gracias por comunicarte con Tradición Café»)
  ya no define para quién es el pedido, y un contacto suelto de nombre parecido y sin pedidos no
  se lo saca a la cuenta que escribe.
- «Microfibra» es Microfibra Multiuso, no rejilla Dynex; «palo de mopa» es el repuesto de la
  giratoria si la cuenta la lleva. Fragancia sin aclarar: la del último pedido de esa sede.
- Una consulta que ya se resolvió por otra cuenta de WhatsApp (con respuesta y pedido
  confirmado) se cierra sola.
- Si hoy ya le escribimos al cliente, la respuesta no vuelve a saludar («pero cómo Hola si ya
  le dijimos»).
- Autotest: sus contactos llevan mail (regla nueva de la base para todo cliente nuevo).

## [18.0.1.104.1] — 2026-12-04

### Fixed — Facturas por mail: el adjunto que queda colgado solo del mensaje
Primera prueba en producción (borrador 158315, foto de una factura de Makro que mandó Guillermo
por mail): el adjunto no tenía `res_model` ni `res_id`, estaba solo en el mensaje y como adjunto
principal, y el flujo decía «no tiene un PDF o una imagen que se pueda leer». Ahora `_adjunto`
suma el adjunto principal y los de los mensajes del borrador. Con el adjunto a la vista el flujo
leyó bien la foto (tipo, número, CUIT, fecha, total y CAE), encontró al proveedor, cargó la
cabecera y dejó la nota con el motivo por el que no confirma. Costo de la lectura: US$ 0,017.

---

## [18.0.1.104.0] — 2026-12-04

### Added — Administración: facturas de proveedor que llegan por mail (Sergio, 2 y 4/12/2026)
Pasa al módulo lo que hacía desde afuera la tarea de las 17:13: de borrador vacío con el PDF a
factura completa (`cristal.agent.facturas.mail`; detalle y reglas en
`docs/facturas-proveedor-por-mail.md`). Lee el PDF o la foto, busca al proveedor por CUIT,
carga cabecera, renglones, IVA y percepciones como el comprobante, los une a la orden de compra
y compara pedido, recibido, facturado y precio. Deja una nota `[Facturas por mail]` con lo que
hizo y por qué no confirma. En modo activo confirma solo la mercadería que cierra entera contra
su orden y cancela (no borra) el borrador repetido. Escrito el 3/12 en la rama
`claude/facturas-proveedor-por-mail`; integrado a `main` el 4/12 por Claudio.

Tres cambios al integrarlo (4/12):
- **También toma lo que sube una persona con la foto** (así las carga Guillermo desde el
  celular): borrador sin proveedor ni referencia, con su adjunto, que nadie empezó en 20 minutos.
- **Convive con la regla de la base 100 / acción 1693**: el flujo escribe con la marca de
  contexto `qc_facturas_mail` y la 1693 se saltea esas escrituras, así no hay dos controles ni
  actividades a personas por lo que carga el flujo. Lo que carga una persona lo sigue
  controlando la 1693.
- Sergio, 4/12: el código de este repositorio lo escribe y lo sube Claudio.

**Nace apagado**: cron inactivo y `qc.facturasmail.modo` = `prueba`. Tests sin Odoo:
`python3 custom-addons/cristal_agent/tests/test_facturas_mail_reglas.py` (53 casos).

---

## [18.0.1.103.0] — 2026-12-03

### Changed — Empresas: sin stock, reemplazo directo sin fricción (B378)
Joaco: "hay otras rejillas igual de buenas que son la alternativa directa… que las encuentre y
no genere fricción; si no las encuentra, recién ahí me pregunta a mí, y si no, al cliente".
Auxiliares del Sur pidió 6 Rejilla Doble cocina Dynex (sin stock) y el borrador le preguntaba
al cliente si las dejaba pendientes. Ahora:
- campo «Alternativas directas» en el producto (`cristal_alternative_ids`), para fijar el
  reemplazo una vez;
- si no hay uno cargado, `cc.direct_alternative` busca en la misma categoría uno del mismo
  tipo (dos palabras en común) y la MISMA medida, talle o presentación, de otra plantilla
  (nunca otra fragancia o talle), con stock para toda la cantidad; solo productos con control
  de stock;
- el historial y `buscar_productos` muestran «SIN STOCK → reemplazo directo», y la cotización
  lo cambia sola aunque el modelo no lo haga (`_swap_out_of_stock`), con nota «cambié X por Y»;
- sin reemplazo: no se le dice al cliente; la nota dice «sin reemplazo directo: decidí vos» y
  el borrador espera tu OK.
Autotest 2j.

---

## [18.0.1.102.1] — 2026-12-03

### Fixed — Empresas: «esponja tipo Mortimer» y la jerga que la cuenta ya usa
Joaco: "lo he pasado 800 veces, es una esponja común". B375 le preguntaba a Daniel qué era.
La tabla de jerga suma «Mortimer» / «esponja común» = fibra esponja (la que la cuenta lleva;
si ninguna, Fibra Esponja Extralimp), y una regla general: un nombre raro o de jerga se busca
en el último pedido de esa cuenta o sede (misma familia, misma cantidad) y no se pregunta.

---

## [18.0.1.102.0] — 2026-12-03

### Fixed — Empresas: pedidos de quien escribe desde un número no cargado (B375)
Daniel (Coop Mant Ciudad) escribió desde un celular nuevo dos pedidos para Economía: uno lo
recibe Rita Pereyra y otro Paola Arabel. Salió una sola cotización, a nombre de Fabricio, con
entrega en Registro Civil y sin el historial de la cooperativa. Ahora:
- quien escribe desde un número suelto se reconoce dentro de la cuenta por su nombre de pila
  (`cc.writer_in`, `cc.is_loose`) y el borrador se rearma con SU historial, también cuando
  trae varios pedidos (`_retarget`);
- la sede de otra cuenta copia el último pedido DE ESA SEDE (quién pide y dónde se entrega),
  no el último de toda la cuenta; un contacto suelto sin pedidos no le gana a la sede real;
  la búsqueda también va de a dos palabras;
- el mismo lugar con distinta persona que recibe son dos pedidos (prompt);
- un pedido que no se puede armar deja aviso en la nota en vez de perderse.
Autotest 2i.

---

## [18.0.1.95.0] — 2026-12-01

### Changed — Empresas, camino a la autonomía (etapa 1): facturas y pagos resueltos
Joaco: "si te piden una factura, que puedas resolver todo con inteligencia". El borrador ya no
dice «ya te la paso» cuando el dato está en Odoo: ve las facturas y notas de crédito emitidas
de la cuenta, el saldo, los pedidos sin facturar y los datos para transferir (parámetro
`cristal_agent.client_draft_transfer_data`). Si piden una factura, va el PDF adjunto
(`invoice_ids`, `cc.invoice_pdf`, `pc.wa_send(attachments=)`); si preguntan cuánto deben, el
saldo detallado y el alias; si mandan un comprobante, queda en la ficha con la foto y una tarea
para quien verifica cobros (`_log_receipt`). Sigue saliendo con el OK de Joaco.

## [18.0.1.94.0] — 2026-12-01

### Changed — Empresas: un contacto que pide para más de una cuenta
Joaco: "con A2 tiene que entender que esa persona escribe para A2 y para Arena… le pregunta
[al cliente]… hay que ir llevándolo a la autonomía". Las cuentas de un contacto son la suya y
las de las cotizaciones ya armadas desde su chat (`cc.linked_accounts`). Si el mensaje nombra
una («para A2», «para Arena»), el pedido va a esa; si nombra dos, un pedido por cuenta; si no
dice para cuál, no se asume por pedidos anteriores: el borrador le pregunta al cliente de forma
cerrada y la cotización se arma cuando conteste (`_which_account`). Criterio general del
prompt: cada borrador se arma como si fuera a salir solo.

## [18.0.1.93.0] — 2026-12-01

### Changed — Empresas en modo borrador: refuerzo completo (pedido de Joaco)
Joaco (01/12): "no tiene criterio y funciona muy mal… le falta estructura… a mí ya ni me
escribe". Revisados los 109 mensajes del 30/11 y 01/12:
- **El mensaje de ausencia de la app contaba como una persona contestando**: 65 de 109 mensajes
  quedaron como "lo atendió una persona" y el chat mudo dos horas. Las respuestas automáticas
  (ausencia, bienvenida) se reconocen por su texto (`cc.is_auto_reply`, ampliable con el
  parámetro `cristal_agent.client_draft_auto_reply_markers`, separadas por `|`).
- **Fotos y PDF**: se guardan en el borrador (`image_attachment_ids`) y el modelo los lee
  (planillas mensuales de una cooperativa: una planilla por sede = un pedido por sede).
- **Para quién es el pedido**: si el mensaje nombra otra sede de la empresa u otra cuenta
  («tengo un pedido para A2 Padel Indoor»), la cotización va a esa cuenta, armada con SU
  historial (`cc.find_site`, `_retarget`). Los números coinciden enteros (Dispensario 2 ≠ 12).
- **Estructura de atención**: el borrador avanza la venta (alternativa concreta si falta stock,
  pregunta cerrada con dos opciones, precio + paso siguiente, ofrecimiento con porqué tomado de
  lo que a esa cuenta le falta, que va como opcional en la cotización). «Me agregás…» se suma a
  la cotización ya armada (`_add_to_previous`).
- **Avisos a Joaco**: todo lo que espera OK se avisa por WhatsApp; con la ventana cerrada,
  pedidos, reclamos, consultas y pagos salen igual por plantilla.
- Los pedidos y las fotos van con el modelo avanzado.

## [18.0.1.86.0] — 2026-11-30

### Changed — Empresas en modo borrador: los pedidos se pasan con el criterio de Joaco
Joaco (30/11): "necesito que la pasada de pedidos sea con criterio… me pregunta boludeces que
están en el registro del cliente". Se llevó al borrador el criterio de la habilidad con la que
Joaco carga los pedidos a mano: el historial de la cuenta resuelve producto, tamaño y fragancia
(entre dos parecidos, el de compra más reciente; si el cliente da opciones, la que ya compró); la
tabla de jerga se da por resuelta; lo que la cuenta nunca compró se busca en el catálogo; al
cliente solo se le pregunta lo irresoluble y las dudas menores van en la nota. El historial ahora
trae fecha de última compra, cantidad de pedidos y stock; entra la ficha de trato (notas internas).
La cotización suma el renglón de envío como lo viene pagando la cuenta y avisa producto nuevo o
falta de stock. El aviso a Joaco lista los renglones cargados. El mensaje del cliente conserva
los saltos de línea.

## [18.0.1.82.7] — 2026-11-27

### Fixed — Nada sale por la cuenta Info: se manda por Cristal Mayorista
- La cuenta "Quimica Cristal Info" tiene la conexión con Meta vencida ("Invalid OAuth
  access token") y nunca recibió mensajes en Odoo. Del 03/11 al 26/11 Claudio intentó 86
  seguimientos de cotización por ahí (plantilla `crm_hola_como_estas_copy`): todos fallaron.
- `send_whatsapp`: si la cuenta no es de ventas (ni de las excluidas), sale por la primera
  cuenta de ventas (Cristal Mayorista): por el chat del cliente si lo tiene, si no por la
  plantilla genérica de esa cuenta.
- `send_whatsapp_template`: la plantilla genérica de una cuenta que no es de ventas se
  cambia por la de la cuenta de ventas (`hola_mayorista_crm`).

---

## [18.0.1.82.6] — 2026-11-26

### Fixed — Los mensajes a clientes salen solo por su propio chat, en una cuenta de ventas
Sergio (26/11): el seguimiento de la cotización S07217, que estaba a su nombre, le salió a un
proveedor por el WhatsApp de Compras. En diez lugares se elegía "el chat del cliente" como cualquier
chat donde el contacto participa, y Sergio participa en todos los de Compras. Ahora hay una sola
función (`helpers.customer_wa_channel`): el chat es el del número del cliente y solo en las cuentas
de «Cuentas WhatsApp donde actúa el bot». Además `send_whatsapp` no escribe por una cuenta que no es
de clientes ni a un número que no es el del chat. El autotest de Compras cubre los cuatro casos.

## [18.0.1.82.2] — 2026-11-26

### Added — Claudio pasa un pedido confirmado a retiro
- Caso Leila S07183: pedido del camión que la clienta pasó a retirar; Claudio prometió
  "te confirmo el monto hoy" y hubo que hacerlo a mano.
- Tool `switch_order_to_pickup(order_id, remove_product_names)`: pedido confirmado y sin
  entregar → saca flete de ruta / envío a domicilio, saca la salida del camión, carrier
  "Retirar en el Local", fecha de hoy (también en los remitos), nota en el pedido y le pide
  la hora a Guillermo con `pickup_staff.ask_staff` (cubre los pedidos viejos que el cron no
  toma por `pickup_staff_since`). Devuelve el total nuevo para decírselo al cliente ya.
- Migración: bloque "PEDIDO CONFIRMADO QUE PASA A RETIRO" en el prompt.

---

## [18.0.1.81.3] — 2026-11-26

### Fixed — "No me manden promociones" ahora marca No contactar solo
- Claudio contestaba "listo, no te mandamos más" y no llamaba a `mark_opt_out`
  (Cristian Merlo 25/11, Natalia Espinosa 26/11): el contacto seguía recibiendo envíos.
- `helpers.detect_opt_out_request()` reconoce el pedido explícito ("no me manden
  promociones", "no quiero que me envíes nada más", "no me escriban más", "dejen de
  mandarme", "stop") y `_maybe_trigger_agent` marca No contactar ANTES de que responda
  el modelo. No cuenta como baja: rechazar una promo, "por ahora / hasta el lunes /
  esta semana", ni "lo di de baja al pedido".

---

## [18.0.1.81.0] — 2026-11-20

### Added — Retiros: el depósito dice a qué hora queda listo
- Al confirmarse un pedido con retiro, en horario de la planta, Guillermo recibe por WhatsApp
  (cuenta Cristal Mayorista) el pedido y "¿a qué hora lo tenés listo?". Contesta "a las 18",
  "S07220 a las 11", "en media hora" o "listo S07220": al cliente le llega la hora estimada o
  el aviso de listo. Recordatorio a los 40 min y actividad si no contesta
  (`services/pickup_staff.py`, crons `cron_pickup_staff` y `cron_pickup_staff_replies`).
- Los mensajes del depósito por esa cuenta nunca pasan por el agente de ventas.
- Campo "Listo para retirar (hora estimada)" en el pedido.

### Changed
- Los pedidos con retiro quedan con el método "Retirar en el Local" también en mayoristas.
- Reglas de atención al principio del prompt (caso Pablo Montero): retiro por terceros sin
  autorización de Joaco, prohibido "lo consulto con Joaquín y te confirmo hoy", comprobante no
  frena el pedido, respetar presupuesto y bidones del cliente, no insistir si dio fecha, sumar
  a la misma cotización, no nombrar salidas vencidas, siempre "vos".
- Un sticker solo no pasa al modelo avanzado.

## [18.0.1.80.0] — 2026-11-20

### Added — Mayoristas en el local: retiro solo con pedido previo
Joaco (20/11): "los pedidos para retirar en el local deben hacerse anticipadamente … tenemos que
rumbear a que vayan con el pedido listo". Claudio avisa que el retiro es con pedido previo y que se
prepara con demora (prompt, KB, `create_sale_order` y `confirm_order`). Botón "Avisar que está listo
para retirar" en el pedido (`action_cristal_pickup_ready`). Desde la caja (cristal_venta_guiada 1.11):
hoja imprimible de bidones de 20 L más vendidos (`/cristal/lista-bidones`) y envío de la lista
mayorista completa por WhatsApp (`res.partner.cristal_pos_send_pricelist`).

## [18.0.1.79.0] — 2026-11-20

### Changed — Ya no se vende a granel: bidones de 20 L
"Desde hoy no se vende más producto a granel … se venden los productos 'x 20 lts' … el precio por
litro sale de dividir el precio del bidón por 20". `search_products` devuelve el precio del bidón y
`precio_por_litro`; `create_sale_order` toma la qty como bidones (pasa litros a bidones y cambia un
granel por su "x 20 lts" con `bidon20_equivalent`); el recambio de bidones cuenta cada bidón; combos
de entrada, control de precios por litro, lista de precios y placas usan los bidones. Migración:
catálogo mayorista pasa a los "x 20 lts", Combo Revendedor, reglas viejas de granel apagadas y aviso
en el prompt.

## [18.0.1.78.0] — 2026-11-20

### Added — Compras en modo consulta, completo
Lo que Sergio contesta desde el celular (convivencia) ahora queda en Odoo: se procesa el webhook
`smb_message_echoes`, que Odoo descarta (`controllers/wa_echo.py`, `whatsapp.account._cristal_process_echoes`);
con eso el borrador ve la conversación entera y el agente se corre cuando Sergio ya respondió.
Aviso a Sergio con la ventana de 24 h cerrada por la plantilla de utilidad `compras_consulta_proveedor`
(una por hora como mucho; el cron de mantenimiento la manda a aprobar a Meta en producción). Las notas
de voz de proveedores se transcriben. El autotest corre solo tras cada actualización y deja el resultado
en `purchase_selftest_log`.

## [18.0.1.77.0] — 2026-11-20

### Added — Compras en modo consulta (pedido de Sergio, 18/11)
Cuando un proveedor escribe al WhatsApp de Compras, se arma un borrador de respuesta con contexto
de compras (ficha, órdenes abiertas, lo que se le debe) y se le consulta a Sergio por WhatsApp:
"dale" lo manda tal cual, "no" lo descarta y cualquier otro texto es una corrección. Sin su OK no
sale nada. Una sola llamada a Claude, sin herramientas; no pasa por el agente de ventas ni por
`cristal.agent.memory`. Modelo `cristal.agent.supplier.draft`, servicio
`services/purchase_consult.py`, menú Cristal Agent → 🛒 Compras (con autotest). Nace APAGADO
(`purchase_consult_enabled`). `mcp_server` 1.3.1 deja fuera de la cola de pendientes las cuentas
de `sistemas.wa_cuentas_fuera_de_clientes`.

## [18.0.1.76.0] — 2026-11-18

### Changed — Claudio confirma solo: Joaco ya no interviene en pedidos
Joaco (18/11): "no quiero intervenir más yo en pedidos, que sea autónomo". Sin tope de monto;
`confirm_order` y `escalate_to_joaco` ya no derivan a Joaco (parámetro
`cristal_agent.owner_confirm_whatsapp`, 0): indican cómo resolver cada traba con el cliente. La
alarma de 24 h confirma sola o le pide el OK al cliente con lo que falta
(`sale.order.cristal_send_ok_reminder`, campo `cristal_ok_reminder_at`).

## [18.0.1.75.0] — 2026-11-17

### Changed — Consumidor final con atención simple y mayoristas de fuera de ruta sin escalar
Joaco (17/11): "si son para la casa que los derive a la web o que los atienda simple; si son
mayoristas a todos los atiende igual, solo que a los que nuestras rutas no cubren les ofrece retiro
con comisionista o que vengan a nuestro local". Prompt (sección 4b y entregas), `get_route_info`
(fuera de zona ya no pide escalar) y `create_sale_order` (fuera de zona con envío → recotizar con
retiro, sin aviso a Joaco).

## [18.0.1.74.1] — 2026-11-17

### Changed — Ruta: una salida cada dos semanas
Joaco (17/11): "en vez de salir todas las semanas salimos cada 2, una vez a Sur-Oeste y otra a
Norte". Parámetro `cristal_agent.route_weeks_between_departures` (2): cada circuito vuelve cada
semanas × circuitos activos (28 días). Calendario: Sur-Oeste 26/11, Norte 10/12, Sur-Oeste mié 23/12.

## [18.0.1.74.0] — 2026-11-17

### Changed — "Pedido para confirmar": motivo exacto, orden adjunta y menos pedidos a Joaco
Joaco (17/11): "¿en base a qué criterio me sigue mandando pedidos para confirmar, si era autónomo?".
De 7 pedidos en dos días, 3 llegaron sin motivo. Ahora el motivo lo calcula el sistema con la misma
lista de control de `confirm_order` (`owner_confirm.confirm_blockers`), incluido qué producto no
tiene stock y cuánto falta; el mensaje lleva el link al PDF de la orden (y el PDF adjunto si la
ventana de 24 h está abierta). Si el pedido pasa todos los controles, o solo le falta un dato del
cliente (dirección, bidones), `escalate_to_joaco` no se lo pide a Joaco y le indica a Claudio qué
hacer. La alarma de 24 h (`cron_requested_unconfirmed`) confirma sola si el cliente lo pidió con
todas las letras y el pedido pasa los controles; si no, va a Joaco con el motivo.

### Changed — Ruta del camión: solo Norte y Sur-Oeste; Este y Sur-Este pausados
Decisión de Joaco del 17/11/2026. Campo `paused` en el circuito: las localidades se siguen
reconociendo (no son "fuera de zona"), pero no hay salidas; `get_route_info` responde
`ruta_pausada` (retiro en el local con comisionista, sin fecha) y `create_sale_order` solo cotiza
con retiro. La rotación es de 7 días por circuito activo (14 con dos). Las salidas corridas de su
día habitual cierran el día anterior. Migración: calendario Norte 26/11, Sur-Oeste 03/12, Norte
10/12, Sur-Oeste 17/12, Norte 23/12 y tope `cristal_agent.route_no_departures_after` = 23/12
(enero lo define Joaco).

## [18.0.1.72.6] — 2026-11-16

### Fixed — Las oportunidades automáticas ya no caen en el CRM de Joaco
Al mandar una plantilla a un cliente sin oportunidad abierta (`send_whatsapp_template`) o al armar
un pedido (`create_sale_order`), la oportunidad se creaba sin vendedor ni equipo y Odoo le ponía el
usuario que ejecutaba el envío (Joaco) y el equipo Ventas. Ahora nace con el bot como vendedor y en
el equipo Cristal Mayorista. Joaco (16/11): "está bien que las cree, lo que está mal es si se cargan
en MI CRM".

## [18.0.1.72.1] — 2026-11-12

### Fixed — Autotest 57 (orgánico mensual)
`generate_organic_month` también arma las historias del mes desde la v1.60; el autotest contaba
todo junto (38 en vez de 8). Ahora cuenta solo los posteos orgánicos.

## [18.0.1.63.5] — 2026-11-10

### Changed — Kits en tarjetas, palos acostados y "Fabricado" solo para la categoría Fabricación
En las placas, lo largo y finito (palos, cabos, secadores) va acostado sobre la mesada adelante y
lo demás parado atrás; si todo es largo, foto cenital con cada pieza a lo ancho
(`_lineup_lying`). Antes los palos quedaban parados como hilos y achicaban el resto.

Además: solo lo de la categoría "Fabricación" cuenta como nuestro (Joaco 10/11). Las placas de combos
dicen "Fabricado en Río Cuarto" solo si todo es de Fabricación; si no, "Con productos de nuestra
fábrica" o "Química Cristal · Río Cuarto". Las placas mayoristas toman los más vendidos de Fabricación.
El recorte mide la caja sobre lo que tiene color. Los kits van en tarjetas con el nombre de cada pieza
(sin escenario) y si una opción no tiene foto se muestra otra de la misma parte del combo.

## [18.0.1.63.4] — 2026-11-10

### Fixed — Notificaciones que inundaban a Joaco (WhatsApp y bandeja de entrada)
- Las actividades que OdooBot (crons/automatizaciones) le asigna a los partners silenciados ya no dejan el aviso "Te asignaron ..." en la bandeja de entrada; las que asigna una persona sí. La migración marca como leída la bandeja (1.287 avisos).
- Los chats de WhatsApp de los partners del parámetro `cristal_agent.whatsapp_silenciar_partner_ids` (por defecto Joaco) nacen silenciados y la migración silencia y marca como leídos los existentes (eran 1.491 sin leer).
- El aviso "Desfijó su conversación con X" (uno por cada chat vencido que Odoo desfija a diario) se descarta en el cliente web (`static/src/js/avisos_silenciosos.js`).

## [18.0.1.63.1] — 2026-11-10

### Changed — Placa mayorista de granel rediseñada
Joaco: las etiquetas impresas sobre cada bidón quedaban corridas y no se entendía. Ahora la placa
(`_render_granel`) es: título → tres bidones de 20 L limpios en el escenario (`_hero_bidones`) →
tarjeta blanca "EN BIDONES DE 20 L" con la lista de productos en letra grande (`_granel_card`) →
promo y CTA. `_pauta_photos` devuelve etiquetas (`("GRANEL", label)`) para lo a granel.

## [18.0.1.62.2] — 2026-11-10

### Changed — Lo a granel se muestra en el bidón de 20 L
Joaco: "las placas mayoristas están hechas con los bidones de 5 cuando en realidad se hacen con
los de 20 L". En las placas mayoristas (`_pauta_photos`) cada producto "a granel" se muestra con
la foto del bidón plástico azul de 20 L (`static/img/bidon_20l.png`) y una etiqueta impresa con el
producto y "20 LITROS" (`placa.bidon_granel()`, `_granel_label()`). Los combos para la casa no cambian.

## [18.0.1.62.1] — 2026-11-10

### Changed — Placas con fotos REALES de los productos (sin IA)
Joaco: "las publicaciones no están buenas, error en las etiquetas; que las fotos las saque de
la variante de ese producto, se ven feas, muy IA". Las placas usaban fondos generados con IA
(Joaco, depósito, pallet con bidones "CRISTAL" que no existen) y los combos de consumidor final
una foto de Higgsfield con etiquetas inventadas ("limpito", "Demogante").
- `services/placa.py`: `render(..., products=[...])` arma la placa con las fotos de las variantes
  sobre un panel claro (sin fondo de IA); `render_combo()` nueva placa de combo para la casa con
  las fotos reales de lo que trae, su nombre, precio, suelto y ahorro.
- `cristal.agent.pauta`: `_pauta_photos()` (productos de la oferta o los más vendidos con foto,
  rotando), aplicado a placas de ruta, orgánico, historias y Río Cuarto;
  `generate_cf_combo_placas()` + cron lunes 8:00 (`placa_cf_<variante>_feed|story.jpg`);
  `regenerate_future_images(from_day)` rearma lo ya programado.
- Escenarios (static/img/escenas: cocina, lavadero, baño, pileta, almacén, depósito) generados SIN productos ni texto; los productos reales se recortan del fondo blanco y se paran en la mesada con sombra. Las fotos WEBP se abren importando WebPImagePlugin (Odoo no lo carga). El orgánico usa el Combo Emprendedor (no las ofertas de "1 caja de…").
- Recorte (`_cutout`): saca el fondo claro y sin color conectado
  con los bordes; lo que no tiene fondo para sacar va en tarjeta blanca. Sin fotos repetidas,
  cada producto en su celda y una o dos filas según el ancho real.
- Autotest 65.

## [18.0.1.61.1] — 2026-11-05

### Fixed — Las campañas dejaban a los clientes sin respuesta 12 h
Las plantillas de campaña ("Hola X. Como estas? …") mandadas con el usuario de Joaco cuentan
como "intervención manual" y pausaban a Claudio 12 h en cada chat. Entre el 20/10 y el 05/11,
37 de 92 clientes que respondieron una campaña quedaron sin respuesta (o con horas de demora):
Elisa, Claudia Vilchez (pedido de ruta perdido), Mónica Rubiolo, etc. El cron 160 (04/11) los
liberaba cada 5 min, pero el que respondía antes seguía sin respuesta.
- `whatsapp.message._takeover_only_templates`: al llegar un mensaje con takeover por
  "Intervención manual", si desde que empezó solo se le mandaron PLANTILLAS (nada escrito a
  mano), se libera y contesta Claudio en el momento. Un mensaje a mano o un /off lo mantienen.
- Autotest 63.

## [18.0.1.60.0] — 2026-11-05

### Changed — Claudio vende bien los combos para la casa
Joaco: "no es coherente a la hora de ofrecer los combos minoristas, no sabe ni qué tienen, mal
vendedor". Claudio tenía nombre y precio fijos en el prompt pero no qué traía cada combo (a Angy
le dijo "productos para toda la casa" y lo escaló a Joaco) y cotizar un combo salía en $0 y vacío.
- `services/cf_combos.py`: catálogo real (los combos de la caja): qué trae cada uno, aromas/colores
  a elegir, precio, suelto, ahorro y si hoy falta stock (⛔ HOY NO OFRECER). Va en el bloque
  estable del prompt "COMBOS PARA LA CASA".
- `create_sale_order`: un combo se arma con sus productos (líneas de combo, precio repartido como
  en la caja y la web); `choices` en la línea elige aromas/colores; el `client_summary` muestra el
  combo con su precio y debajo lo que trae. Rearmar no duplica.
- Prompt (migración): reglas de venta de combos en la sección 4b (recomendar uno según la
  necesidad, decir qué trae, precio, ahorro y envío; no preguntar "casa o revende" si nombró un
  combo; nunca escalarlo por no saber qué trae). Se saca el pedido de permiso de avisos (desde el
  04/11 llegan a todos) y se corrigen restos de "camión los miércoles" (es el jueves).
- Autotest 59: combos para la casa.

## [18.0.1.54.3] — 2026-11-03

### Changed — E-cheqs: ante la duda, se consulta (criterio de Sergio)

Sergio (03/11): mismo criterio que la conciliación de transferencias. Sin facturas
indicadas, el cheque se imputa solo si coincide (una factura del mismo importe, o las más
viejas que suman justo) o si la diferencia con una sola factura parece retención (hasta
10 %). Se sacó el último paso: si no hay coincidencia NO imputa a las más viejas, no
registra, no manda mail y consulta en «Administración · Agente» (`needs_review`). Con
facturas indicadas, la diferencia es retención solo si el cheque es menor y hasta un 10 %;
si no, también consulta. Sergio queda como seguidor del recibo: si el cliente responde
el mail, le llega. Arreglo: en los avisos del canal la mención a Sergio y el link al
registro salían como texto HTML (se armaba un str y se sumaba a un Markup, que lo escapa).

---

## [18.0.1.54.2] — 2026-11-03

### Changed — El cierre de preventa es el MIÉRCOLES 18 h (el día anterior al jueves)

Joaco, 03/11: "Miércoles 18 h". Hasta acá el módulo cerraba dos días antes (martes). Migración:
config a miércoles (2), KB #102, plantilla 252 y prompt en prod con "miércoles 18 h".
Default del campo, migración 1.54.0 (para instalaciones limpias) y autotest (casos 2 y 5)
en miércoles. El rescate sigue cerrando el miércoles 12 h.

---

## [18.0.1.54.0] — 2026-11-03

### Changed — La ruta del camión vuelve a salir los JUEVES (v1.35-1.53: miércoles)

Joaco, 03/11: "a partir de ahora la zona se hace los jueves, incluyendo esta zona Norte
de esta semana".

- Config: Río Cuarto sin reparto = jueves; cierre de preventa miércoles 18 h (1.54.2); rescate hasta
  el miércoles 12 h (día anterior a la salida, como siempre). Defaults nuevos en el modelo.
- Circuitos: jueves; primeras salidas Sur-Oeste 29/10, Norte 05/11, Este 12/11,
  Sur-Este 19/11. Migración: cada salida futura de miércoles pasa al jueves siguiente
  **con sus pedidos** (se recalcula el commitment_date) y no queda marcada como
  postergada; después se completan 12 semanas. KB #102 → "Ruta camión jueves";
  KB #89 sin reparto los jueves. Avisa por el canal interno qué salidas movió.
- Prompt v10 = v9 con jueves (se carga solo si la config estaba en v9). Los textos del
  bot siguen saliendo de la config (`rc_no_delivery_day`, `route_weekday`).
- Autotest: casos 2, 5, 6, 8 y 17 en jueves / miércoles.
- Plantillas WhatsApp ruta_* (252-256, en borrador) decían miércoles/lunes/martes: se
  corrigen por datos, no por código.

---

## [18.0.1.51.1] — 2026-11-02

### Fixed — E-cheqs: mail con etiquetas a la vista y retención inventada

Probado en staging: el mail salía con `<p>` escapados (Odoo 18 escapa un str; ahora va
como Markup) y, sin facturas indicadas, el cheque que coincidía justo con una factura se
imputaba a las dos más viejas y pedía certificado por la "diferencia". Ahora busca primero
una factura del mismo importe, después las más viejas que suman justo, después una sola
factura apenas mayor (hasta 10 %, eso sí es retención); si no, imputa a las más viejas
sin pedir certificado y avisa a Sergio para que lo revise.

---

## [18.0.1.51.0] — 2026-11-02

### Added — Modo administración, etapa 2: e-cheqs recibidos

Sergio (02/11): los e-cheqs recibidos se aceptan, se asienta el cobro y se valida, y sale
un mail desde admin@ pidiendo el comprobante de pago y el certificado de retención.
Nuevo `cristal.agent.admin.register_echeq(partner_id, check_number, amount, payment_date,
invoice_ids=None, bank_id=None, issuer_vat=None)`, que llama Claudio por RPC después de
aceptar el cheque en el Galicia:

- registra el cobro en el diario 35 con «Nuevo Cheque de Tercero», imputado a las
  facturas pasadas o a las más viejas del cliente hasta cubrir el importe, y lo valida;
  la diferencia queda abierta como retención; si el cheque ya está registrado no repite;
- manda el mail desde admin@ en el chatter del recibo con el texto del doc de Sergio;
  mientras `cristal_agent.admin_mail_ready` no esté en True (falta la redirección de
  DonWeb) el mail no sale y queda como nota en el recibo;
- los avisos van al canal «Administración · Agente» mencionando a Sergio (todo dentro
  de Odoo).

Caso 41 del autotest (texto del mail, sin crear cobros).

---

## [18.0.1.49.2] — 2026-10-29

### Changed — Envío a domicilio gratis desde $65.000 (para todos)

Joaco: "cambio, el envío a domicilio es gratis a partir de 65000". En la 1.49.0/1.49.1 el
de consumidor final (método 14, el de la web y de la regla #73 para la lista L.C 1) había
pasado a $49.000; el mayorista (método 1) ya estaba en $65.000. La migración pone el
método 14 en $65.000 y recarga el prompt v7 ("$6.500, gratis desde $65.000").

### Fixed — Claudio no confirmaba pedidos de consumidor final con envío

El servicio del envío de consumidor final ("Envío a domicilio GRATIS (Kit Cloro)") quedó
marcado con seguimiento de stock y `confirm_cf_order` pedía stock del envío. Ahora el
control de stock ignora servicios y líneas de envío (caso 40 del autotest).

---

## [18.0.1.48.0] — 2026-10-28

### Added — Claudio confirma solo los pedidos de consumidor final

- Tool `confirm_cf_order(partner_id, order_id, payment)`: confirma la cotización si es
  L.C 1, el cliente no es negocio, hay stock, y es envío en Río Cuarto / Las Higueras con
  dirección o retiro en el local; pago solo efectivo o transferencia. Avisa en el canal
  interno. Si algo falla devuelve `not_confirmed` con los motivos.
- Prompt v7: reglas de oro 2 y 5 y sección 4b. Autotest 40.

## [18.0.1.47.0] — 2026-10-28

### Added

- Contexto del cliente: el último mensaje automático de fidelización de los últimos 3 días
  (texto ya armado y su respuesta), con la instrucción de cotizar ese producto si quiere
  pedir. Con Claudio activo, cristal_fidelizacion ya no arma su propia cotización.

## [18.0.1.46.0] — 2026-10-28

### Added — Reseñas en Google

- Prompt v7: a un cliente que dice que le llegó bien o quedó conforme, Claudio le pide UNA
  vez una reseña con el link directo a "Escribir una opinión" de la ficha de Google.
- Las respuestas "Muy bien" a la encuesta de fidelización las contesta cristal_fidelizacion
  con el pedido de reseña; Claudio no escribe encima.

## [18.0.1.45.0] — 2026-10-28

### Added — Claudio le vende al consumidor final

- `create_sale_order(consumidor_final=true)`: lista L.C 1, sin compra mínima ni 20% de
  primera compra; envío solo en Río Cuarto / Las Higueras (lo cobra la regla #73: $6.500,
  gratis desde $65.000) o retiro en el local (método "Retirar en el Local"). Fuera de zona
  devuelve `blocked_cf_zone`. Devuelve `cf_note` con la escalera de venta y, si falta para
  el envío gratis, cuánto.
- Prompt v7, sección 4b: atender y vender al consumidor final (escalera combo → tamaño →
  complemento, permiso de avisos al cerrar).

### Changed

- KB 17, 22, 24 y 26 (derivar al consumidor final al local) quedan inactivas.

## [18.0.1.44.0] — 2026-10-28

### Added — Permiso para avisos por WhatsApp (sistema minorista)

- Tool `set_promo_consent`: anota si el cliente acepta avisos por WhatsApp (reposición y
  promos) o pide no recibir promos. Usa los campos de `cristal_minorista`; sin ese módulo
  no hace nada.
- El bloque del cliente dice si ya se le preguntó; la regla del prompt v7 pide preguntarlo
  una sola vez, al cerrar una cotización.

## [18.0.1.43.0] — 2026-10-27

### Added — Las mejoras propuestas en el informe de la 1.42

- **Informe semanal** (lunes 9 h, modelo `cristal.agent.weekly.report`, menú "Informes
  semanales"): respuestas, costo, costo por respuesta y **por pedido vendido**, % y motivos
  del modelo avanzado, cotizaciones, pedidos confirmados, pases a Joaco, controles que
  frenaron mensajes, nuevos "No contactar" y errores. Se publica en el canal interno.
- **Revisión semanal:** cada informe elige 20 conversaciones de Haiku al azar
  (`review_sample`); menú "Revisión semanal" para marcarlas Bien / Con error.
- **Fotos y PDF:** los que manda el cliente llegan ADJUNTOS al modelo (imagen / documento),
  también si vienen sin texto (antes se descartaban). `view_attachment` adjunta la imagen
  de verdad (antes devolvía base64 como texto). Con foto o PDF atiende el modelo avanzado.
  El log de la corrida no guarda los bytes.
- **Rechazos de WhatsApp** (diario): 131050 (bloqueó marketing) o 131026 dos veces (sin
  WhatsApp) → "No contactar". La migración revisa los últimos 120 días.
- **Recompra** (diario, máx. 15): a quien compra seguido (3+ pedidos) y ya pasó su
  intervalo habitual sin pedir, se le agenda un seguimiento para Claudio con los productos
  que suele llevar.

### Changed

- **Claves de API** solo en `ir.config_parameter` (el conector MCP podía leerlas de
  `cristal.agent.config`); el campo queda vacío y muestra "Guardada (…xxxx)".
- **Espera antes de contestar:** 10 → 15 segundos.

### Fixed

- **"Hoy no atendemos" bloqueado:** el control de "hoy estamos abiertos" no veía el "no"
  y frenaba justo el mensaje correcto (59 entre el 18 y el 26/10).
- **Builds de Odoo.sh descartados:** el autotest (que Odoo.sh corre en cada build) ya no
  depende del modelo configurado ni del gasto del día.
- Autotest: casos 37 y 38 (38 casos).

---

## [18.0.1.42.0] — 2026-10-27

### Changed — Costo por respuesta de ~US$ 0,13 a ~US$ 0,01, sin perder funciones

Medido del 20 al 27/10 (Sonnet 5.5): US$ 0,13 por respuesta; ~90 % se iba en escribir la
conversación de cada cliente en la caché de 1 hora (2x), que solo se reusaba segundos.

- **Caché:** lo fijo (tools + instrucciones + KB) sigue en 1 h; la conversación del
  cliente pasa a 5 min (1,25x).
- **Modelo:** Claude Haiku 5.5 atiende el día a día (cadencias y seguimientos incluidos).
  Claude Sonnet 5.5 entra por reglas fijas (`pick_model`): reclamo o cliente molesto, foto
  o PDF, pedido largo, institucional, comando de Joaco; o cuando Haiku lo pide con la tool
  nueva `ask_advanced_model`; o si Haiku se niega a responder (reintento).
- **Tope diario** (US$ 2, configurable): al pasarlo sigue solo con Haiku y avisa una vez
  en el canal interno. **Grupo de control** opcional (% de clientes con Sonnet).
- **Costo exacto:** se calcula por llamada con los precios del modelo que atendió (Haiku
  5.5 cargado; caché de 5 min y 1 h por separado; Haiku >100K tokens a 5x). La corrida
  guarda por qué se eligió el modelo.

### Added — Haiku más autónomo: contexto ya cargado

- El bloque del cliente trae sus **cotizaciones abiertas** y la **conversación reciente**
  (últimos 10 mensajes): no se contradice con lo ya dicho y ahorra la vuelta de
  `read_message_history`. Lo que con Haiku 4.5 fallaba (20 % fuera de zona, precios,
  promesas, feriados, bidones, duplicados) ya lo frenan los controles de envío (v1.33-1.39).

### Added — No contactar

- `res.partner.agent_opt_out` (+ motivo, fecha y etiqueta "No contactar"). Tool
  `mark_opt_out`: Claudio marca a quien dice claro que no le interesa, que no vende
  limpieza, que cerró o que no le escriban; `undo=true` si vuelve a pedir.
- Fuera de: cadencias, seguimientos (la actividad se cierra sin corrida), plantillas por
  iniciativa propia, envío de los lunes y avisos de la ruta. Si escribe él, se lo atiende.
- Autotest: casos 34 (modelo y costo), 35 (contexto del cliente) y 36 (no contactar).

---

## [18.0.1.41.0] — 2026-10-26

### Changed — Horario nuevo de la planta

Desde el 26/10/2026 la planta atiende de lunes a viernes de 8 a 13 y de 17 a 20 hs (el
sábado sigue de 9 a 13).

- `PLANT_HOURS` (abierto ahora / próxima apertura) con el horario nuevo.
- KB #89 (oficial), #70, #26 y #81: se reemplaza el horario viejo sin tocar el resto.

---

## [18.0.1.40.0] — 2026-10-21

### Fixed — Envío de los lunes (oferta semanal a mayoristas)

El cron #94 estaba apagado desde el 14/09. Prendido, mandaba la oferta vigente de mayor
prioridad (el 19/10 habría sido la promo de cierre de Sur-Oeste a 604 mayoristas) y le
ponía al cliente los primeros 300 caracteres de la descripción interna para Claudio.

- Ofertas: "Va en el envío de los lunes", "Texto para el cliente" (obligatorio, hasta 300
  caracteres) y "No mandar a los circuitos". Solo sale la oferta vigente marcada.
- Destinatarios: Mayoristas con teléfono, sin "Fuera de zona", fuera de los circuitos
  excluidos, sin takeover, sin plantilla recibida en las últimas 24 h y sin números
  repetidos. Envía con `from_cristal_agent` y respeta el flag de plantillas.
- Si no hay oferta marcada, avisa en el canal interno. Al terminar, deja el resumen ahí.
- Oferta #22 (pack de regalo) marcada, sin Sur-Oeste. Autotest: caso 33.

---

## [18.0.1.39.0] — 2026-10-21

### Fixed — Seguimientos con la ventana de 24 h cerrada salen por plantilla

Caso real: Margarita (run 11768). `send_whatsapp` devolvía `WINDOW_CLOSED`; Claudio decía
"no tengo template apropiado", escalaba a Joaco, y además anotaba en la ficha y en la
actividad que le había escrito.

- `send_whatsapp`: con la ventana cerrada manda solo el mismo texto (ya pasado por los
  controles de tono, promesas y precios) dentro de la plantilla genérica aprobada de la
  cuenta (`hola_mayorista_crm` en Cristal Mayorista: "Hola {{1}}. Como estas? {{2}}"),
  sin el saludo del texto. Sale con `from_cristal_agent` (no activa el takeover).
- No manda otra plantilla si la anterior (últimas 48 h) no se contestó
  (`TEMPLATE_PENDING`), ni textos de más de 900 caracteres. Cuando no sale, la respuesta
  trae `not_sent` para que Claudio no anote que le escribió.
- Si el canal no dice quién es el cliente, se busca por el número.
- `send_whatsapp_template` también manda con `from_cristal_agent`.
- Instrucciones de las actividades, de la cadencia de cotizaciones, prompt v7 y KB 30:
  nunca escalar por ventana cerrada; observación y cierre de actividad fieles a lo que pasó.
- Autotest: caso 32.

---

## [18.0.1.38.0] — 2026-10-15

### Fixed — Retiro en planta SIN compra mínima

Caso real: Valeria di Giovanni quiso mandar a buscar 1 bidón de Skip y Claudio se lo
negó por la compra mínima de $50.000. La compra mínima es solo para envíos.

- `create_sale_order(delivery_mode='retiro')`: sin compra mínima (ni la de Río Cuarto ni la
  de la ruta), sin flete ni salida del camión, y sin exigir localidad. Los avisos de
  mínimo ofrecen el retiro. Nuevo campo `sale.order.cristal_delivery_mode` (Envío /
  Retira en planta) en la cotización.
- Prompt v7: la compra mínima es solo con envío; si retira, nunca pedir mínimo.
- KB #19 y #59 corregidas (decían que el mínimo aplica siempre); KB #89 y #102: retiro
  sin mínimo.
- Autotest: caso 31.

---

## [18.0.1.37.0] — 2026-10-15

### Changed — Envío sin cargo de la ruta desde la configuración ($150.000)

- Nada fijo: cotizador, get_route_info y prompt leen `route_free_shipping_from` (el
  default del campo pasa a 150.000; se sacó el 99.000 de get_route_info, de la
  migración 1.35 y del prompt v6).
- Base del envío sin cargo: la misma que el mínimo — productos sin IVA, sin flete ni
  bidones nuevos (el bidón deja ~15% de margen; decisión de Joaco 15/10).
  Lógica única en `sale.order._cristal_apply_route_freight`.
- `sale.order.route_free_shipping_granted` ("Envío sin cargo acordado"): con True nunca
  se agrega flete (tampoco al re-cotizar); lo marca un vendedor; Claudio no puede.
- Upsell: entre el mínimo y el umbral, `free_shipping_upsell` dice cuánto falta y lista
  las promos vigentes (sin las de consumidor final) para sugerir UNA opción.
- Migración: KB #102 (base del umbral), KB #58 y #64 archivadas (20% a todos), envío
  acordado en S06319 y S06381, S06344 a la salida Sur-Oeste del 21/10 con flete si
  corresponde, 20% devuelto a S06359 (Any) y S06367 (Miriancordoba) que ya lo habían
  aceptado, prompt v7 recargado.
- Autotest: casos 28-30.

---

## [18.0.1.36.1] — 2026-10-14

### Changed — Claudio pasa a Claude Sonnet 5.5

- `anthropic_model` = `claude-sonnet-5-5` (antes `claude-haiku-4-5-20251001`).
- Modelos nuevos: thinking adaptativo con `output_config.effort` (campo nuevo
  "Esfuerzo de razonamiento", default medio), sin `temperature` (la rechazan),
  `fallbacks: "default"` ante una negativa (si la API no lo acepta, reintenta sin él).
- `max_tokens` 16.000 (el razonamiento cuenta dentro) y timeout 180 s.
- Costos: precios de Sonnet 5.5 / Opus 5.5 en `_prices_for_model`.
- Autotest: caso 27 (parámetros por modelo y precios).

---

## [18.0.1.36.0] — 2026-10-13

### Fixed — Errores de Claudio vistos en las conversaciones del 9 al 13/10

Incluye la 1.35 (ruta de los miércoles), que no estaba en producción.

1. **20% de primera compra SOLO Río Cuarto / Las Higueras.** `create_sale_order` lo saca
   a clientes de la ruta (truck_circuit_id) y de fuera de zona (`zone_discount_note`);
   el contexto del cliente dice si aplica; `send_whatsapp` bloquea los mensajes que lo
   ofrecen a quien no corresponde; el control de precios ya no acepta precios con 20%
   para esos clientes. Migración: se quita de las cotizaciones en borrador (S06359,
   S06367…), respetando el flete; KB #59 y prompt v7 actualizados.
2. **Localidades mal escritas.** Alias por código (Olver/olmberg/holver → Holmberg, Cnel
   Moldes, Vicuña, Mackena, Gral Cabrera, Deheza, Adelia, Río IV…) + parecido fonético /
   Levenshtein: si se parece pero no es exacta, `classify_city` devuelve `maybe` y Claudio
   PREGUNTA ("¿Se refiere a Holmberg?") en vez de marcar fuera de zona. Partner 83205 →
   Holmberg (Sur-Oeste).
3. **Feriados.** Calendario de feriados nacionales 2026-2027 + `config.closed_dates`. El
   contexto temporal y cada mensaje dicen si hoy se atiende; `get_route_info` avisa si la
   salida cae en un día cerrado; KB #101 reactivada.
4. **Sin compromisos propios.** Río Cuarto: "le confirmamos el día de entrega" (se bloquean
   mensajes que prometen día/horario). Fuera de zona: retiro en planta o transporte a
   cargo del cliente; "Joaquín te coordina el envío" bloqueado.
5. **Días de la ruta** calculados desde la fecha (escalaciones "entrega miércoles 14/10").
6. **Una escalación por pedido / cliente:** si ya hay un aviso de la cotización (72 h) o
   del cliente (24 h), se actualiza ese mensaje.
7. **Sin promesas de minutos:** "lo consulto y le confirmo hoy / el [próximo día hábil]".
8. **Sin stock:** la línea no se carga; vuelven `no_stock_lines` con alternativas del
   mismo tipo. Productos fuera de catálogo: decirlo y escalar una vez.
9. **Duplicados:** causa real = el bot adjuntó un id inventado (1), el mensaje salió y lo
   repitió con el PDF correcto. Ahora se validan los adjuntos (solo los que generaron las
   tools) y no se manda el mismo texto dos veces en 5 minutos.
10. **Cliente que no entiende / pide audio:** mensaje corto de una idea + escalar.
11. **Revendedor vs. institucional:** pregunta explícita antes de derivar a Compras.

Autotest: 26 casos (+8).

---

## [18.0.1.35.1] — 2026-10-05

Incluye 18.0.1.34.1 (sin muestras gratis) sobre la ruta de los miércoles. Autotest: 18 casos.

---

## [18.0.1.35.0] — 2026-10-02

### Changed — La ruta del camión sale los MIÉRCOLES (antes jueves)

Joaco ya cambió por MCP la config (Río Cuarto sin reparto = miércoles; cierre de
preventa lunes 18 h) y las plantillas 252-257.

- Circuitos: miércoles; primeras salidas Sur-Oeste 14/10, Norte 21/10, Este 28/10,
  Sur-Este 4/11. Migración: genera las salidas de los miércoles (12 semanas), pasa las
  cotizaciones en borrador de las salidas de jueves al miércoles anterior (con
  commitment_date nuevo), borra las salidas de jueves sin pedidos y, si alguna tiene
  pedidos confirmados, NO la borra y avisa a Joaco por el canal interno.
- Rescate: se avisa el lunes y se confirma hasta el martes 12 h (día anterior a la
  salida). Crons T-7 / T-1 / T+1 quedan miércoles previo / martes / jueves (son
  relativos a la fecha de la salida).
- Plantillas: el código busca `ruta_camion_rescate_lunes` y
  `ruta_camion_confirmacion_de_entrega_martes` (los nombres viejos quedan de respaldo).
- Textos del bot: el día sin reparto en Río Cuarto y el día de la ruta salen de la
  config/circuitos (`rc_no_delivery_day`, `route_weekday`), no están más fijos.
- KB #102 → "Ruta camión miércoles"; KB #89 (planta): sin reparto los miércoles.
- Prompt v7: jueves/martes → miércoles/lunes. Autotest: fechas nuevas + caso 17.
## [18.0.1.34.1] — 2026-10-05

### Removed — Promo de 3 muestras gratis por compras de +$60.000

Joaco: "que no se envíen más automáticamente con todos los pedidos +60".
- Se desregistra la herramienta `add_free_samples` (el archivo queda, sin importar).
- `create_sale_order` ya no devuelve `samples_hint` (no sugiere muestras ni las usa
  de upsell).
- Prompt v7: se saca la sección de la promo y el paso de muestras del CTA "YO"; la
  sección 9 ahora dice que no hay muestras gratis ni a pedido ni por monto.
- Autotest: caso 17 (sin muestras).

---

## [18.0.1.34.0] — 2026-10-02

### Fixed — Precios inventados

Caso real (02/10): un cliente pidió precios de jabones líquidos y detergentes;
Claudio le pasó Ariel y Skip a granel a $720/L (el precio del detergente Magistral)
cuando la Lista Mayorista los tenía a $664 y $656. La búsqueda "jabón líquido" no
traía los jabones a granel (se llaman "Jabon B/E ... a granel", sin "líquido").

- `search_products`: búsqueda sin importar acentos y **catálogo mayorista primero**
  por la palabra clave ("jabón líquido" → Jabon B/E Ariel/Skip/Extra a granel);
  instrucción explícita de usar solo precios de la lista devuelta.
- **Control de precios al enviar:** `send_whatsapp` no manda un mensaje con un precio
  por litro de un producto que no salió de las herramientas en esa conversación (o
  con un precio que no coincide; se admiten 20% de 1ra compra, niveles y precios de
  ofertas vigentes). El bot tiene que buscarlo; si vuelve a fallar, manda sin esos
  precios y avisa a Joaco.
- Prompt v7: regla 6 reforzada. Autotest: +2 casos (búsqueda de jabón, control).

---

## [18.0.1.33.1] — 2026-09-30

### Fixed — Bidones: el recambio es un canje, no "traerlos"

Joaco aclaró que el recambio es general: con envío, el cliente recibe los bidones
con producto y en ese momento entrega sus bidones vacíos **con tapa**; si retira, los
lleva a la planta. Solo si no tiene vacíos para canjear se cobra el bidón nuevo
($3.500). Antes los textos decían "si trae sus bidones", que a un cliente con envío
le da a entender que tiene que acercarlos.

- `create_sale_order` (resumen y nota), aviso automático al enviar, `search_products`
  y prompt v7: redacción de canje, con tapa, según envío o retiro.
- Migración 1.33.1: recarga el prompt y corrige el texto de bidones en la KB #89,
  #102 y #16.

---

## [18.0.1.33.0] — 2026-09-30

### Fixed — Claridad con el cliente: reglas de oro

Los clientes iban al local con cosas que Claudio les había dicho y eran erróneas.

- **Días y horas equivocados:** el servidor corre en UTC (3 h adelante) y el prompt
  armaba "hoy" y "hora de recepción" con `datetime.now()`. Casos reales: "mañana
  martes" dicho un martes; "tu pedido sale esta mañana" a las 21:26. Ahora todo sale
  en hora Argentina, con HOY / MAÑANA / PASADO MAÑANA ya calculados (día + fecha);
  el historial de mensajes también se muestra en hora Argentina.
- **Mensajes a horarios inapropiados:** los seguimientos automáticos salían a las
  00:57, 05:24 o 23:25. Ahora los crons que inician mensajes solo corren de 7:30 a
  21:30 (hora Argentina, todos los días). A quien escribe se le contesta siempre.
- **Bidones:** `create_sale_order` informa siempre cuántos bidones de 20 L lleva el
  pedido (canje de vacíos o $3.500 el bidón nuevo), lo incluye en `client_summary`
  y cobra el bidón correcto ([DA0355]) con `bidones_nuevos` (antes Claudio cargaba
  a veces el bidón c/canilla de $10.864).
- **Montos:** formato argentino ($105.256, no $105,256).
- **IVA:** no se menciona (el precio es el que figura).
- **Horarios:** una sola entrada oficial de dirección y horarios de la planta (L-V
  8:30-12:30 y 15:30-19:30; sáb 9-13); se archivan las duplicadas (13, 21, 25, 33,
  62, 68). La #101 ("HOY cerrado" del 28/09) se archivó a mano.
- **Prompt v7:** sección "REGLAS DE ORO" (bidones, nada confirmado hasta Joaquín,
  día + fecha, horarios oficiales, retiro en planta, precios de las herramientas,
  feriados con fecha, fechas de la ruta textuales y cierre con orden fijo).
- **Reparto ≠ retiro:** en una prueba Claudio dijo "los jueves no hay retiro en
  planta" (mezclaba "no hay reparto en Río Cuarto los jueves"). Todos los textos
  aclaran ahora que el jueves la planta SÍ abre para retiros.
- **Bidones también bajo el mínimo:** la nota de bidones sale aunque el pedido quede
  bloqueado por mínimo (general o de ruta).
- **Sanitizador:** también saca la muletilla después de un guión ("— perfecto,").
- **Aviso de bidones garantizado:** al enviar, si el mensaje habla de granel y no
  menciona los bidones (y Claudio no lo explicó en ese chat en 24 h), se agrega la
  aclaración del recambio ($3.500 el bidón nuevo). Mismo criterio que el sanitizador.
- **Autotest:** +5 casos (fecha Argentina, horario de contacto, bidones, tono, aviso).

---

## [18.0.1.32.0] — 2026-09-30

### Added — Ruta del camión mayorista (Fase 1)

Un camión por semana (jueves) a uno de 4 circuitos que rotan (Sur-Oeste → Norte →
Este → Sur-Este), desde el jueves 15/10/2026.

- **Modelos:** `cristal.agent.circuit` (+ localidades con alias) y
  `cristal.agent.route.departure` — las salidas son REGISTROS con estado (preventa /
  rescate / confirmada / postergada / realizada). Postergar = cambiarle la fecha.
  No se reusó `cristal.ruta.zona`: vive en `cristal_ruteo`, que depende de este
  módulo (se invertiría la dependencia) y modela otra cosa (clúster de visitas).
- **Tools:** `get_route_info` (nueva); `update_partner` normaliza la ciudad y
  resuelve zona + circuito; `create_sale_order` exige localidad y aplica mínimo,
  flete, fecha de entrega, etiqueta de circuito y escalamiento.
- **Reglas:** mínimo $75.000 y envío gratis desde $99.000, ambos sobre el subtotal de
  productos sin IVA **y sin el flete**. Flete $9.000 con `price_unit` fijo (no le
  entra el -20% global de la Lista Mayorista). Rescate: envío gratis desde $75.000 +
  producto de cortesía, cierre miércoles 12 h. Cierre de preventa martes 18 h hora
  Córdoba → UTC. Río Cuarto nunca jueves. Fuera de circuito: fuera_zona + escalamiento,
  sin ofrecer condiciones de envío.
- **agent_zone:** nuevo valor `ruta_camion`.
- **Plantillas ruta_*:** envío manual por tandas de 25 (aviso de paso, rescate) y
  crons T-7 / T-1 / T+1 creados INACTIVOS hasta que Meta las apruebe.
- **Autotest** (Ruta del camión → Autotest) + `tests/test_route.py`.
- **Prompt v6** (`claudio_v6.md`).

### Changed — Base de conocimiento

Nueva entrada **"Ruta camión jueves"** (prioridad 100). Archivadas (no borradas) por
contradecir la ruta:

| # | Entrada | Motivo |
|---|---|---|
| 3 | Mínimo de compra Mayorista | $50.000 para todos; en la ruta el mínimo es $75.000 + IVA |
| 4 | Filtros de calificación Mayorista | pide "facturar $50.000/mes" y "RC + 200 km" |
| 12 | Cuándo escalar a Joaco | dice que los audios no se procesan (la transcripción está activa) y takeover 1 h |
| 15 | Zona de entrega actual | solo RC/LH y "NO mandar lista fuera de zona" |
| 43 | Zona de entrega: RC y LH | reemplazada por la ruta del camión |
| 53 | Compra mínima mayorista $50.000 | "aplica a todo"; en la ruta es $75.000 + IVA |
| 96 | Entregas: solo por la mañana | su contenido pasó a "Ruta camión jueves" y al prompt v6 (+ RC nunca jueves) |

---

## [18.0.1.31.13] — 2026-09-07

### Fixed — "Perfumina/desodorante de pisos" = Limpiador Desodorante (no Perfume p/ropa)

El bot mapeaba "perfumina de pisos" al producto **Perfume p/ropa** (que es para la
ropa) y llegó a cotizar $36.000 por error (caso Julieta Castro). Perfumina /
desodorante / limpiador perfumado **de pisos** es el **Limpiador Desodorante**.

- **`search_products` (SYNONYMS):** `perfumina` y `desodorante` ahora expanden a
  "limpiador desodorante", para que el fallback interpretativo encuentre el producto
  correcto en vez de caer en Perfume p/ropa.
- **Prompt v5 (INTERPRETÁ):** se distingue explícitamente perfumina/perfume **para
  la ROPA** (= Perfume p/ropa) de perfumina/desodorante/limpiador perfumado **para
  PISOS** (= Limpiador Desodorante). Para pisos ofrece los dos formatos: **Base 1+80**
  (concentrado, 1 L rinde 80 L) o el **listo a granel** (Pino/Arpege/Citronella).
  Nunca cotizar Perfume p/ropa para pisos.
- **KB #100** (ya cargada en vivo, prioridad 95) refuerza lo mismo.

---

## [18.0.1.31.12] — 2026-08-25

### Changed — Granel se cotiza en bidones de 20 L (múltiplos de 20)

El granel va en bidones de 20 L: no existe 10/30/50. Antes la tool solo rechazaba
< 20 L, pero dejaba pasar 30, 50, etc.

- **`create_sale_order`:** para productos a granel, redondea la cantidad HACIA ARRIBA
  al próximo múltiplo de 20 (30 → 40) y lo informa en `bidon_note` para que el bot se
  lo comunique al cliente. Ya no pasan fracciones de bidón.
- **Prompt v5:** granel siempre en múltiplos de 20 (20/40/60/80/100), nunca 5/10/30/50.

Migración 1.31.12: recarga el prompt v5.

---

## [18.0.1.31.11] — 2026-08-25

### Changed — Política de entregas: solo por la mañana + pedido grande consultar

A pedido de Joaco, el bot ya debe SABER (no inventar):
- **Entregamos SOLO por la mañana** (RC y Las Higueras) — eso sí lo puede decir. Sigue
  sin comprometerse con hora exacta/ventana ni "te llama el chofer"; el día lo confirma
  el equipo.
- **Pedido grande o especial → consultar a Joaco** antes de comprometer la entrega.
- Nueva entrada de KB "Entregas: solo por la mañana" (política editable, prioridad alta).

Migración 1.31.11: recarga el prompt v5.

---

## [18.0.1.31.10] — 2026-08-25

### Fixed — El bot se metía a coordinar la entrega e interrumpía al humano

Caso real (Silvia): Joaco estaba coordinando la entrega a mano por la mañana
("entregamos por la mañana, ¿hay quién reciba?"). El bot, 2 h después, saltó
contradiciendo ("el reparto va entre 14 y 18 hs"), inventó que la llamaría el
chofer y re-preguntó por los bidones ya resueltos.

- **Takeover más largo:** cuando un humano responde a mano en el chat de un cliente,
  el bot se calla ahora **12 h** (config `human_takeover_hours`), no 1 h. Antes se
  vencía y el bot volvía a interrumpir mientras el humano seguía atendiendo.
- **Prompt v5:** **la entrega la coordina el equipo, NO el bot.** Prohibido inventar
  o comprometerse con día/hora/ventana de entrega o "te llama el chofer". Si un humano
  ya está coordinando en el chat, el bot NO se mete ni contradice.

Migración 1.31.10: setea `human_takeover_hours=12` y recarga el prompt v5.

---

## [18.0.1.31.9] — 2026-08-24

### Fixed — El bot perseguía a clientes que YA compraron (seguimientos fantasma)

Caso real (Silvia): hizo el pedido, Joaco lo confirmó A MANO y coordinó la entrega,
y al otro día el bot le escribía *"¿vas a querer los productos?"* pensando que la
venta nunca se gestionó. Causa: la cadencia miraba la fase (`phase_2_quoted`) y el
borrador, pero al confirmar la venta manualmente la fase NO avanzaba → seguía
siguiendo una cotización ya cerrada.

- **`cron_cadence_quoted` (revisá antes de consultar):** antes de mandar un
  seguimiento, chequea el estado REAL — si la última cotización de la oportunidad ya
  está **confirmada** (`sale`/`done`), corta la cadencia y avanza la fase. No se
  persigue a quien ya compró.
- **Nuevo hook `sale.order`:** al **confirmar** una venta (a mano o por el bot), la
  fase del lead avanza a "primera compra hecha" y se corta la cadencia. El estado del
  cliente queda siempre correcto — esto también arregla que clientes con varias
  compras siguieran figurando "en calificación" (raíz del 20% mal aplicado, caso Ariel).

(Solo código; el bump de versión dispara la actualización del módulo.)

---

## [18.0.1.31.8] — 2026-08-24

### Fixed — El bot inventaba el detalle y el total del pedido al cliente

Caso real (Silvia, S05696): el bot le escribió al cliente *"cerramos en $64.732"*
con 6 productos, cuando el pedido real (S05696) tenía **4 productos + bidones y
$59.400**. Rearmaba el resumen de memoria (desvirtuada tras las idas y vueltas) en
vez de usar los datos reales de la cotización.

- **`create_sale_order`** ahora devuelve **`client_summary`**: el detalle LITERAL del
  pedido real (productos, cantidades, subtotales y TOTAL exacto), + `client_summary_note`
  obligando a copiarlo textual.
- **Prompt v5:** prohibido inventar/agregar productos, cambiar cantidades o recalcular
  el total de memoria — se copia `client_summary` tal cual; el total es SIEMPRE el de
  la tool.

### Changed — Mandar SIEMPRE la lista de precios al cliente

A pedido de Joaco: a TODO cliente con interés comercial se le manda la Lista Mayorista
(PDF) sí o sí, aunque no la pida (única excepción: no repetir dentro de 24 hs). Prompt v5.

Migración 1.31.8: recarga el prompt v5.

---

## [18.0.1.31.7] — 2026-08-24

### Fixed — El 20% de primera compra se aplicaba a clientes que YA compraron

Caso real (Ariel, 3ra compra): el bot le aplicó el 20% de primera compra. Causa:
el prompt decía *"ante la duda, tratalo como primera compra (aplicá el 20%)"* y no
había ninguna validación real del historial — se confiaba en que el LLM infiriera
"primera compra".

- **Guardrail en `create_sale_order`:** cuenta las ventas confirmadas del cliente;
  si ya compró y se pasó un descuento tipo primera compra (≥15%), lo **bloquea** y
  cotiza a precio de nivel normal. Devuelve `previous_purchases`, `first_purchase_blocked`
  y `first_purchase_note` para que el bot NO le diga al cliente que le aplicó el 20%.
- **Prompt v5:** se da vuelta la regla — el 20% es SOLO para clientes sin NINGUNA
  compra; ante la duda NO se aplica; si figura "última compra"/"nivel" en el contexto,
  ya compró. La tool valida igual.

Migración 1.31.7: recarga el prompt v5.

---

## [18.0.1.31.6] — 2026-08-03

### Added — Promos con precio cerrado (campañas / Meta Ads), NO acumulables con el 20%

Joaco lanzó un AD de "Jabón Ariel y Skip a $600 el litro". El bot no debía sumarle
el 20% de primera compra encima (el descuento no es acumulable).

- `create_sale_order`: las líneas aceptan **`price_unit`** (precio por unidad FIJO).
  Cuando viene, esa línea usa ese precio y **NO se le aplica `discount_percent`** (ni
  el 20%). El precio fijo se fuerza al final para que Odoo no lo recompute desde el
  pricelist. Las líneas sin `price_unit` siguen igual (20% / lista normal).
- Prompt v5: regla de **promos con precio cerrado** — cotizar con `price_unit` = el
  precio de la promo y sin `discount_percent`; NUNCA acumular el 20% encima.
- Oferta cargada (`cristal.agent.offer` #8): "Ariel + Skip a $600/L", con la nota de
  no-acumulable, prioridad baja (no interfiere con el broadcast).

Migración 1.31.6: recarga el prompt v5.

---

## [18.0.1.31.5] — 2026-07-28

### Changed — Búsqueda de productos INTERPRETATIVA (no literal)

El cliente casi nunca usa el nombre exacto del sistema. `search_products` hacía
match de TODAS las palabras (AND), así que *"perfume textil"* no encontraba
*"Perfume p/ropa"* (falta "textil") → el bot escalaba o decía que no había.

- `search_products`: si el match exacto falla, **relaja la búsqueda** con un mapa
  de sinónimos del rubro (textil↔ropa, lavavajilla→detergente, hipoclorito→lavandina,
  aromatizante→perfume, etc.) + búsqueda por la **palabra clave** sola, y devuelve
  candidatos marcados como `approximate` para que el bot elija el que corresponde.
- `create_sale_order` (`_resolver_producto`): mismo fallback por palabra clave al
  resolver productos para cotizar.
- Prompt v5: regla de interpretar el pedido (ej: "perfume textil" = "Perfume p/ropa",
  "lavavajilla" = "Detergente") y NO escalar ni decir "no tenemos" por diferencias
  de wording.

Migración 1.31.5: recarga el prompt v5.

---

## [18.0.1.31.4] — 2026-07-27

### Fixed — Al etiquetar Mayorista, setear la Lista Mayorista en la ficha (raíz)

Complemento del fix de cotizaciones: `update_partner`, cuando agrega la etiqueta
**Mayorista**, ahora también fija `property_product_pricelist` = 'Lista Mayorista'
(salvo que se pase otra pricelist explícita). Así los partners consumidor final
re-etiquetados mayorista dejan de conservar L.C 1 en su ficha, y cualquier flujo
(no solo el bot) cotiza con la lista correcta. Corrige la raíz progresivamente a
medida que el bot toca cada cliente. (Solo código; no requiere migración.)

---

## [18.0.1.31.3] — 2026-07-27

### Fixed — CRÍTICO: cotizaciones mayoristas salían con L.C 1 (precio consumidor final)

`create_sale_order` pedía la 'Lista Mayorista', pero Odoo **pisaba el pricelist del
pedido con el del partner** (`pricelist_id` se recomputa desde `partner_id`). Los
partners que eran consumidor final y se re-etiquetaron Mayorista conservaban su
`property_product_pricelist` = **L.C 1**, así que la cotización salía con precios de
consumidor final y se la pasaba al cliente (caso real: Sandra, S05330).

- Ahora la tool **fuerza SIEMPRE la Lista Mayorista** después de crear/reusar el
  borrador, **recomputa el precio de cada línea** desde esa lista y **reaplica el
  descuento** (cambiar el pricelist lo resetea).
- Resolución de pricelist **estricta**: si no existe la 'Lista Mayorista', NO cae a
  la del partner — devuelve error y escala. Nunca más L.C 1 en una cotización mayorista.

(Solo código; no requiere migración.)

---

## [18.0.1.31.2] — 2026-07-22

### Added — Lista de precios de UN solo nivel (ej: Oro para cliente preferencial)

`generate_pricelist_pdf` acepta un parámetro nuevo **`only_level`** (`bronce` /
`plata` / `oro`). Cuando se pasa, el PDF sale con **una sola columna de precio**
de ese nivel (con el descuento ya aplicado: plata −5%, oro −10%), el box de
niveles se reemplaza por un badge del nivel elegido, y el footer/nombre de archivo
lo reflejan. Ideal para mandarle a un cliente preferencial su precio final sin
mostrarle los otros niveles. Sin el parámetro, sigue saliendo la lista de 3
columnas de siempre. (Solo código; no requiere migración.)

---

## [18.0.1.31.1] — 2026-07-22

### Changed — Target mayorista afinado (comercios que revenden) + etiquetado temprano

Joaco marcó que Claudio derivaba mal: muchos dicen *"es para mi despensa"* (revenden
en su comercio) y el bot lo interpretaba como uso propio → derivaba a Compras.

- **Comercio propio = REVENDE = MAYORISTA.** Prompt v5: si el cliente tiene o arma un
  local donde le vende al público (despensa, kiosco, almacén, minimercado, dietética,
  verdulería, forrajería, ferretería, bazar, polirrubro, distribuidora, etc.) → es
  mayorista, NO uso propio. Derivar a Compras SOLO si es indudablemente institución de
  otro rubro para consumo propio (fábrica, escuela, hospital, oficina, etc.).
- **Ante la duda → ES MAYORISTA:** no derivar, no frenar; etiquetar, **mandar la lista**
  y seguir. Si se confirma, se pregunta sin frenar la venta.
- **Etiquetar al primer indicio:** al mínimo indicio de mayorista, `update_partner(
  category_to_add='Mayorista')` de una, sin esperar a cerrar la calificación.

Migración 1.31.1: recarga el prompt v5.

---

## [18.0.1.31.0] — 2026-07-22

### Changed — Iteración comercial: tono, canal con Joaco, autonomía, fuera de zona

Sobre datos reales de producción (534 runs / 1040 mensajes salientes en la
semana). Los problemas eran de formas y de negocio, no técnicos.

- **Tono garantizado (costo $0).** El prompt prohíbe las muletillas de festejo
  ("Perfecto", "Excelente", "Genial", etc.), pero Haiku igual las metía en
  **~13,5% de los mensajes** (1 de cada 7). Nuevo sanitizador determinístico
  `helpers.sanitize_tone()` que las saca del texto SALIENTE al cliente antes de
  enviarlo (`send_whatsapp`), sin costo de tokens. Conservador: solo actúa sobre
  muletillas de apertura, no sobre adjetivos legítimos. El canal interno no se toca.
- **Se elimina el chat con Joaco por WhatsApp.** A pedido de Joaco. `escalate_to_joaco`
  ahora escala **SOLO al canal interno de Odoo** (se quitó `_notify_owner_whatsapp`
  y el envío de la plantilla a su WhatsApp). Se agrega **throttle anti-repetición**
  al canal interno (no repite una escalación parecida en 6 h). `notify_owner_via_whatsapp`
  pasa a `False`.
- **Ultraautonomía: cero actividades para Joaco.** `cron_pending_activities` ya no
  crea una actividad manual para Joaco cuando un cliente se "traba": cierra la
  actividad y deja el log. Si de verdad necesita a Joaco, el bot escala por el
  canal interno.
- **Fuera de zona: SÍ se vende (retiro por comisionista).** Prompt v5: los clientes
  fuera de Río Cuarto/Las Higueras ya no se rebotan — se cotiza y vende normal con
  retiro por comisionista/encomienda en la planta de RC, y se los clasifica por
  ciudad/zona para la futura ruta de reparto. (Antes el prompt decía "no cotices",
  pero el bot ya vendía así igual — se oficializa y se pule.)
- **Calificación menos fría (dar valor primero).** Prompt v5: si el cliente abre
  pidiendo precio/lista/producto, el bot da eso PRIMERO (con el 20% OFF) y mete la
  pregunta en el mismo mensaje. Ya no condiciona la lista a que dé el email antes;
  el email se pide cuando hay interés. Menos interrogatorio, más venta.
- **Datos de transferencia en la KB.** Nueva entrada de conocimiento con los datos
  bancarios reales (Brubank / alias / CBU) para que el bot NUNCA invente un CBU
  (caso Juliana, a quien le pasó un CBU inexistente). El prompt apunta a usarlos textual.

Migración 1.31.0: recarga el prompt v5 y apaga `notify_owner_via_whatsapp`.

---

## [18.0.1.30.0] — 2026-07-06

### Fixed — El broadcast semanal mandaba el NOMBRE en vez de la oferta

El template `oferta_semanal_general` tiene {{1}} = nombre (campo automático) y
{{2}} = un solo texto libre. El broadcast pasaba DOS variables `[nombre, oferta]`,
así que el nombre caía en {{2}} y la oferta se perdía → salía *"Oferta de la
semana: <nombre del cliente>"* sin la promo. Ahora pasa **una** variable (la
oferta). Sin esto, disparar el cron mandaba mensajes vacíos de contenido.

### Added — CTA "YO" → avanza con el Combo Emprendedor

Para el broadcast del combo (responder "YO"): el bot ahora reconoce un "YO" como
intención de compra del Combo Emprendedor y avanza directo — cotiza el combo con
20% OFF, agrega las 3 muestras, detalla la lista literal y manda el PDF.

Migración 1.30.0: recarga el prompt.

---

## [18.0.1.29.0] — 2026-07-03

### Fixed — El bot no detallaba la cotización/combo (decía solo "sale $X")

El bot ofrecía el Combo Emprendedor o cotizaba diciendo solo el total ("te armé
el combo, sale $62.000 y van 3 muestras") sin listar los productos ni adjuntar el
PDF. Prompt reforzado: **prohibido decir solo "sale $X"** — el mensaje TIENE que
listar productos + cantidades (campo `lines`), nombrar las muestras gratis, y
adjuntar el PDF. Ejemplo de formato correcto incluido en el prompt.

Migración 1.29.0: recarga el prompt.

---

## [18.0.1.28.0] — 2026-07-02

### Added — Promo "3 muestras gratis" por compras +$60.000

Nueva promo (Meta Ads): compra > $60.000 → 3 muestras gratis (botellitas ~500ml),
acumulable con el 20% OFF.
- Nueva tool **`add_free_samples`**: identifica las muestras en stock (productos
  con "Muestra" en el nombre), las relaciona con su granel, y elige 3 de productos
  que el cliente **NO** compra (si ya lleva todo, 3 al azar). Las agrega GRATIS a
  la cotización y devuelve el **precio por litro** de cada granel para comunicarlo.
- Umbral $60.000 como **upsell**: si el total está por debajo, el bot ofrece las
  muestras como gancho para llegar. Solo se envían si llega a $60.000.
- `create_sale_order` devuelve `samples_hint` para guiar al bot.
- Seguimiento automático a **+2 días** (cómo va la venta + qué le parecieron las
  muestras) vía actividad del bot.

Migración 1.28.0: recarga el prompt.

---

## [18.0.1.27.0] — 2026-07-02

### Fixed — Combo Emprendedor: base 500cc → 1 lt

La línea del Combo Emprendedor que usaba la variante "Base Limpiador Desodorante
(1+80) Arpege, **500cc**" pasa a la de **1 litro** (decisión de Joaco). Migración
1.27.0 hace el swap (el modelo del combo no está expuesto al conector MCP).

---

## [18.0.1.26.0] — 2026-07-02

### Fixed — A Joaco no le llegaban los avisos (spam de escalaciones)

El bot escalaba el MISMO pedido a Joaco muchas veces seguidas; Meta acepta la
plantilla repetida ("sent") pero deja de entregarla → Joaco no recibía nada.
`escalate_to_joaco` ahora **throttlea**: si ya se avisó algo parecido en las
últimas 6 h, no lo repite por WhatsApp (el canal interno queda de log).

### Added — Checklist antes de confirmar un pedido

Antes de avisar "PEDIDO LISTO", el bot ahora: (1) confirma la **dirección de
entrega** exacta con el cliente; (2) pregunta si tiene los **bidones de 20 L**
para el recambio — si NO los tiene, informa **+$3.500 por cada bidón** y lo suma.

### Changed — Siempre adjuntar el PDF de la cotización

Reforzado en el prompt: nunca cotizar sin mandar el PDF adjunto (caso Abigail
Juárez, que no recibía el archivo).

Migración 1.26.0: recarga el prompt.

---

## [18.0.1.25.0] — 2026-07-02

### Fixed — Las notificaciones al operador quedaban en "sent" (no llegaban)

El partner operador había quedado resuelto con el número SIN el 9
(`+543585481191`). Meta acepta esos envíos ("sent") pero NO los entrega. El
WhatsApp real de Joaco es `+5493585481191` (con 9, partner "Joaco Ramello").
Migración 1.25.0: re-resuelve el operador prefiriendo el número CON el 9, así los
avisos se entregan de verdad. (En producción ya se corrigió en caliente.)

---

## [18.0.1.24.0] — 2026-07-02

### Fixed — Notificaciones al operador llegaban VACÍAS

La plantilla `hola_mayorista_crm` tiene `{{1}}` = nombre (campo automático) y
`{{2}}` = UN solo texto libre. `escalate_to_joaco` pasaba DOS variables, así que
el nombre caía en `{{2}}` y el mensaje real se perdía → a Joaco le llegaban avisos
vacíos ("Hola Carlos Ramello. Como estas? Carlos -"). Ahora pasa **una** variable
(el mensaje), igual que la cadencia.

### Fixed — El bot no podía sacar un producto de la cotización

No existía forma de quitar una línea de un presupuesto (solo agregar/mergear), así
que ante "sacame el desengrasante" el bot quedaba trabado. Nueva tool
**`remove_quote_product`**: quita el producto del draft del cliente, recalcula el
total y avisa si queda por debajo del mínimo.

### Fixed — El número operador ya no recibe cadencias/ofertas de cliente

El partner operador (WhatsApp de Joaco) se excluye de `cron_cadence_quoted` y del
broadcast de ofertas: aunque tenga una opp/cotización histórica, nunca se le manda
comunicación de cliente.

Migración 1.24.0: recarga el prompt (nueva tool).

---

## [18.0.1.23.0] — 2026-07-02

### Added — Nombre en los chats de WhatsApp (no el número)

Los chats de WhatsApp mostraban el número (ej: `5493585734625`). Ahora muestran
el **nombre del contacto** (perfil de WhatsApp, ya guardado en `whatsapp_partner_id`):
- **En vivo:** cada mensaje entrante sincroniza el nombre del canal con el nombre
  real del contacto (`_sync_whatsapp_channel_name`, idempotente).
- **Backfill:** migración 1.23.0 renombra todos los chats existentes (~1600).

Si el contacto no tiene nombre de perfil (solo número), el chat queda con el número.

---

## [18.0.1.22.0] — 2026-07-02

### Fixed — Calificación: no rebotar mayoristas reales

Claudio derivaba a Compras a mayoristas claros (ej: "micro emprendimiento de
limpieza"). Prompt reforzado: **micro-emprendimiento/emprendedor de limpieza =
MAYORISTA** (atenderlo, no derivar); derivar a Compras SOLO si es empresa/institución
para consumo propio de otro rubro; **ante la duda, PREGUNTAR — nunca derivar por
las dudas** (rebotar un mayorista real = error grave).

### Added — Operador por WhatsApp (reemplaza el chat interno)

El canal interno de Odoo se reemplaza por el **WhatsApp de Joaco (3585481191)**:
- **Saliente:** las escalaciones/urgencias/confirmaciones le llegan a Joaco por
  WhatsApp con la plantilla `hola_mayorista_crm` (el canal interno queda como log
  de respaldo).
- **Entrante:** los mensajes DESDE el número de Joaco se tratan como **órdenes del
  operador** (el bot obedece, ejecuta sobre los clientes y le responde por su
  WhatsApp) — **NUNCA como cliente** (no le vende ni lo califica).
- Config: `owner_whatsapp_number`, `owner_whatsapp_partner_id`,
  `notify_owner_via_whatsapp`. Nuevo `dispatch_agent_for_owner_whatsapp`.

Migración 1.22.0: recarga el prompt + resuelve/crea el partner operador.

---

## [18.0.1.21.0] — 2026-06-26

### Fixed / Changed — Claudio máquina de vender: cotización, mínimos, stock, autonomía

- **Cotización ÚNICA por cliente:** `create_sale_order` reusa el borrador abierto y
  mergea líneas — nunca más varios presupuestos para el mismo cliente.
- **Mínimo a granel 20L por producto, SIN excepción:** la tool rechaza líneas de
  granel con menos de 20L.
- **Mínimo de compra $50.000 con piso duro $39.990:** no se cotiza/envía por menos
  de $39.990; entre 39.990 y 50.000 avisa `upsell` para empujar a 50k.
- **Stock:** los productos de distribución/secos sin stock se marcan (`sin_stock`)
  para ofrecer alternativa / escalar; los granel de fabricación siempre disponibles
  (usa `is_storable`, compatible Odoo 18).
- **Cadencia de cotización:** seguimientos días 1 y 3; a los **+7 días sin
  confirmar la cotización se cancela sola** (`action_cancel`) y se manda un mensaje
  de reenganche ("se canceló por el tiempo, ¿la reactivamos para no perder el 20%?").
- **Actividades siempre al bot, NUNCA a Joaco** (`schedule_activity`).
- **Prompt v4 reforzado:** cotización única, precisión de producto (líquido de
  lampazo ≠ lampazo), stock → alternativa → escalar, mínimos + upsell, y
  **autonomía total** (escalar solo problemas graves tipo "Flor Gramajo").

Migración 1.21.0: recarga el prompt v4.

---

## [18.0.1.20.0] — 2026-06-26

### Changed — Usuarios permitidos por plantilla de WhatsApp (según cuenta)

Se setea `allowed_user_ids` en las plantillas según la cuenta:
- **Crilimp (8)** → Joaquín (18)
- **Ventas (9)** → Joaquín (18) + Alejandra (725)
- **Compras (5)** → Guillermo (15) + Sergio (2) + Joaquín (18)
- Info (3): sin cambios.

Migración 1.20.0 (bulk por cuenta). Las plantillas nuevas se asignan aparte.

---

## [18.0.1.19.0] — 2026-06-26

### Changed — Ocultar apps "avanzadas" del menú (solo Sergio y Joaquín)

Para despejar el menú superior del personal (Alejandra, etc.), se ocultan 7 apps
dejándolas visibles solo para Sergio (2) y Joaquín (18):
**Aplicaciones, Eventos, Empleados, Sitio web, Planeación, Suscripciones e
Información (Knowledge).**

- Nuevo grupo `group_apps_internas` (solo Sergio/Joaquín).
- Migración 1.19.0: gatea el menú raíz de esas apps a ese grupo, buscándolos por
  nombre (es + en) para no depender de xmlids internos. Lo que no matchea se ignora
  (no rompe el deploy). Reversible.
- No se tocan permisos funcionales de nadie; es solo visibilidad de menú.

---

## [18.0.1.18.0] — 2026-06-26

### Changed — Acceso restringido: solo Sergio y Joaquín ven el módulo

El menú raíz de Cristal Agent no tenía grupo → lo veía todo el personal (Alejandra
incluida). Ahora:

- Nuevo grupo `group_cristal_agent_access` (Cristal Agent · Acceso interno) con
  **solo Sergio (id 2) y Joaquín (id 18)**.
- El menú raíz `menu_cristal_agent_root` queda restringido a ese grupo → el resto
  del personal ya no ve ni entra al módulo.
- Se gestiona desde Ajustes → Usuarios (el grupo es administrable; `noupdate`).
- No se tocó el acceso a los modelos (el bot y el conector entran por API/sudo,
  restringirlos los rompería); la restricción es de menú/visibilidad, que es lo
  que saca a Alejandra del módulo.

(Mismo criterio aplicado al módulo "Reporte Plan Control" — `quimica_cristal_reporte_mensual` v18.0.1.2.0.)

---

## [18.0.1.17.0] — 2026-06-26

### Fixed — El bot no encontraba el template de seguimiento (escalaba en vez de mandar)

`send_whatsapp_template` buscaba el template solo por el campo `name` ("Hola
Mayorista crm"), pero el bot pasaba el nombre técnico `template_name`
("hola_mayorista_crm") → "template no existe" → el bot escalaba a Joaco en vez de
mandar el seguimiento con ventana cerrada.

- **FIX:** ahora busca por `name` **o** `template_name` (case-insensitive). El bot
  puede pasar cualquiera de los dos.

### Added — Catch-up del backlog de cotizaciones

- `cron_cadence_quoted` ahora hace **catch-up**: las cotizaciones que nunca tuvieron
  seguimiento (`last_cadence_step_executed < 0`) reciben **un toque** aunque estén
  fuera de los días [1,3,7]. Las nuevas siguen el ritmo normal 1/3/7.
- **Migración 1.17.0:** resetea el contador de las cotizaciones en cola
  (`phase_2_quoted`) para que en la próxima corrida del cron se disparen **todas**
  los pendientes — ahora que el template funciona.

---

## [18.0.1.16.0] — 2026-06-24

### Added — Seguimiento autónomo de cotizaciones (días 1/3/7)

Faltaba la única cadencia que quedaba manual (el ida y vuelta del canal interno):
el seguimiento de **cotizaciones enviadas**. Había crons autónomos para post-muestra
(Fase 2) y post-compra (Fase 3), pero ninguno para `phase_2_quoted`.

- **Nuevo cron `cron_cadence_quoted`** (cada 6hs, activo): para cada oportunidad en
  "Cotización enviada" sin cerrar, a los días **1, 3 y 7** desde la cotización
  (referencia = última `sale.order` colgada de la opp), dispara al bot para que
  mande un seguimiento **autónomo** (recuerda total + 20% off + formas de pago).
  Máx 3 toques y para. Si el cliente responde/compra, la fase cambia y se corta.
- **Sin canal interno**: el bot manda solo — `send_whatsapp` si la ventana 24hs
  está abierta, o el template **`hola_mayorista_crm` (236)** rellenando el texto
  libre `{{2}}` si está cerrada. No escala a Joaco.
- `create_sale_order` ahora marca `agent_managed=True` en la opp y resetea el
  contador de cadencia para que el seguimiento arranque limpio desde la cotización.
- Nuevo flag `enable_quoted_cadences` (default ON) en Configuración → Habilidades.

**Dependencia:** el seguimiento con ventana cerrada necesita que Meta **apruebe el
template 236** (`hola_mayorista_crm`); hasta entonces, los seguimientos con ventana
abierta funcionan y los de ventana cerrada quedan a la espera.

---

## [18.0.1.15.0] — 2026-06-24

### Changed — El bot opera como OdooBot (se da de baja el usuario Claudio)

Para no pagar una licencia de usuario dedicada, el bot deja de actuar como el
usuario **Claudio** (res.users 721 / res.partner 80799) y pasa a operar como
**OdooBot** (res.users 1 / res.partner 2), el usuario de sistema (sin costo).

- **Config** (en vivo): `bot_user_id` → OdooBot (1), `bot_partner_id` → OdooBot (2).
- **Código**: todos los fallbacks hardcodeados a 721/80799 ahora apuntan a 1/2
  (`create_lead`, `confirm_sample_sent`, `send_whatsapp`, `escalate_to_joaco`,
  `read_message_history`, `prompt_builder`, `__init__` post-init). `INTERNAL_PARTNER_IDS`
  suma el partner de OdooBot (2).
- **Migración 1.15.0**: reasigna a OdooBot todo lo que estaba como Claudio —
  oportunidades (crm.lead, incl. archivadas), actividades (mail.activity) y órdenes
  de venta (sale.order) — para poder dar de baja el usuario Claudio sin dejar
  registros colgados.

Tras el deploy, Joaco puede archivar/eliminar el usuario Claudio (721) y liberar
la licencia.

---

## [18.0.1.14.0] — 2026-06-23

### Fixed — CRÍTICO: la transcripción de audio bloqueaba el webhook

En v1.13.0 la transcripción corría **sincrónicamente dentro del `create()` del
mensaje**, o sea **dentro del request del webhook de Meta**. Una nota de voz
disparaba una llamada HTTP a OpenAI (hasta 60s) que **bloqueaba la respuesta a
Meta**; con timeouts repetidos, Meta corta la entrega y dejan de entrar mensajes
(de cualquier tipo). Se neutralizó en caliente apagando `enable_audio_transcription`
por config; este release lo arregla de raíz.

- La transcripción ahora es **100% asíncrona**: el webhook solo **marca** el audio
  (`memory.enqueue_pending_audio`) y responde al instante. La llamada a OpenAI
  corre en el **cron** (`cron_process_debounced`), fuera del camino del webhook.
- Las notas de voz **siempre** van por la cola async (sin importar el debounce),
  para que OpenAI nunca pueda volver a colgar la recepción.
- Nuevo campo `cristal.agent.memory.pending_audio_att_ids` (Json) que encola los
  ids de attachment de audio a transcribir.
- El cron junta la transcripción con el texto pendiente (`[nota de voz] …`) y
  dispara un único run. Si no se puede transcribir y no hay texto, avisa a Joaco.
- Timeout de la llamada a OpenAI bajado 60s → 30s (defensa extra).

### Nota operativa
Tras deployar, re-activar `enable_audio_transcription` en Configuración (quedó
apagado por la mitigación en caliente). Recordar que el rebuild del deploy puede
pausar el webhook de Meta → re-verificarlo.

---

## [18.0.1.13.0] — 2026-06-23

### Added — Lector de notas de voz (transcripción de audio)

La API de Claude no acepta audio (solo texto, imágenes y PDF). Hasta ahora las
notas de voz que mandaba un cliente se perdían en silencio (el inbound cortaba al
no encontrar texto). Ahora:

- **Nuevo `services/transcription.py`**: toma el `ir.attachment` de audio (.ogg/opus
  de WhatsApp) y lo transcribe con **OpenAI** (`gpt-4o-transcribe`) vía
  `requests`/multipart. Devuelve el texto o `None` si falla.
- **`whatsapp_message._maybe_trigger_agent`**: si llega un mensaje sin texto pero
  con audio adjunto, lo transcribe y lo procesa como si el cliente lo hubiera
  escrito (con prefijo `[nota de voz]`). El resto del flujo (debounce, Claude,
  cotización) sigue igual.
- **Si la transcripción está apagada o falla**: el bot avisa a Joaco por el canal
  interno para que escuche el audio a mano (ya no se pierde en silencio).
- **Config** (`cristal.agent.config`): `enable_audio_transcription` (default OFF),
  `openai_api_key` (guardada en `ir.config_parameter`), `transcription_model`
  (default `gpt-4o-transcribe`), `transcription_language` (default `es`). UI en
  Configuración → 🔑 API de Anthropic.
- **Prompt v4**: explica el prefijo `[nota de voz]` y que las notas de voz que no
  se pueden transcribir las escala el sistema solo.

### Migration
- `migrations/18.0.1.13.0/post-migration.py`: recarga el prompt v4 y fija defaults
  de transcripción (queda **apagada** hasta que se cargue la OpenAI API Key).

---

## [18.0.1.12.0] — 2026-06-23

### Fixed — La cotización SIEMPRE cuelga de una oportunidad

`create_sale_order` quedaba "en el aire": creaba la sale.order pero no la ligaba a
ninguna oportunidad ni movía el pipeline. Ahora:
- Busca la oportunidad abierta del cliente (o **la crea** si no existe) y setea
  `order.opportunity_id`, así la cotización aparece en el CRM colgada del lead.
- Avanza la fase a **Propuesta enviada** (`phase_2_quoted`) y deja un mensaje en
  el chatter de la oportunidad.

### Added — Combo Emprendedor (combo fijo configurable)

- Nuevo modelo `cristal.agent.combo.line` + campos en `cristal.agent.config`
  (`combo_emprendedor_active/name/pitch/line_ids`): cargás un combo fijo
  (productos + cantidades) desde Configuración → Habilidades.
- `prompt_builder` inyecta el combo activo al contexto del bot ("🎁 COMBO
  EMPRENDEDOR"). El bot lo ofrece a los clientes que **arrancan** y lo cotiza con
  el **20% off** de primera compra (borrador, Joaco confirma).
- Prompt v4 actualizado con el puntero al combo.

### Migration
- `migrations/18.0.1.12.0/post-migration.py`: recarga el prompt v4 y fija el
  nombre por defecto del combo.

---

## [18.0.1.11.4] — 2026-06-15

### Changed — Fase 1: vendedor que cotiza, sin muestras (prompt v4)

Cambio estratégico del flujo comercial. Se elimina la entrega de muestras y el
bot pasa a comportarse como vendedor que asesora, dice precios y cotiza.

- **Sin muestras:** se quita todo el flujo de muestras (kit fijo, detección de
  confirmación, cadencia post-muestra). Si piden muestra, el bot reorienta al
  gancho nuevo. Flag `enable_confirm_sample=False`.
- **Gancho = 20% OFF primera compra** (reemplaza la muestra como gancho).
- **El bot dice precios y cotiza:** prompt `claudio_v4.md`. Puede consultar
  precios (`search_products` sobre Lista Mayorista) y armar cotizaciones
  (`create_sale_order`) en **BORRADOR**; la venta la **confirma Joaco**.
- **`create_sale_order`** acepta `discount_percent` (20 para el gancho de primera
  compra, aplicado a todas las líneas). **`search_products`** ahora calcula el
  precio sobre la Lista Mayorista (no la del partner) para cotizar bien.
- **KB:** se da vuelta la regla "PROHIBIDO pasar precios" (ahora el bot cotiza en
  borrador y Joaco confirma) y se desactivan las entradas de KB de muestras.
- Flags `enable_create_sale_orders` y `enable_generate_quote_pdf` en True.

Pendiente Fase 2: "Combo Emprendedor" (combo fijo configurable) para los que
arrancan.

### Migration
- `migrations/18.0.1.11.4/post-migration.py`: recarga prompt v4, ajusta flags,
  reescribe la KB de precios y desactiva la KB de muestras.

---

## [18.0.1.11.3] — 2026-06-15

### Changed — Lista de Precios: 3 columnas de nivel por producto

Sobre el rediseño 1.11.2, se reponen las **3 columnas de precio por nivel**
(BRONCE / PLATA −5% / ORO −10%) en cada fila, manteniendo todo lo demás
(líquidos primero, líneas visibles, columna UNIDAD, "a consultar" si no hay
precio). Encabezados con el % de descuento para que se entienda de una.

---

## [18.0.1.11.2] — 2026-06-15

### Changed — Rediseño de la Lista de Precios Mayorista (PDF)

`generate_pricelist_pdf` rediseñado, más claro y mejor segmentado:

- **Líquidos primero:** dos secciones con banner — *"LÍQUIDOS A GRANEL ·
  Fabricación propia"* (Fabricación + Fraccionado) arriba, *"DISTRIBUCIÓN · Línea
  seca y reventa"* abajo.
- **Nombres de línea visibles:** sub-header por línea (Línea Lavandería,
  Detergente, Desengrasante, Lavandina, etc.), ordenadas comercialmente.
- **Precios más claros:** columna UNIDAD ("x litro" / "x unidad") + un único
  precio mayorista (base) por fila; las tarifas por nivel se explican en el box y
  el footer. Productos sin precio cargado muestran "a consultar" en vez de $0.
- Estética: banners, headers de línea, filas alternadas, tipografía legible.

Sin cambios de esquema ni migración (solo el generador del PDF).

---

## [18.0.1.11.1] — 2026-06-15

### Added — Broadcast de campaña a seleccionados (server-side)

Odoo estándar NO tiene envío masivo de WhatsApp desde la lista (sí email/SMS), y
el bot no puede mandar 67+ en una corrida por el límite de iteraciones. Para las
ofertas semanales a un segmento puntual (ej: mayoristas de Río Cuarto sin compras):

- **Acción de servidor "Enviar campaña WhatsApp"** (`data/campaign_broadcast.xml`)
  sobre `crm.lead`, visible en el menú **Acciones** de la lista/ficha. Recorre los
  leads SELECCIONADOS y manda el template configurado, **server-side, sin el límite
  de iteraciones del bot**. Dedup por partner, saltea takeovers, reusa el envío
  nativo (`whatsapp.composer` vía `SendWhatsappTemplate`), que resuelve solo el
  header de imagen y las variables.
- Campo `campaign_template_id` en `cristal.agent.config`: el template que envía la
  acción; se cambia cada semana por la oferta de turno.
- Flujo semanal: CRM → filtrar por etiqueta de campaña → seleccionar → Acciones →
  Enviar campaña WhatsApp.

### Migration
- `migrations/18.0.1.11.1/post-migration.py`: setea `campaign_template_id` al
  template `combo_mayorista_hoy` (si existe y está aprobado).

---

## [18.0.1.11.0] — 2026-06-12

Revisión integral de costo + "formas" + canal interno + segmentación geográfica.
Diagnóstico sobre datos reales de producción (839 runs en 7 días, ~120/día; 0
errores técnicos — los problemas eran de calidad/costo, no crashes).

### Changed — Costo (la palanca grande)

- **System prompt partido en bloque ESTABLE (cacheado) + bloque DINÁMICO (sin
  cachear).** Causa raíz del costo: el contexto por-cliente (ficha +
  observaciones) vivía DENTRO del bloque cacheado, y como el bot actualiza
  observaciones casi en cada charla (R8), el prefijo cambiaba y el cache se
  reescribía en ~todos los runs (cache WRITE a 2x de la TTL 1h = lo más caro).
  Ahora `build_system_prompt` devuelve `(stable, dynamic)`: el estable (prompt +
  reglas + KB global + ofertas) es idéntico para todos los clientes → se escribe
  una vez por hora y lo reusan los ~120 runs/día; el dinámico (ficha del cliente)
  va después del breakpoint, como input barato. Recorte estimado ~70-80% del
  componente de system.
- **Debounce de ráfagas (10s, configurable).** Antes se disparaba un run completo
  por CADA mensaje entrante, sincrónico dentro de `whatsapp.message.create()`
  (caso real: 9 mensajes/9 runs en 5 min para una sola calificación). Ahora los
  mensajes de una ráfaga se encolan en la memoria y se procesan TODOS en un único
  run tras N segundos de silencio (`cron_process_debounced` + `_trigger` one-shot,
  con cron de 1 min de fallback). Menos runs, menos costo y respuesta más
  completa/menos "spam".
- **Cálculo de costo correcto por modelo.** `agent_run._compute_cost` cobraba TODO
  con precios de Sonnet aunque el tráfico corre en **Haiku 4.5** → inflaba el
  costo reportado ~3x. Ahora hay tabla de precios por modelo (haiku/sonnet/opus,
  con cache write a 1h = 2x) y un campo `model_used` que se graba en cada run.

### Changed — Formas (calidad de los mensajes al cliente)

- **Prompt mayorista reescrito a `claudio_v3_2.md`.** Las reglas de tono estaban
  enterradas en 488 líneas y Haiku no las respetaba (decía "Perfecto", "Genial",
  emojis en cadena, saludos de animador). v3.2: el tono va PRIMERO, con lista de
  palabras prohibidas y la regla "si vas a escribir una, borrala y reescribí";
  preguntas AGRUPADAS (nombre+email juntos, etc.) para cortar la fragmentación;
  consciente del debounce ("te llegan los mensajes juntos, respondé una vez").
- **Switch opcional de modelo fuerte para clientes** (`escalate_client_msgs_to_strong`,
  OFF por default). Si las formas con Haiku no alcanzan, prendelo y cargá un
  Sonnet en `anthropic_model_complex`: se usa SOLO para redactar mensajes a
  clientes, dejando lo interno y los cron en Haiku. Costo-primero por default.

### Changed — Canal interno con Joaco

- Respuestas endurecidas: **máximo 1 línea, texto plano, sin tablas markdown ni
  "✅ Resumen"**, y **no responde si no hay acción que tomar**. Antes contestaba
  con tablas markdown (se ven mal en WhatsApp/Discuss) y mensajes largos.

### Added — Segmentación geográfica

- Campo `agent_zone` en `res.partner` (Río Cuarto / Las Higueras / Fuera de zona /
  Otra / No relevada), indexado y con tracking. La ciudad va al campo nativo
  `city`. `update_partner` acepta `city` + `agent_zone` y auto-etiqueta "Fuera de
  zona". El prompt v3.2 obliga a capturar ciudad+zona en la calificación.
- Vista de partner con sección "Ubicación / zona" + filtros y group-by por zona y
  ciudad para segmentar la base mayorista (preparación para armar zonas de reparto).

### Migration

- `migrations/18.0.1.11.0/post-migration.py`: recarga el prompt v3.2, fija
  defaults (`debounce_seconds=10`, `escalate_client_msgs_to_strong=False`) y
  asegura la etiqueta "Fuera de zona".

---

## [18.0.1.10.5] — 2026-06-09

### Fixed

- **Cierre atómico institucional fallaba con AccessError (rollback total).** El
  agente entra como usuario público (id 715, sin permisos CRM). Los `.sudo()` de
  las tools alcanzaban, pero al pasar el lead a stage 14 (Calificado) un
  side-effect del framework tocaba `crm.lead` bajo el público y rebotaba contra
  una record rule, haciendo rollback de todo el cierre: el bot mandaba el mensaje
  pero el lead quedaba en "Contactado", sin empresa/contacto/actividad, y el
  takeover quedaba con `takeover_reason = "Cierre atómico falló…"`. Ahora los
  dispatchers (`_for_message`, `_for_cron`, `_for_activity`,
  `_for_internal_message`) rebindean el env a `SUPERUSER_ID` al inicio, así todo
  el árbol (ClaudeClient → tools → cierre atómico) corre con permisos plenos.

- **Falso `WINDOW_CLOSED` al responder un inbound.** El chequeo de ventana 24hs
  de `send_whatsapp` rebotaba contra el mismo mensaje entrante recién recibido,
  bloqueando la respuesta (caso real: Silvia Bazán, partner 80526, run 1269).
  Ahora, si el run lo disparó un inbound (`trigger='whatsapp_message'`), se
  saltea el chequeo: la ventana está abierta por definición. Los envíos
  proactivos del cron siguen respetando el chequeo.

- **Mensaje de cierre se mandaba aunque la calificación fallara.** El prompt
  institucional disparaba el cierre y mandaba "¡Listo, {nombre}! Tomé nota de
  todo…" sin importar el resultado de `complete_institutional_qualification`.
  Endurecido en `claudio_institutional_v2.md`: el mensaje de cierre se manda
  SOLO si la tool devuelve `ok=true`; si devuelve `ok=false`/error, el bot manda
  una línea neutra, escala a Joaco con el error y pausa con `pause_bot(2h)`.

### Changed — Optimización de costos (API Anthropic)

Diagnóstico sobre 60 runs recientes en producción (Haiku 4.5): el **62.8% del
costo era cache WRITE** — se pagaba un write de ~17k tokens en *casi todos* los
runs, incluso en mensajes seguidos del mismo cliente con 1 minuto de diferencia.

- **Causa raíz: prefijo cacheado inestable.** El system prompt embebía el
  timestamp con precisión de minuto (`%H:%M`) dentro del bloque cacheado, así que
  el texto cambiaba cada minuto y el cache se invalidaba en cada mensaje. Se sacó
  el minuto del bloque cacheado (queda fecha + día, estable todo el día); la hora
  exacta ahora va en el `user_message` (que no se cachea). Esto convierte el grueso
  de los cache WRITE en lecturas baratas. **Este era el verdadero driver del costo
  — sin esto, el cache de 1h no servía de nada.**
- **Cache de 1h (beta).** Header `anthropic-beta: extended-cache-ttl-2025-04-11` y
  `cache_control` con `ttl="1h"` en el system, la última tool y el último mensaje
  del historial. El prefijo (estable) sobrevive 1h, así los mensajes del mismo
  cliente reusan el cache aunque lleguen con minutos/decenas de minutos de
  diferencia.
- **Prompt institucional achicado** ~24% (≈3.6k → ≈2.7k tokens): se sacó el bloque
  "RESUMEN DEL ORDEN OPERATIVO" (duplicaba STEP 0-4) y redundancias entre
  secciones, conservando STEP 0/1/2/3/4, las burbujas de copy y la tabla de rubros.
- **Trim de historial:** `read_message_history` baja su default de 15 → 10 mensajes
  y el cap por mensaje de 1000 → 600 chars; el prompt interno baja `limit=20 → 10`.
- **Modo híbrido opcional (TODO activable):** nuevo campo `anthropic_model_complex`
  en la config. Vacío por default (todo en Haiku). Si Haiku patina con el cierre,
  cargá ahí un Sonnet y se usa SOLO en tareas complejas (`joaco_command` / cron),
  dejando el grueso del tráfico WhatsApp en Haiku.

Ahorro estimado sobre el ya-Haiku: ~40-45% adicional (de ~$62 a ~$35/mes a este
volumen). Combinado con el switch previo a Haiku, el recorte total vs. el baseline
Sonnet supera el 70%.

### Migration

- `migrations/18.0.1.10.5/post-migration.py` recarga el prompt institucional
  achicado + cierre endurecido en la config activa.

---

## [18.0.1.10.4] — 2026-06-01

### Fixed — Lead/contacto mal etiquetado con el nombre del perfil de WhatsApp

Al crear el lead temprano, el `contact_name` y el partner quedaban con el nombre
que trae el perfil de WhatsApp del que escribe (en la prueba: "Química Cristal",
porque el teléfono de test tiene ese nombre de perfil). El nombre de la oportunidad
salía bien, pero el contacto del lead quedaba sucio.

- `create_lead` ahora acepta `contact_name` y `company_name` y los graba en el lead
  (`contact_name` / `partner_name`), en vez de dejar que Odoo los autocomplete desde
  el nombre del partner.
- Si el contacto es fresco (autocreado por WhatsApp: no es company, sin `parent_id`,
  sin email), `create_lead` le pone el nombre real capturado en la conversación.
- STEP 2 del prompt institucional ahora pasa `contact_name` y `company_name`.
- `migrations/18.0.1.10.4/post-migration.py` recarga el prompt.

Nota: el origen del "Química Cristal" era el nombre de perfil de WhatsApp del teléfono
de prueba (Odoo nombra el contacto con eso). En un cliente real sería su nombre/perfil.
El fix hace que, igual, el lead quede con los datos reales de la charla.

---

## [18.0.1.10.3] — 2026-06-01

### Fixed — Confirmación en medio del flujo clasificada como "ruido"

El STEP 0 clasificaba cada mensaje aislado por su texto. Una confirmación en plena
calificación ("asi es" tras "¿en Río Cuarto?") caía en ruido → el bot se quedaba en
silencio y cortaba el flujo.

- `prompt_builder` ahora inyecta el ESTADO DEL HILO en el mensaje: HILO ACTIVO (el
  bot ya intervino — hay `qualification_data` y/o mail.message con `author_id` =
  bot en el canal) vs MENSAJE FRÍO.
- STEP 0 reescrito: en HILO ACTIVO el mensaje es continuación/respuesta y NUNCA es
  ruido (las confirmaciones cortas son respuestas válidas → seguí el flujo). En
  MENSAJE FRÍO: lead claro → corre el flujo; no-lead (operativo/social/ruido) →
  escala a Joaco + `pause_bot(0)`.
- Se elimina el silencio a nivel prompt; el silencio queda solo para takeover activo
  (nivel código, post-calificación).
- `migrations/18.0.1.10.3/post-migration.py` recarga el prompt v2 corregido.

---

## [18.0.1.10.2] — 2026-06-01

### Added — Subida del reporte de muestra desde la config (UI)

El campo `institutional_report_attachment_id` (Many2one) no daba un upload cómodo.
Ahora hay un campo de subida de archivo en Config → Institucional:
- `institutional_report_pdf` (Binary) + `institutional_report_pdf_filename`.
- Al subir un PDF y guardar, el `write` crea un `ir.attachment` standalone y setea
  `institutional_report_attachment_id` (el que adjunta `send_whatsapp` en STEP 3).

Recordatorio: subir una muestra ANONIMIZADA, nunca el reporte real de un cliente.

---

## [18.0.1.10.1] — 2026-06-01

### Fixed — WINDOW_CLOSED falso por resolución de partner incorrecta en send_whatsapp

`send_whatsapp` resolvía el partner para el chequeo de ventana de 24hs adivinando
desde `channel_partner_ids` (primer miembro que no fuera bot ni owner). Si en el
canal había un operador interno (Guillermo, Adrian, etc. — que quedan como miembros
cuando responden manual desde Discuss), el chequeo miraba el historial de ESE
operador (sin inbound reciente → 999hs) y devolvía `WINDOW_CLOSED` aunque el cliente
acabara de escribir. El bot entonces escalaba a Joaco en vez de responder.

- Ahora el chequeo usa `run.partner_id` (el remitente real que disparó el run).
- El fallback por miembros del canal excluye TODOS los `INTERNAL_PARTNER_IDS`, no
  solo bot+owner.

Detectado en prueba post-deploy: mensaje desde 3585481199 (línea interna, canal
preexistente con Guillermo como miembro) → WINDOW_CLOSED → escalado. Sin cambios de
esquema; fix solo de código.

---

## [18.0.1.10.0] — 2026-06-01

### Flow institucional v2 — triage de intención + orden nuevo

El número de Química Cristal (Compras) recibe de todo, no solo leads. Antes el bot
disparaba el pitch de Plan Control ante cualquier mensaje no-bypasseado (incluido un
"gracias"). Esta versión agrega clasificación de intención y reordena el flujo.

#### Added
- `data/prompts/claudio_institutional_v2.md`: nuevo prompt institucional con
  **STEP 0 TRIAGE** (A: lead interesado → corre flujo; B: consulta operativa →
  línea de espera + `escalate_to_joaco` + `pause_bot(0)`; C: ruido/social/equivocado
  → no responde) y el orden nuevo: nombre+empresa → `create_lead` (opp temprana,
  idempotente) → propuesta + reporte de muestra adjunto + CTA de visita → si SÍ,
  calificación completa con chequeo de zona → `complete_institutional_qualification`.
- Campo `institutional_report_attachment_id` en `cristal.agent.config`: PDF de
  muestra del reporte mensual que el bot adjunta en la propuesta.
- `prompt_builder` inyecta el ID del reporte en el placeholder
  `{{REPORTE_MUESTRA_ATTACHMENT_ID}}`. Si no está configurado, el bot manda la
  propuesta sin adjunto y avisa a Joaco.
- Campo del reporte agregado a la vista de config (tab Institucional).
- `migrations/18.0.1.10.0/post-migration.py`: carga el prompt v2 en la config.

#### Notes
- NO cambia el ruteo institucional/mayorista (por cuenta WA) ni el bypass de
  cliente activo: siguen igual.
- Manual post-deploy: subir `reporte_muestra.pdf` como adjunto y seleccionarlo en
  Config → Institucional → "Reporte de muestra". Sin eso, la propuesta sale sin PDF.
- Pendiente para que la opp temprana no ensucie el pipeline: prender una cadencia
  de seguimiento sobre la etapa "Propuesta enviada".

---

## [18.0.1.0.0] — 2026-05-08

### Versión inicial

#### Características principales
- Motor del agente con loop de tool_use propio (sin MCP-via-API).
- Cliente de Claude API con prompt caching (anthropic-version 2023-06-01).
- 25 tools que cubren mensajería WA, partners, CRM, KB, productos, niveles y operativos.
- System prompt Claudio v2 (~406 líneas) que define personalidad, las 5 fases comerciales y las reglas operativas.
- Modelo de auditoría (cristal.agent.run) con tracking de tokens, costo USD y duración.
- Modelo de memoria por cliente (cristal.agent.memory) con buffer de calificación, takeover humano, comandos `/on` `/off`.
- Modelo de KB editable (cristal.agent.knowledge) con prioridad, vigencia, targeting por nivel/cliente.
- Modelo de ofertas (cristal.agent.offer) que el bot consulta al hablar con clientes.
- Extensión de res.partner con campos del agente: nivel, fase comercial, observaciones acumuladas, churn score.
- Extensión de crm.lead con fase comercial y datos de calificación.
- Hook en whatsapp.message: detecta mensajes entrantes y dispara el agente.
- Hook en mail.message: detecta intervención humana, comandos `/on` `/off`, takeover automático.
- Tool `send_whatsapp` con envío INSTANTÁNEO usando `_send_message()` del módulo whatsapp (sin esperar cron).
- Crons:
  - Reactivar takeovers expirados (10 min) — activo
  - Desactivar conocimiento vencido (diario) — activo
  - Desactivar ofertas vencidas (diario) — activo
  - Cadencia Fase 2 (post-muestra) — DESACTIVADO por default
  - Cadencia Fase 3 (onboarding 1ra compra) — DESACTIVADO
  - Recálculo mensual de niveles — DESACTIVADO
  - Detección de churn diario — DESACTIVADO
- Conocimiento inicial: ~13 entries con políticas comerciales, escalación, niveles, calificación.
- Vistas: Dashboard, Ejecuciones, Memorias, KB, Ofertas, Configuración. Pestaña "🤖 Agente Claudio" en partners.
- Endpoints HTTP: health check, test_simulate.

#### Limitaciones conocidas
- Visión multimodal (imágenes) preparada pero no aplicada al loop principal — viene en V2.
- Audio del cliente no se procesa: el bot escala automáticamente.
- Las cadencias proactivas (crons) están desactivadas por seguridad: activación manual.
- Solo opera con clientes Mayoristas. CF y Empresa: respuesta simple + escalación.

#### Próximas versiones
- v18.0.2.0.0 — Visión multimodal completa, calificación Fase 1 con preguntas estructuradas.
- v18.0.3.0.0 — Soporte de audios (transcripción → procesamiento).
- v18.0.4.0.0 — Dashboard de KPIs avanzado, reports semanales.
