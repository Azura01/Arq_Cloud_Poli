"""Procesador de eventos financieros (Cloud Run function `academico-funcion`).

Trigger: Eventarc entrega cada mensaje publicado en el tópico
`academico-eventos-financieros` como un CloudEvent de tipo
`google.cloud.pubsub.topic.v1.messagePublished`.

Garantía de entrega de Pub/Sub: "al menos una vez" (at-least-once). Un mismo
mensaje puede llegar más de una vez, por eso el procesamiento es idempotente.

Regla de reintentos:
- Error PERMANENTE (datos inválidos): se registra y se termina sin excepción.
  El mensaje se confirma (ack) y no se reintenta: reintentarlo nunca lo arregla.
- Error TRANSITORIO (Firestore no disponible, timeout): se lanza la excepción.
  Pub/Sub reintenta con backoff exponencial (10 s a 60 s) y, tras 5 intentos,
  envía el mensaje al tópico de mensajes fallidos (dead-letter topic).
"""

import base64
import json
import os
import sys
from decimal import Decimal, InvalidOperation

import functions_framework

PROJECT_ID = os.environ.get("GOOGLE_CLOUD_PROJECT", "transglobal-gcp-pr")
DATABASE_ID = os.environ.get("FIRESTORE_DATABASE", "academico-eventos")
COLECCION = os.environ.get("FIRESTORE_COLLECTION", "eventos")

CAMPOS_REQUERIDOS = ("event_id", "tipo_evento", "monto", "moneda", "fecha")

# Cliente reutilizado entre invocaciones de la misma instancia (lazy init).
_db = None


def get_db():
    global _db
    if _db is None:
        from google.cloud import firestore

        _db = firestore.Client(project=PROJECT_ID, database=DATABASE_ID)
    return _db


def log(severity, mensaje, **campos):
    """Log estructurado: una línea JSON por evento (ver Cloud Logging)."""
    entrada = {"severity": severity, "message": mensaje, "servicio": "academico-funcion", **campos}
    print(json.dumps(entrada, ensure_ascii=False), file=sys.stdout, flush=True)


class EventoInvalido(Exception):
    """Error permanente: el mensaje nunca podrá procesarse."""


def decodificar(cloud_event):
    """Extrae el evento de negocio del sobre (envelope) de Pub/Sub."""
    try:
        mensaje = cloud_event.data["message"]
        evento = json.loads(base64.b64decode(mensaje["data"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise EventoInvalido(f"Mensaje mal formado: {type(exc).__name__}") from exc

    faltantes = [c for c in CAMPOS_REQUERIDOS if not evento.get(c)]
    if faltantes:
        raise EventoInvalido(f"Campos faltantes: {faltantes}")
    try:
        if Decimal(str(evento["monto"])) <= 0:
            raise EventoInvalido("monto debe ser positivo")
    except InvalidOperation as exc:
        raise EventoInvalido("monto no numérico") from exc
    return evento


@functions_framework.cloud_event
def procesar_evento(cloud_event):
    message_id = (cloud_event.data or {}).get("message", {}).get("messageId")

    try:
        evento = decodificar(cloud_event)
    except EventoInvalido as exc:
        # Validación defensiva: la API ya valida, pero cualquiera con permiso
        # de publicar en el tópico podría enviar basura. Se descarta sin reintento.
        log("ERROR", "Evento descartado (error permanente)", status="INVALID",
            message_id=message_id, error=str(exc))
        return

    from google.api_core.exceptions import AlreadyExists
    from google.cloud import firestore

    documento = get_db().collection(COLECCION).document(evento["event_id"])
    try:
        # create() es ATÓMICO: falla con AlreadyExists si el documento existe.
        # Evita la condición de carrera de "leer si existe y luego escribir",
        # donde dos entregas simultáneas del mismo mensaje pasarían ambas la
        # lectura y escribirían dos veces.
        documento.create({**evento, "processed_at": firestore.SERVER_TIMESTAMP})
    except AlreadyExists:
        log("INFO", "Evento ya procesado; se ignora la entrega repetida",
            status="DUPLICATE", event_id=evento["event_id"], message_id=message_id)
        return
    # Cualquier otra excepción (p. ej. ServiceUnavailable, DeadlineExceeded)
    # NO se captura: se propaga para que Pub/Sub reintente la entrega.

    log("INFO", "Evento procesado y almacenado", status="CREATED",
        event_id=evento["event_id"], message_id=message_id,
        tipo_evento=evento["tipo_evento"], moneda=evento["moneda"])
