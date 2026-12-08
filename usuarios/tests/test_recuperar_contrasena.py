"""
Pruebas de la recuperación de contraseña de la administradora (enlace por
correo con Resend) y del restablecimiento que hace la administradora a
recepcionistas y costureras. Datos ficticios (AGENTS.md §10.1).
"""

from unittest import mock
from urllib.parse import parse_qs, urlparse

import pytest
from django.test import override_settings
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken

from usuarios import correo, services
from usuarios.models import ROL_ADMINISTRADORA, ROL_COSTURERA, Usuario

from .conftest import PASSWORD_TEST, crear_usuario, login_tokens

NUEVA = "Hilo_Nuevo_2026x"
URL_SOLICITAR = "/api/v1/auth/recuperar-contrasena/"
URL_RESTABLECER = "/api/v1/auth/restablecer-contrasena/"


def _headers(tokens):
    return {"HTTP_AUTHORIZATION": f"Bearer {tokens['access']}"}


@pytest.fixture
def envios():
    with mock.patch.object(correo, "enviar_correo", return_value=True) as falso:
        yield falso


def _enlace(envios):
    _, _, _, texto = envios.call_args.args
    linea = next(lin for lin in texto.splitlines() if lin.startswith("http"))
    parametros = parse_qs(urlparse(linea).query)
    return parametros["uid"][0], parametros["token"][0]


@pytest.fixture
def costurera():
    return crear_usuario(
        "cost@fran-costuras.com", nombre="Costurera", rol=ROL_COSTURERA
    )


# --- Solicitud del enlace ---------------------------------------------------


@pytest.mark.django_db
class TestSolicitarRecuperacion:
    def test_administradora_recibe_enlace(self, client, usuario_admin, envios):
        respuesta = client.post(
            URL_SOLICITAR, {"email": "ADMIN@fran-costuras.com"}, format="json"
        )
        assert respuesta.status_code == 202
        assert envios.call_count == 1
        destinatario, asunto, html, texto = envios.call_args.args
        assert destinatario == usuario_admin.email
        assert "Restablece" in asunto
        assert PASSWORD_TEST not in html and PASSWORD_TEST not in texto
        assert "/restablecer-contrasena?uid=" in texto

    @pytest.mark.parametrize(
        "email", ["nadie@fran-costuras.com", "rec@fran-costuras.com"]
    )
    def test_misma_respuesta_si_no_existe_o_no_es_admin(
        self, client, usuario_admin, usuario_recepcionista, envios, email
    ):
        respuesta_admin = client.post(
            URL_SOLICITAR, {"email": usuario_admin.email}, format="json"
        )
        respuesta = client.post(URL_SOLICITAR, {"email": email}, format="json")
        assert respuesta.status_code == 202
        assert respuesta.json() == respuesta_admin.json()
        assert envios.call_count == 1  # solo el de la administradora

    def test_desde_el_portal_solo_se_envia_a_clientes(
        self, client, usuario_admin, envios
    ):
        """Pedido de Arelis (08/12/2026): el portal solo envía a clientes."""
        cliente = crear_usuario("cli@correo.test", nombre="Cliente", rol="cliente")
        respuesta_admin = client.post(
            URL_SOLICITAR,
            {"email": usuario_admin.email, "portal": True},
            format="json",
        )
        assert respuesta_admin.status_code == 202
        assert envios.call_count == 0
        respuesta = client.post(
            URL_SOLICITAR, {"email": cliente.email, "portal": True}, format="json"
        )
        assert respuesta.status_code == 202
        assert respuesta.json() == respuesta_admin.json()
        assert envios.call_count == 1
        assert envios.call_args.args[0] == cliente.email

    def test_administradora_inactiva_no_recibe(self, client, envios):
        crear_usuario("baja@fran-costuras.com", rol=ROL_ADMINISTRADORA, activo=False)
        respuesta = client.post(
            URL_SOLICITAR, {"email": "baja@fran-costuras.com"}, format="json"
        )
        assert respuesta.status_code == 202
        envios.assert_not_called()

    def test_correo_invalido_400(self, client, envios):
        respuesta = client.post(URL_SOLICITAR, {"email": "no-es-correo"}, format="json")
        assert respuesta.status_code == 400
        envios.assert_not_called()

    def test_limite_por_correo_429(self, client, usuario_admin, envios):
        for _ in range(3):
            client.post(URL_SOLICITAR, {"email": usuario_admin.email}, format="json")
        respuesta = client.post(
            URL_SOLICITAR, {"email": usuario_admin.email}, format="json"
        )
        assert respuesta.status_code == 429
        assert envios.call_count == 3


