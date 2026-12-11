# Acciones de servidor de Administración que hoy corren desde la base

Foto tomada el 2/12/2026 (tarde) leyendo la base de producción **en solo lectura**. Sirve para que
el repo y la base se puedan comparar: estas acciones y crons **no están en el código**, viven solo
en la base. Antes de tocarlas, leer `../reglas-establecidas.md` (punto 9).

## Qué falta en esta carpeta

**La copia del código de cada acción está en esta carpeta** (un `.py` por id), exportada de producción el 2/12/2026 a las 20:05 UTC. Las copias de la 1494, la 1862 y la 1840 se volvieron a sacar el 2/12/2026 a las 21:12 UTC, cuando pasaron a llamar a las guardas del módulo `cristal_cobranza` (`res.partner._cobranza_guardas` / `_cobranza_guardas_detalle`) en vez de tener esos bloques escritos adentro; en la 1862 quedan en la acción las reglas por factura («sin plazo» por fecha de vencimiento, plazos 6 y 7 en la búsqueda y resto de un cobro). Antes de eso: Son más de 150.000
caracteres y el conector por el que se leyó la base corta el campo `code` a 500. Las tablas de
abajo salen de los nombres, de los datos de los crons y del encabezado de cada acción; el código
completo de la 1494, la 1862 y la 1840 se leyó aparte para portar las guardas de cobranza
(PR 20), pero no se copió acá.

La copia se saca con este script, desde una consola de Odoo sobre la base de producción o una
copia reciente. **Solo lee la base** y escribe archivos en `/tmp/acciones-base/`; después se copian
a esta carpeta y se suben en un commit aparte.

```python
# odoo-bin shell -d <base>   (o la consola de Odoo.sh)
import os
IDS = [1494, 1862, 1840, 1587, 1823, 1820, 1829, 1833, 1834,
       1805, 1812, 1813, 1842, 1897, 1901, 1884, 1906]
DEST = '/tmp/acciones-base'
os.makedirs(DEST, exist_ok=True)
Cron = env['ir.cron'].sudo().with_context(active_test=False)
Auto = env['base.automation'].sudo().with_context(active_test=False)
for a in env['ir.actions.server'].sudo().browse(IDS).exists():
    cron = Cron.search([('ir_actions_server_id', '=', a.id)], limit=1)
    auto = Auto.search([('action_server_ids', 'in', a.id)], limit=1)
    if cron:
        dispara = 'cron %s, cada %s %s, próxima corrida %s UTC, %s' % (
            cron.id, cron.interval_number, cron.interval_type, cron.nextcall,
            'activo' if cron.active else 'INACTIVO')
    elif auto:
        dispara = 'automatización %s «%s» (%s), %s' % (
            auto.id, auto.name, auto.trigger, 'activa' if auto.active else 'INACTIVA')
    else:
        dispara = 'la llaman otras acciones o se corre a mano'
    cabecera = [
        '# Copia textual del código de una acción de servidor de la base.',
        '# NO se instala ni se ejecuta desde acá: es documentación.',
        '# id: %s' % a.id,
        '# nombre: %s' % a.name,
        '# modelo: %s' % a.model_name,
        '# la dispara: %s' % dispara,
        '# última modificación en la base: %s UTC' % a.write_date,
        '# copiada el: %s UTC' % odoo.fields.Datetime.now(),
        '# ' + '-' * 70,
        '',
    ]
    with open(os.path.join(DEST, '%s.py' % a.id), 'w', encoding='utf-8') as f:
        f.write('\n'.join(cabecera) + (a.code or '') + '\n')
    print(a.id, len(a.code or ''), 'caracteres')

# Parámetros qc.*: nombre y valor, salvo los que puedan traer datos sensibles.
SENSIBLE = ('cbu', 'alias', 'clave', 'token', 'key', 'secret', 'password', 'pass')
for p in env['ir.config_parameter'].sudo().search([('key', '=like', 'qc.%')], order='key'):
    oculto = any(x in p.key.lower() for x in SENSIBLE)
    print('%s = %s' % (p.key, '(no se copia)' if oculto else p.value))
```

Antes de subir los archivos, revisarlos: si alguno trae un CBU, un alias, una clave o un token
escrito en el código, se reemplaza por `(dato omitido)`. La lista de parámetros que imprime el
script se pega más abajo, en «Parámetros `qc.*`».

Tamaños leídos el 2/12 para comparar con lo que exporte el script (caracteres): 1494: 33.145 ·
1862: 9.234 · 1840: 11.002 · 1587: 5.436 · 1823: 16.244 · 1820: 7.792 · 1829: 1.118.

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
| 1906 | QC · Parte diario · Compra X automática y servicios sin pedido | `account.journal` | la llama la 1884 | Pagos sin comprobante: imputa a la factura única (diferencia de hasta $ 100), o crea la compra X si hay antecedente (`qc.pagosueltos.antecedentes_min` = 1), pasaron 3 días hábiles y ARCA se cruzó después (`qc.arca.ultimo_cruce`). Lista las compras X automáticas vigentes de 60 días. Confirma los servicios sin pedido solo si la variación contra la última confirmada de 90 días es de hasta 30 % para arriba o para abajo, el borrador está completo y no es flete, costo en destino ni contacto provisorio. Llaves `qc.pagosueltos.modo` y `qc.servicios.modo` (las dos en prueba al 2/12). |
| 1884 | QC · Parte diario de Administración | `account.journal` | cron 252 | Deja una nota en el diario Banco Galicia. Desde el 2/12 a la noche llama también a la 1906. |

Diferencias con `../reglas-establecidas.md` que se ven solo con los encabezados (a confirmar con el
código entero):

