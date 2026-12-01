"""Pedido de la cliente del 01/12/2026 (segunda parte).

1. La recepcionista edita más datos del pedido: prenda, clienta y costurera
   mientras siga «Pendiente»; cantidad y detalle de cada prenda cotizada
   mientras el total no esté cerrado.
2. El cliente tiene género opcional (Femenino, Masculino o sin indicar).
"""

from decimal import Decimal

import pytest
from rest_framework_simplejwt.tokens import RefreshToken

from clientes.models import Cliente
from pagos.models import Pago
from pedidos.models import Pedido, ServicioPedido
from pedidos.tests.fabricas import (
    crear_catalogo,
    crear_cliente,
    crear_pedido,
    crear_usuario,
)
from servicios.models import Servicio
from usuarios.tests.conftest import ClientSeguro

pytestmark = pytest.mark.django_db

URL = "/api/v1/pedidos/FC-0001/"


def _api(usuario):
    cliente = ClientSeguro()
    cliente.credentials(
        HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(usuario).access_token}"
    )
    return cliente


@pytest.fixture
def datos():
    catalogo = crear_catalogo()
    cliente = crear_cliente("Clienta Ficticia", telefono="0990000101")
    costurera = crear_usuario("cost-edit@fran-costuras.test", "costurera")
    return {
        "blusa": catalogo["blusa"],
        "camisa": catalogo["camisa"],
        "cliente": cliente,
        "otro_cliente": crear_cliente("Cliente Ficticio Dos", telefono="0990000102"),
        "admin": crear_usuario("admin-edit@fran-costuras.test", "administradora"),
        "recep": crear_usuario("recep-edit@fran-costuras.test", "recepcionista"),
        "costurera": costurera,
        "otra": crear_usuario("otra-edit@fran-costuras.test", "costurera"),
        "pedido": crear_pedido(
            "FC-0001", cliente, catalogo["blusa"], costurera=costurera
        ),
    }


def _patch(usuario, cuerpo):
    return _api(usuario).patch(URL, cuerpo, format="json")


# --- 1. Edición ampliada del pedido -----------------------------------------


def test_recepcion_cambia_prenda_y_categoria(datos):
    respuesta = _patch(datos["recep"], {"prenda": datos["camisa"].pk})
    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert cuerpo["prenda"] == datos["camisa"].pk
    assert cuerpo["categoria_codigo"] == "HOMBRE"


def test_recepcion_cambia_clienta(datos):
    respuesta = _patch(datos["recep"], {"cliente": datos["otro_cliente"].pk})
    assert respuesta.status_code == 200
    assert respuesta.json()["cliente_nombre"] == "Cliente Ficticio Dos"


def test_recepcion_cambia_y_quita_costurera(datos):
    respuesta = _patch(datos["recep"], {"costurera": datos["otra"].pk})
    assert respuesta.status_code == 200
    assert respuesta.json()["costurera"] == datos["otra"].pk
    respuesta = _patch(datos["recep"], {"costurera": None})
    assert respuesta.status_code == 200
    assert respuesta.json()["costurera"] is None


def test_administradora_tambien_edita(datos):
    assert _patch(datos["admin"], {"prenda": datos["camisa"].pk}).status_code == 200


def test_costurera_no_edita_el_pedido(datos):
    respuesta = _patch(datos["costurera"], {"prenda": datos["camisa"].pk})
    assert respuesta.status_code == 403
    datos["pedido"].refresh_from_db()
    assert datos["pedido"].prenda_id == datos["blusa"].pk


@pytest.mark.parametrize(
    "campo", ["prenda", "cliente", "costurera"], ids=["prenda", "cliente", "cost"]
)
def test_en_proceso_no_cambia_prenda_clienta_ni_costurera(datos, campo):
    Pedido.objects.filter(pk=datos["pedido"].pk).update(estado=Pedido.EN_PROCESO)
    valores = {
        "prenda": datos["camisa"].pk,
        "cliente": datos["otro_cliente"].pk,
        "costurera": datos["otra"].pk,
    }
    respuesta = _patch(datos["recep"], {campo: valores[campo]})
    assert respuesta.status_code == 409
    assert respuesta.json()["error"] == "pedido_no_editable"


def test_en_proceso_sigue_aceptando_descripcion(datos):
    Pedido.objects.filter(pk=datos["pedido"].pk).update(estado=Pedido.EN_PROCESO)
    respuesta = _patch(datos["recep"], {"descripcion": "Sin mangas"})
    assert respuesta.status_code == 200
    assert respuesta.json()["descripcion"] == "Sin mangas"


def test_no_cambia_clienta_con_abonos(datos):
    Pago.objects.create(
        pedido=datos["pedido"], monto=Decimal("5.00"), registrado_por=datos["recep"]
    )
    respuesta = _patch(datos["recep"], {"cliente": datos["otro_cliente"].pk})
    assert respuesta.status_code == 409
    datos["pedido"].refresh_from_db()
    assert datos["pedido"].cliente_id == datos["cliente"].pk


def test_misma_clienta_con_abonos_no_es_error(datos):
    Pago.objects.create(
        pedido=datos["pedido"], monto=Decimal("5.00"), registrado_por=datos["recep"]
    )
    respuesta = _patch(
        datos["recep"], {"cliente": datos["cliente"].pk, "descripcion": "Ok"}
    )
    assert respuesta.status_code == 200