# --- Uso del enlace -----------------------------------------------------------


@pytest.mark.django_db
class TestRestablecerConEnlace:
    def _pedir(self, client, usuario, envios):
        client.post(URL_SOLICITAR, {"email": usuario.email}, format="json")
        return _enlace(envios)

    def test_cambia_contrasena_y_cierra_sesiones(self, client, usuario_admin, envios):
        tokens = login_tokens(client, usuario_admin)
        uid, token = self._pedir(client, usuario_admin, envios)
        respuesta = client.post(
            URL_RESTABLECER,
            {"uid": uid, "token": token, "nueva_contrasena": NUEVA},
            format="json",
        )
        assert respuesta.status_code == 200
        usuario_admin.refresh_from_db()
        assert usuario_admin.check_password(NUEVA)
        assert usuario_admin.debe_cambiar_contraseña is False
        assert BlacklistedToken.objects.filter(token__user=usuario_admin).exists()
        refresco = client.post(
            "/api/v1/auth/refresh/", {"refresh": tokens["refresh"]}, format="json"
        )
        assert refresco.status_code == 401
        login_tokens(client, usuario_admin, password=NUEVA)

    def test_enlace_de_un_solo_uso(self, client, usuario_admin, envios):
        uid, token = self._pedir(client, usuario_admin, envios)
        datos = {"uid": uid, "token": token, "nueva_contrasena": NUEVA}
        assert client.post(URL_RESTABLECER, datos, format="json").status_code == 200
        datos["nueva_contrasena"] = "Otra_Clave_2026x"
        segunda = client.post(URL_RESTABLECER, datos, format="json")
        assert segunda.status_code == 400
        assert segunda.json()["error"] == "enlace_invalido"

    def test_enlace_vencido(self, client, usuario_admin, envios):
        uid, token = self._pedir(client, usuario_admin, envios)
        with override_settings(PASSWORD_RESET_TIMEOUT=-1):
            respuesta = client.post(
                URL_RESTABLECER,
                {"uid": uid, "token": token, "nueva_contrasena": NUEVA},
                format="json",
            )
        assert respuesta.status_code == 400
        assert respuesta.json()["error"] == "enlace_invalido"

    @pytest.mark.parametrize(
        "uid,token", [("xx", "abc"), ("MQ", "token-falso"), ("", "")]
    )
    def test_enlace_alterado(self, client, usuario_admin, uid, token):
        respuesta = client.post(
            URL_RESTABLECER,
            {"uid": uid or "x", "token": token or "x", "nueva_contrasena": NUEVA},
            format="json",
        )
        assert respuesta.status_code == 400
        assert respuesta.json()["error"] == "enlace_invalido"

    def test_contrasena_debil(self, client, usuario_admin, envios):
        uid, token = self._pedir(client, usuario_admin, envios)
        respuesta = client.post(
            URL_RESTABLECER,
            {"uid": uid, "token": token, "nueva_contrasena": "corta"},
            format="json",
        )
        assert respuesta.status_code == 400
        assert respuesta.json()["error"] == "datos_invalidos"
        usuario_admin.refresh_from_db()
        assert usuario_admin.check_password(PASSWORD_TEST)

    def test_token_de_otra_rol_no_sirve(self, client, usuario_recepcionista):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode

        uid = urlsafe_base64_encode(force_bytes(usuario_recepcionista.pk))
        token = default_token_generator.make_token(usuario_recepcionista)
        respuesta = client.post(
            URL_RESTABLECER,
            {"uid": uid, "token": token, "nueva_contrasena": NUEVA},
            format="json",
        )
        assert respuesta.status_code == 400


# --- Restablecimiento por la administradora ---------------------------------


