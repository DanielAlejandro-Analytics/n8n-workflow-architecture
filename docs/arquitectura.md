# Decisiones de arquitectura

## n8n orquesta; el trabajo pesado va en un worker

En Nocturna, n8n decide el orden, los reintentos, la espera de la aprobación humana y qué hacer cuando algo falla. El guion, las voces, el render en GPU y la subida a Instagram corren en un worker de Python.

**Por qué:** el render tarda minutos, usa la GPU y necesita librerías que no existen dentro de n8n. Meterlo en nodos `Code` no lo haría más auditable y ataría el render al proceso de n8n. El costo de esta decisión es que n8n solo ve un resultado por paso; el detalle de cada paso vive en el worker.

**Qué cambiaría con tráfico real:** hoy el worker se llama con `Execute Command` en la misma máquina. El paso siguiente es exponerlo por HTTP (`POST /jobs`, `GET /jobs/{id}`) y llamarlo con `HTTP Request` y una credencial. Así n8n y la GPU pueden estar en máquinas distintas y el flujo no lleva ninguna ruta del sistema de archivos.

## Tres capas para los errores

1. **Reintentos en el nodo** (`retryOnFail`) para fallas pasajeras: una red lenta o un límite de llamadas. Solo en pasos que se pueden repetir sin efectos dobles.
2. **Salida de error del nodo** (`continueErrorOutput`) cuando hay un plan B: en la API, si la IA falla, la solicitud va a la DLQ y el cliente recibe 502.
3. **Flujo global de errores** (`settings.errorWorkflow`) para todo lo demás. Registra la falla en `DeadLetterQueue`, con el flujo, la ejecución y el nodo que falló.

En la Nocturna original, la capa 3 se hacía a mano con un `IF` después de cada paso. Funcionaba, pero duplicaba la misma lógica nueve veces y hacía ilegible el lienzo.

## Idempotencia

- **API:** cada solicitud trae un `requestId` elegido por el cliente. Si ya existe en `Inquiries`, se responde 409 con el id original y no se vuelve a llamar a la IA. Una solicitud que falló no queda registrada, así que se puede reenviar.
- **Nocturna:** el worker guarda el avance de cada capítulo y, si un paso ya se hizo, devuelve el resultado guardado sin repetirlo. Por eso relanzar el flujo después de una caída retoma donde quedó y no publica dos veces.

## Grupos de nodos

n8n 2.x permite agrupar nodos en cajas plegables. Sus reglas: un grupo no puede contener disparadores y debe tener una sola entrada y una sola salida, y la salida tiene que salir de un nodo final del grupo, no de un `IF`. Por eso los grupos siguen etapas completas (validar, clasificar y guardar; preparar, producir, aprobar y publicar) y no nodos sueltos.

Los dos flujos con grupos pasan el validador que usa n8n al guardar (`validateWorkflowGroups`).

## Lo que no está y por qué

- **Sub-workflows:** con un solo flujo que llame a cada pieza, separarlas agrega saltos entre lienzos sin reutilización real. Tendrían sentido si un segundo pipeline usara el mismo juez o la misma publicación.
- **Base de datos externa:** las tablas de datos de n8n bastan para una demo. Con tráfico real, `Inquiries` iría a PostgreSQL con una restricción única sobre `requestId`.
