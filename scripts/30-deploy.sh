#!/usr/bin/env bash
# Despliega la API (Cloud Run) y la función (Cloud Run functions + Eventarc),
# y configura reintentos + DLQ en la suscripción que crea el trigger.
set -euo pipefail
source "$(dirname "$0")/config.env"
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
gcloud config set project "$PROJECT_ID" >/dev/null

# --- API -------------------------------------------------------------------
# --no-allow-unauthenticated: solo invoca quien tenga run.invoker (el gateway).
# --concurrency 20 / --max-instances 2: tope de 40 solicitudes simultáneas.
# --min-instances 0: costo cero sin tráfico, a cambio de cold starts.
gcloud run deploy "$API_SERVICE" --source="$RAIZ/api" --region="$REGION" \
  --service-account="$SA_API" --no-allow-unauthenticated \
  --concurrency=20 --max-instances=2 --min-instances=0 --cpu=1 --memory=512Mi \
  --set-env-vars="TOPIC_ID=${TOPIC},GOOGLE_CLOUD_PROJECT=${PROJECT_ID}"

gcloud run services add-iam-policy-binding "$API_SERVICE" --region="$REGION" \
  --member="serviceAccount:${SA_GATEWAY}" --role=roles/run.invoker

# --- Función ---------------------------------------------------------------
# --trigger-topic crea el trigger de Eventarc; --retry activa el reintento
# cuando la función lanza una excepción.
gcloud functions deploy "$FUNCTION_NAME" --gen2 --runtime=python312 \
  --region="$REGION" --source="$RAIZ/funcion" --entry-point=procesar_evento \
  --trigger-topic="$TOPIC" --trigger-service-account="$SA_EVENTARC" \
  --service-account="$SA_FUNCION" --retry \
  --max-instances=3 --memory=256Mi \
  --set-env-vars="FIRESTORE_DATABASE=${FIRESTORE_DB},GOOGLE_CLOUD_PROJECT=${PROJECT_ID}"

gcloud run services add-iam-policy-binding "$FUNCTION_NAME" --region="$REGION" \
  --member="serviceAccount:${SA_EVENTARC}" --role=roles/run.invoker

# --- Reintentos y DLQ ------------------------------------------------------
# La política de reintentos y el dead-letter topic viven en la suscripción
# de Pub/Sub que Eventarc creó para el trigger.
TRIGGER=$(gcloud functions describe "$FUNCTION_NAME" --gen2 --region="$REGION" \
  --format='value(eventTrigger.trigger)')
SUBSCRIPTION=$(gcloud eventarc triggers describe "$TRIGGER" \
  --format='value(transport.pubsub.subscription)')
echo "Suscripción del trigger: $SUBSCRIPTION"

gcloud pubsub subscriptions update "$SUBSCRIPTION" \
  --min-retry-delay=10s --max-retry-delay=60s \
  --dead-letter-topic="$DLQ_TOPIC" --max-delivery-attempts=5

# El agente de servicio de Pub/Sub necesita publicar en la DLQ y confirmar
# (ack) en la suscripción original para poder mover el mensaje.
PROJECT_NUMBER=$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')
PUBSUB_AGENT="serviceAccount:service-${PROJECT_NUMBER}@gcp-sa-pubsub.iam.gserviceaccount.com"
gcloud pubsub topics add-iam-policy-binding "$DLQ_TOPIC" \
  --member="$PUBSUB_AGENT" --role=roles/pubsub.publisher
gcloud pubsub subscriptions add-iam-policy-binding "$SUBSCRIPTION" \
  --member="$PUBSUB_AGENT" --role=roles/pubsub.subscriber
echo "API y función desplegadas con reintentos y DLQ."
