# Checklist para cerrar la entrega

Orden recomendado. Los pasos con ☁️ requieren acceso al proyecto
`transglobal-gcp-pr` (quien desplegó la versión actual).

## A. Código (sin nube)
- [ ] Comparar `api/main.py` y `funcion/main.py` con el código desplegado
      (`apis-financieras-serverless`). El repo debe contener **lo que corre**:
      o se redespliega desde este repo (paso B) o se sube aquí el código real.
- [ ] `pytest -q` → captura con **16 passed**.

## B. Despliegue ☁️ (en Cloud Shell: `git clone` del repo y `cd`)
- [ ] Revisar `scripts/config.env` (nombre real del gateway y del dataset).
- [ ] `./scripts/10-iam.sh` y `./scripts/20-pubsub-firestore.sh`
- [ ] `./scripts/25-bigquery.sh` (integración con la Entrega 1)
- [ ] `./scripts/30-deploy.sh` (API, función, reintentos y DLQ)
- [ ] `./scripts/40-gateway.sh` (cuota 60/min) → restringir la API key al servicio administrado
- [ ] `./scripts/50-observabilidad.sh` (métricas basadas en logs y alertas)

## C. Evidencias (capturas) ☁️
- [ ] Salida de `./scripts/60-prueba-e2e.sh`: 202, 202+DUPLICATE, 400, 401 y 429
- [ ] Pub/Sub → suscripción del trigger: retry policy 10–60 s y dead-letter `academico-eventos-dlq`, 5 intentos
- [ ] BigQuery: consulta que imprime `25-bigquery.sh` con filas reales
- [ ] Metrics Explorer: `request_count` y `request_latencies` de `academico-api` (reemplaza la captura "Compute Engine – No data")
- [ ] Monitoring → Alerting: las 3 políticas creadas
- [ ] Latencia de una solicitud en frío vs. una en caliente (Logs Explorer)
- [ ] Calculadora de precios de GCP con los dos escenarios de la sección 4.3
- [ ] Firestore: confirmar la ubicación de `academico-eventos` (us-central1 o nam5)

## D. Documento
- [ ] Pegar los textos de `docs/textos-para-el-documento.md` y resolver cada **[VERIFICAR]**
- [ ] Reemplazar el diagrama por `docs/diagramas/arquitectura-serverless.png`
- [ ] Corregir "SCloud" (5.2) y "Aqui" → "Aquí" (1.4)
- [ ] Los subtítulos (1.1, 2.1…) usan el estilo *Título 1*: pasarlos a *Título 2* para que la tabla de contenido quede jerárquica, y actualizarla
- [ ] Agregar la sección de Referencias
- [ ] **Extensión: 15–20 páginas.** Hoy son 17; con lo nuevo se pasa. Reducir capturas (recortar al área relevante) y dejar el código completo en el repo, solo fragmentos en el documento.
