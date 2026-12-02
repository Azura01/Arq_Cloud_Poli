import base64
import json

import pytest
from cloudevents.http import CloudEvent
from google.api_core.exceptions import AlreadyExists, ServiceUnavailable

EVENTO = {
    "event_id": "ba2d22a7-353c-4b72-975b-74791e634356",
    "tipo_evento": "TRANSACCION_REGISTRADA",
    "monto": "150000",
    "moneda": "COP",
    "fecha": "2026-12-01T23:48:00.381237Z",
}


def cloud_event(payload):
    """Construye el CloudEvent que Eventarc entrega para un mensaje de Pub/Sub."""
    data = base64.b64encode(json.dumps(payload).encode()).decode()
    atributos = {
        "type": "google.cloud.pubsub.topic.v1.messagePublished",
        "source": "//pubsub.googleapis.com/projects/p/topics/t",
    }
    return CloudEvent(atributos, {"message": {"data": data, "messageId": "m-1"}})


class FirestoreFalso:
    """Doble de Firestore: create() falla si el documento ya existe, como el real."""

    def __init__(self, error=None):
        self.docs = {}
        self.error = error

    def collection(self, nombre):
        return self

    def document(self, doc_id):
        return DocumentoFalso(self, doc_id)


class DocumentoFalso:
    def __init__(self, db, doc_id):
        self.db, self.doc_id = db, doc_id

    def create(self, datos):
        if self.db.error:
            raise self.db.error
        if self.doc_id in self.db.docs:
            raise AlreadyExists("existe")
        self.db.docs[self.doc_id] = datos


def estados(capsys):
    return [json.loads(l)["status"] for l in capsys.readouterr().out.strip().splitlines()]


def test_primera_entrega_crea_documento(funcion, capsys):
    funcion._db = FirestoreFalso()
    funcion.procesar_evento(cloud_event(EVENTO))
    assert EVENTO["event_id"] in funcion._db.docs
    assert estados(capsys) == ["CREATED"]


def test_entrega_repetida_es_duplicate_y_no_reescribe(funcion, capsys):
    funcion._db = FirestoreFalso()
    funcion.procesar_evento(cloud_event(EVENTO))
    funcion.procesar_evento(cloud_event(EVENTO))
    assert len(funcion._db.docs) == 1
    assert estados(capsys) == ["CREATED", "DUPLICATE"]


def test_evento_invalido_no_lanza_excepcion(funcion, capsys):
    # No lanzar = ack: el mensaje no se reintenta porque nunca será válido.
    funcion._db = FirestoreFalso()
    funcion.procesar_evento(cloud_event({"event_id": "x"}))
    assert funcion._db.docs == {}
    assert estados(capsys) == ["INVALID"]


def test_error_transitorio_se_propaga_para_reintento(funcion):
    funcion._db = FirestoreFalso(error=ServiceUnavailable("firestore caído"))
    with pytest.raises(ServiceUnavailable):
        funcion.procesar_evento(cloud_event(EVENTO))
