# Cristal — Mi día · instalar y probar

Módulo `cristal_jornada` 18.0.0.5.0. Depende de `cristal_reparto` (rama
`claude/reparto-app-20261210`), por eso esta rama sale de esa. No está probado
dentro de Odoo: solo las cuentas (`python3 tests/test_plan_dia.py`, 10 pruebas).

## Qué hace
- Arma el día de cada persona: reparto primero (5 pedidos por hora) y, en lo
  que queda, las órdenes de fabricación de ese día por urgencia (menos días
  de stock primero). Preparar 20 + 10 min; controlar 5; envasar 2 h cada 1.000 L; lavar el tanque 10; lavar un bidón 2; preparar un pedido 5.
- Las tareas de Guillermo no llevan hora (atiende el mostrador): son una lista para los ratos libres. Cuando Adrián finaliza «Preparar la materia prima», el control de Guillermo sube primero con el cartel AHORA y le salta el aviso en pantalla.
- Lo que no entra queda «Pasada a otro día». En `activo` además mueve la
  fecha de la orden de fabricación al próximo día de planta.
- Cada tarea: Iniciar y Finalizar. Un paso no inicia si el anterior de esa
  orden no está finalizado (controlar la materia prima antes de cargar;
  envasar antes de contar y cerrar). Una sola tarea en curso por persona.
- «Empezar recorrido» y «Cerrar recorrido» de Reparto inician y finalizan la
  tarea de reparto; al cerrar, el resto del día se pone en hora de nuevo.
- «No se hizo» pide el motivo. «Cerrar mi día» no deja cerrar con tareas
  abiertas. A las 20:30 se arma el resumen (menú Cierres del día).
- Los tiempos se corrigen solos con las últimas 20 tareas de cada tipo.

## Parámetros del sistema
| Clave | Valor |
|---|---|
| `cristal_jornada.modo` | `prueba` (sin crear) o `activo` |
| `cristal_jornada.operario_user_id` | id de Adrián (si falta usa `cristal_reparto.chofer_user_id`) |
| `cristal_jornada.deposito_user_id` | id de Guillermo |
| `cristal_jornada.aviso_user_id` | id de Sergio (recibe el aviso de la noche, solo en activo) |
| `qc.fabricacion.no_se_trabaja` | fechas AAAA-MM-DD separadas por coma |

## Probar en Staging
1. Instalar `cristal_reparto` y `cristal_jornada`. Cargar los parámetros.
2. Dar el grupo «Mi día / Trabaja con Mi día» a Adrián y Guillermo, y
   «Control» a Sergio y Joaquín.
3. Menú Mi día › Rearmar hoy. Mirar «El día de todos»: horas, orden y lo
   pasado a otro día.
4. Entrar como Adrián: Iniciar y Finalizar; probar que «Cargar el tanque» no
   inicia sin el control de Guillermo; probar «No se hizo» y «Cerrar mi día».
5. Los tres crons nacen apagados (19:30, 6:45 y 20:30).

## Supuestos a revisar con los datos reales
- Tipos de operación: 9 fabricación, 63 envasado, 64 lavado, 3 PICK.
- Los litros de un envasado salen de lo que la orden consume de granel
  (`x_qc_tipo` granel o intermedio); la urgencia, de `x_qc_dias_dura` y
  `x_qc_libre` del producto.
- «Ajustar la viscosidad» sale para toda fabricación cargada el día de planta
  anterior, no solo los viscosos.
