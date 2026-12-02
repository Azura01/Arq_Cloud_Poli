# Textos para el documento de la Entrega 2

Textos listos para pegar en `Actividad-U3-serverless.docx`, en la misma voz del
documento actual (primera persona del plural). Cada bloque indica **dónde va** y
si **reemplaza** o **se agrega**.

> ⚠️ Las partes marcadas con **[VERIFICAR]** dependen de algo que solo se sabe
> mirando la consola (ubicación de Firestore, nombre del dataset, cifras de
> la calculadora). No las entreguen sin confirmar.
>
> ⚠️ Los textos sobre DLQ, cuota (429), métricas basadas en logs, alertas y
> BigQuery describen cosas que **solo son ciertas después de ejecutar los
> scripts** del repo (ver `docs/checklist-evidencias.md`). Si no alcanzan a
> desplegarlas, cambien "configuramos" por "se propone configurar".

---

## 1.4 Evidencia funcional — SE AGREGA al final de la sección

El código fuente del flujo, los scripts de despliegue y las pruebas
automatizadas se encuentran en el repositorio del proyecto: https://github.com/Azura01/Arq_Cloud_Poli.
El repositorio incluye 16 pruebas automatizadas, ejecutadas en cada cambio con GitHub Actions, que verifican la
validación de datos, la respuesta 202, el comportamiento ante fallos de Pub/Sub
(503), la detección de duplicados (CREATED / DUPLICATE) y la propagación de
errores transitorios para que Pub/Sub reintente, además de la configuración de seguridad y cuota del gateway.

**Fragmento 1 — Publicación del evento en la API (`api/main.py`)**

```python
event_id, error_clave = obtener_event_id()   # usa Idempotency-Key si el cliente la envía
evento["event_id"] = event_id
try:
    futuro = get_publisher().publish(
        topic_path,
        json.dumps(evento).encode("utf-8"),
        tipo_evento=evento["tipo_evento"],   # atributos: permiten filtrar sin abrir el mensaje
        event_id=event_id,
    )
    message_id = futuro.result(timeout=PUBLISH_TIMEOUT_S)
except Exception as exc:
    log("ERROR", "No se pudo publicar el evento", status="PUBLISH_FAILED", event_id=event_id)
    return jsonify(error="no_disponible", event_id=event_id), 503   # el cliente puede reintentar
return jsonify(event_id=event_id, estado="ACEPTADO"), 202           # se procesa de forma asíncrona
```

**Fragmento 2 — Idempotencia en la función (`funcion/main.py`)**

```python
documento = get_db().collection(COLECCION).document(evento["event_id"])
try:
    # create() es atómico: falla con AlreadyExists si el documento ya existe.
    documento.create({**evento, "processed_at": firestore.SERVER_TIMESTAMP})
except AlreadyExists:
    log("INFO", "Evento ya procesado", status="DUPLICATE", event_id=evento["event_id"])
    return            # se confirma el mensaje: no hay nada que reintentar
# Otras excepciones (Firestore no disponible) NO se capturan: Pub/Sub reintenta.
log("INFO", "Evento procesado y almacenado", status="CREATED", event_id=evento["event_id"])
```

*(Captura sugerida: salida de `pytest` con los 16 tests en verde.)*

---

## 2.2 Manejo de reintentos — REEMPLAZA el párrafo actual

Pub/Sub garantiza una entrega **al menos una vez** (*at-least-once*): un
mensaje nunca se pierde mientras no sea confirmado, pero puede llegar más de
una vez. Sobre esa garantía definimos la política de reintentos en la
suscripción que Eventarc crea para el trigger: si la función termina con una
excepción, el mensaje no se confirma y Pub/Sub lo vuelve a entregar con
*backoff* exponencial, esperando entre 10 y 60 segundos entre intentos para no
saturar un servicio que ya está fallando.

Para que un mensaje defectuoso no se reintente indefinidamente, configuramos
un **tópico de mensajes fallidos** (*dead-letter topic*) llamado
`academico-eventos-dlq`: tras 5 intentos fallidos, Pub/Sub mueve el mensaje a
ese tópico, donde queda retenido 7 días para su análisis y reprocesamiento, y
una alerta de Cloud Monitoring avisa cuando la DLQ tiene mensajes.

## 2.4 Manejo de errores — REEMPLAZA el párrafo actual

La función distingue dos tipos de error, porque reintentar solo tiene sentido
en uno de ellos:

