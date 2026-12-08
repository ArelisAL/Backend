"""Cuenta propia del cliente: «Crear cuenta» y Google solo para clientes.

Pedido de Arelis (08/12/2026): el cliente tiene su propio apartado para crear
su cuenta o iniciar sesión con Google; Google es solo para clientes.
"""

from unittest import mock

import pytest
from django.core.cache import cache

from clientes.models import Cliente
from pedidos.tests.fabricas import crear_cliente, crear_usuario
from usuarios.models import Usuario
from usuarios.tests.conftest import ClientSeguro

pytestmark = pytest.mark.django_db

REGISTRO = "/api/v1/auth/registro/"
GOOGLE = "/api/v1/auth/google/"
VERIFICAR = "usuarios.services.id_token.verify_oauth2_token"
CLAVE = "Aguja-Lila-2026"


@pytest.fixture(autouse=True)
def _sin_limites_previos(settings):
    settings.GOOGLE_OAUTH_CLIENT_ID = "fran-web-client-id"
    cache.clear()
    yield
    cache.clear()


def _registrar(**cambios):
    cuerpo = {"nombre": "Lucía Ficticia", "email": "lucia@correo.test"}
    cuerpo["password"] = CLAVE
    cuerpo.update(cambios)
    return ClientSeguro().post(REGISTRO, cuerpo, format="json")


def _google(email, nombre="Lucía Google", verificado=True):
    datos = {"email": email, "email_verified": verificado, "name": nombre}
    with mock.patch(VERIFICAR, return_value=datos):
        return ClientSeguro().post(GOOGLE, {"credential": "token"}, format="json")


def _portal(tokens):
    api = ClientSeguro()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    return api


# --- Crear cuenta con correo y contraseña ------------------------------------


def test_crear_cuenta_crea_ficha_y_cuenta_y_entra_al_portal():
    respuesta = _registrar(email="Lucia@Correo.test")
    assert respuesta.status_code == 201, respuesta.json()
    cuenta = Usuario.objects.get(email="lucia@correo.test")
    assert cuenta.rol == "cliente"
    assert cuenta.debe_cambiar_contraseña is False
    assert cuenta.check_password(CLAVE)
    ficha = Cliente.objects.get(usuario=cuenta)
    assert ficha.nombre == "Lucía Ficticia" and ficha.correo == "lucia@correo.test"
    api = _portal(respuesta.json())
    assert api.get("/api/v1/portal/pedidos/").json()["count"] == 0
    assert api.get("/api/v1/portal/perfil/").status_code == 200
    login = ClientSeguro().post(
        "/api/v1/auth/login/",
        {"email": "lucia@correo.test", "password": CLAVE},
        format="json",
    )
    assert login.status_code == 200


def test_crear_cuenta_no_reclama_una_ficha_del_taller_sin_verificar_el_correo():
    """Nadie ve pedidos ajenos solo por escribir el correo de otra persona."""
    ficha = crear_cliente("Ana del Taller", correo="ana@correo.test")
    respuesta = _registrar(email="ana@correo.test")
    assert respuesta.status_code == 409
    assert "Google" in respuesta.json()["detalle"]
    ficha.refresh_from_db()
    assert ficha.usuario is None
    assert not Usuario.objects.filter(email="ana@correo.test").exists()


def test_crear_cuenta_con_correo_que_ya_tiene_cuenta_409():
    crear_usuario("recep@fran-costuras.test", "recepcionista")
    respuesta = _registrar(email="recep@fran-costuras.test")
    assert respuesta.status_code == 409
    assert Usuario.objects.get(email="recep@fran-costuras.test").rol == "recepcionista"


@pytest.mark.parametrize(
    "cambios",
    [
        {"password": "corta"},
        {"password": "1234567890"},
        {"nombre": "   "},
        {"email": "no-es-correo"},
    ],
)
def test_crear_cuenta_datos_invalidos_400(cambios):
    respuesta = _registrar(**cambios)
    assert respuesta.status_code == 400
    assert not Usuario.objects.filter(rol="cliente").exists()
    assert not Cliente.objects.exists()


def test_crear_cuenta_no_permite_elegir_rol():
    respuesta = _registrar(rol="administradora")
    assert respuesta.status_code == 201
    assert Usuario.objects.get(email="lucia@correo.test").rol == "cliente"


# --- Iniciar sesión con Google (solo clientes) -------------------------------


def test_google_sin_cuenta_ni_ficha_crea_ambas():
    respuesta = _google("nueva@gmail.test", nombre="Nueva Google")
    assert respuesta.status_code == 200, respuesta.json()
    cuenta = Usuario.objects.get(email="nueva@gmail.test")
    assert cuenta.rol == "cliente" and not cuenta.has_usable_password()
    ficha = Cliente.objects.get(usuario=cuenta)
    assert ficha.nombre == "Nueva Google"
    assert _portal(respuesta.json()).get("/api/v1/portal/pedidos/").status_code == 200


def test_google_liga_la_ficha_del_taller_con_ese_correo_verificado():
    ficha = crear_cliente("Rosa del Taller", correo="rosa@gmail.test")
    respuesta = _google("ROSA@gmail.test")
    assert respuesta.status_code == 200, respuesta.json()
    ficha.refresh_from_db()
    assert ficha.usuario is not None
    assert ficha.usuario.email == "rosa@gmail.test"
    # Conserva el nombre de la ficha, no se crea otra.
    assert Cliente.objects.filter(correo__iexact="rosa@gmail.test").count() == 1
    # La segunda vez entra a la misma cuenta.
    assert _google("rosa@gmail.test").status_code == 200
    assert Usuario.objects.filter(email="rosa@gmail.test").count() == 1


def test_google_entra_con_cuenta_creada_con_contrasena():
    assert _registrar(email="lucia@gmail.test").status_code == 201
    assert _google("lucia@gmail.test").status_code == 200
    assert Usuario.objects.filter(email="lucia@gmail.test").count() == 1


@pytest.mark.parametrize("rol", ["administradora", "recepcionista", "costurera"])
def test_google_es_solo_para_clientes(rol):
    crear_usuario(f"{rol}@fran-costuras.test", rol)
    respuesta = _google(f"{rol}@fran-costuras.test")
    assert respuesta.status_code == 403
    assert "solo para clientes" in respuesta.json()["detalle"]
    assert not Cliente.objects.exists()


def test_google_no_reactiva_una_cuenta_desactivada_por_el_taller():
    cuenta = crear_usuario("baja@gmail.test", "cliente")
    cuenta.activo = False
    cuenta.save(update_fields=["activo"])
    assert _google("baja@gmail.test").status_code == 401
    cuenta.refresh_from_db()
    assert cuenta.activo is False


def test_google_correo_no_verificado_no_crea_nada():
    assert _google("x@gmail.test", verificado=False).status_code == 401
    assert not Usuario.objects.filter(email="x@gmail.test").exists()
    assert not Cliente.objects.exists()


def test_google_sin_configuracion_503(settings):
    settings.GOOGLE_OAUTH_CLIENT_ID = ""
    respuesta = ClientSeguro().post(GOOGLE, {"credential": "t"}, format="json")
    assert respuesta.status_code == 503
