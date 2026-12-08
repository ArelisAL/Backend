"""Cuenta propia del cliente: «Crear cuenta», Google solo para clientes y
aprobación de recepción.

Pedidos de Arelis (08/12/2026): el cliente tiene su propio apartado para crear
su cuenta o iniciar sesión con Google (solo clientes), y recepción recibe esas
solicitudes y las aprueba o rechaza antes de que el cliente pueda entrar.
"""

from unittest import mock

import pytest
from django.core.cache import cache

from clientes.models import Cliente
from pedidos.tests.fabricas import crear_cliente, crear_usuario
from portal.models import SolicitudCuenta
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


def _api(usuario):
    from rest_framework_simplejwt.tokens import RefreshToken

    api = ClientSeguro()
    token = RefreshToken.for_user(usuario).access_token
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return api


def _login(email, password=CLAVE):
    return ClientSeguro().post(
        "/api/v1/auth/login/", {"email": email, "password": password}, format="json"
    )


@pytest.fixture
def recep():
    return crear_usuario("recep@fran-costuras.test", "recepcionista")


def _aprobar(recep, solicitud):
    return _api(recep).post(f"/api/v1/solicitudes-cuenta/{solicitud.id}/aprobar/")


def _portal(tokens):
    api = ClientSeguro()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    return api


# --- Crear cuenta con correo y contraseña: queda pendiente ------------------


def test_crear_cuenta_queda_pendiente_sin_tokens_ni_ficha():
    respuesta = _registrar(email="Lucia@Correo.test")
    assert respuesta.status_code == 202, respuesta.json()
    assert respuesta.json()["estado"] == "PENDIENTE"
    assert "access" not in respuesta.json()
    cuenta = Usuario.objects.get(email="lucia@correo.test")
    assert cuenta.rol == "cliente" and cuenta.activo is False
    assert cuenta.check_password(CLAVE)
    assert cuenta.solicitud_cuenta.estado == "PENDIENTE"
    assert cuenta.solicitud_cuenta.metodo == "CORREO"
    assert not Cliente.objects.exists()


def test_cliente_pendiente_no_entra_y_ve_que_esta_en_revision():
    _registrar()
    respuesta = _login("lucia@correo.test")
    assert respuesta.status_code == 403
    assert respuesta.json()["error"] == "cuenta_en_revision"
    # Con contraseña incorrecta no se revela nada.
    assert _login("lucia@correo.test", "Otra-Clave-2026").status_code == 401


def test_recepcion_ve_y_aprueba_la_solicitud_y_el_cliente_entra(recep):
    _registrar()
    lista = _api(recep).get("/api/v1/solicitudes-cuenta/?estado=PENDIENTE")
    assert lista.status_code == 200
    assert lista.json()["pendientes"] == 1
    fila = lista.json()["results"][0]
    assert fila["nombre"] == "Lucía Ficticia" and fila["correo"] == "lucia@correo.test"
    assert fila["ficha_existente"] is None
    solicitud = SolicitudCuenta.objects.get()
    aprobada = _aprobar(recep, solicitud)
    assert aprobada.status_code == 200, aprobada.json()
    assert aprobada.json()["estado"] == "APROBADA"
    assert aprobada.json()["revisada_por_nombre"] == recep.nombre
    ficha = Cliente.objects.get(correo="lucia@correo.test")
    assert ficha.usuario.email == "lucia@correo.test"
    login = _login("lucia@correo.test")
    assert login.status_code == 200
    assert _portal(login.json()).get("/api/v1/portal/pedidos/").status_code == 200
    # No se aprueba dos veces.
    assert _aprobar(recep, solicitud).status_code == 409


def test_al_aprobar_se_liga_a_la_ficha_del_taller_con_ese_correo(recep):
    ficha = crear_cliente("Ana del Taller", correo="ana@correo.test")
    assert _registrar(email="ana@correo.test").status_code == 202
    solicitud = SolicitudCuenta.objects.get()
    fila = _api(recep).get("/api/v1/solicitudes-cuenta/").json()["results"][0]
    assert fila["ficha_existente"]["id"] == ficha.id
    # Antes de aprobar, la ficha no está ligada: nadie ve sus pedidos.
    ficha.refresh_from_db()
    assert ficha.usuario is None
    assert _aprobar(recep, solicitud).status_code == 200
    ficha.refresh_from_db()
    assert ficha.usuario.email == "ana@correo.test"
    assert Cliente.objects.count() == 1


