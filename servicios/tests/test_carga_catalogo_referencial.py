"""Carga del catálogo con precios referenciales (pedido de la cliente, 01/12/2026)."""

from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from pedidos.tests.fabricas import crear_usuario
from servicios.catalogo_referencial import servicios_referenciales
from servicios.models import HistorialServicio, Servicio

pytestmark = pytest.mark.django_db


def _cargar(*args):
    salida = StringIO()
    call_command("cargar_catalogo_servicios", *args, stdout=salida)
    return salida.getvalue()


def test_codigos_unicos_y_tarifas_validas():
    datos = servicios_referenciales()
    codigos = [item["codigo"] for item in datos]
    assert len(codigos) == len(set(codigos)) == 130
    assert all(Decimal(item["tarifa_base"]) > 0 for item in datos)


def test_carga_activa_con_historial_y_sin_duplicar():
    admin = crear_usuario("admin-catalogo@fran-costuras.test", "administradora")
    assert "Servicios creados: 130" in _cargar()
    assert Servicio.objects.filter(activo=True).count() == 130
    assert HistorialServicio.objects.filter(accion="CREADO").count() == 130
    blusa = Servicio.objects.get(codigo="MUJ-001")
    assert (blusa.nombre, blusa.tarifa_base) == ("Blusa sencilla", Decimal("18.00"))
    assert blusa.creado_por == admin
    terno = Servicio.objects.get(nombre="Terno elaborado")
    assert terno.requiere_valoracion and terno.tarifa_base == Decimal("160.00")

    # Una edición manual de la administradora no se pisa al volver a cargar.
    blusa.tarifa_base = Decimal("20.00")
    blusa.save()
    assert "Servicios creados: 0. Ya existían (sin cambios): 130" in _cargar()
    assert Servicio.objects.count() == 130
    blusa.refresh_from_db()
    assert blusa.tarifa_base == Decimal("20.00")


def test_carga_como_borrador_inactivo():
    crear_usuario("admin-borrador@fran-costuras.test", "administradora")
    _cargar("--inactivos")
    assert not Servicio.objects.filter(activo=True).exists()


def test_sin_administradora_no_carga():
    with pytest.raises(CommandError):
        _cargar()
    assert Servicio.objects.count() == 0
