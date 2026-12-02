"""Valida los archivos de configuración antes de desplegarlos."""

import json
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent


def openapi():
    return yaml.safe_load((RAIZ / "gateway/openapi.yaml").read_text(encoding="utf-8"))


def test_openapi_exige_api_key_global():
    spec = openapi()
    assert spec["swagger"] == "2.0"
    assert spec["securityDefinitions"]["api_key"]["in"] == "header"
    assert spec["security"] == [{"api_key": []}]


def test_health_no_exige_api_key():
    assert openapi()["paths"]["/health"]["get"]["security"] == []


def test_eventos_consume_la_cuota_definida():
    spec = openapi()
    limite = spec["x-google-management"]["quota"]["limits"][0]
    costo = spec["paths"]["/eventos"]["post"]["x-google-quota"]["metricCosts"]
    assert limite["metric"] in costo
    assert limite["values"]["STANDARD"] == 60
    assert "429" in spec["paths"]["/eventos"]["post"]["responses"]


def test_politicas_de_alerta_son_json_validos():
    politicas = sorted((RAIZ / "monitoring").glob("alerta-*.json"))
    assert len(politicas) == 3
    for archivo in politicas:
        politica = json.loads(archivo.read_text(encoding="utf-8"))
        assert politica["conditions"][0]["conditionThreshold"]["filter"]
        assert politica["documentation"]["content"]
