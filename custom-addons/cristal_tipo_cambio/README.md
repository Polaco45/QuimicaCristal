# Cristal · Tipo de cambio (dólar billete BNA)

Carga solo, cada día hábil, el **dólar billete vendedor del Banco de la Nación Argentina** como
tipo de cambio del USD en Odoo. Regla de Sergio: billete vendedor, **nunca divisa**.

**Nace apagado y en modo prueba**: al instalarlo no cambia nada. El cron viene inactivo y, aunque
se lo corra a mano, en modo prueba no escribe ninguna tasa.

## Qué hace

1. Abre la página de cotizaciones del banco (`qc.dolar_bna.url`) y lee la fila «Dolar U.S.A» de la
   tabla de **billetes**, columna **Venta**. Si no puede asegurar que es esa tabla y esa columna,
   no carga nada.
2. Controla:
   - que la fecha de la cotización publicada sea la de hoy (si no: feriado o página sin actualizar);
   - que el valor sea un número positivo;
   - que no varíe más que el tope (`qc.dolar_bna.tope_variacion`, 10 % por defecto) contra el
     último tipo de cambio del USD cargado.
3. Según el modo (`qc.dolar_bna.modo`):
   - `prueba`: deja el valor en el log y en `qc.dolar_bna.ultimo_leido`. No escribe tasas.
   - `activo`: crea o actualiza el tipo de cambio del USD de hoy para la compañía 1, y también
     anota en `qc.dolar_bna.ultimo_leido`.
4. Si algo falla (red, formato de la página, un control) **no rompe**: queda el motivo en el log y
   en `qc.dolar_bna.ultimo_leido`. En modo activo, además, avisa en el canal interno
   «Administración · Agente» si `cristal_agent` está instalado. No le escribe a nadie por fuera
   de Odoo.

Sábados y domingos no lee. Los feriados se frenan solos por el control de fecha.

## Parámetros de sistema

Ajustes → Técnico → Parámetros del sistema. Se crean al instalar y una actualización del módulo no
los pisa (`noupdate`).

| Parámetro | Valor inicial | Para qué |
|---|---|---|
| `qc.dolar_bna.modo` | `prueba` | `prueba` o `activo`. Cualquier otro texto cuenta como prueba. |
| `qc.dolar_bna.url` | `https://www.bna.com.ar/Personas` | Página de cotizaciones del banco. |
| `qc.dolar_bna.tope_variacion` | `10` | Variación máxima contra el último tipo de cambio, en %. |
| `qc.dolar_bna.ultimo_leido` | (lo escribe el módulo) | Último valor leído, de qué fecha, y si se cargó o por qué no. |

Si alguno de los tres primeros ya existe en la base con ese mismo nombre, hay que borrarlo antes de
instalar (la clave es única y la instalación fallaría).

## Cómo se prueba en pruebaAle

1. Instalar `cristal_tipo_cambio`. Verificar que el cron «Tipo de cambio: dólar billete vendedor
   BNA» quedó **inactivo** y que `qc.dolar_bna.modo` dice `prueba`.
2. Un día hábil, después de las 10:40, abrir el cron y tocar **Ejecutar manualmente**.
3. Mirar `qc.dolar_bna.ultimo_leido`: tiene que decir el valor de venta del dólar **billete** que
   muestra la página del banco en ese momento, la fecha de hoy y «modo prueba: NO se cargó».
   Comparar a ojo contra la pestaña «Cotización Billetes» de la página (no contra «Divisas»).
4. Verificar en Contabilidad → Configuración → Monedas → USD que **no** se creó ninguna tasa.
5. Si `ultimo_leido` dice «NO se cargó: …», el motivo indica qué pasó: la página no abre desde
   Odoo.sh, cambió el formato, la fecha no es la de hoy, o la variación superó el tope.
6. Para probar la carga: poner `qc.dolar_bna.modo` en `activo` **solo en pruebaAle**, ejecutar de
   nuevo y verificar en la moneda USD que la tasa de hoy muestra «1 USD = el valor leído en pesos»
   (y no al revés). Ejecutar otra vez y verificar que no se duplicó la fila. Volver a `prueba`.
7. Los tests del lector corren sin red:
   `odoo-bin -d <base> -i cristal_tipo_cambio --test-tags /cristal_tipo_cambio`, o con Python
   suelto `python3 custom-addons/cristal_tipo_cambio/tests/test_bna_parser.py -v`.

## Cómo se pasa a activo en producción

En este orden, y con el OK de Sergio:

1. **Apagar la tarea externa que hoy carga el dólar.** No pueden quedar dos cosas cargando el
   mismo tipo de cambio (una sola automatización por área).
2. Revisar en Contabilidad → Ajustes → «Tipos de cambio automáticos» que no haya un proveedor
   nativo actualizando el USD con otra cotización; si lo hay, dejarlo en manual.
3. Dejar unos días el cron **activo** con el modo en `prueba` y comparar `ultimo_leido` contra lo
   que cargó la tarea externa.
4. Poner `qc.dolar_bna.modo` en `activo`.

## Detalles

- **Sentido de la tasa:** Odoo guarda cuántos dólares vale un peso. El módulo escribe
  `inverse_company_rate` («pesos por dólar») y Odoo calcula el resto.
- **Horario:** 10:40 de Argentina (13:40 UTC en el cron). El banco actualiza el billete durante el
  día; se carga el valor publicado en el momento en que corre.
- **Compañía:** la 1. Está fija en `models/tipo_cambio.py` (`COMPANY_ID`).
- **Sin dependencias nuevas:** usa `requests` y `lxml`, que ya trae Odoo.
- El lector (`models/bna_parser.py`) no depende de Odoo: busca la tabla por el rótulo «billete» (o,
  si no hay rótulos, por las monedas que trae), la columna por su título «Venta» y la fila por el
  nombre «Dolar…». Acepta `1640,00`, `1.640,00` y `1640.00`.
