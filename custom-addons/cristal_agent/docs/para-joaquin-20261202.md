# Para Joaquín — qué revisar y subir (2/12/2026)

Sergio pidió que lo de Administración que necesita código quede escrito hoy y que las reglas vivan
en el módulo, no en reglas sueltas de la base. Son tres PR en borrador contra `main`. Ninguno
cambia la versión de un manifest existente; se integran por cherry-pick, como siempre.

## Orden

| Orden | PR | Rama | Qué es | Al subir |
|---|---|---|---|---|
| 1 | 18 | `claude/administracion-reglas-20261202` | Reglas establecidas (docs), esta lista, foto de las acciones de la base y fuente única del mínimo de cobranza | No cambia el comportamiento |
| 2 | 19 | `claude/dolar-bna-billete-20261202` | Módulo nuevo `cristal_tipo_cambio` (dólar billete vendedor BNA) | Nace apagado y en modo prueba |
| 3 | 20 | `claude/cobranza-guardas-20261202` | Guardas de cobranza dentro del motor | La cadencia tiene que dar igual que antes (prueba clave abajo) |

El 19 es independiente. El 20 sale de la rama del 18: va después del 18 (sus dos primeros commits
son los del 18; los propios son los dos últimos).

## PR 18 — reglas y mínimo de cobranza

**Probar en pruebaAle**
1. Cherry-pick de los commits. Es Python y archivos `.md`: alcanza con el reinicio.
2. `env['cristal.agent.config'].cobranza_get_min_amount()` devuelve lo mismo que «Importe mínimo a
   gestionar» (Cristal Agent → Configuración → Cobranza).

**Al subir:** nada cambia. El motor lee el mínimo por un método en vez de leer el campo directo.

## PR 19 — dólar billete vendedor BNA

**Probar en pruebaAle**
1. Instalar `cristal_tipo_cambio`. El cron «Tipo de cambio: dólar billete vendedor BNA» tiene que
   quedar **inactivo** y `qc.dolar_bna.modo` en `prueba`.
2. Un día hábil, «Ejecutar manualmente» el cron y mirar `qc.dolar_bna.ultimo_leido`: el valor de
   venta de la pestaña «Cotización Billetes» de la página del banco (no «Divisas»), la fecha de hoy
   y «modo prueba: NO se cargó». No tiene que aparecer ninguna tasa nueva en la moneda USD.
3. Solo en pruebaAle: modo `activo`, ejecutar, y verificar en la moneda USD que la tasa de hoy
   muestra 1 USD = el valor leído en pesos (no al revés). Ejecutar otra vez: no se duplica.

**A verificar (no se pudo probar fuera de Odoo)**
- El formato real de la página del banco: el lector se probó contra un ejemplo armado a mano.
- Que la página abra desde Odoo.sh (el banco puede bloquear pedidos automáticos o de afuera).
- Instalación, parámetros, cron y la escritura con `inverse_company_rate`.
- Si ya existe en la base un parámetro `qc.dolar_bna.*`, la instalación falla: borrarlo antes.

**Al subir:** queda todo apagado (cron inactivo, modo prueba). Para activarlo hace falta el OK de
Sergio y, antes, apagar la tarea externa que hoy carga el dólar. Está en el README del módulo.

## PR 20 — guardas de cobranza dentro del motor

Las cuatro reglas (recibo provisorio por validar, contado sin «cobrar ya», feriados y mínimo)
pasan a `cristal_cobranza`, portadas del código que hoy tienen las acciones 1494, 1862 y 1840.
Hay un solo método, `partner._cobranza_guardas(tipo)`, con tres tipos: `cadencia`, `vencimiento`
y `resumen`.

**Prueba clave en pruebaAle**
1. **Antes** de aplicar el PR: correr la acción 1494 («Cristal Cobranza: Cadencia diaria») con el
   contexto `{'cobranza_dry_run': True}` y guardar el detalle que devuelve.
2. Aplicar el 18 y el 20, reiniciar.
3. Correr la 1494 otra vez con el mismo contexto. **El detalle tiene que dar igual.** La acción ya
   aplica estas guardas antes de llamar a `_cobranza_decide_stage`; el módulo ahora las vuelve a
   evaluar ahí con las mismas reglas, así que no puede cambiar a quién se le avisa.
4. Tests: `odoo-bin -d <base> -u cristal_cobranza --test-tags /cristal_cobranza`, o sin Odoo
   `python3 custom-addons/cristal_cobranza/tests/test_cobranza_guardas.py`.
