"""Imagen y colores disponibles de cada tela (pedido de la cliente, 01/12/2026)."""

import base64
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from inventario import services
from inventario.models import Tela
from usuarios.models import Usuario

PNG_MINIMO = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
JPG_MINIMO = b"\xff\xd8\xff\xe0" + b"\x00" * 24
WEBP_MINIMO = b"RIFF\x10\x00\x00\x00WEBPVP8 " + b"\x00" * 16


def _usuario(rol: str) -> Usuario:
    return Usuario.objects.create_user(
        email=f"{rol}-telas@fran-costuras.test",
        password="Hilo-Morado-2026",
        nombre=rol.title(),
        rol=rol,
        debe_cambiar_contraseña=False,
    )


@pytest.fixture
def admin():
    return _usuario("administradora")


@pytest.fixture
def tela():
    return Tela.objects.create(
        nombre="Lino ficticio",
        color="Crudo",
        metros_disponibles=Decimal("12.00"),
        precio_metro=Decimal("4.20"),
        proveedor="Proveedor de prueba",
    )


def _archivo(contenido: bytes, nombre="tela.png", tipo="image/png"):
    return SimpleUploadedFile(nombre, contenido, content_type=tipo)


@pytest.mark.django_db
def test_crear_tela_con_colores_limpia_repetidos_y_vacios(client, admin):
    client.force_authenticate(admin)
    respuesta = client.post(
        "/api/v1/telas/",
        {
            "nombre": "Seda ficticia",
            "color": "Rosa",
            "metros_disponibles": "8.00",
            "precio_metro": "6.00",
            "proveedor": "Proveedor de prueba",
            "colores_disponibles": ["Rosa", "  rosa ", "", "Lila  pastel", "Azul"],
        },
        format="json",
    )
    assert respuesta.status_code == 201
    datos = respuesta.json()
    assert datos["colores_disponibles"] == ["Rosa", "Lila pastel", "Azul"]
    assert datos["tiene_imagen"] is False
    assert datos["imagen_actualizada_en"] is None


@pytest.mark.django_db
def test_editar_colores_y_listado_los_muestra(client, admin, tela):
    client.force_authenticate(admin)
    respuesta = client.patch(
        f"/api/v1/telas/{tela.id}/",
        {"colores_disponibles": ["Crudo", "Beige"]},
        format="json",
    )
    assert respuesta.status_code == 200
    assert respuesta.json()["colores_disponibles"] == ["Crudo", "Beige"]
    listado = client.get("/api/v1/telas/").json()["results"][0]
    assert listado["colores_disponibles"] == ["Crudo", "Beige"]
    assert "imagen" not in listado


@pytest.mark.django_db
def test_colores_invalidos_se_rechazan_con_error_uniforme(client, admin, tela):
    client.force_authenticate(admin)
    muchos = [f"Color {i}" for i in range(21)]
    respuesta = client.patch(
        f"/api/v1/telas/{tela.id}/",
        {"colores_disponibles": muchos},
        format="json",
    )
    assert respuesta.status_code == 400
    assert respuesta.json()["error"] == "datos_invalidos"
    tela.refresh_from_db()
    assert tela.colores_disponibles == []


def test_normalizar_colores_valida_tipos_y_largo():
    assert services.normalizar_colores(None) == []
    with pytest.raises(services.DatosInventarioInvalidos):
        services.normalizar_colores("Rojo")
    with pytest.raises(services.DatosInventarioInvalidos):
        services.normalizar_colores([3])
    with pytest.raises(services.DatosInventarioInvalidos):
        services.normalizar_colores(["x" * 41])


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("contenido", "tipo"),
    [
        (PNG_MINIMO, "image/png"),
        (JPG_MINIMO, "image/jpeg"),
        (WEBP_MINIMO, "image/webp"),
    ],
)
def test_subir_consultar_y_quitar_imagen(client, admin, tela, contenido, tipo):
    client.force_authenticate(admin)
    subida = client.put(
        f"/api/v1/telas/{tela.id}/imagen/",
        {"imagen": _archivo(contenido)},
        format="multipart",
    )
    assert subida.status_code == 200
    assert subida.json()["tiene_imagen"] is True
    assert subida.json()["imagen_actualizada_en"]

    consulta = client.get(f"/api/v1/telas/{tela.id}/imagen/")
    assert consulta.status_code == 200
    esperado = f"data:{tipo};base64,{base64.b64encode(contenido).decode()}"
    assert consulta.json()["imagen"] == esperado
    assert consulta.json()["tipo"] == tipo

    quitada = client.delete(f"/api/v1/telas/{tela.id}/imagen/")
    assert quitada.status_code == 200
    assert quitada.json()["tiene_imagen"] is False
    sin_imagen = client.get(f"/api/v1/telas/{tela.id}/imagen/")
    assert sin_imagen.status_code == 404
    assert sin_imagen.json()["error"] == "sin_imagen"


