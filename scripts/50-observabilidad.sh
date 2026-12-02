#!/usr/bin/env bash
# Métricas basadas en logs (a partir de los logs JSON) y políticas de alerta.
set -euo pipefail
source "$(dirname "$0")/config.env"
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
gcloud config set project "$PROJECT_ID" >/dev/null

FILTRO_FUNCION='resource.type="cloud_run_revision" AND resource.labels.service_name="academico-funcion"'

crear_metrica() {  # nombre, descripción, filtro
  gcloud logging metrics describe "$1" >/dev/null 2>&1 \
    || gcloud logging metrics create "$1" --description="$2" --log-filter="$3"
}

# Cada estado del log estructurado se convierte en un contador consultable
# en Metrics Explorer: logging/user/<nombre>.
crear_metrica eventos_creados    "Eventos procesados y guardados"     "${FILTRO_FUNCION} AND jsonPayload.status=\"CREATED\""
crear_metrica eventos_duplicados "Entregas repetidas detectadas"      "${FILTRO_FUNCION} AND jsonPayload.status=\"DUPLICATE\""
crear_metrica eventos_invalidos  "Eventos descartados por validación" "${FILTRO_FUNCION} AND jsonPayload.status=\"INVALID\""

for politica in "$RAIZ"/monitoring/alerta-*.json; do
  gcloud alpha monitoring policies create --policy-from-file="$politica"
done
echo "Métricas y alertas creadas. Vea Monitoring > Alerting."
