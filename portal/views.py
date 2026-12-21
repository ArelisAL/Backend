"""Vistas del portal del cliente: token + permisos + servicio + JSON.

Rutas del cliente bajo /api/v1/portal/ (rol cliente); rutas del personal para
gestionar el acceso, revisar solicitudes y ver respuestas de cotización.
"""

from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.settings import api_settings
from rest_framework.views import APIView

from clientes import services as clientes_services
from usuarios import services as usuarios_services
from usuarios.throttles import LoginPorIPThrottle, RegistroPorIPThrottle

from . import services
from .permissions import EsCliente, EsRecepcionOAdministradora
from .serializers import (
    AccesoPortalSerializer,
    CambioEstadoPortalSerializer,
    ComprobanteSerializer,
    CotizacionSerializer,
    CrearSolicitudSerializer,
    CredencialGoogleSerializer,
    DarAccesoPortalSerializer,
    EstadoCuentaSerializer,
    FiltroSolicitudesCuentaSerializer,
    FiltroSolicitudesSerializer,
    FotoPortalSerializer,
    ImagenSerializer,
    PedidoPortalDetalleSerializer,
    PedidoPortalSerializer,
    PerfilClienteSerializer,
    RechazarSolicitudCuentaSerializer,
    RegistroClienteSerializer,
    ResponderCotizacionSerializer,
    RespuestaCotizacionPersonalSerializer,
    RevisarSolicitudSerializer,
    ServicioReferencialSerializer,
    SolicitudCuentaSerializer,
    SolicitudEnviadaSerializer,
    SolicitudPersonalSerializer,
    SolicitudSerializer,
    TokensSerializer,
    TomaMedidaPortalSerializer,
)

R401 = OpenApiResponse(description="Token JWT inválido o ausente")
R403 = OpenApiResponse(description="Rol sin permiso")
R404 = OpenApiResponse(description="No existe o no es tuyo")


def _error(codigo: str, detalle: str, estado: int) -> Response:
    return Response({"error": codigo, "detalle": detalle}, status=estado)


def _respuesta_de_error(exc: Exception) -> Response:
    if isinstance(exc, services.SinPerfilCliente):
        return _error("sin_permiso", str(exc), status.HTTP_403_FORBIDDEN)
    if isinstance(exc, services.NoEncontrado):
        return _error("no_encontrado", str(exc), status.HTTP_404_NOT_FOUND)
    if isinstance(exc, services.Conflicto):
        return _error("conflicto", str(exc), status.HTTP_409_CONFLICT)
    if isinstance(exc, services.DatosInvalidos):
        return _error("datos_invalidos", str(exc), status.HTTP_400_BAD_REQUEST)
    raise exc


ERRORES = (
    services.SinPerfilCliente,
    services.NoEncontrado,
    services.Conflicto,
    services.DatosInvalidos,
)


def _paginar(request, view, consulta, serializer):
    paginador = api_settings.DEFAULT_PAGINATION_CLASS()
    pagina = paginador.paginate_queryset(consulta, request, view=view)
    return paginador.get_paginated_response(serializer(pagina, many=True).data)


class VistaCliente(APIView):
    permission_classes = [EsCliente]

    def cliente(self, request):
        return services.cliente_de(request.user)

    def pedido(self, request, codigo):
        return services.obtener_pedido(self.cliente(request), codigo)


# --- Cliente ----------------------------------------------------------------


class PerfilView(VistaCliente):
    @extend_schema(responses={200: PerfilClienteSerializer, 401: R401, 403: R403})
    def get(self, request):
        try:
            cliente = self.cliente(request)
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(
            PerfilClienteSerializer(
                {
                    "nombre": cliente.nombre,
                    "correo": cliente.correo,
                    "telefono": cliente.telefono,
                }
            ).data
        )


class MisPedidosView(VistaCliente):
    @extend_schema(responses={200: PedidoPortalSerializer(many=True), 403: R403})
    def get(self, request):
        try:
            cliente = self.cliente(request)
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return _paginar(
            request, self, services.listar_pedidos(cliente), PedidoPortalSerializer
        )


