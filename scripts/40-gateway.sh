#!/usr/bin/env bash
# Publica una nueva configuración del gateway (con cuota) y la activa.
set -euo pipefail
source "$(dirname "$0")/config.env"
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
gcloud config set project "$PROJECT_ID" >/dev/null

BACKEND_URL=$(gcloud run services describe "$API_SERVICE" --region="$REGION" --format='value(status.url)')
TMP=$(mktemp --suffix=.yaml)
sed "s#BACKEND_URL#${BACKEND_URL}#g" "$RAIZ/gateway/openapi.yaml" > "$TMP"

gcloud api-gateway api-configs create "$GATEWAY_CONFIG" --api="$GATEWAY_API" \
  --openapi-spec="$TMP" --backend-auth-service-account="$SA_GATEWAY"
gcloud api-gateway gateways update "$GATEWAY_ID" --api="$GATEWAY_API" \
  --api-config="$GATEWAY_CONFIG" --location="$REGION"

# La API key debe estar restringida a este servicio administrado:
MANAGED=$(gcloud api-gateway apis describe "$GATEWAY_API" --format='value(managedService)')
gcloud services enable "$MANAGED"
echo "Gateway actualizado. Servicio administrado: $MANAGED"
echo "Restrinja la API key a ese servicio en APIs y servicios > Credenciales."
rm -f "$TMP"
