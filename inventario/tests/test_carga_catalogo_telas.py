"""Carga del catálogo de telas de «TelasConPrecios.md» (pedido de la cliente, 01/12/2026)."""

from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command

from inventario.catalogo_referencial import telas_referenciales
from inventario.models import ColorTela, Tela

pytestmark = pytest.mark.django_db

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


def _cargar():
    salida = StringIO()
    call_command("cargar_catalogo_telas", stdout=salida)
    return salida.getvalue()


def test_nombres_unicos_precios_y_stock_validos():
    datos = telas_referenciales()
    nombres = [item["nombre"].casefold() for item in datos]
    assert len(nombres) == len(set(nombres)) == 36
    assert all(Decimal(item["precio_metro"]) > 0 for item in datos)
    assert all(Decimal(item["metros_disponibles"]) > 0 for item in datos)
    bajos = [
        item
        for item in datos
        if Decimal(item["metros_disponibles"]) <= Decimal(item["stock_minimo"])
    ]
    assert 5 <= len(bajos) < len(datos)


def test_carga_crea_telas_con_colores_y_no_duplica():
    assert "Telas creadas: 36" in _cargar()
    assert Tela.objects.count() == 36
    lino = Tela.objects.get(nombre="Lino")
    assert lino.precio_metro == Decimal("8.00")
    assert lino.color == "Natural"
    assert lino.colores.count() == 5
    assert "Telas creadas: 0. Actualizadas: 0. Sin cambios: 36" in _cargar()
    assert Tela.objects.count() == 36
    assert ColorTela.objects.filter(tela=lino).count() == 5


def test_tela_existente_actualiza_precio_y_conserva_stock_fotos_y_colores():
    scuba = Tela.objects.create(
        nombre="scuba",
        color="Rojo",
        metros_disponibles=Decimal("14.00"),
        precio_metro=Decimal("2.50"),
        proveedor="China",
        stock_minimo=Decimal("15.00"),
        colores_disponibles=["negro", "azul"],
        imagen=PNG,
        imagen_tipo="image/png",
    )
    negro = ColorTela.objects.create(
        tela=scuba, nombre="negro", orden=0, imagen=PNG, imagen_tipo="image/png"
    )
    ColorTela.objects.create(tela=scuba, nombre="azul", orden=1)

    salida = _cargar()

    assert "Telas creadas: 35. Actualizadas: 1." in salida
    scuba.refresh_from_db()
    assert scuba.precio_metro == Decimal("7.00")
    assert scuba.metros_disponibles == Decimal("14.00")
    assert scuba.stock_minimo == Decimal("15.00")
    assert (scuba.proveedor, scuba.color) == ("China", "Rojo")
    assert bytes(scuba.imagen) == PNG
    assert scuba.colores_disponibles == ["negro", "azul", "Blanco", "Rojo", "Rosa"]
    negro.refresh_from_db()
    assert bytes(negro.imagen) == PNG
    assert Tela.objects.filter(nombre__iexact="scuba").count() == 1
