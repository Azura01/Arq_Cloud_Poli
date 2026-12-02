#!/usr/bin/env bash
# Integración con la infraestructura previa: cada evento publicado llega
# también al dataset de BigQuery de la Entrega 1 mediante una suscripción
# de BigQuery (Pub/Sub escribe directo en la tabla, sin código adicional).
# El mismo evento alimenta dos consumidores independientes (fan-out):
# la función (operación) y BigQuery (analítica).
set -euo pipefail
source "$(dirname "$0")/config.env"
gcloud config set project "$PROJECT_ID" >/dev/null

# Esquema que exige --write-metadata cuando el tópico no tiene schema.
bq show "${PROJECT_ID}:${BQ_DATASET}.${BQ_TABLE}" >/dev/null 2>&1 \
  || bq mk --table "${PROJECT_ID}:${BQ_DATASET}.${BQ_TABLE}" \
       subscription_name:STRING,message_id:STRING,publish_time:TIMESTAMP,data:STRING,attributes:STRING

# El agente de Pub/Sub necesita escribir en el dataset.
PROJECT_NUMBER=$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')
bq add-iam-policy-binding \
  --member="serviceAccount:service-${PROJECT_NUMBER}@gcp-sa-pubsub.iam.gserviceaccount.com" \
  --role=roles/bigquery.dataEditor "${PROJECT_ID}:${BQ_DATASET}.${BQ_TABLE}"

gcloud pubsub subscriptions describe "$BQ_SUBSCRIPTION" >/dev/null 2>&1 \
  || gcloud pubsub subscriptions create "$BQ_SUBSCRIPTION" --topic="$TOPIC" \
       --bigquery-table="${PROJECT_ID}:${BQ_DATASET}.${BQ_TABLE}" --write-metadata

cat <<SQL
Consultas de verificación (pegar en BigQuery):

-- Últimos eventos recibidos
SELECT publish_time, JSON_VALUE(data, '$.event_id') AS event_id
FROM \`${PROJECT_ID}.${BQ_DATASET}.${BQ_TABLE}\`
ORDER BY publish_time DESC LIMIT 10;

-- Monto por moneda (la consulta que aparece en el informe)
SELECT JSON_VALUE(data, '$.moneda') AS moneda, COUNT(*) AS eventos,
       SUM(CAST(JSON_VALUE(data, '$.monto') AS NUMERIC)) AS monto_total
FROM \`${PROJECT_ID}.${BQ_DATASET}.${BQ_TABLE}\`
GROUP BY moneda;
SQL
