#!/usr/bin/env bash
# Cuentas de servicio y permisos mínimos. Cada rol se otorga sobre el RECURSO
# concreto (tópico, servicio) y no sobre todo el proyecto, salvo que el rol no
# admita otro alcance.
set -euo pipefail
source "$(dirname "$0")/config.env"
gcloud config set project "$PROJECT_ID" >/dev/null

for sa in academico-api academico-funcion academico-eventarc academico-gateway; do
  gcloud iam service-accounts describe "${sa}@${PROJECT_ID}.iam.gserviceaccount.com" >/dev/null 2>&1 \
    || gcloud iam service-accounts create "$sa" --display-name="$sa"
done

# API: solo puede PUBLICAR en su tópico (no leer, no administrar).
gcloud pubsub topics add-iam-policy-binding "$TOPIC" \
  --member="serviceAccount:${SA_API}" --role=roles/pubsub.publisher

# Función: lectura/escritura en Firestore, restringida con una condición IAM
# a la base de datos academico-eventos (no a otras bases del proyecto).
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${SA_FUNCION}" --role=roles/datastore.user \
  --condition="title=solo-academico-eventos,expression=resource.name.startsWith(\"projects/${PROJECT_ID}/databases/${FIRESTORE_DB}\")"

# Eventarc: recibir eventos (rol a nivel de proyecto; no admite otro alcance).
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${SA_EVENTARC}" --role=roles/eventarc.eventReceiver --condition=None
# La invocación de la función y de la API se otorga en 30-deploy.sh, una vez
# que los servicios existen (run.invoker sobre cada servicio).
echo "IAM listo."
