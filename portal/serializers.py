"""Forma del JSON del portal del cliente (sin reglas de negocio)."""

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from pedidos.models import FotoPedido, Pedido
from servicios.models import Servicio

from .models import RespuestaCotizacion, SolicitudCliente, SolicitudCuenta


class PerfilClienteSerializer(serializers.Serializer):
    nombre = serializers.CharField()
    correo = serializers.EmailField(allow_null=True)
    telefono = serializers.CharField(allow_null=True)


class PedidoPortalSerializer(serializers.ModelSerializer):
    prenda = serializers.CharField(source="prenda.nombre")
    estado_display = serializers.CharField(source="get_estado_display")

    class Meta:
        model = Pedido
        fields = [
            "codigo",
            "prenda",
            "descripcion",
            "estado",
            "estado_display",
            "fecha_entrega",
            "creado_en",
            "entregado_en",
        ]
        read_only_fields = fields


class CambioEstadoPortalSerializer(serializers.Serializer):
    estado_anterior = serializers.CharField()
    estado_nuevo = serializers.CharField()
    fecha_hora = serializers.DateTimeField()


class FotoPortalSerializer(serializers.ModelSerializer):
    class Meta:
        model = FotoPedido
        fields = ["id", "estado_pedido", "creada_en"]
        read_only_fields = fields


class PedidoPortalDetalleSerializer(PedidoPortalSerializer):
    historial = CambioEstadoPortalSerializer(many=True)
    fotos = FotoPortalSerializer(many=True)

    class Meta(PedidoPortalSerializer.Meta):
        fields = PedidoPortalSerializer.Meta.fields + ["historial", "fotos"]
        read_only_fields = fields


class ImagenSerializer(serializers.Serializer):
    imagen = serializers.CharField(help_text="Imagen como data URL")
    tipo = serializers.CharField()


class LineaCotizacionSerializer(serializers.Serializer):
    servicio = serializers.CharField()
    detalle = serializers.CharField(allow_blank=True)
    cantidad = serializers.IntegerField()
    precio_unitario = serializers.DecimalField(max_digits=10, decimal_places=2)
    subtotal = serializers.DecimalField(max_digits=12, decimal_places=2)


class RespuestaResumenSerializer(serializers.Serializer):
    decision = serializers.CharField()
    comentario = serializers.CharField(allow_blank=True)
    total_respondido = serializers.DecimalField(max_digits=10, decimal_places=2)
    respondida_en = serializers.DateTimeField()


class CotizacionSerializer(serializers.Serializer):
    codigo = serializers.CharField()
    lineas = LineaCotizacionSerializer(many=True)
    total = serializers.DecimalField(max_digits=12, decimal_places=2)
    cerrada = serializers.BooleanField()
    puede_responder = serializers.BooleanField()
    respuesta = RespuestaResumenSerializer(allow_null=True)
    nota = serializers.CharField()


class ResponderCotizacionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=RespuestaCotizacion.DECISIONES)
    comentario = serializers.CharField(
        max_length=500, required=False, allow_blank=True, default=""
    )


class RespuestaCotizacionPersonalSerializer(serializers.ModelSerializer):
    class Meta:
        model = RespuestaCotizacion
        fields = ["decision", "comentario", "total_respondido", "respondida_en"]
        read_only_fields = fields


class AbonoSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    monto = serializers.DecimalField(max_digits=10, decimal_places=2)
    fecha = serializers.DateTimeField()


class EstadoCuentaSerializer(serializers.Serializer):
    codigo = serializers.CharField()
    total_cerrado = serializers.BooleanField()
    total = serializers.DecimalField(max_digits=10, decimal_places=2, allow_null=True)
    pagado = serializers.DecimalField(max_digits=10, decimal_places=2)
    saldo = serializers.DecimalField(max_digits=10, decimal_places=2, allow_null=True)
    anticipo_definido = serializers.BooleanField(
        help_text="Falso mientras el taller no defina su política de anticipo."
    )
    abonos = AbonoSerializer(many=True)


class ComprobanteSerializer(serializers.Serializer):
    numero = serializers.CharField()
    codigo_pedido = serializers.CharField()
    cliente = serializers.CharField()
    prenda = serializers.CharField()
    monto = serializers.DecimalField(max_digits=10, decimal_places=2)
    fecha = serializers.DateTimeField()
    total_pedido = serializers.DecimalField(max_digits=10, decimal_places=2)
    pagado_a_la_fecha = serializers.DecimalField(max_digits=10, decimal_places=2)
    saldo_despues = serializers.DecimalField(max_digits=10, decimal_places=2)


class ValorMedidaSerializer(serializers.Serializer):
    codigo = serializers.CharField()
    nombre = serializers.CharField()
    valor_cm = serializers.FloatField()


class TomaMedidaPortalSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    fecha = serializers.DateTimeField()
    categoria = serializers.CharField()
    prenda = serializers.CharField(allow_null=True)
    valores = ValorMedidaSerializer(many=True)


class ServicioReferencialSerializer(serializers.ModelSerializer):
    class Meta:
        model = Servicio
        fields = [
            "id",
            "codigo",
            "nombre",
            "categoria",
            "descripcion",
            "unidad",
            "tarifa_base",
            "requiere_valoracion",
        ]
        read_only_fields = fields


class FotoSolicitudSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    creada_en = serializers.DateTimeField()


