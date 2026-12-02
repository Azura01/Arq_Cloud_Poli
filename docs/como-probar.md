# Cómo probar el flujo

Cuatro niveles, del más rápido (sin nube) al más completo (en GCP). Cada
prueba indica qué criterio de la rúbrica respalda y qué captura tomar.

| Nivel | Dónde | Necesita GCP | Tiempo |
|---|---|---|---|
| 1. Pruebas automatizadas | Local o GitHub Actions | No | 5 s |
| 2. Integración local y prueba de humo | Local o GitHub Actions | No | 1–2 min |
| 3. Flujo local con emuladores | Cloud Shell | Solo `gcloud` | 10 min |
| 4. Extremo a extremo en la nube | Cloud Shell | Sí (`transglobal-gcp-pr`) | 20 min |

---

## Nivel 1 — Pruebas automatizadas

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -v
```

Resultado esperado: `16 passed`. Las mismas pruebas corren solas en cada push
(pestaña **Actions** del repositorio, workflow `CI`).

| Archivo | Qué comprueba |
|---|---|
| `tests/test_api.py` | 202 y publicación; 400 por datos inválidos (sin publicar); 503 si Pub/Sub falla; misma `Idempotency-Key` → mismo `event_id`; logs JSON |
| `tests/test_funcion.py` | Primera entrega → `CREATED`; entrega repetida → `DUPLICATE` sin reescribir; dato inválido → `INVALID` sin excepción (no se reintenta); Firestore caído → la excepción se propaga (Pub/Sub reintenta) |
| `tests/test_config.py` | OpenAPI exige API key, `/health` es público, `/eventos` consume la cuota de 60/min; las 3 alertas son JSON válidos |

Las pruebas usan **dobles de prueba** (*test doubles*) de Pub/Sub y Firestore,
así que no necesitan credenciales ni internet.

📸 Captura: terminal con `16 passed` o la ejecución verde en Actions.

---

## Nivel 2 — Integración local (y prueba de humo)

### 2.1 Flujo completo con `scripts/prueba_local.py`

Ejecuta el código **real** de `api/` y `funcion/`. Solo Pub/Sub y Firestore
se reemplazan por dobles en memoria; el doble de Pub/Sub aplica la misma
política que `scripts/30-deploy.sh` (hasta 5 intentos y luego DLQ). También
corre en cada push (GitHub Actions).

```bash
.venv/bin/python scripts/prueba_local.py
```

| Escenario | Resultado esperado | Qué demuestra |
|---|---|---|
| 1. Evento válido con `Idempotency-Key` | API 202 → función `CREATED` | Flujo completo |
| 2. Mismo evento, misma clave | API 202 → función `DUPLICATE` | Idempotencia de extremo a extremo |
| 3. Evento inválido | API 400, 0 mensajes publicados | Validación antes de la cola |
| 4. Pub/Sub no disponible | API 503 | El cliente puede reintentar |
| 5. Reintento tras el 503; Firestore falla 2 veces | intentos 1-2 fallan, intento 3 `CREATED` | Reintentos ante error transitorio |
| 6. Firestore caído siempre | intentos 1-5 fallan → DLQ | Dead-letter topic |

Termina con `OK: todos los escenarios se comportaron como se esperaba`; si
algo no coincide, el script falla (y el CI también).

### 2.2 Prueba de humo con los servidores locales

Levanta la API y la función en tu máquina y prueba los caminos que no tocan
Pub/Sub ni Firestore.

```bash
# Terminal 1: API en el puerto 8080
cd api && ../.venv/bin/python main.py

# Terminal 2: función en el puerto 8081
cd funcion && ../.venv/bin/functions-framework --target=procesar_evento \
  --signature-type=cloudevent --port=8081
```

```bash
# Terminal 3
curl -s localhost:8080/health
# {"estado": "ok"}

curl -s -X POST localhost:8080/eventos -H 'Content-Type: application/json' \
  -d '{"tipo_evento":"X","monto":-1,"moneda":"EUR"}'
# 400 con los tres errores de validación

# CloudEvent como lo enviaría Eventarc, con un mensaje incompleto:
DATA=$(printf '{"monto":"10"}' | base64 -w0)
curl -s -X POST localhost:8081 -H 'Content-Type: application/json' \
  -H 'ce-id: 1' -H 'ce-specversion: 1.0' \
  -H 'ce-type: google.cloud.pubsub.topic.v1.messagePublished' \
  -H 'ce-source: //pubsub.googleapis.com/projects/p/topics/t' \
  -d "{\"message\":{\"data\":\"$DATA\",\"messageId\":\"m-1\"}}"
# Responde 200 (OK) y la terminal 2 muestra el log JSON con "status": "INVALID"
```

---

## Nivel 3 — Flujo local con emuladores (Cloud Shell)

Cloud Shell ya trae `gcloud` y los emuladores. Aquí sí se publica y se guarda
de verdad, pero en emuladores locales.

```bash
git clone https://github.com/Azura01/Arq_Cloud_Poli.git && cd Arq_Cloud_Poli
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt

# Terminal 1: emulador de Firestore
gcloud emulators firestore start --host-port=localhost:8085

# Terminal 2: función conectada al emulador
export FIRESTORE_EMULATOR_HOST=localhost:8085 GOOGLE_CLOUD_PROJECT=demo-local
export FIRESTORE_DATABASE='(default)'
cd funcion && ../.venv/bin/functions-framework --target=procesar_evento \
  --signature-type=cloudevent --port=8081
