# Reglas establecidas — Administración

**Leer antes de tocar.** Antes de cambiar código o configuración que toque alguno de estos temas
(cobranza, conciliación, proveedores, cheques, impuestos, bidones de 20 L, o las acciones y crons
listados al final), leé este archivo. Si el cambio contradice una regla, **no se hace sin el OK de
Sergio**. Vale para Sergio, para Joaquín y para cualquier agente que trabaje sobre el repo o sobre la
base.

Cada regla dice quién la cerró y cuándo. Una regla se cambia solo con una decisión nueva de Sergio; en
ese caso se edita acá mismo, con la fecha nueva, en el mismo cambio que toca el código.

Este archivo dice **qué está decidido**, no cómo está programado. Al final hay una foto de dónde vive
hoy cada cosa (repo o base), para saber qué mirar.

---

## 1. Dónde corre cada automatización

- El orden para resolver cualquier cosa es: **primero lo nativo de Odoo**; si no alcanza, **el agente
  de Odoo por código** (este módulo y los `cristal_*`); **recién al final, por fuera** (tareas
  externas). (Sergio, 2/12/2026)
- **Una sola automatización por área.** No puede haber dos mecanismos haciendo lo mismo (por ejemplo,
  un cron del módulo y una acción de servidor de la base que avisan la misma deuda). (Sergio,
  2/12/2026)
- **Todo lo nuevo arranca en modo prueba.** Cada regla nueva tiene su parámetro de sistema
  `qc.<regla>.modo` con valor `prueba` o `activo`, y nace en `prueba`. (Sergio, 2/12/2026)

## 2. Lo que decide siempre Sergio

Ninguna automatización ejecuta esto por su cuenta; como mucho propone y espera el OK:

- todo pago;
- qué se hace con cada cheque;
- toda compra;
- todo cambio de precio que esté fuera de las reglas;
- todo mensaje a terceros (clientes, proveedores, quien sea).

(Sergio, 2/12/2026)

## 3. Cobranza

- **Mínimo para avisar deuda: $ 5.000.** Hay una sola fuente del número: el campo
  `cobranza_min_amount` del módulo de cobranza (Cristal Agent → Configuración → pestaña Cobranza →
  «Importe mínimo a gestionar»). Nadie escribe el número a mano en otro lado: el código lo lee con
  `env['cristal.agent.config'].cobranza_get_min_amount()`. (Sergio, 2/12/2026)
- **Por debajo del mínimo no hay aviso**: el saldo viaja con la próxima factura. Si pasan **3 meses
  sin compra**, decide Sergio qué se hace con ese saldo. (Sergio, 2/12/2026)
- **Con un recibo provisorio pendiente no sale ningún aviso** a ese cliente. (Sergio, 2/12/2026)
- **Cliente de contado que no pagó: no se le avisa** hasta que Sergio decida un plazo o marque
  «cobrar ya» (campo `x_cobrar_ya` de `account.move`). (Sergio, 2/12/2026)
- **Los clientes excluidos a mano** con `cobranza_exclude` («Excluir de cobranza automática» en la
  ficha) **se respetan** siempre. (Sergio, 2/12/2026)

## 4. Conciliación

- **Restos de hasta $ 200** se cierran contra diferencia de efectivo. (Sergio, 2/12/2026)
- **Depósitos de efectivo: sin botón y sin salida automática.** Se hace de la forma nativa: la salida
  se carga en la caja y la regla de conciliación solo une. (Sergio, 2/12/2026)

## 5. Proveedores

- **Control de cuatro puntas** (pedido, recepción, factura, pago). El control **informa, no frena
  pagos**. Se compara **por total**. (Sergio, 2/12/2026)
- Una orden que tiene una nota en el chatter que empieza con **«[Cuatro puntas] se acepta»** no se
  vuelve a informar. (Sergio, 2/12/2026)
- **Lo que vino distinto al pedido y los aumentos de precio se informan siempre.** (Sergio, 2/12/2026)
- **Servicios sin pedido** se confirman solos, salvo que tengan **más de 30 % de aumento** o sean de
  un **proveedor nuevo**. (Sergio, 2/12/2026)
- **Pago sin comprobante:** 3 días hábiles y compra X (se espera el comprobante 3 días hábiles; si no
  llega, se carga como compra X). (Sergio, 2/12/2026)

## 6. Cheques

- Odoo **propone** el destino de cada cheque (endosar a un proveedor, dejarlo en cartera o
  depositarlo) y **nunca lo ejecuta**. (Sergio, 2/12/2026)
- Rumbo: **emitir la menor cantidad posible de e-cheqs propios.** (Sergio, 2/12/2026)

## 7. Impuestos

