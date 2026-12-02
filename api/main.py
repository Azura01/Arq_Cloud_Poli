"""API de recepción de eventos financieros (servicio Cloud Run `academico-api`).

Flujo: API Gateway -> esta API -> Pub/Sub (`academico-eventos-financieros`).

La API NO procesa la transacción: valida, asigna un `event_id`, publica el
evento y responde 202 (Accepted). El procesamiento ocurre de forma asíncrona
en la función `academico-funcion`. Así la latencia que ve el cliente no
depende de Firestore ni de la carga del procesamiento.
"""

import json
import os
import sys
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from flask import Flask, has_request_context, jsonify, request

PROJECT_ID = os.environ.get("GOOGLE_CLOUD_PROJECT", "transglobal-gcp-pr")
TOPIC_ID = os.environ.get("TOPIC_ID", "academico-eventos-financieros")
PUBLISH_TIMEOUT_S = float(os.environ.get("PUBLISH_TIMEOUT_S", "10"))

TIPOS_PERMITIDOS = {"TRANSACCION_REGISTRADA"}
MONEDAS_PERMITIDAS = {"COP", "USD"}
MONTO_MAXIMO = Decimal("1000000000")  # tope de negocio para rechazar valores absurdos

app = Flask(__name__)
app.json.ensure_ascii = False  # respuestas con tildes legibles ("número", no "n\u00famero")

# El cliente se crea una sola vez por instancia y se reutiliza entre solicitudes.
# Se inicializa de forma perezosa (lazy) para no alargar el cold start ni
# requerir credenciales al importar el módulo (lo que facilita las pruebas).
_publisher = None


def get_publisher():
    global _publisher
    if _publisher is None:
        from google.cloud import pubsub_v1

        _publisher = pubsub_v1.PublisherClient()
    return _publisher


def log(severity, mensaje, **campos):
    """Escribe un log estructurado (una línea JSON) en stdout.

    Cloud Logging interpreta cada línea JSON como `jsonPayload`; el campo
    `severity` define el nivel y `logging.googleapis.com/trace` correlaciona
    el log con la traza de la solicitud que llegó desde API Gateway.
    """
    entrada = {"severity": severity, "message": mensaje, "servicio": "academico-api", **campos}
    trace_header = request.headers.get("X-Cloud-Trace-Context") if has_request_context() else None
    if trace_header:
        trace_id = trace_header.split("/")[0]
        entrada["logging.googleapis.com/trace"] = f"projects/{PROJECT_ID}/traces/{trace_id}"
    print(json.dumps(entrada, ensure_ascii=False), file=sys.stdout, flush=True)


def validar_evento(datos):
    """Devuelve (evento_normalizado, errores). Errores vacío = evento válido."""
    errores = []
    if not isinstance(datos, dict):
        return None, ["El cuerpo debe ser un objeto JSON"]

    tipo = datos.get("tipo_evento")
    if tipo not in TIPOS_PERMITIDOS:
        errores.append(f"tipo_evento debe ser uno de {sorted(TIPOS_PERMITIDOS)}")

    moneda = datos.get("moneda")
    if moneda not in MONEDAS_PERMITIDAS:
        errores.append(f"moneda debe ser una de {sorted(MONEDAS_PERMITIDAS)}")

    # El monto se maneja con Decimal y se guarda como texto para no perder
    # precisión: float(0.1) + float(0.2) != 0.3, inaceptable en dinero.
    monto = None
    try:
        monto = Decimal(str(datos.get("monto")))
        if not monto.is_finite() or monto <= 0 or monto > MONTO_MAXIMO:
            errores.append("monto debe ser un número positivo y menor al tope permitido")
    except (InvalidOperation, ValueError):
        errores.append("monto debe ser numérico")

    if errores:
        return None, errores
    return {"tipo_evento": tipo, "moneda": moneda, "monto": str(monto)}, []


def obtener_event_id():
    """Usa la cabecera Idempotency-Key si el cliente la envía.

    Si el cliente reintenta la MISMA operación (por ejemplo, por un timeout de
    red) con la misma clave, el evento conserva el mismo `event_id` y la
    función lo reconoce como DUPLICATE. Sin clave, se genera un UUID nuevo.
    """
    clave = request.headers.get("Idempotency-Key")
    if clave is None:
        return str(uuid.uuid4()), None
    try:
        return str(uuid.UUID(clave)), None
    except ValueError:
        return None, "Idempotency-Key debe ser un UUID válido"


@app.get("/health")
def health():
    return jsonify(estado="ok"), 200


@app.post("/eventos")
def recibir_evento():
    datos = request.get_json(silent=True)
    evento, errores = validar_evento(datos)
    if errores:
        # Error del cliente: se rechaza aquí y nunca llega a la cola.
        log("WARNING", "Evento rechazado por validación", status="REJECTED", errores=errores)
        return jsonify(error="validacion", detalles=errores), 400

    event_id, error_clave = obtener_event_id()
    if error_clave:
        log("WARNING", "Idempotency-Key inválida", status="REJECTED")
        return jsonify(error="validacion", detalles=[error_clave]), 400

    evento["event_id"] = event_id
    evento["fecha"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    try:
        topic_path = get_publisher().topic_path(PROJECT_ID, TOPIC_ID)
        futuro = get_publisher().publish(
            topic_path,
            json.dumps(evento).encode("utf-8"),
            # Atributos: permiten filtrar suscripciones sin abrir el mensaje.
            tipo_evento=evento["tipo_evento"],
            event_id=event_id,
        )
        message_id = futuro.result(timeout=PUBLISH_TIMEOUT_S)
    except Exception as exc:  # error transitorio de Pub/Sub o timeout
        log("ERROR", "No se pudo publicar el evento", status="PUBLISH_FAILED",
            event_id=event_id, error=type(exc).__name__)
        # 503 indica al cliente que puede reintentar con la misma Idempotency-Key.
        return jsonify(error="no_disponible", event_id=event_id), 503

    log("INFO", "Evento publicado", status="PUBLISHED", event_id=event_id, message_id=message_id)
    return jsonify(event_id=event_id, estado="ACEPTADO"), 202


if __name__ == "__main__":  # ejecución local: python main.py
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), debug=True)
