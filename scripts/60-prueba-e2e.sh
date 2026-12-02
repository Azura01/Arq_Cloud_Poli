#!/usr/bin/env bash
# Prueba de extremo a extremo a través del gateway: genera la evidencia
# funcional (202, CREATED, DUPLICATE, 400, 401 y 429).
# Uso: GATEWAY_URL=https://... API_KEY=... ./scripts/60-prueba-e2e.sh
set -euo pipefail
source "$(dirname "$0")/config.env"
: "${GATEWAY_URL:?Defina GATEWAY_URL}" "${API_KEY:?Defina API_KEY}"

CLAVE=$(python3 -c 'import uuid; print(uuid.uuid4())')
CUERPO='{"tipo_evento":"TRANSACCION_REGISTRADA","monto":150000,"moneda":"COP"}'
post() { curl -s -o /dev/null -w '%{http_code}' -X POST "$GATEWAY_URL/eventos" \
           -H 'Content-Type: application/json' "$@"; }

echo "1) Evento válido con Idempotency-Key  -> $(post -H "x-api-key: $API_KEY" -H "Idempotency-Key: $CLAVE" -d "$CUERPO")  (esperado 202)"
echo "2) Mismo evento, misma clave (retry)  -> $(post -H "x-api-key: $API_KEY" -H "Idempotency-Key: $CLAVE" -d "$CUERPO")  (esperado 202 + DUPLICATE en logs)"
echo "3) Evento inválido                    -> $(post -H "x-api-key: $API_KEY" -d '{"tipo_evento":"X","monto":-1,"moneda":"EUR"}')  (esperado 400)"
echo "4) Sin API key                        -> $(post -d "$CUERPO")  (esperado 401)"
echo "5) Ráfaga de 70 solicitudes (cuota 60/min):"
for i in $(seq 1 70); do post -H "x-api-key: $API_KEY" -d "$CUERPO"; echo; done | sort | uniq -c

echo; echo "Esperando 20 s a que la función procese..."; sleep 20
gcloud logging read "resource.type=\"cloud_run_revision\" AND resource.labels.service_name=\"${FUNCTION_NAME}\" AND jsonPayload.event_id=\"${CLAVE}\"" \
  --project="$PROJECT_ID" --limit=10 --format='table(timestamp,jsonPayload.status,jsonPayload.event_id)'