class SolicitudSerializer(serializers.ModelSerializer):
    tiene_foto = serializers.SerializerMethodField()
    fotos = FotoSolicitudSerializer(many=True, read_only=True)
    servicio_nombre = serializers.CharField(
        source="servicio.nombre", allow_null=True, default=None, read_only=True
    )

    class Meta:
        model = SolicitudCliente
        fields = [
            "id",
            "tipo",
            "descripcion",
            "fecha_preferida",
            "estado",
            "respuesta",
            "revisada_en",
            "creada_en",
            "tiene_foto",
            "fotos",
            "servicio",
            "servicio_nombre",
            "monto_cotizado",
        ]
        read_only_fields = fields

    def get_tiene_foto(self, obj) -> bool:
        return len(obj.fotos.all()) > 0


class SolicitudPersonalSerializer(SolicitudSerializer):
    cliente_id = serializers.IntegerField(source="cliente.id")
    cliente_nombre = serializers.CharField(source="cliente.nombre")
    cliente_telefono = serializers.CharField(source="cliente.telefono", allow_null=True)

    class Meta(SolicitudSerializer.Meta):
        fields = SolicitudSerializer.Meta.fields + [
            "cliente_id",
            "cliente_nombre",
            "cliente_telefono",
        ]
        read_only_fields = fields


class CrearSolicitudSerializer(serializers.Serializer):
    tipo = serializers.ChoiceField(choices=SolicitudCliente.TIPOS)
    descripcion = serializers.CharField(max_length=1000)
    fecha_preferida = serializers.DateField(required=False, allow_null=True)
    servicio = serializers.IntegerField(required=False, allow_null=True)
    # Varias imágenes en el campo repetido «fotos»; «foto» (una) se conserva.
    fotos = serializers.ListField(child=serializers.FileField(), required=False)
    foto = serializers.FileField(required=False, allow_null=True)


class RevisarSolicitudSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(
        choices=[
            (SolicitudCliente.APROBADA, "Aprobada"),
            (SolicitudCliente.RECHAZADA, "Rechazada"),
        ]
    )
    respuesta = serializers.CharField(
        max_length=500, required=False, allow_blank=True, default=""
    )
    # Solo al aprobar una solicitud de cotización; la regla está en services.
    monto_cotizado = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, default=None
    )


class FiltroSolicitudesSerializer(serializers.Serializer):
    estado = serializers.ChoiceField(choices=SolicitudCliente.ESTADOS, required=False)
    tipo = serializers.ChoiceField(choices=SolicitudCliente.TIPOS, required=False)


class AccesoPortalSerializer(serializers.Serializer):
    tiene_acceso = serializers.BooleanField()
    correo = serializers.EmailField(allow_null=True)
    tiene_contrasena = serializers.BooleanField()
    debe_cambiar_contrasena = serializers.BooleanField()


class DarAccesoPortalSerializer(serializers.Serializer):
    """Contraseña temporal opcional que recepción entrega en persona."""

    password_temporal = serializers.CharField(
        max_length=128,
        trim_whitespace=False,
        write_only=True,
        required=False,
        allow_blank=True,
    )


class RegistroClienteSerializer(serializers.Serializer):
    """«Crear cuenta» del portal: el cliente se registra solo (08/12/2026)."""

    nombre = serializers.CharField(max_length=100)
    email = serializers.EmailField()
    password = serializers.CharField(
        max_length=128, trim_whitespace=False, write_only=True
    )


class CredencialGoogleSerializer(serializers.Serializer):
    """Token de identidad de Google (no OAuth code)."""

    credential = serializers.CharField(
        write_only=True, trim_whitespace=True, max_length=8192
    )


class TokensSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()


class SolicitudEnviadaSerializer(serializers.Serializer):
    """Respuesta 202: la cuenta quedó pendiente de aprobación de recepción."""

    estado = serializers.CharField()
    detalle = serializers.CharField()


class SolicitudCuentaSerializer(serializers.ModelSerializer):
    """Solicitud de cuenta del portal, para recepción (08/12/2026)."""

    nombre = serializers.CharField(source="usuario.nombre")
    correo = serializers.EmailField(source="usuario.email")
    revisada_por_nombre = serializers.CharField(
        source="revisada_por.nombre", allow_null=True, default=None
    )
    ficha_existente = serializers.SerializerMethodField()

    class Meta:
        model = SolicitudCuenta
        fields = [
            "id",
            "nombre",
            "correo",
            "metodo",
            "estado",
            "creada_en",
            "revisada_en",
            "revisada_por_nombre",
            "motivo",
            "ficha_existente",
        ]
        read_only_fields = fields

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_ficha_existente(self, solicitud):
        """Ficha del taller con ese correo, a la que se ligará la cuenta."""
        from . import services

        if solicitud.estado == SolicitudCuenta.APROBADA:
            ficha = getattr(solicitud.usuario, "perfil_cliente", None)
        else:
            ficha = services.ficha_existente(solicitud)
        if ficha is None:
            return None
        return {"id": ficha.id, "nombre": ficha.nombre, "telefono": ficha.telefono}


class FiltroSolicitudesCuentaSerializer(serializers.Serializer):
    estado = serializers.ChoiceField(choices=SolicitudCuenta.ESTADOS, required=False)


class RechazarSolicitudCuentaSerializer(serializers.Serializer):
    motivo = serializers.CharField(
        max_length=300, required=False, allow_blank=True, default=""
    )
