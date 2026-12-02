# Acciones de servidor de Administración que hoy corren desde la base

Foto tomada el 2/12/2026 (tarde) leyendo la base de producción **en solo lectura**. Sirve para que
el repo y la base se puedan comparar: estas acciones y crons **no están en el código**, viven solo
en la base. Antes de tocarlas, leer `../reglas-establecidas.md` (punto 9).

## Qué falta en esta carpeta

**Todavía no está la copia del código de cada acción** (un `.py` por id). El conector por el que se
leyó la base corta el campo `code` a 500 caracteres y la lectura completa no fue autorizada en esta
sesión. Lo de abajo sale de los nombres, de los datos de los crons y del encabezado (los primeros
500 caracteres) de cada acción. Cuando se pueda leer el código entero se agregan los archivos
`<id>.py` con un encabezado (id, nombre, qué la dispara, horario, modo).

Tampoco se pudieron leer los valores de los parámetros `qc.*`: el modelo de parámetros del sistema
no está habilitado en el conector.

## Tareas programadas (ir.cron)

Horario en hora de Argentina (la base guarda UTC; Argentina es UTC−3). Todas estaban **activas**.

| Cron | Nombre | Cada | Hora (Arg.) | Acción |
|---|---|---|---|---|
| 105 | Cristal Cobranza: Cadencia diaria (0/5/10/15/20) | 1 día | 11:00 | 1494 |
| 235 | Química Cristal: revisión diaria de Conciliar (clientes y proveedores) | 1 día | 06:00 | 1820 |
| 238 | Química Cristal: conciliación automática de bancos (cobros Galicia y Brubank, liquidaciones MP, depósitos de efectivo) | 12 horas | 00:40 y 12:40 | 1823 |
| 240 | QC · Control diario de bandejas | 1 día | 08:05 | 1834 |
| 241 | QC · Resumen de cuenta del día 1 (mail) | 1 día | 10:00 | 1840 |
| 247 | QC · Aviso del día del vencimiento (mail) | 1 día | 10:00 | 1862 |
| 252 | QC · Parte diario de Administración (solo informa) | 1 día | 06:30 | 1884 |

Ojo con dos horarios, que cambiaron el mismo 2/12 mientras se tomaba la foto:

- **Cron 252:** a primera hora de la tarde su próxima corrida era 13:30 UTC (10:30 de Argentina);
  más tarde figuraba 09:30 UTC (06:30). El encabezado de la acción 1884 dice «lunes a sábado a las
  10:30, después de la conciliación de la mañana y antes del aviso de deuda de las 11». Si se
  cargó 09:30 pensando en hora local, corre cuatro horas antes de lo que dice. A revisar.
- **Cron 235:** pasó de 10:00 UTC (07:00) a 09:00 UTC (06:00).

## Acciones de servidor (ir.actions.server)

| Id | Nombre | Modelo | La dispara | Qué dice su encabezado |
|---|---|---|---|---|
| 1494 | Cristal Cobranza: Cadencia diaria (0/5/10/15/20) | `cristal.agent.run` | cron 105 | Reemplazó a `model.cron_cobranza()` el 30/10/2026. Usa funciones del módulo `cristal_cobranza`; manda por WhatsApp y mail. |
| 1862 | QC · Aviso del día del vencimiento (mail) | `account.move` | cron 247 | Mail informativo el día que vence la factura, para clientes con plazo. Los de «Fin de mes» no lo reciben. Sale en días hábiles; si vence sábado, domingo o feriado, sale el hábil anterior. |
| 1840 | QC · Resumen de cuenta del día 1 (mail) | `res.partner` | cron 241 | Primer día hábil del mes: a los clientes con plazo «Fin de mes» (id 6) y a los que tienen un vencido chico (menos de $ 5.000). Por mail y WhatsApp. |
| 1587 | [Admin auto] Factura + remito firmado por mail | `account.move` | automatización 26 (al crear o modificar) | Manda la factura con el remito firmado de la entrega. No es un aviso de deuda. |
| 1823 | Conciliación automática de bancos | `account.move` | cron 238 | Cobros del Galicia y del Brubank, liquidaciones de Mercado Pago y depósitos de efectivo. Cada parte tiene su propio modo (`qc.cobros.modo` y otros). |
| 1820 | Revisión diaria de Conciliar | `account.move` | cron 235 | Cierra saldos que suman cero, imputa pagos a cuenta a las facturas y deja listado lo que sigue abierto. |
| 1829 | QC · Avisar a Sergio por WhatsApp | `res.partner` | la llaman otras acciones | Plantilla de aviso a gerencia. Apagado salvo `qc.aviso_sergio_whatsapp = si`. |
| 1833 | Ejecutar código | `cristal.agent.supplier.draft` | automatización 125 | Hilo del WhatsApp de Compras → tarea de seguimiento. Usa `qc.whatsapp.ruteo`. |
| 1834 | QC · Control diario de bandejas | `project.task` | cron 240 | Revisa las tareas abiertas de las bandejas, lunes a sábado. |
| 1805 | Ejecutar código | `stock.picking` | automatización 120 (entrega validada) | Recambio de bidones al validar la entrega: lo que no volvió queda como «Bidones de 20 L que debe». |
| 1812 | Ejecutar código | `stock.picking` | automatización 122 (entrega lista) | Agrega el renglón «Bidones de 20 L que devuelve el cliente (recambio)». |
| 1813 | Ejecutar código | `stock.picking` | automatización 123 | Bidones sucios validados: salen de «llenos y en clientes». |
| 1842 | Ejecutar código | `res.partner` | automatización 126 (al crear) | Todo cliente nuevo nace con plazo «Contado». Modo en `qc.contado.modo`. |
| 1897 | QC · Parte diario · Compras (solo informa) | `account.journal` | la llama la 1884 | Las cuatro puntas, pagos sin comprobante y servicios sin pedido. |
| 1901 | QC · Parte diario · Finanzas (solo informa) | `account.journal` | la llama la 1884 | Cheques, e-cheqs propios, pagos, vencimientos y cierre de mes. Solo propone. |
| 1884 | QC · Parte diario de Administración (solo informa) | `account.journal` | cron 252 | Deja una nota en el diario Banco Galicia. Se estaba modificando el 2/12 a la tarde. |

