#!/usr/bin/env bash
# Tópico de eventos, tópico de mensajes fallidos (DLQ) y base de datos Firestore.
set -euo pipefail
source "$(dirname "$0")/config.env"
gcloud config set project "$PROJECT_ID" >/dev/null

gcloud pubsub topics describe "$TOPIC" >/dev/null 2>&1 || gcloud pubsub topics create "$TOPIC"

# DLQ: tópico + suscripción de "estacionamiento" para revisar mensajes que
# fallaron 5 veces. Retención de 7 días para poder analizarlos y reprocesarlos.
gcloud pubsub topics describe "$DLQ_TOPIC" >/dev/null 2>&1 || gcloud pubsub topics create "$DLQ_TOPIC"
gcloud pubsub subscriptions describe "$DLQ_SUBSCRIPTION" >/dev/null 2>&1 \
  || gcloud pubsub subscriptions create "$DLQ_SUBSCRIPTION" --topic="$DLQ_TOPIC" \
       --message-retention-duration=7d --ack-deadline=60

gcloud firestore databases describe --database="$FIRESTORE_DB" >/dev/null 2>&1 \
  || gcloud firestore databases create --database="$FIRESTORE_DB" \
       --location="$REGION" --type=firestore-native
echo "Pub/Sub y Firestore listos."