def test_recepcion_rechaza_y_el_cliente_no_entra(recep):
    _registrar()
    solicitud = SolicitudCuenta.objects.get()
    respuesta = _api(recep).post(
        f"/api/v1/solicitudes-cuenta/{solicitud.id}/rechazar/",
        {"motivo": "No es cliente del taller"},
        format="json",
    )
    assert respuesta.status_code == 200
    assert respuesta.json()["estado"] == "RECHAZADA"
    login = _login("lucia@correo.test")
    assert login.status_code == 403
    assert login.json()["error"] == "cuenta_rechazada"
    again = _registrar()
    assert again.status_code == 409
    assert "no aprobó" in again.json()["detalle"]
    assert not Cliente.objects.exists()


def test_dar_acceso_desde_la_ficha_aprueba_la_solicitud(recep):
    _registrar()
    ficha = crear_cliente("Lucía del Taller", correo="lucia@correo.test")
    respuesta = _api(recep).post(
        f"/api/v1/clientes/{ficha.id}/acceso-portal/", {}, format="json"
    )
    assert respuesta.status_code == 200, respuesta.json()
    assert respuesta.json()["tiene_acceso"] is True
    assert SolicitudCuenta.objects.get().estado == "APROBADA"
    assert _login("lucia@correo.test").status_code == 200


def test_solicitudes_de_cuenta_solo_para_recepcion_y_administracion():
    costurera = crear_usuario("cost@fran-costuras.test", "costurera")
    cliente = crear_usuario("cli@correo.test", "cliente")
    assert _api(costurera).get("/api/v1/solicitudes-cuenta/").status_code == 403
    assert _api(cliente).get("/api/v1/solicitudes-cuenta/").status_code == 403
    assert ClientSeguro().get("/api/v1/solicitudes-cuenta/").status_code == 401
    admin = crear_usuario("admin@fran-costuras.test", "administradora")
    assert _api(admin).get("/api/v1/solicitudes-cuenta/").status_code == 200


def test_segunda_solicitud_con_el_mismo_correo_409():
    assert _registrar().status_code == 202
    respuesta = _registrar()
    assert respuesta.status_code == 409
    assert "revisando" in respuesta.json()["detalle"]


def test_crear_cuenta_con_correo_del_personal_409(recep):
    respuesta = _registrar(email=recep.email)
    assert respuesta.status_code == 409
    assert Usuario.objects.get(email=recep.email).rol == "recepcionista"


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


def test_crear_cuenta_no_permite_elegir_rol():
    assert _registrar(rol="administradora").status_code == 202
    assert Usuario.objects.get(email="lucia@correo.test").rol == "cliente"


# --- Iniciar sesión con Google (solo clientes, con aprobación) --------------


def test_google_sin_cuenta_crea_solicitud_pendiente(recep):
    respuesta = _google("nueva@gmail.test", nombre="Nueva Google")
    assert respuesta.status_code == 202, respuesta.json()
    assert "access" not in respuesta.json()
    cuenta = Usuario.objects.get(email="nueva@gmail.test")
    assert cuenta.activo is False and not cuenta.has_usable_password()
    assert cuenta.nombre == "Nueva Google"
    assert cuenta.solicitud_cuenta.metodo == "GOOGLE"
    # Mientras está pendiente, Google responde que está en revisión.
    otra = _google("nueva@gmail.test")
    assert otra.status_code == 403
    assert otra.json()["error"] == "cuenta_en_revision"
    assert _aprobar(recep, cuenta.solicitud_cuenta).status_code == 200
    entra = _google("nueva@gmail.test")
    assert entra.status_code == 200
    assert _portal(entra.json()).get("/api/v1/portal/pedidos/").status_code == 200


def test_google_con_ficha_del_taller_tambien_pasa_por_aprobacion(recep):
    ficha = crear_cliente("Rosa del Taller", correo="rosa@gmail.test")
    assert _google("ROSA@gmail.test").status_code == 202
    ficha.refresh_from_db()
    assert ficha.usuario is None
    cuenta = Usuario.objects.get(email="rosa@gmail.test")
    assert _aprobar(recep, cuenta.solicitud_cuenta).status_code == 200
    ficha.refresh_from_db()
    assert ficha.usuario == cuenta
    assert _google("rosa@gmail.test").status_code == 200


@pytest.mark.parametrize("rol", ["administradora", "recepcionista", "costurera"])
def test_google_es_solo_para_clientes(rol):
    crear_usuario(f"{rol}@personal.test", rol)
    respuesta = _google(f"{rol}@personal.test")
    assert respuesta.status_code == 403
    assert "solo para clientes" in respuesta.json()["detalle"]
    assert not SolicitudCuenta.objects.exists()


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


def test_google_sin_configuracion_503(settings):
    settings.GOOGLE_OAUTH_CLIENT_ID = ""
    respuesta = ClientSeguro().post(GOOGLE, {"credential": "t"}, format="json")
    assert respuesta.status_code == 503
