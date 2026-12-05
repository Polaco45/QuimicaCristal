# Cierre de recepciones

Pasa al agente de Odoo lo que hoy hace por fuera la tarea programada «Contabilidad · Facturas de
proveedores y cierre de recepciones del día» (lunes a viernes 17:13), salvo cargar y controlar
las facturas, que ya hace `cristal.agent.facturas.mail`. Sale del diseño del 5/12/2026
(«Administración · Diseño para completarla»). Antes de tocar algo de esto, leer
`reglas-establecidas.md`.

**Nace apagado y en modo prueba.** El cron viene inactivo y `qc.cierre.modo` vale `prueba`: en
prueba no escribe nada en Odoo; solo deja en `qc.cierre.ultima_corrida` (JSON) lo que hubiera
hecho, para compararlo con lo que hace la tarea de las 17:13.

## Qué hace

Por cada factura de proveedor confirmada de los últimos `qc.cierre.dias` días (10) que tiene
renglones de una orden de compra y todavía no tiene la nota `[Cierre de recepciones]`:

1. **Precio de proveedor.** Por renglón, compara el neto facturado (precio con descuento, en la
   unidad de compra) con el renglón de ese proveedor en la ficha (`product.supplierinfo`, sin
   ofertas con fecha; el primero por secuencia).
2. **Flete de Cuarto de Milla.** Si el proveedor lo trae Cuarto de Milla, por cada recepción de
   esa factura: una factura en Compras X (31) a Transporte Cuarto de Milla (65014), sin IVA,
   producto Transporte (11876), con el renglón y la referencia como los cargados a mano hasta
   hoy, y el costo en destino nativo sobre la recepción, repartido por costo y validado.
3. **Precio de venta en L.C 1** (cuando el precio de proveedor cambió y ese proveedor es el
   principal del producto): costo de reposición = neto × cotización (dólar BNA cargado en Odoo si
   la ficha está en USD) × (1 + flete: 0 % sin flete, 2,5 % materia prima, 4 % el resto); precio =
   costo × factor de la categoría más específica con margen en L.C 1, redondeado a $10. Después,
   piso de 25 % en L.E 2, Mayorista y L.C 2 (renglón propio a costo × 1,5125 donde la fórmula no
   llega; vuelve a fórmula donde ya lo supera). Nota «[Agente precios] Aplicado AAAA-MM-DD (cierre
   de recepciones)» en L.C 1 con `item_id:precio`, y «(piso 25 %)» en cada lista tocada.
4. **Nota** en la factura (`_message_log`, no notifica) con lo que hizo. Esa nota es la marca
   para no volver a cerrarla.

Además, en cada corrida arma la lista de **recepciones sin factura a los 3 días** (validadas en
los últimos 30 días, con orden, y con algo recibido y no facturado).

`resumen_para_parte()` devuelve la última corrida para sumarla al parte diario (acción 1884).

## Reglas y de dónde sale cada una

| Regla | De dónde sale |
|---|---|
| Sin precio de ese proveedor: se crea con el de la factura | Tarea 17:13, punto 4(a) |
| Diferencia de hasta 0,5 %: no se toca (redondeos) | Tolerancia del control de cuatro puntas (acción 1897) |
| Proveedor sin lista: se actualiza con el neto facturado, suba o baja | Criterio compras_factura_actualiza_orden_y_proveedor |
| Más de 10 %: se actualiza y se informa | Tarea 17:13, punto 4(a) («primero verificá la factura»); la factura ya está confirmada y controlada contra el comprobante |
| Más de 25 %: no se toca, va al parte para Sergio | Skill de precios: cambios de más de 25 % se consultan |
| Proveedor con lista («Trabaja con lista de precios» en la ficha): manda la lista; más de 1 % de diferencia no se toca y va al parte | Criterio precio_proveedor_vs_costo_real |
| Otra moneda que la ficha: no se toca, va al parte | No se convierte sin el dólar de la ficha |
| El costo de la ficha no se toca | Criterio recepciones_cierre_diario, punto 2 |
| Flete: 4 % sobre el neto de la factura del proveedor; 2,5 % en materias primas (categoría 48 y sus hijas) y cuñetes de cloro (plantillas 6891, 6893, 7928); redondeado al peso | Criterios fletes_cuarto_de_milla y compras_flete_sobre_factura_proveedor |
| Base del flete: lo recibido de esa factura en cada recepción, no la valuación de la recepción ni la orden | Criterio compras_flete_sobre_factura_proveedor |
| Quién lo trae: el campo «Flete» de la ficha manda. Vacío: Río Cuarto (ciudad y provincia Córdoba) o los proveedores de `qc.cierre.sin_flete_ids` no llevan; si no se sabe, no se carga y va al parte | Tarea 17:13, punto 4(d); antecedente Argen Pel (26/11/2026) |
| Lo que retira Sergio no lleva flete | Criterio fletes_cuarto_de_milla |
| No se carga dos veces: se busca la referencia «Flete SM/IN/…» | Tarea 17:13, punto 4(d) |
| Recepción sin factura a los 3 días: al parte | Tarea 17:13, punto 4(e) |
| Precio de venta: se aplica en el momento con el costo que estamos recibiendo, sin umbral | Sergio, 26/11/2026 16:29 y 16:36 (skill de precios) |
| Más de 25 % de cambio en el precio de venta: no se aplica, va al parte | Skill de precios |
| Precio puesto a mano (escrito después del 2/10/2026 y no figura en una nota «[Agente precios] Aplicado», o distinto a la última): no se toca | Skill de precios, paso 5 |
| Renglón en $ 0 o $ 1: se toma como sin precio y se carga | Criterio precios_productos_nuevos_automatico |
| Piso de 25 % en L.E 2, Mayorista y L.C 2 | Criterio precios_piso_25_le2_mayorista |

