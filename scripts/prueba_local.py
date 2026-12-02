"""Prueba local de integración del flujo completo, sin nube.

Ejecuta el código REAL de api/main.py y funcion/main.py. Solo se reemplazan
los servicios administrados por dobles en memoria:
- Pub/Sub: entrega cada mensaje a la función y aplica la misma política que
  configura scripts/30-deploy.sh (máximo 5 intentos; después, DLQ).
- Firestore: create() falla con AlreadyExists si el documento existe, y se le
  pueden inyectar caídas transitorias (ServiceUnavailable).

Uso:  .venv/bin/python scripts/prueba_local.py
"""

import base64
import importlib.util
import io
import json
from contextlib import redirect_stdout
from pathlib import Path

from cloudevents.http import CloudEvent
from google.api_core.exceptions import AlreadyExists, ServiceUnavailable

RAIZ = Path(__file__).resolve().parent.parent
MAX_INTENTOS = 5  # igual que --max-delivery-attempts en scripts/30-deploy.sh


def cargar(nombre, ruta):
    spec = importlib.util.spec_from_file_location(nombre, RAIZ / ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


api = cargar("api_main", "api/main.py")
funcion = cargar("funcion_main", "funcion/main.py")


# ----------------------------------------------------------- Firestore local
class FirestoreLocal:
    def __init__(self):
        self.docs = {}
        self.caidas_pendientes = 0  # cuántas escrituras fallarán antes de recuperarse

    def collection(self, _nombre):
        return self

    def document(self, doc_id):
        return DocumentoLocal(self, doc_id)


class DocumentoLocal:
    def __init__(self, db, doc_id):
        self.db, self.doc_id = db, doc_id

    def create(self, datos):
        if self.db.caidas_pendientes > 0:
            self.db.caidas_pendientes -= 1
            raise ServiceUnavailable("Firestore no disponible")
        if self.doc_id in self.db.docs:
            raise AlreadyExists("el documento ya existe")
        self.db.docs[self.doc_id] = datos


# -------------------------------------------------------------- Pub/Sub local
class Futuro:
    def __init__(self, valor=None, error=None):
        self.valor, self.error = valor, error

    def result(self, timeout=None):
        if self.error:
            raise self.error
        return self.valor


class PubSubLocal:
    def __init__(self):
        self.disponible = True
        self.pendientes = []
        self.dlq = []
        self.contador = 0

    def topic_path(self, proyecto, topico):
        return f"projects/{proyecto}/topics/{topico}"

    def publish(self, _topic, data, **atributos):
        if not self.disponible:
            return Futuro(error=ServiceUnavailable("Pub/Sub no disponible"))
        self.contador += 1
        message_id = f"local-{self.contador}"
        self.pendientes.append({"data": data, "messageId": message_id, "attributes": atributos})
        return Futuro(valor=message_id)

    def entregar(self):
        """Entrega los mensajes pendientes a la función con la política de reintentos."""
        resultados = []
        while self.pendientes:
            mensaje = self.pendientes.pop(0)
            evento = CloudEvent(
                {"type": "google.cloud.pubsub.topic.v1.messagePublished",
                 "source": "//pubsub.googleapis.com/projects/local/topics/academico-eventos-financieros"},
                {"message": {"data": base64.b64encode(mensaje["data"]).decode(),
                             "messageId": mensaje["messageId"]}},
            )
            for intento in range(1, MAX_INTENTOS + 1):
                salida = io.StringIO()
                try:
                    with redirect_stdout(salida):
                        funcion.procesar_evento(evento)
                except Exception as exc:  # sin ack: Pub/Sub reintentaría
                    resultados.append((intento, f"{type(exc).__name__} -> reintento"))
                    continue
                estado = json.loads(salida.getvalue().strip().splitlines()[-1])["status"]
                resultados.append((intento, estado))
                break
            else:
                self.dlq.append(mensaje)
                resultados.append((None, "enviado a la DLQ academico-eventos-dlq"))
        return resultados


# ------------------------------------------------------------------ escenarios
pubsub, firestore = PubSubLocal(), FirestoreLocal()
api._publisher = pubsub
funcion._db = firestore
cliente = api.app.test_client()

VALIDO = {"tipo_evento": "TRANSACCION_REGISTRADA", "monto": 150000, "moneda": "COP"}
CLAVE_1 = "11111111-1111-4111-8111-111111111111"
CLAVE_2 = "22222222-2222-4222-8222-222222222222"
CLAVE_3 = "33333333-3333-4333-8333-333333333333"


def enviar(cuerpo, clave=None):
    cabeceras = {"Idempotency-Key": clave} if clave else {}
    with redirect_stdout(io.StringIO()):  # los logs de la API se omiten en el reporte
        r = cliente.post("/eventos", json=cuerpo, headers=cabeceras)
    return r.status_code, r.get_json()


def mostrar_api(codigo, cuerpo):
    resumen = {k: v for k, v in cuerpo.items() if k != "detalles"}
    if "event_id" in resumen:
        resumen["event_id"] = resumen["event_id"][:8] + "…"  # abreviado para el reporte
    if "detalles" in cuerpo:
        resumen["errores"] = len(cuerpo["detalles"])
    print(f"    API      -> {codigo} {json.dumps(resumen, ensure_ascii=False)}")


def mostrar_funcion():
    """Agrupa intentos consecutivos con el mismo resultado: 'intentos 1-5: ...'."""
    grupos = []
    for intento, estado in pubsub.entregar():
        if grupos and intento and grupos[-1][2] == estado:
            grupos[-1][1] = intento
        else:
            grupos.append([intento, intento, estado])
    for desde, hasta, estado in grupos:
        if desde is None:
            print(f"    Pub/Sub  -> {estado}")
        elif desde == hasta:
            print(f"    Función  -> intento {desde}: {estado}")
        else:
            print(f"    Función  -> intentos {desde}-{hasta}: {estado}")


print("PRUEBA LOCAL: código real de api/ y funcion/; Pub/Sub y Firestore en memoria")
print(f"Política de entrega: hasta {MAX_INTENTOS} intentos y luego DLQ (igual que scripts/30-deploy.sh)\n")

print("[1] Evento válido con Idempotency-Key")
mostrar_api(*enviar(VALIDO, CLAVE_1)); mostrar_funcion()

print("[2] El cliente reintenta con la misma Idempotency-Key")
mostrar_api(*enviar(VALIDO, CLAVE_1)); mostrar_funcion()

print("[3] Evento inválido (tipo, monto y moneda)")
mostrar_api(*enviar({"tipo_evento": "OTRO", "monto": -5, "moneda": "EUR"}))
print(f"    Pub/Sub  -> mensajes publicados: {len(pubsub.pendientes)}")

print("[4] Pub/Sub no disponible")
pubsub.disponible = False
mostrar_api(*enviar(VALIDO, CLAVE_2))
pubsub.disponible = True

print("[5] El cliente reintenta tras el 503; Firestore falla 2 veces y se recupera")
firestore.caidas_pendientes = 2
mostrar_api(*enviar(VALIDO, CLAVE_2)); mostrar_funcion()

print("[6] Firestore caído durante todos los intentos")
firestore.caidas_pendientes = 99
mostrar_api(*enviar(VALIDO, CLAVE_3)); mostrar_funcion()
firestore.caidas_pendientes = 0

print(f"\nResumen: documentos en Firestore = {len(firestore.docs)} | mensajes en la DLQ = {len(pubsub.dlq)}")
assert len(firestore.docs) == 2 and len(pubsub.dlq) == 1, "resultado inesperado"
print("OK: todos los escenarios se comportaron como se esperaba")