| Tipo | Ejemplo | Acción de la función | Resultado en Pub/Sub |
|---|---|---|---|
| Permanente | Mensaje sin `event_id`, monto negativo, JSON mal formado | Registra un log `ERROR` con estado `INVALID` y termina sin excepción | Se confirma; no se reintenta (reintentar nunca lo corregiría) |
| Transitorio | Firestore no disponible, tiempo de espera agotado | Deja propagar la excepción | Reintento con backoff; a los 5 intentos pasa a la DLQ |
| Duplicado | La misma transacción llega dos veces | Registra `DUPLICATE` y termina sin excepción | Se confirma; no se escribe dos veces |

Los errores de datos del cliente se detienen antes: la API valida el tipo de
evento, la moneda y el monto, y responde **400** sin publicar nada. Si la
publicación en Pub/Sub falla, la API responde **503** para que el cliente
reintente con la misma `Idempotency-Key`.

## 2.3 Estrategia de idempotencia — SE AGREGA al párrafo actual

Usamos `create()` en lugar de "consultar si existe y luego escribir" porque
`create()` es una operación atómica en Firestore. Con la consulta previa, dos
entregas simultáneas del mismo mensaje podrían pasar ambas la verificación y
escribir dos veces (condición de carrera). Además, la idempotencia es de
extremo a extremo: si el cliente envía la cabecera `Idempotency-Key`, la API
usa ese valor como `event_id`, de modo que un reintento del cliente por un
corte de red también se detecta como `DUPLICATE` y no solo los reintentos
internos de Pub/Sub.

---

## 3.1 Permisos mínimos — SE AGREGA esta tabla

| Cuenta de servicio | Rol | Alcance |
|---|---|---|
| `academico-gateway` | `roles/run.invoker` | Solo el servicio `academico-api` |
| `academico-api` | `roles/pubsub.publisher` | Solo el tópico `academico-eventos-financieros` |
| `academico-eventarc` | `roles/run.invoker` | Solo el servicio `academico-funcion` |
| `academico-eventarc` | `roles/eventarc.eventReceiver` | Proyecto (el rol no admite un alcance menor) |
| `academico-funcion` | `roles/datastore.user` | Condición IAM: solo la base `academico-eventos` |

Ninguna cuenta tiene roles de propietario o editor, y ninguna tiene claves
descargadas ("No keys" en la consola): las credenciales las entrega la
plataforma en tiempo de ejecución.

## 3.4 Protección ante abuso — REEMPLAZA el párrafo actual

Configuramos una **cuota** en API Gateway mediante la extensión
`x-google-management` del archivo OpenAPI: cada consumidor, identificado por
su API key, puede hacer como máximo 60 solicitudes por minuto a `/eventos`.
Al superar el límite, el gateway responde **429 Too Many Requests** sin que la
solicitud llegue a Cloud Run, de modo que el abuso no consume instancias ni
genera costo de cómputo. Como segunda barrera, Cloud Run tiene un máximo de
dos instancias con 20 solicitudes concurrentes cada una, lo que pone un techo
al gasto aun si la cuota fuera evadida.

*(Captura sugerida: salida de `scripts/60-prueba-e2e.sh` mostrando respuestas 202 y 429.)*

---

## 4.1 Concurrencia — SE AGREGA al párrafo actual

Con esta configuración, la API admite como máximo 2 × 20 = **40 solicitudes
simultáneas**. Por la ley de Little (*throughput = concurrencia / latencia*),
con una latencia en caliente de unos 100 ms la capacidad teórica es de ~400
solicitudes por segundo; con la latencia de 2,3 s que observamos en la primera
solicitud (cold start) baja a ~17 por segundo. La función se configuró con un
máximo de 3 instancias y concurrencia 1, es decir, procesa hasta 3 eventos a la
vez; los demás esperan en Pub/Sub sin perderse.

## 4.2 Cold start — SE AGREGA al párrafo actual

En las pruebas, la primera solicitud registrada en Cloud Logging tardó
**2,313 s** (captura de Logs Explorer con estado 202), valor típico de un
arranque en frío que incluye iniciar el contenedor, cargar Python y crear el
cliente de Pub/Sub. Para reducirlo, los clientes se crean de forma perezosa y
se reutilizan entre solicitudes. Si el negocio exigiera latencia baja
constante, la opción sería `--min-instances=1`, que elimina el cold start a
cambio de pagar una instancia encendida permanentemente.
**[VERIFICAR: comparar con la latencia de una segunda solicitud en caliente y citar ese valor.]**

