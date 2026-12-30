# Cristal — Control de precios: instalar y probar

Diseño aprobado por Sergio el 18/12/2026. Criterio único de precios del 14/12/2026.

## Qué hace

- **En el momento:** cuando cambia un precio de compra (ficha del proveedor), recalcula ese
  producto y los fabricados que lo usan.
- **Todas las noches (23:00):** repasa todos los productos a la venta con el dólar del día,
  y controla el piso de 25 % en L.C 2, L.E 2 y Mayorista.
- **Desde el día 15:** suma la inflación al precio de venta de lo que no tuvo lista ni compra
  desde la aplicación anterior. No toca nunca el precio de compra.
- **Nunca baja un precio.** Toda suba de costo se aplica sola (Sergio, 30/12/2026); solo una de más
  de 100 % queda frenada, como posible error de carga.
- Cada precio que cambia deja una nota «[Agente precios] Aplicado…» en la lista, con
  `item_id:precio`, igual que la tarea de afuera.

## Instalar

1. Actualizar la lista de aplicaciones e instalar «Cristal — Control de precios».
2. Nace en **modo prueba** (`cristal_precios.modo = prueba`) y con el cron **apagado**.
3. Ventas → Control de precios → **Repasar ahora** (solo administrador). En modo prueba no
   cambia ningún precio: llena la pantalla y anota en el historial lo que cambiaría.

## Probar (modo prueba)

- Ventas → Control de precios → Productos. Agrupado por estado.
- Comparar algunos productos conocidos:
  - Detergente Crilimp 5 lts: costo ≈ granel × 5 + bidón a precio de compra; margen 2,4.
  - Un producto de Extralimp: precio de compra −19 % + 4 % de flete; margen 2,2.
  - Un producto de Makro o de Río Cuarto: sin flete.
- «A revisar» lista lo que no tiene precio de compra, fórmula en cero, categoría sin margen
  . Lo que tiene margen propio (Felpita, Tratamiento pileta) se ajusta con ese margen.
- Prender el cron «Control de precios: repaso nocturno» y dejarlo una semana en prueba.

## Pasar a activo

1. Revisar con Sergio lo que quedó «Por debajo del piso» y «Espera aprobación».
2. `cristal_precios.modo = activo`.
3. **Un solo mecanismo:** sacar la parte de precios de la tarea de afuera (17:13 diaria y
   día 15 a las 18:23). Si quedan las dos, la inflación se aplica dos veces.
4. Cada mes, cargar la inflación en `cristal_precios.ipc` como `AAAA-MM:porcentaje`
   (ej. `2026-12:2,5`). Se aplica una sola vez, desde el día 15 del mes siguiente.

## Parámetros

Ver el encabezado de `models/motor.py`. Los ids (lista base 19, categorías 48 y 25, listas
20/33/6) son los de producción.

## Límites conocidos

- Fragancias: la regla «todas las fragancias de una presentación al costo de la más cara»
  no está programada; cada variante se calcula con su propia fórmula.
- El piso de las listas derivadas se controla por unidad, no por tramo de cantidad.
- No lee listas de proveedores ni facturas: eso lo sigue cargando el agente.

## Pruebas de las cuentas

    python custom-addons/cristal_precios/tests/test_calculo.py