- Las acciones 1805 y 1812 (del 20/11) todavía nombran el **granel** al contar los bidones que
  tienen que volver; la regla del 2/12 dice que ya no se vende a granel y que se cuentan solo los
  productos de 20 L entregados.
- La 1862 no avisa el «resto de un cobro»: pago parcial con saldo de hasta el 5 % del total. Ese
  5 % estaba solo en la base; el PR 20 lo lleva al módulo (`cobranza_guardas.es_resto_de_cobro`).

## Parámetros `qc.*`

Solo los nombres que se conocen por el código y los encabezados (los valores no se leyeron; los
imprime el script de arriba):

| Parámetro | Para qué | Valores |
|---|---|---|
| `qc.cobranza.feriados` | Feriados para los avisos de cobranza | fechas `AAAA-MM-DD` separadas por coma |
| `qc.cobranza.minimo.modo` | Mínimo en el aviso del día del vencimiento | `activo` frena; otra cosa = prueba |
| `qc.contado.avisos.modo` | Contado sin cobrar: no avisar hasta que Sergio decida | `activo` frena; otra cosa = prueba |
| `qc.provisorio.excluye.modo` | Provisorio por validar en el aviso del vencimiento y el resumen | `activo` frena; otra cosa = prueba |
| `qc.cobros.modo` | Conciliación: cobros del Galicia (la acción 1823 tiene más modos) | — |
| `qc.contado.modo` | Cliente nuevo nace con plazo Contado (acción 1842) | `prueba` / `activo` |
| `qc.aviso_sergio_whatsapp` | Aviso a Sergio por WhatsApp (acción 1829) | `si` lo prende |
| `qc.whatsapp.ruteo` | Ruteo del WhatsApp de Compras a tareas (acción 1833) | — |

El módulo `cristal_cobranza` (PR 20) lee los cuatro primeros con los mismos nombres.

## Valores de los parámetros `qc.*` en producción (2/12/2026 20:05 UTC)

Copiados con la exportación de solo lectura. Los que traen nombres de clientes, mails, teléfonos o pagos no se copian.

| Parámetro | Valor |
|---|---|
| `qc.aviso_sergio_whatsapp` | no |
| `qc.certificado.lector` | activo |
| `qc.certificado.modo` | activo |
| `qc.certificado.no_pedir` |  |
| `qc.certificado.plural_ok` | 1 |
| `qc.certificado.responsable` | 2 |
| `qc.certificado.tarea_ok` | 1 |
| `qc.cheques.modo` | prueba |
| `qc.cheques.no_endosar` | (no se copia: trae datos de clientes, contactos o pagos) |
| `qc.cheques.ventana_dias` | 5 |
| `qc.cobranza.feriados` | 2026-12-07,2026-12-08,2026-12-25,2027-01-01,2027-02-08,2027-02-09,2027-03-24,2027-03-25,20 … |
| `qc.cobranza.minimo` | 5000 |
| `qc.cobranza.minimo.modo` | prueba |
| `qc.cobro_provisorio.mail` | 1 |
| `qc.cobros.antecedentes` | (no se copia: trae datos de clientes, contactos o pagos) |
| `qc.cobros.brubank.modo` | prueba |
| `qc.cobros.cuit.modo` | prueba |
| `qc.cobros.modo` | activo |
| `qc.cobros.solo_linea` |  |
| `qc.cobros.ultimo_pend` |  |
| `qc.compras4.modo` | prueba |
| `qc.contado.avisos.modo` | prueba |
| `qc.contado.modo` | prueba |
| `qc.deposito.modo` | prueba |
| `qc.dolar_bna.modo` | prueba |
| `qc.dolar_bna.tope_variacion` | 10 |
| `qc.dolar_bna.url` | https://www.bna.com.ar/Personas |
| `qc.mail.ruteo` | (no se copia: trae datos de clientes, contactos o pagos) |
| `qc.mp.modo` | prueba |
| `qc.mp.tasas` | 4.397,5.365,8.207 |
| `qc.pagosueltos.modo` | prueba |
| `qc.parte.modo` | prueba |
| `qc.parte.standby` | (no se copia: trae datos de clientes, contactos o pagos) |
| `qc.provisorio.excluye.modo` | activo |
| `qc.recibo.desde` | 2026-11-27 18:47:18 |
| `qc.recibo.modo` | activo |
| `qc.restos.modo` | prueba |
| `qc.restos.tope` | 200 |
| `qc.servicios.modo` | prueba |
| `qc.vence.modo` | activo |
| `qc.vencimientos` | (no se copia: trae datos de clientes, contactos o pagos) |
| `qc.whatsapp.ruteo` | (no se copia: trae datos de clientes, contactos o pagos) |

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

## Cambios en la base después de la foto (4/12/2026)

La foto de esta carpeta es del 2 y 3/12/2026. El 4/12/2026 cambiaron en la base, y todavía no se
volvieron a copiar acá:

- **1805** (recambio de bidones al validar la entrega): versión 4, con el cobro del bidón no devuelto.
- **1812** (renglón de recambio): versión 2, suma lo que el cliente debía de antes; sin granel.
- **1884** (parte diario): llama a la 1914 (sección K4).
- **1914** (nueva): «QC · Parte diario · Bidones de 20 L: resumen y facturación a 30 días sin compras».
- **1641** (cuenta de la noche de Fabricación): versión 3, con las reglas del diseño del 2/12/2026.
- **1911** (personal, K3): sin cambios de código; `qc.personal.modo` pasó a `activo`.

El código anterior de cada una quedó guardado en la base como adjunto de la propia acción
(`accion_<id>_..._antes_del_20261204.py.txt`). Hasta que se actualice esta carpeta, vale la base.
