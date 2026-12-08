"""Portal del cliente (pedido de la cliente, 07/12/2026).

Prioridad de estas pruebas: un cliente NUNCA ve datos de otro cliente ni
puede usar rutas del personal del taller. Datos ficticios (AGENTS.md §10.1).
"""

import re
from decimal import Decimal
from unittest import mock

import pytest
from django.contrib.auth.tokens import default_token_generator
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import URLPattern, URLResolver, get_resolver
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework_simplejwt.tokens import RefreshToken

from clientes.models import Medida
from flujo import services as flujo_services
from pagos.models import Pago
from pedidos.models import FotoPedido, Pedido, ServicioPedido
from pedidos.tests.fabricas import (
    crear_catalogo,
    crear_cliente,
    crear_pedido,
    crear_usuario,
)
from portal import services
from portal.models import FotoSolicitud, RespuestaCotizacion, SolicitudCliente
from servicios.models import Servicio
from usuarios.models import Usuario
from usuarios.tests.conftest import ClientSeguro

pytestmark = pytest.mark.django_db

JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
CORREO = "usuarios.correo.enviar_correo"


def _api(usuario=None):
    cliente = ClientSeguro()
    if usuario is not None:
        token = RefreshToken.for_user(usuario).access_token
        cliente.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return cliente


def _cuenta_cliente(email):
    return crear_usuario(email, "cliente")


@pytest.fixture
def datos():
    catalogo = crear_catalogo()
    admin = crear_usuario("admin-portal@fran-costuras.test", "administradora")
    recep = crear_usuario("recep-portal@fran-costuras.test", "recepcionista")
    costurera = crear_usuario("cost-portal@fran-costuras.test", "costurera")

    cuenta_a = _cuenta_cliente("ana.ficticia@correo.test")
    cuenta_b = _cuenta_cliente("berta.ficticia@correo.test")
    ana = crear_cliente(
        "Ana Ficticia", correo="ana.ficticia@correo.test", usuario=cuenta_a
    )
    berta = crear_cliente(
        "Berta Ficticia", correo="berta.ficticia@correo.test", usuario=cuenta_b
    )

    servicio = Servicio.objects.create(
        codigo="ARR-001",
        nombre="Basta de pantalón",
        categoria="Arreglos",
        unidad="prenda",
        tarifa_base=Decimal("5.00"),
        activo=True,
        creado_por=admin,
    )
    Servicio.objects.create(
        codigo="MUJ-001",
        nombre="Vestido de fiesta",
        categoria="Mujer",
        unidad="prenda",
        tarifa_base=Decimal("60.00"),
        requiere_valoracion=True,
        activo=True,
        creado_por=admin,
    )
    Servicio.objects.create(
        codigo="INA-001",
        nombre="Servicio inactivo",
        categoria="Otros",
        unidad="prenda",
        tarifa_base=Decimal("9.00"),
        activo=False,
        creado_por=admin,
    )

    def pedido_con_todo(codigo, cliente):
        pedido = crear_pedido(codigo, cliente, catalogo["blusa"], costurera=costurera)
        ServicioPedido.objects.create(
            pedido=pedido,
            servicio=servicio,
            cantidad=2,
            precio_unitario=Decimal("5.00"),
            registrado_por=recep,
        )
        FotoPedido.objects.create(
            pedido=pedido,
            imagen=JPG,
            imagen_tipo="image/jpeg",
            estado_pedido=Pedido.EN_PROCESO,
            subida_por=costurera,
        )
        Medida.objects.create(
            cliente=cliente,
            categoria=catalogo["mujer"],
            prenda=catalogo["blusa"],
            valores_cm={"contorno_busto": 90.5},
            tomada_por=costurera,
        )
        return pedido

    pedido_a = pedido_con_todo("FC-0001", ana)
    pedido_b = pedido_con_todo("FC-0002", berta)
    for pedido in (pedido_a, pedido_b):
        pedido.total = Decimal("10.00")
        pedido.total_cerrado_en = timezone.now()
        pedido.total_cerrado_por = recep
        pedido.save()
    pago_b = Pago.objects.create(
        pedido=pedido_b, monto=Decimal("4.00"), registrado_por=recep
    )
    pago_a = Pago.objects.create(
        pedido=pedido_a, monto=Decimal("3.00"), registrado_por=recep
    )
    Pago.objects.create(
        pedido=pedido_a,
        monto=Decimal("2.00"),
        registrado_por=recep,
        anulado=True,
        anulado_por=admin,
    )
    solicitud_b = SolicitudCliente.objects.create(
        cliente=berta,
        tipo=SolicitudCliente.CITA,
        descripcion="Cita para medir",
    )
    FotoSolicitud.objects.create(
        solicitud=solicitud_b, imagen=JPG, imagen_tipo="image/jpeg"
    )
    return {
        **catalogo,
        "admin": admin,
        "recep": recep,
        "costurera": costurera,
        "cuenta_a": cuenta_a,
        "cuenta_b": cuenta_b,
        "ana": ana,
        "berta": berta,
        "pedido_a": pedido_a,
        "pedido_b": pedido_b,
        "pago_a": pago_a,
        "pago_b": pago_b,
        "solicitud_b": solicitud_b,
        "servicio": servicio,
    }