Diferencias con `../reglas-establecidas.md` que se ven solo con los encabezados (a confirmar con el
código entero):

- Las acciones 1805 y 1812 (del 20/11) todavía nombran el **granel** al contar los bidones que
  tienen que volver; la regla del 2/12 dice que ya no se vende a granel y que se cuentan solo los
  productos de 20 L entregados.
- La 1862 nombra un «resto de retención (hasta 5 …)» entre lo que no avisa. Ese 5 no está en ningún
  lugar del repo.

## Parámetros `qc.*` que aparecen en los encabezados

Solo los nombres (los valores no se pudieron leer):

- `qc.cobros.modo` (conciliación, cobros del Galicia; hay más modos en la misma acción)
- `qc.contado.modo` (cliente nuevo nace Contado)
- `qc.aviso_sergio_whatsapp`
- `qc.whatsapp.ruteo`

La lista completa hay que sacarla de Ajustes → Técnico → Parámetros del sistema, filtrando por
`qc.`. Al copiarla acá, de los que tengan CBU, alias, claves o tokens va solo el nombre.

## Datos de la base que usan estas reglas y no son de ningún módulo

- Modelo manual `x_cobro_provisorio` (recibo provisorio de la calle) y `x_cobro_provisorio_linea`.
  Campos del primero: `x_partner_id`, `x_estado` (`borrador` «Sin enviar», `enviado` «Por validar»,
  `confirmado`, `anulado`), `x_payment_id` (recibo en Odoo), `x_total`, `x_fecha`, `x_cobrador_id`.
- `account.move`: `x_cobrar_ya` («Contado sin cobrar: Sergio decidió cobrar, libera el aviso de
  deuda») y `x_aviso_vence_el` (aviso del día del vencimiento enviado el).
- `account.payment`: `x_certificado`, `x_cert_pedido_el`, `x_cert_pedidos`, `x_recibo_enviado_el`,
  `x_recibo_envio`, `x_consulta_el`.
- `res.partner`: `x_bidones_adeudados` («Bidones de 20 L que debe»).

Si el código de un módulo lee uno de estos campos, tiene que hacerlo de forma segura (si el campo
no existe, la regla no aplica) o declararlo en el módulo.

## Cómo mudar una acción al módulo sin duplicarla

Para decidir más adelante; hoy esta carpeta es solo documentación.

1. Copiar el código de la acción tal cual a un método del módulo.
2. En una migración del módulo, «adoptar» el registro que ya existe: crear su identificador externo
   (`ir.model.data` con `module`, `name`, `model` y `res_id` = el id que ya tiene en la base, y
   `noupdate = True`). Así el XML del módulo apunta al mismo registro y no crea otro.
3. Recién después agregar el registro al XML del módulo, dentro de `<data noupdate="1">`.
4. Dejar la acción de la base llamando al método (una línea), en modo prueba primero y con una sola
   automatización activa a la vez.
