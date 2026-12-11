# Cristal — Reparto: instalar y probar en Staging

Para Joaquín. Módulo `cristal_reparto`, rama `claude/reparto-app-20261210`.
Escrito el 10/12/2026 con las reglas que definió Sergio ese día.

**Importante:** este módulo nunca corrió en una base de Odoo. Se prueba primero
en Staging. No se pasa a producción (main) sin el OK de Sergio.

## 1. Instalar

1. En Odoo.sh, pasar la rama `claude/reparto-app-20261210` a **Staging**.
2. Esperar a que el armado termine. Si queda en rojo, copiar el error del
   registro y pasárselo a Claude en el hilo de Reparto.
3. En la base de Staging: Aplicaciones → actualizar lista → instalar
   **«Cristal — Reparto»**. Si da error al instalar, copiar el mensaje completo.

Al instalar no cambia nada de lo que ya funciona: los dos controles sobre los
pedidos y los dos procesos automáticos nacen apagados.

## 2. Configurar (Ajustes → Técnico → Parámetros del sistema)

| Clave | Valor | Para qué |
|---|---|---|
| `cristal_reparto.chofer_user_id` | `436` | Adrián: repartidor por defecto |
| `cristal_reparto.control_user_id` | `2` | Sergio: recibe los avisos de desvío |
| `cristal_reparto.estacion_partner_id` | id del contacto de la estación | Parada «Cargar combustible» |
| `cristal_reparto.gps_token` | una clave larga inventada | Protege la dirección del GPS |
| `cristal_reparto.modo` | no crear (= prueba) | En prueba no manda WhatsApp |

Permisos (Ajustes → Usuarios), categoría **Reparto**:
- Adrián: **Repartidor**.
- Joaquín y Sergio: **Carga cobros**.
- Guillermo: **Depósito**.

La planta tiene que tener coordenadas: es el contacto de la empresa (Crilim).

## 3. Probar, en este orden

1. **El recorrido se arma solo.** Validar el PACK de un pedido con envío.
   En Reparto → Reparto del día tiene que aparecer un recorrido con esa entrega.
   Validar otro PACK: se suma y el orden se rearma.
2. **Cobro a mano.** Reparto → Cobros a validar → nuevo: cliente, importe, día.
   Con «Va» entra en el recorrido de hoy; con «No va», no.
3. **Pasar a cobrar desde el cliente.** Ficha del cliente → pestaña Reparto →
   «Pasar a cobrar».
4. **Pantalla de Adrián** (entrar con su usuario, desde el celular):
   Reparto → Mi recorrido. En el recorrido, «Empezar recorrido». En una parada:
   «Ir con el mapa», «Entregar» (valida la entrega como siempre), y si hay que
   cobrar: «Cobrar» → carga el recibo → vuelve → «Ya cargué el cobro».
   Probar que no deja pasar a otra parada sin cargar el cobro o «No cobré».
5. **Combustible.** En el recorrido, «Cargar combustible». En la parada, sacar
   las dos fotos y «Listo, cargué». Tiene que leer litros, importe y km.
6. **Cerrar.** Con todas las paradas resueltas, foto del odómetro en la pestaña
   Cierre y «Cerrar recorrido». Con el usuario de Adrián y sin GPS tiene que
   negarse; con el de Guillermo tiene que dejar y anotar «cerrado sin GPS».
7. **Rendición.** Con Guillermo: pestaña Rendición, cargar lo recibido y
   «Recibí la rendición». Con diferencia tiene que pedir la nota.
8. **Horario y deuda en el pedido.** En un presupuesto, debajo del plazo de
   pago: «Horario especial de entrega», «Deuda vencida del cliente» y
   «El reparto cobra». Para probar los bloqueos, crear los parámetros
   `cristal_reparto.horario_obligatorio` y `cristal_reparto.cobro_obligatorio`
   con valor `activo`.

## 4. El celular (GPS)

App **Traccar Client** (gratis, Android). En la app:
- Identificador del dispositivo: uno cualquiera, por ejemplo `reparto1`.
- Dirección del servidor: `https://<dirección de Odoo>/cristal_reparto/gps/<gps_token>`
- Frecuencia 30 segundos, distancia 50 metros, guardar sin conexión: sí.
- En Android: ubicación «Permitir siempre» y batería «Sin restricciones».

En Odoo: el celular se da de alta solo con la primera señal (si la clave es la
correcta) y queda «Pendiente de asignar»; a quien controla el reparto le llega
una actividad. En Reparto → Celulares, elegí en «Lo lleva» el usuario de Adrián
(hasta entonces no se guardan posiciones). También se puede cargar a mano antes,
con el mismo identificador y el usuario
de Adrián. Reparto → Movimientos del celular tiene que empezar a llenarse.

Para los avisos de desvío, activar el proceso planificado
«Reparto: control de desvíos y movimientos (cada 10 min)».

## 5. Qué falta (no probar todavía)

- Aviso por WhatsApp «tu pedido está próximo a tu domicilio»: necesita una
  plantilla de utilidad aprobada por Meta. En prueba solo queda anotado en el
  historial del recorrido a quién le habría avisado. Texto propuesto:
  «Hola {{1}}, tu pedido de Química Cristal está próximo a tu domicilio.»
  y, si hay que cobrar: «Importe a abonar: $ {{2}}.»
- Que el agente proponga un cobro cuando el cliente contesta por WhatsApp
  «pasen el martes» (el punto de entrada ya existe; falta conectarlo al agente).
- Sección del reparto en el parte diario y costo mensual: los cálculos están;
  falta sumarlos al parte.
- Pasar km y combustible a Flota (lo toma Mantenimiento).
- Carga inicial del horario de entrega en las fichas: se le muestra antes la
  lista a Sergio.

## 6. Qué anotar mientras se prueba

Lo que dé error (con el mensaje), lo que confunda en la pantalla del celular y
lo que no coincida con cómo se trabaja hoy. Con eso se corrige antes de
pensar en producción.