class MiPedidoView(VistaCliente):
    @extend_schema(responses={200: PedidoPortalDetalleSerializer, 404: R404})
    def get(self, request, codigo: str):
        try:
            pedido = self.pedido(request, codigo)
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        datos = PedidoPortalSerializer(pedido).data
        datos["historial"] = CambioEstadoPortalSerializer(
            services.historial_publico(pedido), many=True
        ).data
        datos["fotos"] = FotoPortalSerializer(
            services.listar_fotos(pedido), many=True
        ).data
        return Response(datos)


class MiFotoPedidoView(VistaCliente):
    @extend_schema(responses={200: ImagenSerializer, 404: R404})
    def get(self, request, codigo: str, foto_id: int):
        try:
            datos = services.foto_de_pedido(self.pedido(request, codigo), foto_id)
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(ImagenSerializer(datos).data)


class MisFotosPedidoView(VistaCliente):
    @extend_schema(responses={200: FotoPortalSerializer(many=True), 404: R404})
    def get(self, request, codigo: str):
        try:
            fotos = services.listar_fotos(self.pedido(request, codigo))
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(FotoPortalSerializer(fotos, many=True).data)


class MiCotizacionView(VistaCliente):
    @extend_schema(responses={200: CotizacionSerializer, 404: R404})
    def get(self, request, codigo: str):
        try:
            datos = services.cotizacion(self.pedido(request, codigo))
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(CotizacionSerializer(datos).data)


class ResponderCotizacionView(VistaCliente):
    @extend_schema(
        request=ResponderCotizacionSerializer,
        responses={
            201: CotizacionSerializer,
            400: OpenApiResponse(description="Decisión inválida"),
            404: R404,
            409: OpenApiResponse(
                description="Cotización sin cerrar, pedido entregado o ya respondida"
            ),
        },
    )
    def post(self, request, codigo: str):
        entrada = ResponderCotizacionSerializer(data=request.data)
        if not entrada.is_valid():
            return _error(
                "datos_invalidos",
                "Indica si aceptas (ACEPTADA) o rechazas (RECHAZADA) la cotización.",
                status.HTTP_400_BAD_REQUEST,
            )
        try:
            cliente = self.cliente(request)
            services.responder_cotizacion(
                cliente,
                codigo,
                entrada.validated_data["decision"],
                entrada.validated_data["comentario"],
                request.user,
            )
            datos = services.cotizacion(services.obtener_pedido(cliente, codigo))
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(
            CotizacionSerializer(datos).data, status=status.HTTP_201_CREATED
        )


class MiEstadoCuentaView(VistaCliente):
    @extend_schema(responses={200: EstadoCuentaSerializer, 404: R404})
    def get(self, request, codigo: str):
        try:
            datos = services.estado_cuenta(self.pedido(request, codigo))
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(EstadoCuentaSerializer(datos).data)


class MiComprobanteView(VistaCliente):
    @extend_schema(responses={200: ComprobanteSerializer, 404: R404})
    def get(self, request, codigo: str, pago_id: int):
        try:
            cliente = self.cliente(request)
            pedido = services.obtener_pedido(cliente, codigo)
            datos = services.comprobante(cliente, pedido, pago_id)
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(ComprobanteSerializer(datos).data)


class MisMedidasView(VistaCliente):
    @extend_schema(responses={200: TomaMedidaPortalSerializer(many=True), 403: R403})
    def get(self, request):
        try:
            datos = services.listar_medidas(self.cliente(request))
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(TomaMedidaPortalSerializer(datos, many=True).data)


class CatalogoReferencialView(VistaCliente):
    @extend_schema(responses={200: ServicioReferencialSerializer(many=True)})
    def get(self, request):
        try:
            self.cliente(request)
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return _paginar(
            request,
            self,
            services.catalogo_referencial(),
            ServicioReferencialSerializer,
        )