## 4.3 Estimación de costos — REEMPLAZA el párrafo actual

Estimamos el costo mensual para dos escenarios. Un dato importante: la cuota
gratuita de Firestore solo aplica a la base de datos `(default)`; nuestra base
`academico-eventos` es una base con nombre, por lo que **sus operaciones se
cobran desde la primera escritura**.

| Servicio | Base de cobro | 30.000 eventos/mes | 3.000.000 eventos/mes |
|---|---|---|---|
| API Gateway | 2 M llamadas gratis; luego USD 3 por millón | USD 0 | 1 M × 3 = USD 3,00 |
| Cloud Run (API + función) | 2 M solicitudes gratis; luego USD 0,40 por millón + CPU/memoria | USD 0 | 4 M × 0,40 = USD 1,60 + CPU **[VERIFICAR]** |
| Pub/Sub | 10 GiB gratis al mes | USD 0 (~60 MB) | USD 0 (~6 GB) |
| Firestore (base con nombre) | Por escritura y almacenamiento | centavos **[VERIFICAR]** | ~USD 3 **[VERIFICAR]** |
| Cloud Logging | 50 GiB gratis por proyecto | USD 0 | USD 0 |
| **Total aproximado** | | **< USD 1** | **~USD 10** |

**[VERIFICAR: confirmar en la calculadora de precios de GCP
(cloud.google.com/products/calculator) con la región real y pegar la captura.]**

El costo crece de forma lineal con el uso y es cero sin tráfico. El riesgo
está en el crecimiento no controlado (un bucle de reintentos o un ataque), por
eso combinamos la cuota del gateway, el límite de instancias y la DLQ.

## 4.4 Comportamiento ante picos — SE AGREGA al párrafo actual

Ejemplo: si llegan 1.000 eventos en un minuto (~17 por segundo), la API los
acepta con dos instancias y responde 202 de inmediato; Pub/Sub retiene los
mensajes y la función los procesa a su ritmo (3 a la vez), por lo que la
cola puede tardar algunos minutos en vaciarse, pero ningún evento se pierde.
Este análisis también mostró un límite propio: la cuota de 60 solicitudes por
minuto es **por consumidor**, así que un pico legítimo de un solo cliente sería
rechazado con 429. En producción, la cuota debe dimensionarse por tipo de
cliente y no con un valor único.

---

## 5.2 Métricas mínimas — REEMPLAZA (corrige "SCloud")

A partir de los logs estructurados creamos **métricas basadas en logs** que
cuentan cada estado del procesamiento: `eventos_creados`,
`eventos_duplicados` y `eventos_invalidos`. Junto con las métricas nativas,
el conjunto mínimo es:

| Métrica | Fuente | Para qué |
|---|---|---|
| Solicitudes por código de respuesta (2xx, 4xx, 5xx) | `run.googleapis.com/request_count` | Disponibilidad de la API |
| Latencia p95 | `run.googleapis.com/request_latencies` | Experiencia del cliente y cold starts |
| Instancias activas | `run.googleapis.com/container/instance_count` | Escalamiento frente a picos |
| Mensajes pendientes en la cola | `pubsub.googleapis.com/subscription/num_undelivered_messages` | Retraso del procesamiento |
| Mensajes en la DLQ | misma métrica, suscripción DLQ | Eventos que fallaron 5 veces |
| Eventos creados / duplicados / inválidos | métricas basadas en logs | Resultado del procesamiento |

*(Reemplazar la captura de "Compute Engine Logs by Severity — No data" por
una de Metrics Explorer con las métricas de Cloud Run: esa captura muestra
un servicio que no usamos y sin datos.)*

## 5.3 Estrategia de monitoreo — SE AGREGA

Creamos tres políticas de alerta en Cloud Monitoring: (1) mensajes en la DLQ
mayores que cero; (2) más de cinco respuestas 5xx de la API en cinco minutos;
y (3) latencia p95 mayor a 2 s durante cinco minutos. Cada alerta incluye
documentación con el primer paso de diagnóstico. Gracias al campo
`logging.googleapis.com/trace`, los logs de la API quedan asociados a la traza
de la solicitud, lo que permite seguir un evento desde el gateway hasta su
publicación.

## 5.4 SLI iniciales — REEMPLAZA el párrafo actual

Un SLI se define como la proporción de eventos "buenos" sobre los válidos:

| SLI | Fórmula | Objetivo inicial (SLO) |
|---|---|---|
| Disponibilidad de la API | solicitudes no 5xx / solicitudes totales | 99,5 % mensual |
| Latencia de la API | solicitudes < 2 s / solicitudes totales | 95 % |
| Éxito del procesamiento | eventos CREATED + DUPLICATE / eventos publicados | 99,9 % |
| Frescura | eventos procesados en < 60 s desde la publicación / total | 99 % |

Un SLO de 99,5 % de disponibilidad equivale a un **presupuesto de error** de
unas 3,6 horas al mes. Estos valores son objetivos iniciales; se ajustarán
cuando haya datos reales de operación.

---

## 6. Ajustes arquitectónicos

### 6.1 Cambios realizados frente a la arquitectura inicial

La arquitectura de la Entrega 1 era síncrona: las aplicaciones consumidoras
llegaban por Cloud Load Balancing y Cloud Armor a las APIs en Cloud Run, que
leían y escribían directamente en Cloud SQL y BigQuery. Sobre esa base
realizamos los siguientes ajustes:

1. **Nuevo punto de entrada para escritura de eventos.** Agregamos API Gateway
   para el flujo de registro de transacciones. El balanceador con Cloud Armor
   se mantiene para las APIs de consulta existentes.
2. **De síncrono a asíncrono.** La API ya no escribe directamente en la base
   de datos: valida, publica en Pub/Sub y responde 202. El procesamiento pasa
   a una Cloud Run function activada por Eventarc.
3. **Firestore para los eventos procesados.** Los eventos se guardan en
   Firestore (`academico-eventos`) y no en Cloud SQL.
4. **Identidades separadas.** En lugar de la cuenta compartida
   `transglobal-runtime` de la Entrega 1, cada componente nuevo tiene su
   propia cuenta de servicio con permisos sobre recursos concretos.
5. **Resiliencia explícita.** Se añadieron política de reintentos, tópico de
   mensajes fallidos (DLQ) y límites de escalamiento.
6. **Integración analítica.** Una suscripción de BigQuery sobre el mismo
   tópico lleva cada evento al dataset de la Entrega 1
   **[VERIFICAR: nombre del dataset]**, sin código adicional.

### 6.2 Justificación de los ajustes

- **API Gateway y no solo el balanceador:** API Gateway ofrece de forma
  administrada autenticación por API key y cuotas por consumidor, que era lo
  que necesitábamos para controlar quién registra eventos y cuánto. Cloud Armor
  protege muy bien contra ataques a nivel de red y aplicación (WAF), pero no
  identifica consumidores. La desventaja es que hoy tenemos dos puntos de
  entrada; como mejora futura, el gateway podría quedar detrás del mismo
  balanceador para aplicar las reglas de Cloud Armor también a este flujo.
- **Asincronía:** si la API escribiera directamente en la base de datos, un
  pico de solicitudes o una falla de la base se trasladaría al cliente. Con
  Pub/Sub en medio, la cola absorbe los picos y los fallos se reintentan sin
  que el cliente lo note.
- **Firestore en lugar de Cloud SQL:** Cloud SQL tiene un número máximo de
  conexiones y requiere acceso por la VPC; con muchas instancias de la función
  escalando al mismo tiempo podríamos agotar las conexiones. Firestore es
  serverless, se consume por API, escala sin administrar conexiones y permite
  usar el `event_id` como identificador del documento, que es la base de la
  idempotencia. Cloud SQL sigue siendo la fuente de los datos operativos de
  las APIs de consulta.
- **Cuentas separadas:** si una cuenta se ve comprometida, el daño queda
  limitado a lo que ese componente puede hacer; por ejemplo, la API solo
  puede publicar en un tópico, no leer ni borrar datos.
- **BigQuery como segundo consumidor:** el mismo evento alimenta dos
  consumidores independientes (procesamiento y analítica), un patrón de
  distribución (*fan-out*) que la arquitectura orientada a eventos permite sin
  modificar la API.

---

## 7. Reflexión técnica

### 7.1 Ventajas reales del modelo Serverless

Más allá de la teoría, en esta implementación comprobamos ventajas concretas.
Primero, **no administramos servidores**: no instalamos sistema operativo, no
aplicamos parches y no configuramos balanceo interno; el despliegue de cada
componente fue un solo comando. Segundo, **el costo sigue al uso**: con
mínimo de instancias en cero, el flujo no cuesta nada cuando no hay tráfico,
y para un volumen académico el gasto mensual estimado es menor a un dólar.
Tercero, **el escalamiento es automático y acotado**: Cloud Run crea
instancias ante la demanda y las elimina al terminar, dentro de los límites
que definimos. Por último, el **desacoplamiento** que da Pub/Sub nos permitió
agregar un segundo consumidor (BigQuery) sin tocar la API, y una falla en la
función no afecta la recepción de solicitudes.

