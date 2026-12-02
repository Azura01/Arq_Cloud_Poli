# Arquitectura Serverless y Event-Driven en GCP

[![CI](https://github.com/Azura01/Arq_Cloud_Poli/actions/workflows/ci.yml/badge.svg)](https://github.com/Azura01/Arq_Cloud_Poli/actions/workflows/ci.yml)

Entrega 2 — *Construcción de Software con Tecnología Cloud*, Politécnico Grancolombiano.

Flujo de registro de transacciones financieras simuladas sobre la plataforma de
APIs de la Entrega 1 (proyecto GCP `transglobal-gcp-pr`, región `us-central1`).

```mermaid
flowchart LR
    C[Aplicación consumidora] -->|POST /eventos + x-api-key| GW[API Gateway<br/>cuota 60/min]
    GW -->|OIDC run.invoker| API[Cloud Run<br/>academico-api]
    API -->|publica| T[(Pub/Sub<br/>academico-eventos-financieros)]
    T -->|Eventarc, reintento 10-60 s| F[Cloud Run function<br/>academico-funcion]
    F -->|create por event_id| FS[(Firestore<br/>academico-eventos)]
    T -->|suscripción BigQuery| BQ[(BigQuery<br/>Entrega 1)]
    T -.->|5 intentos fallidos| DLQ[(DLQ<br/>academico-eventos-dlq)]
    API -.-> L[Cloud Logging / Monitoring]
    F -.-> L
```

## Estructura

| Ruta | Contenido |
|---|---|
| `api/` | API en Flask (Cloud Run): valida, asigna `event_id` (o usa `Idempotency-Key`), publica y responde 202 |
| `funcion/` | Cloud Run function: procesa el CloudEvent con idempotencia atómica (`create()`) |
| `gateway/openapi.yaml` | Configuración de API Gateway: API key, backend con OIDC y cuota (rate limiting) |
| `scripts/` | Infraestructura reproducible con `gcloud`, numerada en orden de ejecución |
| `monitoring/` | Políticas de alerta (DLQ, errores 5xx, latencia p95) |
| `tests/` | Pruebas de la API, la función y la configuración (dobles de Pub/Sub y Firestore) |
| `.github/workflows/ci.yml` | CI: pruebas y sintaxis de scripts en cada push |
| `docs/como-probar.md` | **Guía de pruebas en 4 niveles**, de local a extremo a extremo en GCP |
| `docs/` | Diagrama, textos para el informe y checklist de evidencias |

## Pruebas

Guía completa: [docs/como-probar.md](docs/como-probar.md). Lo mínimo:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q        # 16 passed
.venv/bin/python scripts/prueba_local.py   # flujo completo: 202/400/503, CREATED/DUPLICATE, reintentos, DLQ
```

## Despliegue (Cloud Shell)

```bash
./scripts/10-iam.sh
./scripts/20-pubsub-firestore.sh
./scripts/25-bigquery.sh      # requiere BQ_DATASET en scripts/config.env
./scripts/30-deploy.sh
./scripts/40-gateway.sh
./scripts/50-observabilidad.sh
GATEWAY_URL=https://... API_KEY=... ./scripts/60-prueba-e2e.sh
```

## Decisiones de diseño

- **Asíncrono (202 Accepted):** la latencia del cliente no depende del procesamiento.
- **At-least-once + idempotencia:** `event_id` es el ID del documento; `create()` falla si existe → `DUPLICATE`.
- **Errores permanentes vs. transitorios:** los datos inválidos se confirman sin reintento; los fallos de Firestore se propagan para que Pub/Sub reintente y, tras 5 intentos, pasen a la DLQ.
- **Dinero con `Decimal`**, serializado como texto, para no perder precisión.
- **Mínimo privilegio:** una cuenta de servicio por componente, con roles sobre recursos concretos.
- **Logs JSON** con `severity`, `event_id`, `status` y traza → métricas basadas en logs.