class MisSolicitudesView(VistaCliente):
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    @extend_schema(responses={200: SolicitudSerializer(many=True)})
    def get(self, request):
        try:
            cliente = self.cliente(request)
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return _paginar(
            request, self, services.listar_solicitudes_de(cliente), SolicitudSerializer
        )

    @extend_schema(
        request={"multipart/form-data": CrearSolicitudSerializer},
        responses={
            201: SolicitudSerializer,
            400: OpenApiResponse(
                description="Datos inválidos, más de 5 imágenes, imagen mayor de "
                "2 MB o no JPG/PNG/WebP, o cotización sin imágenes"
            ),
        },
    )
    def post(self, request):
        entrada = CrearSolicitudSerializer(data=request.data)
        if not entrada.is_valid():
            return _error(
                "datos_invalidos",
                "Elige el tipo de solicitud y cuéntanos qué necesitas.",
                status.HTTP_400_BAD_REQUEST,
            )
        archivos = list(entrada.validated_data.pop("fotos", []) or [])
        unica = entrada.validated_data.pop("foto", None)
        if unica:
            archivos.insert(0, unica)
        contenidos = [archivo.read() for archivo in archivos]
        try:
            solicitud = services.crear_solicitud(
                self.cliente(request), entrada.validated_data, contenidos
            )
            solicitud = services.obtener_solicitud(solicitud.pk)
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(
            SolicitudSerializer(solicitud).data, status=status.HTTP_201_CREATED
        )


class MiSolicitudView(VistaCliente):
    @extend_schema(
        responses={
            204: OpenApiResponse(description="Solicitud cancelada"),
            404: R404,
            409: OpenApiResponse(description="Recepción ya la revisó"),
        }
    )
    def delete(self, request, solicitud_id: int):
        try:
            services.cancelar_solicitud(self.cliente(request), solicitud_id)
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(status=status.HTTP_204_NO_CONTENT)


class CompletarSolicitudView(VistaCliente):
    @extend_schema(
        request=None,
        responses={
            200: SolicitudSerializer,
            404: R404,
            409: OpenApiResponse(description="La solicitud no está aprobada"),
        },
    )
    def post(self, request, solicitud_id: int):
        try:
            solicitud = services.completar_solicitud(
                self.cliente(request), solicitud_id
            )
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(SolicitudSerializer(solicitud).data)


class MiFotoSolicitudView(VistaCliente):
    @extend_schema(responses={200: ImagenSerializer, 404: R404})
    def get(self, request, solicitud_id: int, foto_id: int | None = None):
        try:
            solicitud = services.obtener_solicitud_de(
                self.cliente(request), solicitud_id
            )
            datos = services.foto_solicitud(solicitud, foto_id)
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(ImagenSerializer(datos).data)


# --- Cuenta propia del cliente: crear cuenta y Google (08/12/2026) ----------


def _error_google_no_disponible() -> Response:
    return _error(
        "proveedor_no_disponible",
        "El acceso con Google no está disponible temporalmente",
        status.HTTP_503_SERVICE_UNAVAILABLE,
    )


class RegistroClienteView(APIView):
    """POST /api/v1/auth/registro/ — el cliente crea su cuenta del portal."""

    authentication_classes = []
    permission_classes = []
    throttle_classes = [LoginPorIPThrottle, RegistroPorIPThrottle]

    @extend_schema(
        request=RegistroClienteSerializer,
        responses={
            202: SolicitudEnviadaSerializer,
            400: OpenApiResponse(description="Datos o contraseña no válidos"),
            409: OpenApiResponse(
                description="El correo ya tiene cuenta o ya está en una ficha del taller"
            ),
            429: OpenApiResponse(description="Demasiados intentos"),
        },
        description=(
            "Crea la cuenta del portal INACTIVA y una solicitud pendiente: el "
            "cliente entra cuando recepción o la administradora la aprueba (202, "
            "sin tokens)."
        ),
    )
    def post(self, request):
        entrada = RegistroClienteSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            respuesta = services.registrar_cliente(**entrada.validated_data)
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(respuesta, status=status.HTTP_202_ACCEPTED)