# --- Aislamiento entre clientes ---------------------------------------------


def test_cliente_solo_lista_sus_pedidos(datos):
    respuesta = _api(datos["cuenta_a"]).get("/api/v1/portal/pedidos/")
    assert respuesta.status_code == 200
    codigos = [p["codigo"] for p in respuesta.json()["results"]]
    assert codigos == ["FC-0001"]


@pytest.mark.parametrize(
    "ruta",
    [
        "/api/v1/portal/pedidos/FC-0002/",
        "/api/v1/portal/pedidos/fc-0002/",
        "/api/v1/portal/pedidos/FC-0002/fotos/",
        "/api/v1/portal/pedidos/FC-0002/cotizacion/",
        "/api/v1/portal/pedidos/FC-0002/pagos/",
    ],
)
def test_cliente_no_ve_pedido_ajeno(datos, ruta):
    respuesta = _api(datos["cuenta_a"]).get(ruta)
    assert respuesta.status_code == 404
    assert "Berta" not in respuesta.content.decode()


def test_cliente_no_ve_foto_ni_comprobante_ajeno(datos):
    api = _api(datos["cuenta_a"])
    foto_b = FotoPedido.objects.get(pedido=datos["pedido_b"])
    assert (
        api.get(f"/api/v1/portal/pedidos/FC-0002/fotos/{foto_b.id}/").status_code == 404
    )
    # La foto de B pedida a través del pedido propio tampoco aparece.
    assert (
        api.get(f"/api/v1/portal/pedidos/FC-0001/fotos/{foto_b.id}/").status_code == 404
    )
    pago_b = datos["pago_b"].id
    assert (
        api.get(
            f"/api/v1/portal/pedidos/FC-0002/pagos/{pago_b}/comprobante/"
        ).status_code
        == 404
    )
    assert (
        api.get(
            f"/api/v1/portal/pedidos/FC-0001/pagos/{pago_b}/comprobante/"
        ).status_code
        == 404
    )


def test_cliente_no_responde_cotizacion_ajena(datos):
    respuesta = _api(datos["cuenta_a"]).post(
        "/api/v1/portal/pedidos/FC-0002/cotizacion/respuesta/",
        {"decision": "ACEPTADA"},
        format="json",
    )
    assert respuesta.status_code == 404
    assert not RespuestaCotizacion.objects.exists()


def test_cliente_solo_ve_sus_medidas_y_solicitudes(datos):
    api = _api(datos["cuenta_a"])
    medidas = api.get("/api/v1/portal/medidas/").json()
    assert len(medidas) == 1
    assert medidas[0]["valores"] == [
        {"codigo": "contorno_busto", "nombre": "Contorno de busto", "valor_cm": 90.5}
    ]
    assert "tomada_por" not in medidas[0]
    assert api.get("/api/v1/portal/solicitudes/").json()["results"] == []
    foto = f"/api/v1/portal/solicitudes/{datos['solicitud_b'].id}/foto/"
    foto_b = FotoSolicitud.objects.get(solicitud=datos["solicitud_b"])
    assert (
        api.get(
            f"/api/v1/portal/solicitudes/{datos['solicitud_b'].id}/fotos/{foto_b.id}/"
        ).status_code
        == 404
    )
    assert api.get(foto).status_code == 404