## Qué NO hace (y quién lo hace)

- Cargar y confirmar facturas: `cristal.agent.facturas.mail`.
- Precio de venta de lo **fabricado** con un componente que cambió de costo: queda para el día de
  actualización (tarea del 15) y sale en el resumen como «fabricados». Productos con regla propia
  por plantilla en L.C 1 (Tratamiento sin cloro, ECOMAX) tampoco se calculan acá.
- La planilla de precios aplicados en el Drive y el aviso al celular: se reemplazan por la nota en
  L.C 1 y la sección del parte (cambio a confirmar con Sergio).
- Fecha esperada de la recepción: nativo, con el plazo de entrega del precio de proveedor; la
  regla 82 la copia a la recepción.
- Actividad por recepción vencida: cron 155.
- Notas de crédito, facturas en dólares, Makro sin orden y listas de precios por mail: siguiente
  etapa del agente de facturas.
- No paga, no confirma compras, no toca recepciones ni costos de ficha, no borra nada y no le
  escribe a nadie.

## Parámetros

| Parámetro | Valor inicial | Para qué |
|---|---|---|
| `qc.cierre.modo` | `prueba` | `prueba` o `activo` |
| `qc.cierre.dias` | `10` | Días para atrás de facturas confirmadas |
| `qc.cierre.sin_flete_ids` | (vacío) | Ids de proveedores que nunca llevan flete (Makro, Superimperio, Ed Servicios) |
| `qc.cierre.ultima_corrida` | (lo escribe el flujo) | JSON con lo hecho o lo que hubiera hecho |

Cron «Cristal Agent: cierre de recepciones (precio de proveedor y flete)»: nace **inactivo**,
todos los días a las 17:30 de Argentina (20:30 UTC).

## Antes de pasarlo a activo

1. Cargar una vez el campo «Flete» de los proveedores. `proponer_flete_proveedores()` devuelve
   los proveedores que ya tuvieron fletes de Cuarto de Milla, para usar de base.
2. Cargar `qc.cierre.sin_flete_ids` y marcar «Trabaja con lista de precios» en los proveedores
   con lista.
3. Correr en prueba en paralelo con la tarea de las 17:13 y comparar `qc.cierre.ultima_corrida`
   con su informe.
4. Con el OK de Sergio: modo `activo`, prender el cron y sacarle a la tarea de las 17:13 los
   puntos 4(a), 4(d) y 4(e).

## Cómo se prueba

Sin Odoo, desde la raíz del repo:

    python3 custom-addons/cristal_agent/tests/test_cierre_recepciones_reglas.py -v

Dentro de Odoo:

    odoo-bin -d <base> -u cristal_agent --test-tags /cristal_agent:cierre_recepciones

En pruebaAle: actualizar el módulo, verificar cron inactivo y modo prueba, correr
`env['cristal.agent.cierre.recepciones'].procesar([ID])` sobre una factura de Pire o Química
Olivos de noviembre (ya tienen flete cargado: tiene que decir que no hace falta) y sobre una sin
flete, y leer `qc.cierre.ultima_corrida`.

**No se probó contra una base real.** Mirar especialmente: la conversión de unidad de compra, el
reparto del neto cuando una factura cubre dos recepciones y la validación del costo en destino.