class LoginGoogleView(APIView):
    """POST /api/v1/auth/google/ — «Iniciar sesión con Google», solo clientes.

    Si el cliente no tiene cuenta, la crea (ligándola a su ficha si el taller
    ya la tiene con ese correo verificado por Google).
    """

    authentication_classes = []
    permission_classes = []
    throttle_classes = [LoginPorIPThrottle]

    @extend_schema(
        request=CredencialGoogleSerializer,
        responses={
            200: TokensSerializer,
            202: SolicitudEnviadaSerializer,
            400: OpenApiResponse(description="Formato inválido"),
            401: OpenApiResponse(description="Credencial Google inválida"),
            403: OpenApiResponse(description="Google es solo para clientes"),
            409: OpenApiResponse(description="La ficha ya tiene otra cuenta"),
            429: OpenApiResponse(description="Demasiados intentos"),
            503: OpenApiResponse(description="Google no configurado o no responde"),
        },
    )
    def post(self, request):
        entrada = CredencialGoogleSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            tokens = services.entrar_con_google(entrada.validated_data["credential"])
        except usuarios_services.CredencialesInvalidas as exc:
            return _error("credenciales_invalidas", str(exc), 401)
        except usuarios_services.ProveedorGoogleNoDisponible:
            return _error_google_no_disponible()
        except services.AccesoGoogleSoloClientes as exc:
            return _error("sin_permiso", str(exc), status.HTTP_403_FORBIDDEN)
        except services.CuentaEnRevision as exc:
            return _error("cuenta_en_revision", str(exc), status.HTTP_403_FORBIDDEN)
        except services.CuentaRechazada as exc:
            return _error("cuenta_rechazada", str(exc), status.HTTP_403_FORBIDDEN)
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        if "access" not in tokens:
            # Cuenta nueva: queda pendiente de aprobación de recepción.
            return Response(tokens, status=status.HTTP_202_ACCEPTED)
        return Response(tokens, status=status.HTTP_200_OK)


# --- Personal del taller (recepción y administradora) -----------------------


class AccesoPortalView(APIView):
    """Dar acceso al portal (Google o contraseña temporal), restablecer o quitar."""

    permission_classes = [EsRecepcionOAdministradora]

    def _cliente(self, cliente_id):
        return clientes_services.obtener_cliente(cliente_id)

    @extend_schema(responses={200: AccesoPortalSerializer, 404: R404})
    def get(self, request, cliente_id: int):
        try:
            cliente = self._cliente(cliente_id)
        except clientes_services.ClienteNoEncontrado:
            return _error("no_encontrado", "El cliente no existe.", 404)
        return Response(AccesoPortalSerializer(services.estado_acceso(cliente)).data)

    @extend_schema(
        request=DarAccesoPortalSerializer,
        responses={
            200: AccesoPortalSerializer,
            400: OpenApiResponse(
                description="Sin correo o contraseña temporal no válida"
            ),
            404: R404,
            409: OpenApiResponse(description="El correo ya lo usa otra cuenta"),
        },
        description=(
            "Crea o reactiva la cuenta del portal sin enviar correo: el cliente "
            "entra con Google usando el correo de su ficha. Con "
            "password_temporal, además fija una contraseña temporal (o la "
            "restablece) que el cliente debe cambiar en su primer ingreso."
        ),
    )
    def post(self, request, cliente_id: int):
        entrada = DarAccesoPortalSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            cliente = self._cliente(cliente_id)
            estado = services.dar_acceso_portal(
                cliente,
                entrada.validated_data.get("password_temporal") or None,
                actor=request.user,
            )
        except clientes_services.ClienteNoEncontrado:
            return _error("no_encontrado", "El cliente no existe.", 404)
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(AccesoPortalSerializer(estado).data)

    @extend_schema(responses={200: AccesoPortalSerializer, 404: R404, 409: R404})
    def delete(self, request, cliente_id: int):
        try:
            estado = services.quitar_acceso_portal(self._cliente(cliente_id))
        except clientes_services.ClienteNoEncontrado:
            return _error("no_encontrado", "El cliente no existe.", 404)
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(AccesoPortalSerializer(estado).data)


class SolicitudesPersonalView(APIView):
    permission_classes = [EsRecepcionOAdministradora]

    @extend_schema(
        parameters=[FiltroSolicitudesSerializer],
        responses={200: SolicitudPersonalSerializer(many=True)},
    )
    def get(self, request):
        filtro = FiltroSolicitudesSerializer(data=request.query_params)
        filtro.is_valid(raise_exception=True)
        return _paginar(
            request,
            self,
            services.listar_solicitudes(
                filtro.validated_data.get("estado"),
                filtro.validated_data.get("tipo"),
            ),
            SolicitudPersonalSerializer,
        )


