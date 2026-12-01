"""Pedido de la cliente del 01/12/2026.

1. Solo la costurera toma medidas (web y móvil); los demás roles solo consultan.
2. La recepcionista edita y elimina clientes y pedidos, y asigna la costurera.
3. La costurera agrega fotos del trabajo al pedido (visibles para el personal).
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework_simplejwt.tokens import RefreshToken

from clientes.models import Cliente, Medida
from flujo.models import HistorialEstado
from pagos.models import Pago
from pedidos import services
from pedidos.models import FotoPedido, Pedido
from pedidos.tests.fabricas import (
    crear_catalogo,
    crear_cliente,
    crear_pedido,
    crear_usuario,
)
from usuarios.tests.conftest import ClientSeguro

pytestmark = pytest.mark.django_db

JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24


def _api(usuario):
    cliente = ClientSeguro()
    cliente.credentials(
        HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(usuario).access_token}"
    )
    return cliente


@pytest.fixture
def datos():
    catalogo = crear_catalogo()
    return {
        "blusa": catalogo["blusa"],
        "cliente": crear_cliente("Clienta Ficticia", telefono="0990000001"),
        "admin": crear_usuario("admin-perm@fran-costuras.test", "administradora"),
        "recep": crear_usuario("recep-perm@fran-costuras.test", "recepcionista"),
        "costurera": crear_usuario("cost-perm@fran-costuras.test", "costurera"),
        "otra": crear_usuario("otra-perm@fran-costuras.test", "costurera"),
    }


def _medida(datos):
    return {
        "categoria": "MUJER",
        "prenda": datos["blusa"].pk,
        "valores_cm": {"contorno_busto": 88},
    }


# --- 1. Medidas: solo la costurera ------------------------------------------


@pytest.mark.parametrize("rol", ["admin", "recep"])
def test_admin_y_recepcion_ya_no_registran_medidas(datos, rol):
    url = f"/api/v1/clientes/{datos['cliente'].pk}/medidas/"
    respuesta = _api(datos[rol]).post(url, _medida(datos), format="json")
    assert respuesta.status_code == 403
    assert respuesta.json()["error"]
    assert Medida.objects.count() == 0


@pytest.mark.parametrize("rol", ["admin", "recep"])
def test_admin_y_recepcion_siguen_consultando_medidas(datos, rol):
    url = f"/api/v1/clientes/{datos['cliente'].pk}/medidas/"
    assert _api(datos[rol]).get(url).status_code == 200


def test_costurera_asignada_registra_medidas(datos):
    crear_pedido(
        "FC-0001", datos["cliente"], datos["blusa"], costurera=datos["costurera"]
    )
    url = f"/api/v1/clientes/{datos['cliente'].pk}/medidas/"
    respuesta = _api(datos["costurera"]).post(url, _medida(datos), format="json")
    assert respuesta.status_code == 201
    assert respuesta.json()["tomada_por"] == datos["costurera"].nombre


def test_costurera_sin_pedido_del_cliente_no_registra(datos):
    crear_pedido(
        "FC-0001", datos["cliente"], datos["blusa"], costurera=datos["costurera"]
    )
    url = f"/api/v1/clientes/{datos['cliente'].pk}/medidas/"
    respuesta = _api(datos["otra"]).post(url, _medida(datos), format="json")
    assert respuesta.status_code == 403


def test_costurera_cambia_la_categoria_al_tomar_medidas(datos):
    """Corrección 01/12/2026: el pedido es de Mujer (blusa), pero la persona es
    hombre; la costurera debe poder elegir Hombre y una prenda de esa categoría.
    """
    from catalogo.models import CategoriaMedida, Prenda, PrendaMedida, TipoMedida

    hombre = CategoriaMedida.objects.get(nombre="HOMBRE")
    pecho = TipoMedida.objects.create(
        codigo="contorno_pecho",
        nombre="Contorno de pecho",
        como_se_toma="Alrededor del pecho.",
        categoria=hombre,
    )
    camisa = Prenda.objects.get(codigo="camisas")
    PrendaMedida.objects.create(prenda=camisa, tipo_medida=pecho, opcional=False)
    crear_pedido(
        "FC-0001", datos["cliente"], datos["blusa"], costurera=datos["costurera"]
    )
    url = f"/api/v1/clientes/{datos['cliente'].pk}/medidas/"
    api = _api(datos["costurera"])
    cuerpo = {
        "categoria": "HOMBRE",
        "prenda": camisa.pk,
        "valores_cm": {"contorno_pecho": 98.5},
    }
    respuesta = api.post(url, cuerpo, format="json")
    assert respuesta.status_code == 201, respuesta.json()
    assert respuesta.json()["categoria"] == "HOMBRE"
    # La ve en su historial aunque la prenda no sea la del pedido.
    listado = api.get(url).json()["results"]
    assert [m["prenda"] for m in listado] == [respuesta.json()["prenda"]]
    # La otra costurera sigue sin acceso, elija la categoría que elija.
    assert _api(datos["otra"]).post(url, cuerpo, format="json").status_code == 403


def test_costurera_no_mezcla_prenda_y_categoria(datos):
    crear_pedido(
        "FC-0001", datos["cliente"], datos["blusa"], costurera=datos["costurera"]
    )
    url = f"/api/v1/clientes/{datos['cliente'].pk}/medidas/"
    cuerpo = {**_medida(datos), "categoria": "HOMBRE"}
    respuesta = _api(datos["costurera"]).post(url, cuerpo, format="json")
    assert respuesta.status_code == 400
    assert respuesta.json()["error"] == "medidas_invalidas"


def test_medidas_sin_token_401(datos):
    url = f"/api/v1/clientes/{datos['cliente'].pk}/medidas/"
    assert ClientSeguro().post(url, _medida(datos), format="json").status_code == 401


# --- 2a. Recepción edita y elimina clientes ---------------------------------


def test_recepcion_edita_cliente(datos):
    url = f"/api/v1/clientes/{datos['cliente'].pk}/"
    respuesta = _api(datos["recep"]).patch(
        url, {"nombre": "  Clienta Editada ", "correo": "NUEVA@Ficticia.test"}
    )
    assert respuesta.status_code == 200
    assert respuesta.json()["nombre"] == "Clienta Editada"
    assert respuesta.json()["correo"] == "nueva@ficticia.test"
    assert respuesta.json()["telefono"] == "0990000001"


def test_editar_cliente_con_contacto_de_otro_409(datos):
    crear_cliente("Otra", telefono="0990000002")
    url = f"/api/v1/clientes/{datos['cliente'].pk}/"
    respuesta = _api(datos["recep"]).patch(url, {"telefono": "0990000002"})
    assert respuesta.status_code == 409
    assert respuesta.json()["error"] == "cliente_duplicado"


def test_editar_cliente_nombre_vacio_400(datos):
    url = f"/api/v1/clientes/{datos['cliente'].pk}/"
    respuesta = _api(datos["recep"]).patch(url, {"nombre": "  "}, format="json")
    assert respuesta.status_code == 400


def test_costurera_no_edita_ni_elimina_clientes(datos):
    url = f"/api/v1/clientes/{datos['cliente'].pk}/"
    assert _api(datos["costurera"]).patch(url, {"nombre": "X"}).status_code == 403
    assert _api(datos["costurera"]).delete(url).status_code == 403


def test_recepcion_elimina_cliente_sin_pedidos_y_sus_medidas(datos):
    Medida.objects.create(
        cliente=datos["cliente"],
        categoria=datos["blusa"].categoria,
        prenda=datos["blusa"],
        valores_cm={"contorno_busto": 88},
        tomada_por=datos["costurera"],
    )
    url = f"/api/v1/clientes/{datos['cliente'].pk}/"
    assert _api(datos["recep"]).delete(url).status_code == 204
    assert not Cliente.objects.filter(pk=datos["cliente"].pk).exists()
    assert Medida.objects.count() == 0


@pytest.mark.parametrize("estado", [Pedido.PENDIENTE, Pedido.ENTREGADO])
def test_cliente_con_pedidos_no_se_elimina(datos, estado):
    crear_pedido("FC-0001", datos["cliente"], datos["blusa"], estado=estado)
    url = f"/api/v1/clientes/{datos['cliente'].pk}/"
    respuesta = _api(datos["recep"]).delete(url)
    assert respuesta.status_code == 409
    assert respuesta.json()["error"] == "cliente_con_pedidos"


def test_eliminar_cliente_inexistente_404(datos):
    assert _api(datos["recep"]).delete("/api/v1/clientes/9999/").status_code == 404
    assert _api(datos["recep"]).patch("/api/v1/clientes/9999/", {}).status_code == 404


# --- 2b. Recepción edita y elimina pedidos ----------------------------------


def test_recepcion_edita_fecha_y_descripcion_del_pedido(datos):
    crear_pedido("FC-0001", datos["cliente"], datos["blusa"])
    nueva = timezone.localdate() + timedelta(days=10)
    respuesta = _api(datos["recep"]).patch(
        "/api/v1/pedidos/FC-0001/",
        {"fecha_entrega": nueva.isoformat(), "descripcion": "  Con bolsillos "},
        format="json",
    )
    assert respuesta.status_code == 200
    assert respuesta.json()["fecha_entrega"] == nueva.isoformat()
    assert respuesta.json()["descripcion"] == "Con bolsillos"


def test_editar_pedido_sin_campos_o_fecha_pasada_400(datos):
    crear_pedido("FC-0001", datos["cliente"], datos["blusa"])
    api = _api(datos["recep"])
    assert api.patch("/api/v1/pedidos/FC-0001/", {}, format="json").status_code == 400
    ayer = (timezone.localdate() - timedelta(days=1)).isoformat()
    respuesta = api.patch(
        "/api/v1/pedidos/FC-0001/", {"fecha_entrega": ayer}, format="json"
    )
    assert respuesta.status_code == 400


def test_pedido_entregado_no_se_edita(datos):
    crear_pedido("FC-0001", datos["cliente"], datos["blusa"], estado=Pedido.ENTREGADO)
    respuesta = _api(datos["recep"]).patch(
        "/api/v1/pedidos/FC-0001/", {"descripcion": "x"}, format="json"
    )
    assert respuesta.status_code == 409


def test_costurera_no_edita_ni_elimina_pedido(datos):
    crear_pedido(
        "FC-0001", datos["cliente"], datos["blusa"], costurera=datos["costurera"]
    )
    api = _api(datos["costurera"])
    assert (
        api.patch(
            "/api/v1/pedidos/FC-0001/", {"descripcion": "x"}, format="json"
        ).status_code
        == 403
    )
    assert api.delete("/api/v1/pedidos/FC-0001/").status_code == 403


def test_recepcion_elimina_pedido_pendiente(datos):
    crear_pedido("FC-0001", datos["cliente"], datos["blusa"])
    assert _api(datos["recep"]).delete("/api/v1/pedidos/FC-0001/").status_code == 204
    assert not Pedido.objects.filter(codigo="FC-0001").exists()


def test_pedido_en_proceso_no_se_elimina(datos):
    crear_pedido("FC-0001", datos["cliente"], datos["blusa"], estado=Pedido.EN_PROCESO)
    respuesta = _api(datos["recep"]).delete("/api/v1/pedidos/FC-0001/")
    assert respuesta.status_code == 409
    assert respuesta.json()["error"] == "pedido_no_eliminable"


def test_pedido_con_abonos_no_se_elimina(datos):
    pedido = crear_pedido("FC-0001", datos["cliente"], datos["blusa"], total="20.00")
    Pago.objects.create(
        pedido=pedido, monto=Decimal("5.00"), registrado_por=datos["recep"]
    )
    assert _api(datos["recep"]).delete("/api/v1/pedidos/FC-0001/").status_code == 409


def test_pedido_con_historial_no_se_elimina(datos):
    pedido = crear_pedido("FC-0001", datos["cliente"], datos["blusa"])
    HistorialEstado.objects.create(
        pedido=pedido,
        estado_anterior="PENDIENTE",
        estado_nuevo="EN_PROCESO",
        usuario=datos["admin"],
    )
    with pytest.raises(services.PedidoNoEditable):
        services.eliminar_pedido("FC-0001")


def test_eliminar_pedido_inexistente_404(datos):
    assert _api(datos["recep"]).delete("/api/v1/pedidos/FC-9999/").status_code == 404


# --- 2c. Recepción asigna costurera ------------------------------------------


def test_recepcion_asigna_costurera(datos):
    crear_pedido("FC-0001", datos["cliente"], datos["blusa"])
    respuesta = _api(datos["recep"]).post(
        "/api/v1/pedidos/FC-0001/asignar/",
        {"costurera": datos["costurera"].pk},
        format="json",
    )
    assert respuesta.status_code == 200
    assert respuesta.json()["costurera"] == datos["costurera"].pk


def test_recepcion_lista_costureras_activas_sin_correo(datos):
    crear_usuario("inactiva@fran-costuras.test", "costurera", activo=False)
    respuesta = _api(datos["recep"]).get("/api/v1/costureras-disponibles/")
    assert respuesta.status_code == 200
    ids = {c["id"] for c in respuesta.json()}
    assert ids == {datos["costurera"].pk, datos["otra"].pk}
    assert set(respuesta.json()[0]) == {"id", "nombre"}
    costurera = _api(datos["costurera"]).get("/api/v1/costureras-disponibles/")
    assert costurera.status_code == 403


def test_costurera_no_asigna(datos):
    crear_pedido("FC-0001", datos["cliente"], datos["blusa"])
    respuesta = _api(datos["costurera"]).post(
        "/api/v1/pedidos/FC-0001/asignar/",
        {"costurera": datos["costurera"].pk},
        format="json",
    )
    assert respuesta.status_code == 403


# --- 3. Fotos del trabajo ----------------------------------------------------


def _foto(contenido=JPG, nombre="trabajo.jpg"):
    return SimpleUploadedFile(nombre, contenido, content_type="image/jpeg")


def _pedido_en_proceso(datos, **extra):
    return crear_pedido(
        "FC-0001",
        datos["cliente"],
        datos["blusa"],
        costurera=datos["costurera"],
        estado=extra.pop("estado", Pedido.EN_PROCESO),
        **extra,
    )


def test_costurera_asignada_sube_foto_y_el_personal_la_ve(datos):
    _pedido_en_proceso(datos)
    respuesta = _api(datos["costurera"]).post(
        "/api/v1/pedidos/FC-0001/fotos/",
        {"imagen": _foto(), "nota": "Costuras listas"},
        format="multipart",
    )
    assert respuesta.status_code == 201
    foto = respuesta.json()
    assert foto["estado_pedido"] == "EN_PROCESO"
    assert foto["nota"] == "Costuras listas"
    for rol in ("recep", "admin", "costurera"):
        api = _api(datos[rol])
        lista = api.get("/api/v1/pedidos/FC-0001/fotos/")
        assert lista.status_code == 200
        assert [f["id"] for f in lista.json()] == [foto["id"]]
        imagen = api.get(f"/api/v1/pedidos/FC-0001/fotos/{foto['id']}/")
        assert imagen.status_code == 200
        assert imagen.json()["imagen"].startswith("data:image/jpeg;base64,")


def test_otra_costurera_no_ve_ni_sube_fotos(datos):
    _pedido_en_proceso(datos)
    api = _api(datos["otra"])
    assert api.get("/api/v1/pedidos/FC-0001/fotos/").status_code == 403
    respuesta = api.post(
        "/api/v1/pedidos/FC-0001/fotos/", {"imagen": _foto()}, format="multipart"
    )
    assert respuesta.status_code == 403


@pytest.mark.parametrize("rol", ["recep", "admin"])
def test_solo_la_costurera_sube_fotos(datos, rol):
    _pedido_en_proceso(datos)
    respuesta = _api(datos[rol]).post(
        "/api/v1/pedidos/FC-0001/fotos/", {"imagen": _foto()}, format="multipart"
    )
    assert respuesta.status_code == 403


@pytest.mark.parametrize("estado", [Pedido.PENDIENTE, Pedido.ENTREGADO])
def test_fotos_solo_en_proceso_o_terminado(datos, estado):
    _pedido_en_proceso(datos, estado=estado)
    respuesta = _api(datos["costurera"]).post(
        "/api/v1/pedidos/FC-0001/fotos/", {"imagen": _foto()}, format="multipart"
    )
    assert respuesta.status_code == 409


def test_foto_en_terminado_se_acepta_y_no_imagen_se_rechaza(datos):
    _pedido_en_proceso(datos, estado=Pedido.TERMINADO)
    api = _api(datos["costurera"])
    ok = api.post(
        "/api/v1/pedidos/FC-0001/fotos/",
        {"imagen": _foto(PNG, "a.png")},
        format="multipart",
    )
    assert ok.status_code == 201
    assert ok.json()["estado_pedido"] == "TERMINADO"
    malo = api.post(
        "/api/v1/pedidos/FC-0001/fotos/",
        {"imagen": _foto(b"no es imagen", "a.jpg")},
        format="multipart",
    )
    assert malo.status_code == 400
    sin_archivo = api.post("/api/v1/pedidos/FC-0001/fotos/", {}, format="multipart")
    assert sin_archivo.status_code == 400


def test_foto_mayor_de_2mb_se_rechaza(datos):
    _pedido_en_proceso(datos)
    grande = JPG + b"\x00" * (services.MAX_BYTES_FOTO + 1)
    respuesta = _api(datos["costurera"]).post(
        "/api/v1/pedidos/FC-0001/fotos/", {"imagen": _foto(grande)}, format="multipart"
    )
    assert respuesta.status_code == 400


def test_limite_de_fotos_por_pedido(datos):
    pedido = _pedido_en_proceso(datos)
    for _ in range(services.MAX_FOTOS_PEDIDO):
        services.agregar_foto(pedido, JPG, datos["costurera"])
    with pytest.raises(services.PedidoNoEditable):
        services.agregar_foto(pedido, JPG, datos["costurera"])


def test_quitar_foto_permisos_y_entrega(datos):
    pedido = _pedido_en_proceso(datos)
    foto = services.agregar_foto(pedido, JPG, datos["costurera"])
    url = f"/api/v1/pedidos/FC-0001/fotos/{foto.pk}/"
    assert _api(datos["recep"]).delete(url).status_code == 403
    assert _api(datos["costurera"]).delete(url).status_code == 204
    assert not FotoPedido.objects.exists()

    foto = services.agregar_foto(pedido, JPG, datos["costurera"])
    Pedido.objects.filter(pk=pedido.pk).update(estado=Pedido.ENTREGADO)
    url = f"/api/v1/pedidos/FC-0001/fotos/{foto.pk}/"
    assert _api(datos["admin"]).delete(url).status_code == 409


def test_foto_inexistente_404(datos):
    _pedido_en_proceso(datos)
    api = _api(datos["recep"])
    assert api.get("/api/v1/pedidos/FC-0001/fotos/999/").status_code == 404
    assert api.get("/api/v1/pedidos/FC-9999/fotos/").status_code == 404


def test_fotos_se_borran_al_eliminar_pedido_pendiente(datos):
    pedido = _pedido_en_proceso(datos)
    services.agregar_foto(pedido, JPG, datos["costurera"])
    Pedido.objects.filter(pk=pedido.pk).update(estado=Pedido.PENDIENTE)
    services.eliminar_pedido("FC-0001")
    assert not FotoPedido.objects.exists()


def test_fotos_sin_token_401(datos):
    _pedido_en_proceso(datos)
    assert ClientSeguro().get("/api/v1/pedidos/FC-0001/fotos/").status_code == 401