```

```bash
# Terminal 3: enviar DOS veces el mismo evento (simula una entrega repetida)
EVENTO='{"event_id":"11111111-2222-3333-4444-555555555555","tipo_evento":"TRANSACCION_REGISTRADA","monto":"150000","moneda":"COP","fecha":"2026-12-01T00:00:00Z"}'
DATA=$(printf '%s' "$EVENTO" | base64 -w0)
for i in 1 2; do
  curl -s -X POST localhost:8081 -H 'Content-Type: application/json' \
    -H "ce-id: $i" -H 'ce-specversion: 1.0' \
    -H 'ce-type: google.cloud.pubsub.topic.v1.messagePublished' \
    -H 'ce-source: //pubsub.googleapis.com/projects/demo-local/topics/t' \
    -d "{\"message\":{\"data\":\"$DATA\",\"messageId\":\"m-$i\"}}"; echo
done
# Terminal 2: primero "status": "CREATED", luego "status": "DUPLICATE"
```

Para la API con el emulador de Pub/Sub:

```bash
gcloud beta emulators pubsub start --project=demo-local --host-port=localhost:8086 &
export PUBSUB_EMULATOR_HOST=localhost:8086 GOOGLE_CLOUD_PROJECT=demo-local
.venv/bin/python -c "from google.cloud import pubsub_v1 as p; c=p.PublisherClient(); c.create_topic(name=c.topic_path('demo-local','academico-eventos-financieros'))"
cd api && ../.venv/bin/python main.py &
curl -s -X POST localhost:8080/eventos -H 'Content-Type: application/json' \
  -d '{"tipo_evento":"TRANSACCION_REGISTRADA","monto":150000,"moneda":"COP"}'
# 202 {"estado": "ACEPTADO", "event_id": "..."}
```

---

## Nivel 4 — Extremo a extremo en GCP

Requisito: haber ejecutado los scripts `10` a `50` (ver README).

### 4.1 Flujo completo, idempotencia, validación, API key y cuota

```bash
export GATEWAY_URL=https://<host-del-gateway>     # gcloud api-gateway gateways describe ...
export API_KEY=<api-key>                          # no la suban al repositorio
./scripts/60-prueba-e2e.sh
```

| Paso | Esperado | Criterio de la rúbrica |
|---|---|---|
| Evento válido | `202` | Implementación del flujo |
| Mismo evento, misma `Idempotency-Key` | `202` + logs `CREATED` y `DUPLICATE` con el mismo `event_id` | Event-driven: idempotencia |
| Evento inválido | `400` | Event-driven: manejo de errores |
| Sin API key | `401` | Seguridad: control de acceso |
| Ráfaga de 70 solicitudes | algunas `202` y el resto `429` | Seguridad: protección ante abuso |

📸 Captura de la salida completa del script.

### 4.2 Cloud Run no es accesible sin pasar por el gateway

```bash
URL=$(gcloud run services describe academico-api --region=us-central1 --format='value(status.url)')
curl -s -o /dev/null -w '%{http_code}\n' "$URL/health"
# 403: sin token de una cuenta con run.invoker, Cloud Run rechaza la solicitud
```

📸 Seguridad: permisos mínimos.

### 4.3 Reintentos y DLQ (falla provocada y controlada)

Se le quita temporalmente a la función el permiso sobre Firestore. Cada
escritura falla con `PermissionDenied`, la excepción se propaga, Pub/Sub
reintenta y, al quinto intento, el mensaje termina en la DLQ.

```bash
source scripts/config.env
CONDICION="title=solo-academico-eventos,expression=resource.name.startsWith(\"projects/${PROJECT_ID}/databases/${FIRESTORE_DB}\")"

# 1. Quitar el permiso
gcloud projects remove-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${SA_FUNCION}" --role=roles/datastore.user --condition="$CONDICION"

# 2. Enviar un evento por el gateway (respuesta 202: la API no se entera de la falla)
curl -s -X POST "$GATEWAY_URL/eventos" -H "x-api-key: $API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"tipo_evento":"TRANSACCION_REGISTRADA","monto":1000,"moneda":"COP"}'

# 3. Esperar ~3-4 minutos (5 intentos con backoff de 10 a 60 s) y revisar la DLQ
gcloud pubsub subscriptions pull "$DLQ_SUBSCRIPTION" --limit=5 --auto-ack

# 4. RESTAURAR el permiso (¡no olvidar!)
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${SA_FUNCION}" --role=roles/datastore.user --condition="$CONDICION"
```

📸 Capturas: los 5 errores en Logs Explorer (`resource.labels.service_name="academico-funcion" severity>=ERROR`),
el mensaje en la DLQ y el incidente de la alerta "Eventos en la DLQ".
Event-driven: reintentos + Observabilidad: alertas.

### 4.4 Integración con BigQuery (Entrega 1)

Ejecutar en BigQuery la consulta que imprime `scripts/25-bigquery.sh`. Deben
aparecer los eventos enviados en 4.1, incluso los duplicados: BigQuery recibe
cada publicación, y la deduplicación ocurre en la función, no en el tópico.

📸 Implementación: integración real con la infraestructura previa.

### 4.5 Observabilidad

- **Logs Explorer:** `jsonPayload.event_id="<id>"` muestra el recorrido de un evento por la API y la función.
- **Metrics Explorer:** `logging/user/eventos_creados`, `eventos_duplicados`, `eventos_invalidos`; `run.googleapis.com/request_latencies` de `academico-api`.
- **Alerting:** las 3 políticas creadas por `50-observabilidad.sh`.
- **Cold start:** comparar en Logs Explorer la latencia de la primera solicitud tras unos 15 minutos sin tráfico con la de la segunda.

📸 Observabilidad y monitoreo.