class SolicitudFotoPersonalView(APIView):
    permission_classes = [EsRecepcionOAdministradora]

    @extend_schema(responses={200: ImagenSerializer, 404: R404})
    def get(self, request, solicitud_id: int, foto_id: int | None = None):
        try:
            datos = services.foto_solicitud(
                services.obtener_solicitud(solicitud_id), foto_id
            )
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(ImagenSerializer(datos).data)


class RevisarSolicitudView(APIView):
    permission_classes = [EsRecepcionOAdministradora]

    @extend_schema(
        request=RevisarSolicitudSerializer,
        responses={
            200: SolicitudPersonalSerializer,
            404: R404,
            409: OpenApiResponse(description="Solicitud ya revisada"),
        },
    )
    def post(self, request, solicitud_id: int):
        entrada = RevisarSolicitudSerializer(data=request.data)
        if not entrada.is_valid():
            return _error(
                "datos_invalidos",
                "Indica APROBADA o RECHAZADA.",
                status.HTTP_400_BAD_REQUEST,
            )
        try:
            solicitud = services.revisar_solicitud(
                solicitud_id,
                entrada.validated_data["decision"],
                entrada.validated_data["respuesta"],
                request.user,
                entrada.validated_data.get("monto_cotizado"),
            )
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(SolicitudPersonalSerializer(solicitud).data)


class RespuestaCotizacionPersonalView(APIView):
    permission_classes = [EsRecepcionOAdministradora]

    @extend_schema(
        responses={
            200: RespuestaCotizacionPersonalSerializer,
            204: OpenApiResponse(description="El cliente aún no responde"),
            404: R404,
        }
    )
    def get(self, request, codigo: str):
        try:
            respuesta = services.respuesta_para_personal(codigo)
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        if respuesta is None:
            return Response(status=status.HTTP_204_NO_CONTENT)
        return Response(RespuestaCotizacionPersonalSerializer(respuesta).data)


# --- Recepción: solicitudes de cuenta del portal (08/12/2026) ----------------


class SolicitudesCuentaView(APIView):
    """GET /api/v1/solicitudes-cuenta/ — cuentas que crearon los clientes."""

    permission_classes = [EsRecepcionOAdministradora]

    @extend_schema(
        parameters=[FiltroSolicitudesCuentaSerializer],
        responses={200: SolicitudCuentaSerializer(many=True)},
    )
    def get(self, request):
        filtro = FiltroSolicitudesCuentaSerializer(data=request.query_params)
        filtro.is_valid(raise_exception=True)
        respuesta = _paginar(
            request,
            self,
            services.listar_solicitudes_cuenta(filtro.validated_data.get("estado")),
            SolicitudCuentaSerializer,
        )
        respuesta.data["pendientes"] = services.contar_solicitudes_cuenta_pendientes()
        return respuesta


class AprobarSolicitudCuentaView(APIView):
    """POST /api/v1/solicitudes-cuenta/{id}/aprobar/ — activa la cuenta."""

    permission_classes = [EsRecepcionOAdministradora]

    @extend_schema(
        request=None,
        responses={
            200: SolicitudCuentaSerializer,
            404: R404,
            409: OpenApiResponse(description="Ya revisada o ficha con otra cuenta"),
        },
    )
    def post(self, request, solicitud_id: int):
        try:
            solicitud = services.aprobar_solicitud_cuenta(
                services.obtener_solicitud_cuenta(solicitud_id), request.user
            )
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(SolicitudCuentaSerializer(solicitud).data)


class RechazarSolicitudCuentaView(APIView):
    """POST /api/v1/solicitudes-cuenta/{id}/rechazar/ — la cuenta sigue inactiva."""

    permission_classes = [EsRecepcionOAdministradora]

    @extend_schema(
        request=RechazarSolicitudCuentaSerializer,
        responses={
            200: SolicitudCuentaSerializer,
            404: R404,
            409: OpenApiResponse(description="Ya revisada"),
        },
    )
    def post(self, request, solicitud_id: int):
        entrada = RechazarSolicitudCuentaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            solicitud = services.rechazar_solicitud_cuenta(
                services.obtener_solicitud_cuenta(solicitud_id),
                request.user,
                entrada.validated_data.get("motivo", ""),
            )
        except ERRORES as exc:
            return _respuesta_de_error(exc)
        return Response(SolicitudCuentaSerializer(solicitud).data)
