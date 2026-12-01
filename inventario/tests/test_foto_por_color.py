"""Foto por cada color de la tela (pedido de la cliente, 01/12/2026)."""

import importlib
from decimal import Decimal

import pytest
from django.apps import apps as django_apps
from django.core.files.uploadedfile import SimpleUploadedFile

from inventario.models import ColorTela, Tela
from usuarios.models import Usuario

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 24


def _usuario(rol: str) -> Usuario:
    return Usuario.objects.create_user(
        email=f"{rol}-color@fran-costuras.test",
        password="Hilo-Morado-2026",
        nombre=rol.title(),
        rol=rol,
        debe_cambiar_contraseña=False,
    )


@pytest.fixture
def admin():
    return _usuario("administradora")


@pytest.fixture
def tela_con_colores(client, admin):
    client.force_authenticate(admin)
    respuesta = client.post(
        "/api/v1/telas/",
        {
            "nombre": "Popelina ficticia",
            "color": "Varios",
            "metros_disponibles": "10.00",
            "precio_metro": "3.00",
            "proveedor": "Proveedor de prueba",
            "colores_disponibles": ["Rojo", "Azul marino"],
        },
        format="json",
    )
    assert respuesta.status_code == 201
    return respuesta.json()


def _png(contenido=PNG):
    return SimpleUploadedFile("color.png", contenido, content_type="image/png")


@pytest.mark.django_db
def test_crear_tela_crea_un_color_por_nombre(tela_con_colores):
    colores = tela_con_colores["colores"]
    assert [c["nombre"] for c in colores] == ["Rojo", "Azul marino"]
    assert all(c["tiene_imagen"] is False for c in colores)
    assert tela_con_colores["colores_disponibles"] == ["Rojo", "Azul marino"]


@pytest.mark.django_db
def test_subir_ver_y_quitar_foto_de_un_color(client, admin, tela_con_colores):
    tela_id = tela_con_colores["id"]
    rojo = tela_con_colores["colores"][0]
    url = f"/api/v1/telas/{tela_id}/colores/{rojo['id']}/imagen/"

    subida = client.put(url, {"imagen": _png()}, format="multipart")
    assert subida.status_code == 200
    colores = {c["nombre"]: c for c in subida.json()["colores"]}
    assert colores["Rojo"]["tiene_imagen"] is True
    assert colores["Azul marino"]["tiene_imagen"] is False
    # La foto general de la tela no cambia.
    assert subida.json()["tiene_imagen"] is False

    recepcion = _usuario("recepcionista")
    client.force_authenticate(recepcion)
    consulta = client.get(url)
    assert consulta.status_code == 200
    assert consulta.json()["imagen"].startswith("data:image/png;base64,")
    opciones = client.get("/api/v1/telas/opciones-consumo/").json()["results"][0]
    assert opciones["colores"][0]["tiene_imagen"] is True
    # Recepción no sube ni quita fotos.
    assert client.put(url, {"imagen": _png()}, format="multipart").status_code == 403
    assert client.delete(url).status_code == 403

    client.force_authenticate(admin)
    quitada = client.delete(url)
    assert quitada.status_code == 200
    assert quitada.json()["colores"][0]["tiene_imagen"] is False
    assert client.get(url).status_code == 404


@pytest.mark.django_db
def test_costurera_no_ve_fotos_de_color(client, tela_con_colores):
    client.force_authenticate(_usuario("costurera"))
    color = tela_con_colores["colores"][0]
    url = f"/api/v1/telas/{tela_con_colores['id']}/colores/{color['id']}/imagen/"
    assert client.get(url).status_code == 403


@pytest.mark.django_db
def test_renombrar_mayusculas_conserva_foto_y_quitar_color_la_borra(
    client, tela_con_colores
):
    tela_id = tela_con_colores["id"]
    rojo, azul = tela_con_colores["colores"]
    client.put(
        f"/api/v1/telas/{tela_id}/colores/{rojo['id']}/imagen/",
        {"imagen": _png()},
        format="multipart",
    )
    client.put(
        f"/api/v1/telas/{tela_id}/colores/{azul['id']}/imagen/",
        {"imagen": _png(JPG)},
        format="multipart",
    )
    respuesta = client.patch(
        f"/api/v1/telas/{tela_id}/",
        {"colores_disponibles": ["Verde", "ROJO"]},
        format="json",
    )
    assert respuesta.status_code == 200
    colores = respuesta.json()["colores"]
    assert [c["nombre"] for c in colores] == ["Verde", "ROJO"]
    assert colores[1]["id"] == rojo["id"]
    assert colores[1]["tiene_imagen"] is True
    assert colores[0]["tiene_imagen"] is False
    assert not ColorTela.objects.filter(pk=azul["id"]).exists()


@pytest.mark.django_db
def test_color_de_otra_tela_o_inexistente_404(client, tela_con_colores):
    color = tela_con_colores["colores"][0]
    otra = Tela.objects.create(
        nombre="Otra",
        color="Blanco",
        metros_disponibles=Decimal(1),
        precio_metro=Decimal(1),
        proveedor="P",
    )
    url = f"/api/v1/telas/{otra.id}/colores/{color['id']}/imagen/"
    assert client.get(url).json()["detalle"] == "El color no existe en esta tela."
    assert client.put(url, {"imagen": _png()}, format="multipart").status_code == 404
    url = f"/api/v1/telas/9999/colores/{color['id']}/imagen/"
    assert client.delete(url).json()["detalle"] == "La tela no existe."


@pytest.mark.django_db
def test_foto_de_color_invalida_400(client, tela_con_colores):
    color = tela_con_colores["colores"][0]
    url = f"/api/v1/telas/{tela_con_colores['id']}/colores/{color['id']}/imagen/"
    assert client.put(url, {}, format="multipart").status_code == 400
    respuesta = client.put(url, {"imagen": _png(b"texto")}, format="multipart")
    assert respuesta.status_code == 400
    grande = _png(PNG + b"\x00" * (2 * 1024 * 1024))
    assert client.put(url, {"imagen": grande}, format="multipart").status_code == 400


@pytest.mark.django_db
def test_migracion_copia_los_colores_existentes():
    """La migración 0005 crea un ColorTela por nombre sin perder la lista."""
    tela = Tela.objects.create(
        nombre="Antigua",
        color="Blanco",
        metros_disponibles=Decimal(1),
        precio_metro=Decimal(1),
        proveedor="P",
        colores_disponibles=["Blanco", " blanco ", "", 7, "Gris  perla"],
    )
    migracion = importlib.import_module("inventario.migrations.0005_colortela")
    migracion.copiar_colores(django_apps, None)
    nombres = list(ColorTela.objects.filter(tela=tela).values_list("nombre", flat=True))
    assert nombres == ["Blanco", "Gris perla"]
    tela.refresh_from_db()
    assert tela.colores_disponibles[0] == "Blanco"
    migracion.quitar_colores(django_apps, None)
    assert not ColorTela.objects.exists()