@pytest.mark.django_db
class TestRestablecerPorAdministradora:
    def _url(self, usuario):
        return f"/api/v1/usuarios/{usuario.pk}/restablecer-contrasena/"

    def test_admin_restablece_costurera(self, client, tokens_admin, costurera):
        tokens_costurera = login_tokens(client, costurera)
        respuesta = client.post(
            self._url(costurera),
            {"password_temporal": NUEVA},
            format="json",
            **_headers(tokens_admin),
        )
        assert respuesta.status_code == 200
        datos = respuesta.json()
        assert datos["debe_cambiar_contraseña"] is True
        assert "password" not in datos and "password_temporal" not in datos
        costurera.refresh_from_db()
        assert costurera.check_password(NUEVA)
        refresco = client.post(
            "/api/v1/auth/refresh/",
            {"refresh": tokens_costurera["refresh"]},
            format="json",
        )
        assert refresco.status_code == 401

    def test_admin_restablece_recepcionista(
        self, client, tokens_admin, usuario_recepcionista
    ):
        respuesta = client.post(
            self._url(usuario_recepcionista),
            {"password_temporal": NUEVA},
            format="json",
            **_headers(tokens_admin),
        )
        assert respuesta.status_code == 200

    def test_no_a_otra_administradora_ni_a_si_misma(
        self, client, usuario_admin, tokens_admin
    ):
        otra = crear_usuario("otra@fran-costuras.com", rol=ROL_ADMINISTRADORA)
        for objetivo in (otra, usuario_admin):
            respuesta = client.post(
                self._url(objetivo),
                {"password_temporal": NUEVA},
                format="json",
                **_headers(tokens_admin),
            )
            assert respuesta.status_code == 403
            assert respuesta.json()["error"] == "restablecimiento_no_permitido"

    def test_recepcionista_no_puede(self, client, tokens_recepcionista, costurera):
        respuesta = client.post(
            self._url(costurera),
            {"password_temporal": NUEVA},
            format="json",
            **_headers(tokens_recepcionista),
        )
        assert respuesta.status_code == 403
        costurera.refresh_from_db()
        assert costurera.check_password(PASSWORD_TEST)

    def test_sin_token_401(self, client, costurera):
        respuesta = client.post(
            self._url(costurera), {"password_temporal": NUEVA}, format="json"
        )
        assert respuesta.status_code == 401

    def test_contrasena_debil_400(self, client, tokens_admin, costurera):
        respuesta = client.post(
            self._url(costurera),
            {"password_temporal": "123"},
            format="json",
            **_headers(tokens_admin),
        )
        assert respuesta.status_code == 400

    def test_usuario_inexistente_404(self, client, tokens_admin):
        respuesta = client.post(
            "/api/v1/usuarios/9999/restablecer-contrasena/",
            {"password_temporal": NUEVA},
            format="json",
            **_headers(tokens_admin),
        )
        assert respuesta.status_code == 404

    def test_servicio_rechaza_actor_no_admin(self, costurera, usuario_recepcionista):
        with pytest.raises(services.RestablecimientoNoPermitido):
            services.restablecer_contrasena_por_administradora(
                costurera, NUEVA, actor=usuario_recepcionista
            )


# --- Envío con Resend ---------------------------------------------------------


class TestEnviarCorreo:
    @override_settings(RESEND_API_KEY="")
    def test_sin_clave_no_envia(self):
        with mock.patch("urllib.request.urlopen") as abrir:
            assert correo.enviar_correo("a@b.com", "x", "<p>x</p>", "x") is False
        abrir.assert_not_called()

    @override_settings(
        RESEND_API_KEY="re_prueba_ficticia", CORREO_REMITENTE="FC <no@ejemplo.com>"
    )
    def test_envia_a_resend(self):
        respuesta = mock.MagicMock(status=200)
        respuesta.__enter__.return_value = respuesta
        with mock.patch("urllib.request.urlopen", return_value=respuesta) as abrir:
            assert correo.enviar_correo("a@b.com", "x", "<p>x</p>", "x") is True
        solicitud = abrir.call_args.args[0]
        assert solicitud.full_url == correo.URL_RESEND
        assert solicitud.get_header("Authorization") == "Bearer re_prueba_ficticia"

    @override_settings(RESEND_API_KEY="re_prueba_ficticia")
    def test_error_de_red_no_lanza(self):
        import urllib.error

        with mock.patch(
            "urllib.request.urlopen", side_effect=urllib.error.URLError("sin red")
        ):
            assert correo.enviar_correo("a@b.com", "x", "<p>x</p>", "x") is False


def test_usuario_model_tiene_last_login():
    # El token de Django depende de password y last_login: un solo uso.
    assert hasattr(Usuario, "last_login")