def test_perfil_es_el_del_cliente_de_la_cuenta(datos):
    datos_perfil = _api(datos["cuenta_b"]).get("/api/v1/portal/perfil/").json()
    assert datos_perfil["nombre"] == "Berta Ficticia"


def test_cuenta_cliente_sin_ficha_no_ve_nada(datos):
    huerfana = _cuenta_cliente("sin.ficha@correo.test")
    respuesta = _api(huerfana).get("/api/v1/portal/pedidos/")
    assert respuesta.status_code == 403


# --- El cliente no usa rutas del personal ------------------------------------


def _rutas_api(patrones=None, prefijo=""):
    for patron in patrones if patrones is not None else get_resolver().url_patterns:
        if isinstance(patron, URLResolver):
            yield from _rutas_api(patron.url_patterns, prefijo + str(patron.pattern))
        elif isinstance(patron, URLPattern):
            yield prefijo + str(patron.pattern)


def _concreta(ruta: str) -> str:
    ruta = re.sub(r"<int:[^>]+>", "1", ruta)
    ruta = re.sub(r"<(str:)?[^>]+>", "FC-0001", ruta)
    return "/" + ruta.lstrip("^").rstrip("$")


RUTAS_PERSONAL = sorted(
    {
        _concreta(r)
        for r in _rutas_api()
        if r.startswith("api/v1/")
        and not r.startswith(("api/v1/portal/", "api/v1/auth/"))
    }
)


def test_hay_rutas_del_personal_para_probar():
    assert len(RUTAS_PERSONAL) > 30
    assert "/api/v1/pedidos/" in RUTAS_PERSONAL
    assert "/api/v1/clientes/" in RUTAS_PERSONAL


@pytest.mark.parametrize("ruta", RUTAS_PERSONAL)
def test_cliente_recibe_403_en_toda_ruta_del_personal(datos, ruta):
    api = _api(datos["cuenta_a"])
    for metodo in (api.get, api.post, api.patch, api.delete):
        respuesta = metodo(ruta, {}, format="json")
        assert respuesta.status_code == 403, (ruta, metodo.__name__)
        assert "Ficticia" not in respuesta.content.decode()


@pytest.mark.parametrize("rol", ["administradora", "recepcionista", "costurera"])
def test_personal_no_usa_rutas_del_portal(datos, rol):
    usuario = datos[{"administradora": "admin", "recepcionista": "recep"}.get(rol, rol)]
    api = _api(usuario)
    assert api.get("/api/v1/portal/pedidos/").status_code == 403
    assert api.get("/api/v1/portal/pedidos/FC-0001/pagos/").status_code == 403


def test_portal_exige_token():
    for ruta in ("/api/v1/portal/pedidos/", "/api/v1/portal/medidas/"):
        assert _api().get(ruta).status_code == 401


def test_usuarios_no_lista_ni_crea_cuentas_de_cliente(datos):
    api = _api(datos["admin"])
    correos = [u["email"] for u in api.get("/api/v1/usuarios/").json()["results"]]
    assert "ana.ficticia@correo.test" not in correos
    respuesta = api.post(
        "/api/v1/usuarios/",
        {
            "nombre": "X",
            "email": "x@correo.test",
            "rol": "cliente",
            "password": "Clave-Segura-2026",
        },
        format="json",
    )
    assert respuesta.status_code == 400


# --- Pedidos, fotos, cotización y pagos -------------------------------------


def _en_proceso(pedido):
    pedido.estado = Pedido.EN_PROCESO
    pedido.save(update_fields=["estado"])


def test_detalle_con_historial_sin_nombres_del_personal(datos):
    _en_proceso(datos["pedido_a"])
    with mock.patch(CORREO, return_value=True):
        flujo_services.cambiar_estado("FC-0001", datos["costurera"], confirmar=True)
    detalle = _api(datos["cuenta_a"]).get("/api/v1/portal/pedidos/FC-0001/").json()
    assert detalle["estado"] == "TERMINADO"
    assert detalle["historial"][0]["estado_nuevo"] == "TERMINADO"
    assert "usuario" not in detalle["historial"][0]
    assert "costurera" not in detalle and "nota_interna" not in detalle
    assert "total" not in detalle
    assert len(detalle["fotos"]) == 1


