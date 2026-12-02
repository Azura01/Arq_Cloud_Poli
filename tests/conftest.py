"""Carga api/main.py y funcion/main.py con nombres distintos (ambos se llaman main)."""

import importlib.util
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent


def cargar(nombre, ruta):
    spec = importlib.util.spec_from_file_location(nombre, RAIZ / ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture
def api():
    return cargar("api_main", "api/main.py")


@pytest.fixture
def funcion():
    return cargar("funcion_main", "funcion/main.py")
