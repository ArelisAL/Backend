"""Representación HTTP de pedidos; las reglas permanecen en services.py."""

from rest_framework import serializers

from .models import FotoPedido, Pedido, ServicioPedido


class FiltroPedidosSerializer(serializers.Serializer):
    q = serializers.CharField(required=False, allow_blank=True, max_length=200)
    incluir_entregados = serializers.BooleanField(required=False, default=False)
    estado = serializers.ChoiceField(choices=Pedido.ESTADOS, required=False)


class CrearPedidoSerializer(serializers.Serializer):
    cliente = serializers.IntegerField(min_value=1)
    prenda = serializers.IntegerField(min_value=1)
    fecha_entrega = serializers.DateField()
    descripcion = serializers.CharField(required=False, allow_blank=True)


class EditarFechaPedidoSerializer(serializers.Serializer):
    fecha_entrega = serializers.DateField()


class EditarPedidoSerializer(serializers.Serializer):
    fecha_entrega = serializers.DateField(required=False)
    descripcion = serializers.CharField(required=False, allow_blank=True)
    prenda = serializers.IntegerField(required=False, min_value=1)
    cliente = serializers.IntegerField(required=False, min_value=1)
    costurera = serializers.IntegerField(required=False, allow_null=True, min_value=1)


class SubirFotoPedidoSerializer(serializers.Serializer):
    imagen = serializers.FileField(allow_empty_file=False)
    nota = serializers.CharField(required=False, allow_blank=True, max_length=200)


class FotoPedidoSerializer(serializers.ModelSerializer):
    subida_por_nombre = serializers.CharField(
        source="subida_por.nombre", read_only=True
    )

    class Meta:
        model = FotoPedido
        fields = [
            "id",
            "estado_pedido",
            "nota",
            "subida_por",
            "subida_por_nombre",
            "creada_en",
        ]
        read_only_fields = fields


class ImagenFotoPedidoSerializer(serializers.Serializer):
    imagen = serializers.CharField(help_text="Foto como data URL (base64).")
    tipo = serializers.CharField()


class EditarNotaPedidoSerializer(serializers.Serializer):
    nota_interna = serializers.CharField(allow_blank=True)


class PedidoSerializer(serializers.ModelSerializer):
    cliente_nombre = serializers.CharField(source="cliente.nombre", read_only=True)
    cliente_genero = serializers.CharField(
        source="cliente.get_genero_display", read_only=True, allow_null=True
    )
    prenda_nombre = serializers.CharField(source="prenda.nombre", read_only=True)
    categoria_codigo = serializers.CharField(
        source="prenda.categoria.nombre", read_only=True
    )
    categoria_nombre = serializers.CharField(
        source="prenda.categoria.get_nombre_display", read_only=True
    )
    costurera_nombre = serializers.CharField(
        source="costurera.nombre", read_only=True, allow_null=True
    )
    medidas_ultima_toma = serializers.SerializerMethodField()

    class Meta:
        model = Pedido
        fields = [
            "id",
            "codigo",
            "cliente",
            "cliente_nombre",
            "cliente_genero",
            "prenda",
            "prenda_nombre",
            "categoria_codigo",
            "categoria_nombre",
            "descripcion",
            "fecha_entrega",
            "estado",
            "costurera",
            "costurera_nombre",
            "nota_interna",
            "total",
            "total_cerrado_en",
            "creado_en",
            "entregado_en",
            "medidas_ultima_toma",
        ]
        read_only_fields = fields

    def get_medidas_ultima_toma(self, pedido) -> dict | None:
        from . import services

        toma = services.ultimas_medidas(pedido)
        if toma is None:
            return None
        return {
            "valores_cm": toma.valores_cm,
            "fecha": toma.fecha,
            "categoria": toma.categoria.nombre,
        }


class PedidoCostureraSerializer(PedidoSerializer):
    """Pedido sin datos financieros: la costurera no ve totales (AGENTS.md §13.1)."""

    class Meta(PedidoSerializer.Meta):
        fields = [campo for campo in PedidoSerializer.Meta.fields if campo != "total"]
        read_only_fields = fields


def serializer_pedido_para(usuario):
    """Elige la representación del pedido según el rol de quien consulta."""
    if getattr(usuario, "rol", None) == "costurera":
        return PedidoCostureraSerializer
    return PedidoSerializer


class AgregarServicioPedidoSerializer(serializers.Serializer):
    servicio = serializers.IntegerField(min_value=1)
    cantidad = serializers.IntegerField(min_value=1, default=1)
    detalle = serializers.CharField(required=False, allow_blank=True, max_length=200)


class EditarServicioPedidoSerializer(serializers.Serializer):
    cantidad = serializers.IntegerField(required=False, min_value=1)
    detalle = serializers.CharField(required=False, allow_blank=True, max_length=200)


class ServicioPedidoSerializer(serializers.ModelSerializer):
    servicio_nombre = serializers.CharField(source="servicio.nombre", read_only=True)
    subtotal = serializers.SerializerMethodField()

    class Meta:
        model = ServicioPedido
        fields = [
            "id",
            "servicio",
            "servicio_nombre",
            "cantidad",
            "precio_unitario",
            "subtotal",
            "detalle",
            "creado_en",
        ]
        read_only_fields = fields

    def get_subtotal(self, linea) -> str:
        return f"{linea.precio_unitario * linea.cantidad:.2f}"