def test_cliente_ve_foto_de_su_pedido(datos):
    foto = FotoPedido.objects.get(pedido=datos["pedido_a"])
    datos_foto = (
        _api(datos["cuenta_a"])
        .get(f"/api/v1/portal/pedidos/FC-0001/fotos/{foto.id}/")
        .json()
    )
    assert datos_foto["imagen"].startswith("data:image/jpeg;base64,")


def test_cotizacion_abierta_no_se_puede_responder(datos):
    pedido = datos["pedido_a"]
    pedido.total_cerrado_en = None
    pedido.save()
    api = _api(datos["cuenta_a"])
    cot = api.get("/api/v1/portal/pedidos/FC-0001/cotizacion/").json()
    assert cot["cerrada"] is False and cot["puede_responder"] is False
    assert Decimal(cot["total"]) == Decimal("10.00")
    respuesta = api.post(
        "/api/v1/portal/pedidos/FC-0001/cotizacion/respuesta/",
        {"decision": "ACEPTADA"},
        format="json",
    )
    assert respuesta.status_code == 409


def test_cliente_acepta_cotizacion_una_sola_vez(datos):
    api = _api(datos["cuenta_a"])
    ruta = "/api/v1/portal/pedidos/FC-0001/cotizacion/respuesta/"
    respuesta = api.post(
        ruta, {"decision": "ACEPTADA", "comentario": "Perfecto"}, format="json"
    )
    assert respuesta.status_code == 201
    assert respuesta.json()["respuesta"]["decision"] == "ACEPTADA"
    assert respuesta.json()["puede_responder"] is False
    assert api.post(ruta, {"decision": "RECHAZADA"}, format="json").status_code == 409
    assert api.post(ruta, {"decision": "QUIZAS"}, format="json").status_code == 400
    personal = _api(datos["recep"]).get("/api/v1/pedidos/FC-0001/respuesta-cotizacion/")
    assert personal.json()["decision"] == "ACEPTADA"
    assert (
        _api(datos["recep"])
        .get("/api/v1/pedidos/FC-0002/respuesta-cotizacion/")
        .status_code
        == 204
    )
    assert (
        _api(datos["costurera"])
        .get("/api/v1/pedidos/FC-0001/respuesta-cotizacion/")
        .status_code
        == 403
    )


def test_estado_de_cuenta_sin_abonos_anulados_ni_anticipo_inventado(datos):
    cuenta = _api(datos["cuenta_a"]).get("/api/v1/portal/pedidos/FC-0001/pagos/").json()
    assert Decimal(cuenta["total"]) == Decimal("10.00")
    assert Decimal(cuenta["pagado"]) == Decimal("3.00")
    assert Decimal(cuenta["saldo"]) == Decimal("7.00")
    assert cuenta["anticipo_definido"] is False
    assert [Decimal(a["monto"]) for a in cuenta["abonos"]] == [Decimal("3.00")]
    assert "registrado_por" not in cuenta["abonos"][0]


def test_estado_de_cuenta_con_total_abierto(datos):
    pedido = datos["pedido_a"]
    pedido.total_cerrado_en = None
    pedido.save()
    cuenta = _api(datos["cuenta_a"]).get("/api/v1/portal/pedidos/FC-0001/pagos/").json()
    assert cuenta["total"] is None and cuenta["saldo"] is None


def test_comprobante_de_abono(datos):
    pago = datos["pago_a"]
    comp = (
        _api(datos["cuenta_a"])
        .get(f"/api/v1/portal/pedidos/FC-0001/pagos/{pago.id}/comprobante/")
        .json()
    )
    assert comp["numero"] == f"FC-0001-{pago.id:05d}"
    assert comp["cliente"] == "Ana Ficticia"
    assert Decimal(comp["saldo_despues"]) == Decimal("7.00")


def test_catalogo_referencial_solo_activos(datos):
    servicios = _api(datos["cuenta_a"]).get("/api/v1/portal/servicios/").json()
    nombres = {s["nombre"]: s for s in servicios["results"]}
    assert set(nombres) == {"Basta de pantalón", "Vestido de fiesta"}
    assert nombres["Vestido de fiesta"]["requiere_valoracion"] is True