- **Hasta el período diciembre 2026** presenta el estudio contable. (Sergio, 2/12/2026)
- **Desde enero 2027** se liquida, se presenta y se paga adentro. (Sergio, 2/12/2026)

## 8. Bidones de 20 L

- **«Bidón 20 L sucio (para lavar)»** es el producto que lleva el **stock** de los bidones sucios.
  (Sergio, 2/12/2026)
- **«Bidones de 20 L que devuelve el cliente (recambio)»** es **solo el contador** de la entrega.
  (Sergio, 2/12/2026)
- **Ya no se vende a granel.** La regla de recambio cuenta solo los productos de 20 L entregados.
  (Sergio, 2/12/2026)
- **El bidón que no vuelve se factura** en la entrega siguiente o a los 30 días. (Sergio, 2/12/2026)
- **Los bidones a favor quedan a favor** mientras el cliente siga comprando. (Sergio, 2/12/2026)

## 9. Reglas que hoy viven en la base y una actualización NO debe pisar

Estas reglas están hoy como **acciones de servidor y tareas programadas creadas en la base de
producción**. No están en este repositorio. Una actualización de módulo, una migración o un archivo de
datos **no debe pisarlas, borrarlas ni duplicarlas** (por ejemplo, creando en el módulo una acción o un
cron que haga lo mismo). (Sergio, 2/12/2026)

- Acciones de servidor (`ir.actions.server`), por id: **1823, 1820, 1494, 1862, 1840, 1587, 1842,
  1884, 1897**.
- Tareas programadas (`ir.cron`), por id: **238, 235, 105, 247, 241, 252**.

Cómo se muda una de estas a código del módulo (se desprende de las reglas del punto 1):

1. se lee lo que hace hoy en la base y se copia tal cual (el módulo no cambia la regla al mudarla);
2. la versión del módulo nace en modo prueba (`qc.<regla>.modo = prueba`);
3. la de la base se apaga recién cuando Sergio da el OK, nunca las dos activas a la vez (regla de una
   sola automatización por área).

---

## Foto del código al 2/12/2026 (no es una regla: es dónde mirar)

Lo que se verificó leyendo el repositorio ese día. Si el código cambió, vale el código.

| Tema | Dónde está en el repo | Qué hace hoy |
|---|---|---|
| Mínimo de cobranza | `cristal_cobranza/models/agent_config.py`, campo `cobranza_min_amount` y método `cobranza_get_min_amount()` | El valor por defecto del campo es 0 (gestiona todo). El $ 5.000 tiene que estar cargado en la configuración de la base (desde el repo no se puede ver qué valor tiene). |
| Uso del mínimo | `cristal_cobranza/models/cobranza_guardas.py`, `evaluar_cliente` (lo llama `_cobranza_decide_stage`) | Cadencia: si el total vencido es menor al mínimo, no hay aviso. Aviso del vencimiento: compara el saldo abierto, según `qc.cobranza.minimo.modo`. |
| Clientes excluidos | `cristal_cobranza/models/cobranza_engine.py`, `_cobranza_candidate_partners` | Saca a los que tienen `cobranza_exclude`. |
| Recibo provisorio pendiente | `cristal_cobranza/models/res_partner.py`, `_cobranza_guardas` y `_cobranza_provisorios_pendientes` | Con un provisorio «Por validar» (modelo manual `x_cobro_provisorio`, estado `enviado`) no sale la cadencia; el aviso del vencimiento y el resumen del día 1 lo respetan si `qc.provisorio.excluye.modo` = `activo`. |
| «Cobrar ya» (`x_cobrar_ya`) y clientes de contado | `cristal_cobranza/models/cobranza_guardas.py`, `contado_retenido` | Ficha sin plazo o «Contado», y todas las facturas de contado sin «cobrar ya»: no se avisa si `qc.contado.avisos.modo` = `activo`. |
| Feriados | `cristal_cobranza/models/res_partner.py`, `_cobranza_feriados` | Parámetro `qc.cobranza.feriados` (fechas AAAA-MM-DD separadas por coma), más sábados y domingos. |
| 3 meses sin compra | No está en el repo | — |
| Cron de cobranza del módulo | `cristal_cobranza/data/cron.xml` (`noupdate="1"`) | Nace desactivado. Además exige `cobranza_enabled` y arranca con «Modo prueba» (un solo cliente). |
| Plantillas de mail de cobranza | `cristal_cobranza/data/mail_templates.xml` (`noupdate="1"`) | Una actualización no pisa lo editado en la base. |
| Estado de cuenta en PDF | `cristal_cobranza/report/estado_cuenta_templates.xml` (sin `noupdate`) | **Una actualización del módulo pisa** lo que se haya editado a mano en la base. Los datos de pago salen de la configuración, no del archivo. |
| Acciones y crons del punto 9 | No están en el repo | Viven solo en la base. |
