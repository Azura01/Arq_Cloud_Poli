import json
import uuid

EVENTO_VALIDO = {"tipo_evento": "TRANSACCION_REGISTRADA", "monto": 150000, "moneda": "COP"}


class FuturoFalso:
    def __init__(self, error=None):
        self.error = error

    def result(self, timeout=None):
        if self.error:
            raise self.error
        return "msg-123"


class PublisherFalso:
    """Doble de prueba de pubsub_v1.PublisherClient: guarda lo publicado."""

    def __init__(self, error=None):
        self.publicados = []
        self.error = error

    def topic_path(self, proyecto, topico):
        return f"projects/{proyecto}/topics/{topico}"

    def publish(self, topic, data, **atributos):
        self.publicados.append({"topic": topic, "data": json.loads(data), "attrs": atributos})
        return FuturoFalso(self.error)


def cliente(api, publisher):
    api._publisher = publisher
    return api.app.test_client()


def test_health(api):
    r = cliente(api, PublisherFalso()).get("/health")
    assert r.status_code == 200
    assert r.get_json() == {"estado": "ok"}


def test_evento_valido_responde_202_y_publica(api):
    pub = PublisherFalso()
    r = cliente(api, pub).post("/eventos", json=EVENTO_VALIDO)
    assert r.status_code == 202
    cuerpo = r.get_json()
    assert cuerpo["estado"] == "ACEPTADO"
    assert len(pub.publicados) == 1
    data = pub.publicados[0]["data"]
    assert data["event_id"] == cuerpo["event_id"]
    assert data["monto"] == "150000"  # Decimal serializado como texto
    assert pub.publicados[0]["attrs"]["tipo_evento"] == "TRANSACCION_REGISTRADA"


def test_misma_idempotency_key_genera_mismo_event_id(api):
    pub = PublisherFalso()
    c = cliente(api, pub)
    clave = str(uuid.uuid4())
    r1 = c.post("/eventos", json=EVENTO_VALIDO, headers={"Idempotency-Key": clave})
    r2 = c.post("/eventos", json=EVENTO_VALIDO, headers={"Idempotency-Key": clave})
    assert r1.get_json()["event_id"] == r2.get_json()["event_id"] == clave


def test_idempotency_key_invalida_es_400(api):
    r = cliente(api, PublisherFalso()).post(
        "/eventos", json=EVENTO_VALIDO, headers={"Idempotency-Key": "abc"})
    assert r.status_code == 400


def test_payload_invalido_no_se_publica(api):
    pub = PublisherFalso()
    r = cliente(api, pub).post("/eventos", json={"tipo_evento": "OTRO", "monto": -5, "moneda": "EUR"})
    assert r.status_code == 400
    assert len(r.get_json()["detalles"]) == 3
    assert pub.publicados == []


def test_cuerpo_no_json_es_400(api):
    r = cliente(api, PublisherFalso()).post("/eventos", data="hola", content_type="text/plain")
    assert r.status_code == 400


def test_fallo_de_pubsub_responde_503(api):
    r = cliente(api, PublisherFalso(error=TimeoutError())).post("/eventos", json=EVENTO_VALIDO)
    assert r.status_code == 503
    assert "event_id" in r.get_json()


def test_log_es_json_estructurado(api, capsys):
    cliente(api, PublisherFalso()).post("/eventos", json=EVENTO_VALIDO)
    linea = capsys.readouterr().out.strip().splitlines()[-1]
    entrada = json.loads(linea)
    assert entrada["severity"] == "INFO"
    assert entrada["status"] == "PUBLISHED"
