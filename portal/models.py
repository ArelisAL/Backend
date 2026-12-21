"""Portal del cliente (pedido de la cliente, 07/12/2026).

- RespuestaCotizacion: el cliente acepta o rechaza la cotización (prendas y
  total cerrado por recepción) de su pedido. Solo se registra la respuesta; qué
  pasa después (anticipo, cancelación) sigue pendiente de decisión (A2.0).
- SolicitudCliente: el cliente pide una cita o un pedido nuevo, con foto de
  referencia opcional; recepción o administración la aprueba o la rechaza.
"""

from django.conf import settings
from django.db import models


class RespuestaCotizacion(models.Model):
    ACEPTADA = "ACEPTADA"
    RECHAZADA = "RECHAZADA"
    DECISIONES = [(ACEPTADA, "Aceptada"), (RECHAZADA, "Rechazada")]

    pedido = models.OneToOneField(
        "pedidos.Pedido",
        on_delete=models.PROTECT,
        related_name="respuesta_cotizacion",
    )
    decision = models.CharField(max_length=10, choices=DECISIONES)
    comentario = models.CharField(max_length=500, blank=True)
    # Total que vio el cliente al responder (instantánea).
    total_respondido = models.DecimalField(max_digits=10, decimal_places=2)
    respondida_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="respuestas_cotizacion",
    )
    respondida_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "respuesta de cotización"
        verbose_name_plural = "respuestas de cotización"

    def __str__(self) -> str:
        return f"{self.pedido.codigo}: {self.decision}"


class SolicitudCliente(models.Model):
    CITA = "CITA"
    NUEVO_PEDIDO = "NUEVO_PEDIDO"
    # Pedido de Arelis (08/12/2026): el cliente envía las imágenes del diseño
    # que desea para que recepción lo cotice.
    COTIZACION = "COTIZACION"
    TIPOS = [
        (CITA, "Cita"),
        (NUEVO_PEDIDO, "Nuevo pedido"),
        (COTIZACION, "Solicitud de cotización"),
    ]

    PENDIENTE = "PENDIENTE"
    APROBADA = "APROBADA"
    RECHAZADA = "RECHAZADA"
    # Actividad Formativa #1: el cliente confirma que ya le atendieron una
    # solicitud aprobada («completa»). Solo cambia las opciones del campo.
    COMPLETADA = "COMPLETADA"
    ESTADOS = [
        (PENDIENTE, "Pendiente"),
        (APROBADA, "Aprobada"),
        (RECHAZADA, "Rechazada"),
        (COMPLETADA, "Completada"),
    ]

    cliente = models.ForeignKey(
        "clientes.Cliente", on_delete=models.CASCADE, related_name="solicitudes"
    )
    tipo = models.CharField(max_length=15, choices=TIPOS)
    descripcion = models.TextField(max_length=1000)
    fecha_preferida = models.DateField(blank=True, null=True)
    # Servicio del catálogo que le interesa (opcional).
    servicio = models.ForeignKey(
        "servicios.Servicio",
        on_delete=models.PROTECT,
        related_name="solicitudes_cliente",
        blank=True,
        null=True,
    )
    estado = models.CharField(max_length=10, choices=ESTADOS, default=PENDIENTE)
    respuesta = models.CharField(max_length=500, blank=True)
    # Importe que recepción escribe al cotizar el diseño (no lo calcula el sistema).
    monto_cotizado = models.DecimalField(
        max_digits=10, decimal_places=2, blank=True, null=True
    )
    revisada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="solicitudes_revisadas",
        blank=True,
        null=True,
    )
    revisada_en = models.DateTimeField(blank=True, null=True)
    creada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creada_en", "-id"]
        verbose_name = "solicitud de cliente"
        verbose_name_plural = "solicitudes de clientes"

    def __str__(self) -> str:
        return f"Solicitud {self.pk} · {self.tipo}"


class FotoSolicitud(models.Model):
    """Imagen de referencia o del diseño. Privada: en la base de datos (Vercel
    no guarda archivos) y solo se entrega con sesión."""

    solicitud = models.ForeignKey(
        SolicitudCliente, on_delete=models.CASCADE, related_name="fotos"
    )
    imagen = models.BinaryField(editable=False)
    imagen_tipo = models.CharField(max_length=20)
    creada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["creada_en", "id"]
        verbose_name = "foto de solicitud"
        verbose_name_plural = "fotos de solicitudes"


class SolicitudCuenta(models.Model):
    """Cuenta del portal que el cliente creó solo y que recepción debe aprobar.

    Pedido de Arelis (08/12/2026): las cuentas creadas por el propio cliente
    (con correo y contraseña o con Google) quedan inactivas hasta que recepción
    o la administradora las aprueban. Al aprobar, la cuenta se liga a la ficha
    del taller con ese correo o se crea una ficha nueva. Las cuentas que da
    recepción desde la ficha no pasan por aquí.
    """

    CORREO = "CORREO"
    GOOGLE = "GOOGLE"
    METODOS = [(CORREO, "Correo y contraseña"), (GOOGLE, "Google")]

    PENDIENTE = "PENDIENTE"
    APROBADA = "APROBADA"
    RECHAZADA = "RECHAZADA"
    ESTADOS = [
        (PENDIENTE, "Pendiente"),
        (APROBADA, "Aprobada"),
        (RECHAZADA, "Rechazada"),
    ]

    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="solicitud_cuenta",
    )
    metodo = models.CharField(max_length=10, choices=METODOS)
    estado = models.CharField(max_length=10, choices=ESTADOS, default=PENDIENTE)
    creada_en = models.DateTimeField(auto_now_add=True)
    revisada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="solicitudes_cuenta_revisadas",
        blank=True,
        null=True,
    )
    revisada_en = models.DateTimeField(blank=True, null=True)
    motivo = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = "solicitud de cuenta"
        verbose_name_plural = "solicitudes de cuenta"
        ordering = ["-creada_en", "-id"]

    def __str__(self) -> str:
        return f"{self.usuario.email}: {self.estado}"