# --- Solicitudes ------------------------------------------------------------


def test_cliente_crea_solicitud_con_foto_y_recepcion_la_aprueba(datos):
    api = _api(datos["cuenta_a"])
    respuesta = api.post(
        "/api/v1/portal/solicitudes/",
        {
            "tipo": "NUEVO_PEDIDO",
            "descripcion": "Quiero un vestido como el de la foto",
            "foto": SimpleUploadedFile("ref.jpg", JPG, content_type="image/jpeg"),
        },
        format="multipart",
    )
    assert respuesta.status_code == 201, respuesta.json()
    solicitud_id = respuesta.json()["id"]
    assert respuesta.json()["tiene_foto"] is True
    assert (
        api.get(f"/api/v1/portal/solicitudes/{solicitud_id}/foto/").status_code == 200
    )

    recep = _api(datos["recep"])
    pendientes = recep.get("/api/v1/solicitudes-cliente/?estado=PENDIENTE").json()
    assert {s["cliente_nombre"] for s in pendientes["results"]} == {
        "Ana Ficticia",
        "Berta Ficticia",
    }
    assert (
        recep.get(f"/api/v1/solicitudes-cliente/{solicitud_id}/foto/").status_code
        == 200
    )
    ruta = f"/api/v1/solicitudes-cliente/{solicitud_id}/revisar/"
    revisada = recep.post(
        ruta,
        {"decision": "APROBADA", "respuesta": "Te esperamos el lunes"},
        format="json",
    )
    assert revisada.status_code == 200
    assert revisada.json()["estado"] == "APROBADA"
    assert recep.post(ruta, {"decision": "RECHAZADA"}, format="json").status_code == 409
    mia = api.get("/api/v1/portal/solicitudes/").json()["results"][0]
    assert mia["respuesta"] == "Te esperamos el lunes"
    assert "revisada_por" not in mia


def test_solicitud_rechaza_foto_que_no_es_imagen(datos):
    respuesta = _api(datos["cuenta_a"]).post(
        "/api/v1/portal/solicitudes/",
        {
            "tipo": "CITA",
            "descripcion": "Cita",
            "foto": SimpleUploadedFile("x.txt", b"hola", content_type="text/plain"),
        },
        format="multipart",
    )
    assert respuesta.status_code == 400


def test_costurera_no_revisa_solicitudes(datos):
    api = _api(datos["costurera"])
    assert api.get("/api/v1/solicitudes-cliente/").status_code == 403
    ruta = f"/api/v1/solicitudes-cliente/{datos['solicitud_b'].id}/revisar/"
    assert api.post(ruta, {"decision": "APROBADA"}, format="json").status_code == 403


# --- Acceso al portal, invitación y recuperación ----------------------------


def test_recepcion_da_acceso_y_el_cliente_crea_su_contrasena(datos):
    nueva = crear_cliente("Carla Ficticia", correo="carla.ficticia@correo.test")
    with mock.patch(CORREO, return_value=True) as enviar:
        respuesta = _api(datos["recep"]).post(
            f"/api/v1/clientes/{nueva.id}/acceso-portal/"
        )
    assert respuesta.status_code == 200
    assert respuesta.json() == {
        "tiene_acceso": True,
        "correo": "carla.ficticia@correo.test",
        "contrasena_creada": False,
        "correo_enviado": True,
    }
    nueva.refresh_from_db()
    cuenta = nueva.usuario
    assert cuenta.rol == "cliente" and not cuenta.has_usable_password()
    texto = enviar.call_args.args[3]
    assert "/portal/restablecer-contrasena?" in texto

    uid = urlsafe_base64_encode(force_bytes(cuenta.pk))
    token = default_token_generator.make_token(cuenta)
    restablecer = ClientSeguro().post(
        "/api/v1/auth/restablecer-contrasena/",
        {"uid": uid, "token": token, "nueva_contrasena": "Aguja-Rosa-2026"},
        format="json",
    )
    assert restablecer.status_code == 200, restablecer.json()
    login = ClientSeguro().post(
        "/api/v1/auth/login/",
        {"email": "carla.ficticia@correo.test", "password": "Aguja-Rosa-2026"},
        format="json",
    )
    assert login.status_code == 200