### 7.2 Riesgos y limitaciones

- **Dependencia del proveedor (*vendor lock-in*).** El flujo usa servicios
  propios de Google: Pub/Sub, Eventarc, Firestore y las extensiones
  `x-google-*` de API Gateway. Migrar a otra nube exigiría reescribir la
  integración. Lo mitigamos en parte: la lógica de negocio (validación,
  idempotencia) está separada de los clientes de GCP, el evento llega en
  formato CloudEvents (estándar de la CNCF) y la API es un contenedor que
  puede correr en cualquier plataforma.
- **Costos variables.** El pago por uso es una ventaja con tráfico bajo, pero
  el costo no tiene techo natural: un bucle de reintentos, un error que
  publique mensajes en exceso o un ataque pueden multiplicar la factura. Por
  eso definimos límites de instancias, cuota por consumidor y DLQ, y como
  siguiente paso se debe configurar una alerta de presupuesto.
- **Límites de la plataforma.** Las funciones tienen tiempo máximo de
  ejecución, los mensajes de Pub/Sub un tamaño máximo de 10 MB, y el arranque
  en frío añade latencia (2,3 s observados). La entrega "al menos una vez"
  obliga a que todo consumidor sea idempotente, algo que en una aplicación
  tradicional con una transacción de base de datos no hace falta pensar.
- **Observabilidad y pruebas más difíciles.** Una solicitud atraviesa cinco
  servicios; sin logs estructurados con `event_id` sería muy difícil seguirla.
  También es más difícil reproducir el entorno en local, por lo que usamos
  dobles de prueba para Pub/Sub y Firestore.

### 7.3 Comparación con una arquitectura tradicional

| Aspecto | Serverless (esta entrega) | Tradicional (máquinas virtuales o servidor siempre encendido) |
|---|---|---|
| Aprovisionamiento | Minutos, un comando por componente | Crear VM, instalar runtime, configurar red y balanceo |
| Escalamiento | Automático, de 0 a N instancias | Manual o con grupos de autoescalado que se deben configurar |
| Costo con poco tráfico | Prácticamente cero | Se paga la VM aunque esté ociosa |
| Costo con carga alta y constante | Puede superar al de servidores reservados | Más predecible y, a gran escala, más barato |
| Operación | El proveedor parchea y mantiene la infraestructura | El equipo es responsable del sistema operativo y la seguridad |
| Latencia | Cold start ocasional | Estable, sin arranque en frío |
| Control y portabilidad | Menor; dependencia de servicios del proveedor | Mayor; se elige cada componente |
| Procesos largos | Limitados por el tiempo máximo de ejecución | Sin límite |

Concluimos que el modelo serverless es adecuado para este caso porque la carga
es variable, los eventos son cortos e independientes y el equipo es pequeño.
Para una carga alta y constante, o para procesos de larga duración, una
arquitectura tradicional o de contenedores administrados con capacidad
reservada (por ejemplo, GKE) podría ser más económica y predecible. Por eso la
plataforma combina ambos enfoques: las APIs de consulta de la Entrega 1 y el
flujo de eventos serverless de esta entrega.

---

## Referencias — SE AGREGA al final (formato APA)

- Google Cloud. (s. f.). *Dead-letter topics*. Pub/Sub documentation. https://cloud.google.com/pubsub/docs/handling-failures
- Google Cloud. (s. f.). *Retry events*. Eventarc Standard documentation. https://cloud.google.com/eventarc/docs/retry-events
- Google Cloud. (s. f.). *API Gateway pricing*. https://cloud.google.com/api-gateway/pricing
- Google Cloud. (s. f.). *Firestore pricing*. https://cloud.google.com/firestore/pricing
- Google Cloud. (s. f.). *Configuring quotas*. API Gateway documentation. https://cloud.google.com/api-gateway/docs/quotas-configure
- Beyer, B., Jones, C., Petoff, J. y Murphy, N. R. (2016). *Site Reliability Engineering: How Google Runs Production Systems*. O'Reilly Media.
- CloudEvents. (s. f.). *CloudEvents specification v1.0*. https://cloudevents.io