@pytest.mark.django_db
def test_rechaza_archivo_que_no_es_imagen(client, admin, tela):
    client.force_authenticate(admin)
    respuesta = client.put(
        f"/api/v1/telas/{tela.id}/imagen/",
        {"imagen": _archivo(b"<svg onload=alert(1)>", "tela.png")},
        format="multipart",
    )
    assert respuesta.status_code == 400
    assert respuesta.json()["error"] == "datos_invalidos"
    tela.refresh_from_db()
    assert tela.imagen_actualizada_en is None


@pytest.mark.django_db
def test_rechaza_imagen_mayor_de_2_mb(client, admin, tela):
    client.force_authenticate(admin)
    grande = PNG_MINIMO + b"\x00" * services.MAX_BYTES_IMAGEN
    respuesta = client.put(
        f"/api/v1/telas/{tela.id}/imagen/",
        {"imagen": _archivo(grande)},
        format="multipart",
    )
    assert respuesta.status_code == 400
    assert "2 MB" in respuesta.json()["detalle"]


@pytest.mark.django_db
def test_rechaza_peticion_sin_archivo(client, admin, tela):
    client.force_authenticate(admin)
    respuesta = client.put(f"/api/v1/telas/{tela.id}/imagen/", {}, format="multipart")
    assert respuesta.status_code == 400
    assert respuesta.json()["error"] == "datos_invalidos"


def test_guardar_imagen_vacia_se_rechaza_en_el_servicio():
    with pytest.raises(services.DatosInventarioInvalidos):
        services.guardar_imagen_tela(Tela(), b"")
    with pytest.raises(services.DatosInventarioInvalidos):
        services.guardar_imagen_tela(
            Tela(), PNG_MINIMO + b"\x00" * services.MAX_BYTES_IMAGEN
        )


@pytest.mark.django_db
def test_tela_inexistente_responde_404(client, admin):
    client.force_authenticate(admin)
    assert client.get("/api/v1/telas/999/imagen/").status_code == 404
    assert client.delete("/api/v1/telas/999/imagen/").status_code == 404
    respuesta = client.put(
        "/api/v1/telas/999/imagen/",
        {"imagen": _archivo(PNG_MINIMO)},
        format="multipart",
    )
    assert respuesta.status_code == 404


@pytest.mark.django_db
def test_recepcion_ve_la_foto_y_los_colores_al_escoger_tela(client, tela):
    services.guardar_imagen_tela(tela, PNG_MINIMO)
    tela.colores_disponibles = ["Crudo", "Beige"]
    tela.save(update_fields=["colores_disponibles"])
    client.force_authenticate(_usuario("recepcionista"))
    opcion = client.get("/api/v1/telas/opciones-consumo/").json()["results"][0]
    assert opcion["tiene_imagen"] is True
    assert opcion["colores_disponibles"] == ["Crudo", "Beige"]
    consulta = client.get(f"/api/v1/telas/{tela.id}/imagen/")
    assert consulta.status_code == 200
    assert consulta.json()["imagen"].startswith("data:image/png;base64,")


@pytest.mark.django_db
def test_costurera_no_ve_la_foto(client, tela):
    client.force_authenticate(_usuario("costurera"))
    assert client.get(f"/api/v1/telas/{tela.id}/imagen/").status_code == 403


@pytest.mark.django_db
@pytest.mark.parametrize("rol", ["recepcionista", "costurera"])
def test_solo_la_administradora_cambia_la_imagen(client, tela, rol):
    client.force_authenticate(_usuario(rol))
    respuesta = client.put(
        f"/api/v1/telas/{tela.id}/imagen/",
        {"imagen": _archivo(PNG_MINIMO)},
        format="multipart",
    )
    assert respuesta.status_code == 403
    assert client.delete(f"/api/v1/telas/{tela.id}/imagen/").status_code == 403


@pytest.mark.django_db
def test_sin_token_responde_401(client, tela):
    assert client.get(f"/api/v1/telas/{tela.id}/imagen/").status_code == 401