def test_acceso_portal_reglas(datos):
    sin_correo = crear_cliente("Sin Correo", telefono="0990000099")
    recep = _api(datos["recep"])
    with mock.patch(CORREO, return_value=True):
        assert (
            recep.post(f"/api/v1/clientes/{sin_correo.id}/acceso-portal/").status_code
            == 400
        )
        choca = crear_cliente("Choca", correo="recep-portal@fran-costuras.test")
        assert (
            recep.post(f"/api/v1/clientes/{choca.id}/acceso-portal/").status_code == 409
        )
    assert (
        _api(datos["costurera"])
        .post(f"/api/v1/clientes/{sin_correo.id}/acceso-portal/")
        .status_code
        == 403
    )
    quitar = recep.delete(f"/api/v1/clientes/{datos['ana'].id}/acceso-portal/")
    assert quitar.status_code == 200 and quitar.json()["tiene_acceso"] is False
    datos["cuenta_a"].refresh_from_db()
    assert datos["cuenta_a"].activo is False
    assert _api(datos["cuenta_a"]).get("/api/v1/portal/pedidos/").status_code == 401


def test_cliente_recupera_contrasena_con_enlace_del_portal(datos):
    with mock.patch(CORREO, return_value=True) as enviar:
        respuesta = ClientSeguro().post(
            "/api/v1/auth/recuperar-contrasena/",
            {"email": "ana.ficticia@correo.test"},
            format="json",
        )
    assert respuesta.status_code == 202
    assert "/portal/restablecer-contrasena?" in enviar.call_args.args[3]


def test_cambiar_correo_de_la_ficha_cambia_el_acceso(datos):
    respuesta = _api(datos["recep"]).patch(
        f"/api/v1/clientes/{datos['ana'].id}/",
        {"correo": "ana.nueva@correo.test"},
        format="json",
    )
    assert respuesta.status_code == 200, respuesta.json()
    assert Usuario.objects.get(pk=datos["cuenta_a"].pk).email == "ana.nueva@correo.test"


# --- Avisos por correo ------------------------------------------------------


def test_aviso_de_estado_solo_si_esta_encendido(
    datos, settings, django_capture_on_commit_callbacks
):
    settings.AVISOS_CLIENTE_CORREO = False
    _en_proceso(datos["pedido_b"])
    with (
        mock.patch(CORREO, return_value=True) as enviar,
        django_capture_on_commit_callbacks(execute=True),
    ):
        flujo_services.cambiar_estado("FC-0002", datos["costurera"], True)
    enviar.assert_not_called()

    settings.AVISOS_CLIENTE_CORREO = True
    _en_proceso(datos["pedido_a"])
    with (
        mock.patch(CORREO, return_value=True) as enviar,
        django_capture_on_commit_callbacks(execute=True),
    ):
        flujo_services.cambiar_estado("FC-0001", datos["costurera"], True)
    enviar.assert_called_once()
    destinatario, asunto = enviar.call_args.args[:2]
    assert destinatario == "ana.ficticia@correo.test"
    assert "listo para retirar" in asunto


def test_sin_aviso_si_el_cliente_no_tiene_portal(datos, settings):
    settings.AVISOS_CLIENTE_CORREO = True
    pedido = datos["pedido_a"]
    datos["ana"].usuario = None
    datos["ana"].save()
    with mock.patch(CORREO, return_value=True) as enviar:
        assert services.avisar_cambio_estado(pedido.pk, Pedido.EN_PROCESO) is False
    enviar.assert_not_called()


# --- Solicitud de cotización con imágenes del diseño (08/12/2026) ----------

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24


def _imagen(nombre="diseno.jpg", contenido=JPG, tipo="image/jpeg"):
    return SimpleUploadedFile(nombre, contenido, content_type=tipo)


