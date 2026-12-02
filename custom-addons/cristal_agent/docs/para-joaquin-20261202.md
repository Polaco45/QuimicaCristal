# Para Joaquín — qué revisar y subir (2/12/2026)

Sergio pidió que lo de Administración que necesita código quede escrito hoy y que las reglas vivan
en el módulo. Son tres PR en borrador contra `main`. Ninguno cambia la versión de un manifest
existente; se integran por cherry-pick, como siempre.

## Orden

| Orden | PR | Rama | Qué es | ¿Se puede subir hoy? |
|---|---|---|---|---|
| 1 | 18 | `claude/administracion-reglas-20261202` | Reglas establecidas (docs), esta lista, foto de las acciones de la base y fuente única del mínimo de cobranza | Sí |
| 2 | 19 | `claude/dolar-bna-billete-20261202` | Módulo nuevo `cristal_tipo_cambio` (dólar billete vendedor BNA) | Sí, nace apagado; hay que probarlo antes de activarlo |
| 3 | 20 | `claude/cobranza-guardas-20261202` | Guardas de cobranza dentro del motor | **No. En espera** (ver abajo) |

El 19 es independiente de los otros dos. El 20 sale de la rama del 18 y va después.

## PR 18 — reglas y mínimo de cobranza

**Qué probar en pruebaAle**
1. Cherry-pick de los commits. Es Python y archivos `.md`: alcanza con el reinicio, no hace falta
   actualizar el módulo.
2. `env['cristal.agent.config'].cobranza_get_min_amount()` devuelve lo mismo que «Importe mínimo a
   gestionar» (Cristal Agent → Configuración → Cobranza).
3. Con «Modo prueba» y un «Cliente de prueba» con una factura vencida: con el mínimo por arriba de
   su vencido, el cron de cobranza lo saltea; con el mínimo por debajo, registra el día 0 solo para
   ese cliente. Volver el mínimo a su valor.

**Qué cambia al subir:** nada en el comportamiento. El motor lee el mínimo por un método en vez de
leer el campo directo; mismo valor, misma comparación.

## PR 19 — dólar billete vendedor BNA

**Qué probar en pruebaAle**
1. Instalar `cristal_tipo_cambio`. El cron «Tipo de cambio: dólar billete vendedor BNA» tiene que
   quedar **inactivo** y `qc.dolar_bna.modo` en `prueba`.
2. Un día hábil, «Ejecutar manualmente» el cron y mirar el parámetro `qc.dolar_bna.ultimo_leido`:
   tiene que traer el valor de venta de la pestaña «Cotización Billetes» de la página del banco (no
   el de «Divisas»), la fecha de hoy y «modo prueba: NO se cargó». No tiene que aparecer ninguna
   tasa nueva en la moneda USD.
3. Solo en pruebaAle: modo `activo`, ejecutar, y verificar en la moneda USD que la tasa de hoy
   muestra 1 USD = el valor leído en pesos (no al revés). Ejecutar otra vez: no se duplica.

**A verificar (no se pudo probar fuera de Odoo)**
- El formato real de la página del banco: el lector se probó contra un ejemplo armado a mano.
- Que la página abra desde Odoo.sh (el banco puede bloquear pedidos automáticos o de afuera).
- Instalación, carga de parámetros y cron, y la escritura con `inverse_company_rate`.
- Si ya existe en la base un parámetro `qc.dolar_bna.*`, la instalación falla: borrarlo antes.

**Qué queda apagado al subir:** todo. Cron inactivo y modo prueba. Para activarlo en producción
hace falta el OK de Sergio y, antes, apagar la tarea externa que hoy carga el dólar (y revisar que
no haya un proveedor nativo de tipos de cambio pisando el USD). Está en el README del módulo.

## PR 20 — guardas de cobranza (en espera)

No integrar todavía. Las guardas (recibo provisorio pendiente, contado sin «cobrar ya», feriados y
mínimo) están escritas desde el archivo de reglas, pero falta compararlas con el código completo de
las acciones de la base que hoy las aplican (1494, 1862 y 1840), que no se pudo leer entero. El PR
lista seis puntos a confirmar. Si se sube así, el motor podría dejar de avisarle a clientes a los
que la base hoy sí les avisa, o al revés.

Si querés ir mirándolo: los tests corren con
`python3 custom-addons/cristal_cobranza/tests/test_cobranza_guardas.py`.

## Qué NO tocar

- **Las acciones de servidor y los crons de la base** que lista `reglas-establecidas.md` (punto 9)
  y `acciones-base/README.md`. No están en el repo: no pisarlos, no borrarlos y no crear en un
  módulo otra cosa que haga lo mismo.
- **El cron 105** («Cristal Cobranza: Cadencia diaria»). Por el nombre y por el encabezado de su
  código, es el cron del módulo (`cristal_cobranza.cron_cobranza`) con el código cambiado en la
  base el 30/10: ya no llama a `model.cron_cobranza()`. El XML tiene `noupdate="1"`, así que una
  actualización no lo pisa. No «restaurarlo» ni volver a cargar `data/cron.xml`.
- **El estado de cuenta en PDF** (`cristal_cobranza/report/estado_cuenta_templates.xml`) sí se pisa
  en cada actualización del módulo: si alguien lo editó a mano en la base, se pierde.
- **Versiones de manifest:** ninguno de los tres PR las cambia.

## Para corregir cuando se toque (no está hecho)

- **Datos bancarios por defecto.** En `cristal_cobranza/models/agent_config.py`, líneas 74 a 83 (en
  la rama del PR 18), los valores por defecto de `cobranza_payment_*` son de un banco distinto del
  que Sergio pidió para los avisos de pago. Solo se usan si se crea una config nueva, pero en ese
  caso un aviso saldría con datos que no corresponden. Dejarlos vacíos o con los que indique Sergio.
- **Default del mínimo.** El campo nace en 0 (gestiona todo); la regla es $ 5.000. El valor real
  está en la configuración de la base.

## Preguntas

1. **¿Qué rama y qué versión de `cristal_cobranza` está hoy en producción?** En el repo, `main`
   tiene la 18.0.1.4.3 y `pruebaAle` la 18.0.1.5.3 (con el PDF de facturas con CAE y la limpieza de
   actividades). Desde el repo no se puede saber cuál corre en la base.
2. `main` y `pruebaAle` difieren en 68 archivos. Los parches del 18 y del 20 se probaron con
   `git apply --check` sobre `pruebaAle` y aplican limpio; el 19 es un módulo nuevo.
3. El cron 252 (parte diario) quedó con próxima corrida a las 09:30 UTC, que son las 06:30 de
   Argentina, y el encabezado de su acción dice 10:30. ¿Es a propósito?