5. Opcional, desde la consola: para un cliente con un provisorio «Por validar»,
   `env['res.partner'].browse(ID)._cobranza_guardas('cadencia')` devuelve el motivo; para uno sin
   nada pendiente devuelve `''`.

**Al subir**
- La cadencia que corre hoy (acción 1494, cron 105) sigue igual.
- El cron propio del módulo (`cron_cobranza`, que hoy no es el que corre) ahora tampoco manda en
  feriados. Diferencia con la base: la 1494 los días no hábiles corre en modo «sin envíos»; el cron
  del módulo directamente no corre, como ya hacía los fines de semana.
- Las guardas respetan los mismos parámetros que la base: `qc.cobranza.feriados`,
  `qc.cobranza.minimo.modo`, `qc.contado.avisos.modo` y `qc.provisorio.excluye.modo` (`activo`
  frena; cualquier otra cosa es prueba). **No se tocan con este PR.** Su valor actual no se pudo
  leer: confirmarlo antes de pasar alguno a `activo`.
- Si `qc.cobranza.feriados` está vacío, el módulo usa de respaldo el calendario de `cristal_agent`.

**Paso posterior, de Claudio (no de Joaquín):** con el módulo ya subido, reemplazar en las
acciones 1494, 1862 y 1840 los bloques sueltos de guardas por la llamada a
`partner._cobranza_guardas(...)`, comparando otra vez con `cobranza_dry_run`.

**Lo que sigue en las acciones y no se portó:** el corte por «aviso del vencimiento ya enviado»
(`x_aviso_vence_el`) y el de seguimiento de la 1494, y el armado y envío de cada aviso.

## Copia del código de las acciones (un paso tuyo, corto)

`custom-addons/cristal_agent/docs/acciones-base/README.md` trae un script de consola de Odoo que
**solo lee** y exporta el código de las 16 acciones a `/tmp/acciones-base/<id>.py`, y la lista de
parámetros `qc.*`. Correrlo sobre producción o una copia reciente, revisar que ningún archivo
traiga CBU, alias, claves o tokens, copiarlos a esa carpeta y subirlos en un commit aparte. Así el
repo y la base se pueden comparar.

## Qué NO tocar

- **Las acciones de servidor y los crons de la base** que listan `reglas-establecidas.md`
  (punto 9) y `acciones-base/README.md`. No pisarlos, no borrarlos y no crear en un módulo otra
  cosa que haga lo mismo.
- **El cron 105** («Cristal Cobranza: Cadencia diaria»). Es el cron del módulo con el código
  cambiado en la base el 30/10: ya no llama a `model.cron_cobranza()`. El XML tiene
  `noupdate="1"`, así que una actualización no lo pisa. No «restaurarlo» ni recargar
  `data/cron.xml`.
- **El estado de cuenta en PDF** (`cristal_cobranza/report/estado_cuenta_templates.xml`) sí se pisa
  en cada actualización del módulo: si alguien lo editó a mano en la base, se pierde.
- **Los parámetros `qc.*`** y las versiones de manifest.

## Para corregir cuando se toque (no está hecho)

- **Datos bancarios por defecto.** En `cristal_cobranza/models/agent_config.py`, líneas 74 a 83,
  los valores por defecto de `cobranza_payment_*` son de un banco distinto del que Sergio pidió
  para los avisos de pago. Solo se usan si se crea una config nueva, pero en ese caso un aviso
  saldría con datos que no corresponden. Dejarlos vacíos o con los que indique Sergio.
- **Default del mínimo.** El campo nace en 0 (gestiona todo); la regla es $ 5.000. El valor real
  está en la configuración de la base.

## Preguntas

1. **¿Qué rama y qué versión de `cristal_cobranza` está hoy en producción?** En el repo, `main`
   tiene la 18.0.1.4.3 y `pruebaAle` la 18.0.1.5.3. Desde el repo no se puede saber cuál corre.
   Los parches del 18 y del 20 se probaron con `git apply --check` sobre `pruebaAle` y aplican
   limpio; el 19 es un módulo nuevo.

## Para que sepas (no es pregunta)

- El cron 252 (parte diario de Administración) corre a las 09:30 UTC, que son las 06:30 de
  Argentina, y el 235 (revisión de Conciliar) a las 09:00 UTC. Es a propósito: Sergio pidió el
  2/12 que la lista del día esté lista a las 7:00. No moverlos.