def test_cliente_pide_cotizacion_con_varias_imagenes_y_recepcion_cotiza(datos):
    api = _api(datos["cuenta_a"])
    respuesta = api.post(
        "/api/v1/portal/solicitudes/",
        {
            "tipo": "COTIZACION",
            "descripcion": "Vestido como el de las fotos, en lila",
            "servicio": datos["servicio"].id,
            "fotos": [_imagen(), _imagen("atras.png", PNG, "image/png")],
        },
        format="multipart",
    )
    assert respuesta.status_code == 201, respuesta.json()
    creada = respuesta.json()
    assert creada["tipo"] == "COTIZACION" and creada["estado"] == "PENDIENTE"
    assert len(creada["fotos"]) == 2 and creada["tiene_foto"] is True
    assert creada["servicio_nombre"] == "Basta de pantalón"
    assert creada["monto_cotizado"] is None
    segunda = creada["fotos"][1]["id"]
    ruta_foto = f"/api/v1/portal/solicitudes/{creada['id']}/fotos/{segunda}/"
    assert api.get(ruta_foto).json()["imagen"].startswith("data:image/png")
    # Otra clienta no ve las imágenes del diseño.
    assert _api(datos["cuenta_b"]).get(ruta_foto).status_code == 404

    recep = _api(datos["recep"])
    lista = recep.get("/api/v1/solicitudes-cliente/?tipo=COTIZACION").json()
    assert [s["id"] for s in lista["results"]] == [creada["id"]]
    assert (
        recep.get(
            f"/api/v1/solicitudes-cliente/{creada['id']}/fotos/{segunda}/"
        ).status_code
        == 200
    )
    revisada = recep.post(
        f"/api/v1/solicitudes-cliente/{creada['id']}/revisar/",
        {
            "decision": "APROBADA",
            "respuesta": "Incluye forro",
            "monto_cotizado": "85.50",
        },
        format="json",
    )
    assert revisada.status_code == 200, revisada.json()
    mia = api.get("/api/v1/portal/solicitudes/").json()["results"][0]
    assert mia["estado"] == "APROBADA"
    assert Decimal(mia["monto_cotizado"]) == Decimal("85.50")


def test_cotizacion_exige_imagen_y_limita_cantidad(datos):
    api = _api(datos["cuenta_a"])
    sin_imagen = api.post(
        "/api/v1/portal/solicitudes/",
        {"tipo": "COTIZACION", "descripcion": "Un vestido"},
        format="multipart",
    )
    assert sin_imagen.status_code == 400
    demasiadas = api.post(
        "/api/v1/portal/solicitudes/",
        {
            "tipo": "COTIZACION",
            "descripcion": "Un vestido",
            "fotos": [_imagen(f"{i}.jpg") for i in range(6)],
        },
        format="multipart",
    )
    assert demasiadas.status_code == 400
    assert not SolicitudCliente.objects.filter(tipo="COTIZACION").exists()


def test_cotizacion_rechaza_servicio_inactivo(datos):
    inactivo = Servicio.objects.get(codigo="INA-001")
    respuesta = _api(datos["cuenta_a"]).post(
        "/api/v1/portal/solicitudes/",
        {
            "tipo": "COTIZACION",
            "descripcion": "Algo",
            "servicio": inactivo.id,
            "fotos": [_imagen()],
        },
        format="multipart",
    )
    assert respuesta.status_code == 400


@pytest.mark.parametrize("monto", ["0", "-5", "abc", "1.234"])
def test_monto_cotizado_invalido(datos, monto):
    solicitud = SolicitudCliente.objects.create(
        cliente=datos["ana"], tipo="COTIZACION", descripcion="Vestido"
    )
    respuesta = _api(datos["recep"]).post(
        f"/api/v1/solicitudes-cliente/{solicitud.id}/revisar/",
        {"decision": "APROBADA", "monto_cotizado": monto},
        format="json",
    )
    assert respuesta.status_code == 400


def test_monto_solo_en_cotizacion_aprobada(datos):
    recep = _api(datos["recep"])
    cita = datos["solicitud_b"]
    assert (
        recep.post(
            f"/api/v1/solicitudes-cliente/{cita.id}/revisar/",
            {"decision": "APROBADA", "monto_cotizado": "10.00"},
            format="json",
        ).status_code
        == 400
    )
    cotizacion = SolicitudCliente.objects.create(
        cliente=datos["ana"], tipo="COTIZACION", descripcion="Vestido"
    )
    assert (
        recep.post(
            f"/api/v1/solicitudes-cliente/{cotizacion.id}/revisar/",
            {"decision": "RECHAZADA", "monto_cotizado": "10.00"},
            format="json",
        ).status_code
        == 400
    )
