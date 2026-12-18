# Arquitectura de flujos n8n

> **English summary.** Two n8n workflows with their design decisions: an authenticated inquiries API (contract validation, idempotency, AI classification with a fixed schema, dead-letter queue) tested end to end, and a before/after of a daily video pipeline that ran in production for two months. All workflows import into n8n 2.49+.

Este repositorio muestra cómo diseño flujos en n8n para que fallen de forma visible, no repitan trabajo y se entiendan al abrir el lienzo. Tiene dos piezas:

| Flujo | Qué demuestra | Estado |
|---|---|---|
| [API de solicitudes comerciales](#1-api-de-solicitudes-comerciales) | Autenticación, contrato de entrada, idempotencia, IA con esquema fijo, cola de errores (DLQ) | Probado de punta a punta (5/5 casos, 18-dic-2026) |
| [Nocturna: antes y después](#2-nocturna-antes-y-después) | Refactor de un flujo real de 25 a 15 nodos, errores centralizados, grupos de nodos | La original corrió entre noviembre y diciembre de 2026; el rediseño no se ha ejecutado |

Las decisiones y sus motivos están en [docs/arquitectura.md](docs/arquitectura.md).

---

## 1. API de solicitudes comerciales

Recibe solicitudes de un formulario web, las valida, evita procesar dos veces la misma, las clasifica con Gemini y las guarda.

```mermaid
flowchart LR
    A["POST /v1/inquiries<br/>(clave X-API-Key)"] --> B{"¿Contrato válido?"}
    B -- no --> R400["400 validation_error<br/>+ esquema esperado"]
    B -- sí --> C{"¿requestId ya recibido?"}
    C -- sí --> R409["409 duplicate_request"]
    C -- no --> D["Clasificar con Gemini<br/>(esquema fijo, 3 intentos)"]
    D -- ok --> E["Guardar en Inquiries"] --> R201["201 accepted<br/>+ clasificación"]
    D -- falla --> F["Registrar en DeadLetterQueue"] --> R502["502 upstream_error"]
```

**Contrato de entrada**

```json
{
  "requestId": "8-64 caracteres [A-Za-z0-9_-], único por solicitud",
  "name": "2-100 caracteres",
  "email": "correo válido",
  "company": "opcional, hasta 100 caracteres",
  "message": "10-2000 caracteres"
}
```

**Respuestas**

| Código | Cuándo | Cuerpo |
|---|---|---|
| 201 | Clasificada y guardada | `inquiryId`, `intent`, `urgency`, `summary`, `estimatedBudgetUsd` |
| 400 | No cumple el contrato | Lista de campos con su problema y el esquema esperado |
| 403 | Falta la clave o es incorrecta | Mensaje de n8n |
| 409 | El `requestId` ya fue procesado | `inquiryId` de la solicitud original |
| 502 | La IA no respondió tras 3 intentos | Queda en `DeadLetterQueue` para reprocesar; no se marca como recibida |

**Decisiones que se ven en el lienzo**

- La validación va antes de la IA: una solicitud mal formada no gasta una llamada al modelo.
- El mensaje del cliente se trata como dato. El prompt de sistema le dice al modelo que ignore instrucciones que vengan dentro del mensaje y que no invente presupuesto ni empresa.
- Los errores del cliente (400, 409) se separan de las fallas internas (502). Nunca se responde 200 en un error.
- Una falla de la IA no se pierde: queda en `DeadLetterQueue` con el contenido original y la solicitud se puede reenviar con el mismo `requestId`.
- Lo que falla sin estar previsto lo recoge el flujo global `ops · Registrar errores de todos los flujos`.

**Prueba de punta a punta** ([tests/probar_api.py](tests/probar_api.py))

```
OK    sin clave -> 403
OK    clave errónea -> 403
OK    contrato inválido -> 400
OK    solicitud válida -> 201   (cotizacion · urgencia alta · 1500 USD)
OK    misma solicitud otra vez -> 409
```

Durante el desarrollo, el modelo configurado dejó de existir. El flujo respondió 502 y dejó las dos solicitudes en la DLQ, como estaba diseñado. Se cambió el modelo y la misma prueba pasó.

**Límites conocidos**

- Si dos solicitudes con el mismo `requestId` llegan en el mismo instante, ambas pueden pasar la verificación de duplicado, porque la búsqueda y el guardado no son una sola operación. Con tráfico real, se resuelve con una restricción única en una base de datos (por ejemplo, PostgreSQL).
- No avisa por Telegram ni por correo al recibir una solicitud. Agregarlo es un nodo después de «Guardar solicitud».

### Cómo correrlo

1. n8n 2.49 o superior.
2. Importa los tres archivos de [workflows/solicitudes-api](workflows/solicitudes-api) (`ops-registrar-errores.json` primero).
3. Crea dos credenciales: **Header Auth** (nombre `X-API-Key`, con la clave que quieras) y **Google Gemini (PaLM) API**. Asígnalas a los nodos `POST /v1/inquiries` y `Gemini 3.5 Flash-Lite`.
4. Ejecuta una vez `setup · Crear tablas de datos`.
5. Publica `api · Recibir y clasificar solicitudes comerciales`.
6. Copia `.env.example` a `.env.local`, pon tu clave y ejecuta `python tests/probar_api.py`.

---

## 2. Nocturna: antes y después

Nocturna producía un capítulo diario de una serie de terror en la que el público votaba el siguiente giro. n8n orquestaba y un worker en Python hacía el trabajo pesado (guion, voces, render en GPU, publicación). Produjo 6 capítulos entre noviembre y diciembre de 2026 y hoy está en pausa.

| | [Original](workflows/nocturna/original.json) | [Rediseño](workflows/nocturna/rediseno.json) |
|---|---|---|
| Nodos | 25 | 15 |
| Manejo de fallos | Un `IF` después de cada paso (9) que lleva a un aviso común | El paso falla y el flujo global de errores avisa |
| Reintentos | Ninguno | 2 intentos en los pasos que dependen de la red (votos, Telegram, publicar) |
| Respuesta humana ausente | Se trataba como un fallo más | Rama propia en el enrutador de la decisión, con un error explícito |
| Cajas al abrir el lienzo | 25 | 6 (dos disparadores, configuración y tres grupos) |
| Rutas locales | Escritas en cada nodo | En un solo nodo de configuración |

El rediseño depende de un cambio en el worker: hoy informa los fallos en su última línea de salida con `"ok": false` y termina con código 0. Para que n8n lo detecte sin un `IF` por paso, el worker debe terminar con un código distinto de 0 cuando falla. Ese cambio y la ejecución del rediseño están pendientes.

---

## Revisión automática

[herramientas/revisar_json.py](herramientas/revisar_json.py) revisa en cada push que ningún flujo exportado lleve claves, rutas locales, datos fijados (`pinData`) ni credenciales con contenido. Lo corre [GitHub Actions](.github/workflows/revisar.yml).

Los flujos se generan con [herramientas/generar_flujos.py](herramientas/generar_flujos.py) y [herramientas/exportar_nocturna.py](herramientas/exportar_nocturna.py), así cada cambio queda revisable como código.