@pytest.mark.parametrize(
    "cuerpo",
    [{"prenda": 9999}, {"cliente": 9999}, {"costurera": 9999}],
    ids=["prenda", "cliente", "costurera"],
)
def test_datos_inexistentes_400(datos, cuerpo):
    respuesta = _patch(datos["recep"], cuerpo)
    assert respuesta.status_code == 400
    assert respuesta.json()["error"] == "datos_invalidos"


def test_costurera_debe_estar_activa_y_ser_costurera(datos):
    datos["otra"].activo = False
    datos["otra"].save(update_fields=["activo"])
    assert _patch(datos["recep"], {"costurera": datos["otra"].pk}).status_code == 400
    assert _patch(datos["recep"], {"costurera": datos["recep"].pk}).status_code == 400


def test_edicion_vacia_400(datos):
    assert _patch(datos["recep"], {}).status_code == 400


# --- 1b. Cantidad y detalle de las prendas cotizadas ------------------------


@pytest.fixture
def linea(datos):
    servicio = Servicio.objects.create(
        codigo="basta",
        nombre="Basta",
        categoria="Arreglos",
        unidad="prenda",
        tarifa_base=Decimal("5.00"),
        creado_por=datos["admin"],
    )
    return ServicioPedido.objects.create(
        pedido=datos["pedido"],
        servicio=servicio,
        cantidad=1,
        precio_unitario=Decimal("5.00"),
        registrado_por=datos["recep"],
    )


def test_recepcion_cambia_cantidad_y_detalle(datos, linea):
    respuesta = _api(datos["recep"]).patch(
        f"{URL}servicios/{linea.pk}/",
        {"cantidad": 3, "detalle": "  Pantalón azul "},
        format="json",
    )
    assert respuesta.status_code == 200
    assert respuesta.json()["cantidad"] == 3
    assert respuesta.json()["detalle"] == "Pantalón azul"
    assert respuesta.json()["subtotal"] == "15.00"


def test_cantidad_cero_400(datos, linea):
    respuesta = _api(datos["recep"]).patch(
        f"{URL}servicios/{linea.pk}/", {"cantidad": 0}, format="json"
    )
    assert respuesta.status_code == 400


def test_no_edita_linea_con_total_cerrado(datos, linea):
    _api(datos["recep"]).post(f"{URL}cerrar-total/")
    respuesta = _api(datos["recep"]).patch(
        f"{URL}servicios/{linea.pk}/", {"cantidad": 2}, format="json"
    )
    assert respuesta.status_code == 409
    assert respuesta.json()["error"] == "total_cerrado"


def test_no_edita_linea_de_otro_pedido(datos, linea):
    crear_pedido("FC-0002", datos["cliente"], datos["blusa"])
    respuesta = _api(datos["recep"]).patch(
        f"/api/v1/pedidos/FC-0002/servicios/{linea.pk}/",
        {"cantidad": 2},
        format="json",
    )
    assert respuesta.status_code == 400


def test_edicion_de_linea_vacia_400(datos, linea):
    respuesta = _api(datos["recep"]).patch(
        f"{URL}servicios/{linea.pk}/", {}, format="json"
    )
    assert respuesta.status_code == 400


def test_costurera_no_edita_lineas(datos, linea):
    respuesta = _api(datos["costurera"]).patch(
        f"{URL}servicios/{linea.pk}/", {"cantidad": 2}, format="json"
    )
    assert respuesta.status_code == 403


def test_pedido_inexistente_404(datos, linea):
    respuesta = _api(datos["recep"]).patch(
        f"/api/v1/pedidos/FC-9999/servicios/{linea.pk}/",
        {"cantidad": 2},
        format="json",
    )
    assert respuesta.status_code == 404


# --- 2. Género del cliente ---------------------------------------------------


def test_registrar_cliente_con_genero(datos):
    respuesta = _api(datos["recep"]).post(
        "/api/v1/clientes/",
        {"nombre": "Clienta Nueva", "telefono": "0990000199", "genero": "FEMENINO"},
        format="json",
    )
    assert respuesta.status_code == 201
    assert respuesta.json()["genero"] == "FEMENINO"
    assert respuesta.json()["genero_nombre"] == "Femenino"


def test_registrar_cliente_sin_genero(datos):
    respuesta = _api(datos["recep"]).post(
        "/api/v1/clientes/", {"nombre": "Sin Dato"}, format="json"
    )
    assert respuesta.status_code == 201
    assert respuesta.json()["genero"] is None
    assert respuesta.json()["genero_nombre"] is None


def test_genero_invalido_400(datos):
    respuesta = _api(datos["recep"]).post(
        "/api/v1/clientes/", {"nombre": "X", "genero": "NINO"}, format="json"
    )
    assert respuesta.status_code == 400


def test_editar_y_quitar_genero(datos):
    url = f"/api/v1/clientes/{datos['cliente'].pk}/"
    respuesta = _api(datos["recep"]).patch(url, {"genero": "MASCULINO"}, format="json")
    assert respuesta.status_code == 200
    assert respuesta.json()["genero_nombre"] == "Masculino"
    respuesta = _api(datos["recep"]).patch(url, {"genero": ""}, format="json")
    assert respuesta.status_code == 200
    assert Cliente.objects.get(pk=datos["cliente"].pk).genero is None


def test_pedido_muestra_genero_del_cliente(datos):
    Cliente.objects.filter(pk=datos["cliente"].pk).update(genero="FEMENINO")
    respuesta = _api(datos["costurera"]).get(URL)
    assert respuesta.status_code == 200
    assert respuesta.json()["cliente_genero"] == "Femenino"
