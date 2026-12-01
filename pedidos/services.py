"""Reglas de pedidos (DERCAS RF-04..08)."""

from datetime import date
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from catalogo import services as catalogo_services
from clientes import services as clientes_services

from .models import Pedido


class PedidoNoEncontrado(Exception):
    """El pedido no existe o no pertenece a la costurera."""


class DatosPedidoInvalidos(Exception):
    """Los datos no cumplen los criterios de pedido."""


class CodigoPedidoEnConflicto(Exception):
    """No se pudo reservar un código único."""


def _siguiente_codigo() -> str:
    mayor = 0
    for codigo in Pedido.objects.filter(codigo__startswith="FC-").values_list(
        "codigo", flat=True
    ):
        sufijo = codigo.removeprefix("FC-")
        if sufijo.isdigit():
            mayor = max(mayor, int(sufijo))
    return f"FC-{mayor + 1:04d}"


def crear_pedido(datos: dict) -> Pedido:
    try:
        cliente = clientes_services.obtener_cliente(datos["cliente"])
    except clientes_services.ClienteNoEncontrado:
        raise DatosPedidoInvalidos("El cliente seleccionado no existe.")
    try:
        prenda = catalogo_services.obtener_prenda(datos["prenda"])
    except catalogo_services.PrendaNoEncontrada:
        raise DatosPedidoInvalidos("La prenda seleccionada no existe en el catálogo.")
    fecha_entrega = datos["fecha_entrega"]
    if fecha_entrega < timezone.localdate():
        raise DatosPedidoInvalidos("La fecha de entrega no puede ser anterior a hoy.")

    for _ in range(3):
        try:
            with transaction.atomic():
                return Pedido.objects.create(
                    codigo=_siguiente_codigo(),
                    cliente=cliente,
                    prenda=prenda,
                    descripcion=datos.get("descripcion", "").strip(),
                    fecha_entrega=fecha_entrega,
                )
        except IntegrityError:
            if _ == 2:
                raise CodigoPedidoEnConflicto from None
    raise CodigoPedidoEnConflicto


def listar_pedidos(
    usuario,
    busqueda: str | None = None,
    incluir_entregados=False,
    estado: str | None = None,
):
    pedidos = Pedido.objects.select_related("cliente", "prenda", "costurera")
    if getattr(usuario, "rol", None) == "costurera":
        pedidos = pedidos.filter(costurera=usuario)
    if not incluir_entregados:
        pedidos = pedidos.exclude(estado=Pedido.ENTREGADO)
    if estado:
        pedidos = pedidos.filter(estado=estado)
    termino = (busqueda or "").strip()
    if termino:
        pedidos = pedidos.filter(
            Q(codigo__iexact=termino) | Q(cliente__nombre__icontains=termino)
        )
    return pedidos.order_by("fecha_entrega", "id")


def obtener_pedido_por_codigo(codigo: str, usuario) -> Pedido:
    pedido = (
        Pedido.objects.select_related("cliente", "prenda", "costurera")
        .filter(codigo__iexact=codigo)
        .first()
    )
    if pedido is None:
        raise PedidoNoEncontrado
    if (
        getattr(usuario, "rol", None) == "costurera"
        and pedido.costurera_id != usuario.pk
    ):
        raise PermissionError("No tienes permiso para consultar este pedido.")
    return pedido


def ultimas_medidas(pedido: Pedido):
    return clientes_services.ultima_medida(pedido.cliente_id, pedido.prenda_id)


def prendas_asignadas_de_cliente(costurera, cliente_id: int):
    return list(
        Pedido.objects.filter(cliente_id=cliente_id, costurera=costurera)
        .values_list("prenda_id", "prenda__categoria__nombre")
        .distinct()
    )


def puede_trabajar_con_medidas(costurera, cliente_id: int) -> bool:
    """La costurera toma medidas de los clientes que tienen pedidos suyos.

    Elige libremente la categoría (Mujer, Hombre, Niño/a, Bebé) y la prenda
    del catálogo: el cuerpo de la persona no siempre coincide con la prenda
    con la que se registró el pedido (corrección del 01/12/2026).
    """
    return Pedido.objects.filter(cliente_id=cliente_id, costurera=costurera).exists()


def contar_pedidos_de_cliente(cliente_id: int) -> tuple[int, int]:
    """Devuelve (activos, entregados) del cliente."""
    pedidos = Pedido.objects.filter(cliente_id=cliente_id)
    entregados = pedidos.filter(estado=Pedido.ENTREGADO).count()
    return pedidos.count() - entregados, entregados


class PedidoNoEditable(Exception):
    """El pedido ya no admite cambios o no se puede eliminar."""


def editar_pedido(pedido: Pedido, datos: dict) -> Pedido:
    """Recepción y administración corrigen los datos del pedido.

    Decisiones de la cliente (01/12/2026): la recepcionista edita el pedido y
    puede cambiar lo que se registró mal. Reglas:

    - Fecha de entrega y descripción: mientras el pedido no esté entregado.
    - Prenda (y con ella la categoría), clienta y costurera: solo mientras el
      pedido siga «Pendiente», porque después ya hay trabajo, tela descontada
      o medidas tomadas para esa prenda.
    - La clienta no cambia si el pedido ya tiene abonos: el dinero quedó a su
      nombre.
    """
    from usuarios import services as usuarios_services

    with transaction.atomic():
        pedido = obtener_pedido_bloqueado_por_codigo(pedido.codigo)
        if pedido.estado == Pedido.ENTREGADO:
            raise PedidoNoEditable("Un pedido entregado ya no se puede modificar.")
        campos = []
        if "fecha_entrega" in datos:
            if datos["fecha_entrega"] < timezone.localdate():
                raise DatosPedidoInvalidos(
                    "La fecha de entrega no puede ser anterior a hoy."
                )
            pedido.fecha_entrega = datos["fecha_entrega"]
            campos.append("fecha_entrega")
        if "descripcion" in datos:
            pedido.descripcion = (datos["descripcion"] or "").strip()
            campos.append("descripcion")

        solo_pendiente = [
            campo for campo in ("prenda", "cliente", "costurera") if campo in datos
        ]
        if solo_pendiente and pedido.estado != Pedido.PENDIENTE:
            raise PedidoNoEditable(
                "La prenda, la clienta y la costurera solo se cambian mientras "
                "el pedido sigue en «Pendiente»."
            )
        if "prenda" in datos:
            try:
                pedido.prenda = catalogo_services.obtener_prenda(datos["prenda"])
            except catalogo_services.PrendaNoEncontrada:
                raise DatosPedidoInvalidos(
                    "La prenda seleccionada no existe en el catálogo."
                ) from None
            campos.append("prenda")
        if "cliente" in datos and datos["cliente"] != pedido.cliente_id:
            if pedido.pagos.exists():
                raise PedidoNoEditable(
                    "No se puede cambiar la clienta: el pedido ya tiene abonos."
                )
            try:
                pedido.cliente = clientes_services.obtener_cliente(datos["cliente"])
            except clientes_services.ClienteNoEncontrado:
                raise DatosPedidoInvalidos(
                    "El cliente seleccionado no existe."
                ) from None
            campos.append("cliente")
        if "costurera" in datos:
            if datos["costurera"] is None:
                pedido.costurera = None
            else:
                costurera = usuarios_services.obtener_costurera_activa(
                    datos["costurera"]
                )
                if costurera is None:
                    raise DatosPedidoInvalidos("Selecciona una costurera activa.")
                pedido.costurera = costurera
            campos.append("costurera")
        if not campos:
            raise DatosPedidoInvalidos("Indica al menos un dato para cambiar.")
        pedido.save(update_fields=campos)
        return pedido


def eliminar_pedido(codigo: str) -> None:
    """Elimina un pedido registrado por error.

    Solo si sigue «Pendiente», sin abonos (ni anulados) y sin historial de
    estados: los pedidos con movimientos se conservan (AGENTS.md §4.1.5). Se
    borran con él sus prendas cotizadas, consumos sin confirmar y fotos.
    """
    from .models import ServicioPedido

    with transaction.atomic():
        pedido = obtener_pedido_bloqueado_por_codigo(codigo)
        if pedido.estado != Pedido.PENDIENTE:
            raise PedidoNoEditable(
                "Solo se puede eliminar un pedido que sigue en «Pendiente»."
            )
        if pedido.pagos.exists():
            raise PedidoNoEditable(
                "No se puede eliminar: el pedido tiene abonos registrados."
            )
        if (
            pedido.historial_estados.exists()
            or pedido.usos_tela.filter(confirmado=True).exists()
        ):
            raise PedidoNoEditable(
                "No se puede eliminar: el pedido ya tiene movimientos registrados."
            )
        pedido.usos_tela.all().delete()
        ServicioPedido.objects.filter(pedido=pedido).delete()
        pedido.delete()


def cambiar_fecha_entrega(pedido: Pedido, fecha: date) -> Pedido:
    if fecha < timezone.localdate():
        raise DatosPedidoInvalidos("La fecha de entrega no puede ser anterior a hoy.")
    pedido.fecha_entrega = fecha
    pedido.save(update_fields=["fecha_entrega"])
    return pedido


def cambiar_nota_interna(pedido: Pedido, nota: str) -> Pedido:
    pedido.nota_interna = nota.strip()
    pedido.save(update_fields=["nota_interna"])
    return pedido


def obtener_pedido_bloqueado_por_codigo(codigo: str) -> Pedido:
    try:
        return Pedido.objects.select_for_update().get(codigo__iexact=codigo)
    except Pedido.DoesNotExist:
        raise PedidoNoEncontrado from None


def guardar_estado(pedido: Pedido, estado: str) -> Pedido:
    pedido.estado = estado
    if estado == Pedido.ENTREGADO:
        pedido.entregado_en = timezone.now()
    pedido.save(update_fields=["estado", "entregado_en"])
    return pedido


def siguiente_estado(estado: str) -> str | None:
    return {
        Pedido.PENDIENTE: Pedido.EN_PROCESO,
        Pedido.EN_PROCESO: Pedido.TERMINADO,
        Pedido.TERMINADO: Pedido.ENTREGADO,
    }.get(estado)


def asignar_costurera(pedido: Pedido, costurera) -> Pedido:
    if pedido.costurera_id is not None:
        raise DatosPedidoInvalidos("El pedido ya tiene una costurera asignada.")
    pedido.costurera = costurera
    pedido.save(update_fields=["costurera"])
    return pedido


# --- Servicios del pedido y cierre del total (auditoría C1) -----------------
# Decisión de la cliente (27/11/2026): el precio de cada prenda sale del
# catálogo de servicios y la recepcionista cierra el total cuando la clienta ya
# no tiene más prendas que añadir. Supuesto mientras A2.0 no defina impuestos,
# descuentos ni redondeo: total = suma de cantidad × tarifa, sin ajustes.


class TotalYaCerrado(Exception):
    """El total del pedido ya se cerró y no admite más cambios."""


# --- Fotos del trabajo (pedido de la cliente, 01/12/2026) -------------------
# La costurera asignada toma fotos mientras el pedido está «En proceso» o
# «Terminado» (para mostrar cómo quedó). Supuesto mientras no se apruebe la
# política de retención de fotos (DERCAS v1.5 §14.6): se guardan en privado,
# con un máximo por pedido, y se pueden quitar mientras no se entregue.

MAX_FOTOS_PEDIDO = 6
MAX_BYTES_FOTO = 2 * 1024 * 1024


class FotoNoEncontrada(Exception):
    """La foto no existe o no es de este pedido."""


def listar_fotos(pedido: Pedido):
    from .models import FotoPedido

    return (
        FotoPedido.objects.filter(pedido=pedido)
        .defer("imagen")
        .select_related("subida_por")
    )


def agregar_foto(pedido: Pedido, contenido: bytes, usuario, nota: str = ""):
    from inventario import services as inventario_services

    from .models import FotoPedido

    if (
        getattr(usuario, "rol", None) != "costurera"
        or pedido.costurera_id != usuario.pk
    ):
        raise PermissionError(
            "Solo la costurera asignada puede agregar fotos del trabajo."
        )
    if pedido.estado not in (Pedido.EN_PROCESO, Pedido.TERMINADO):
        raise PedidoNoEditable(
            "Las fotos se agregan cuando el pedido está «En proceso» o «Terminado»."
        )
    if not contenido:
        raise DatosPedidoInvalidos("Selecciona una foto.")
    if len(contenido) > MAX_BYTES_FOTO:
        raise DatosPedidoInvalidos("La foto no puede superar 2 MB.")
    try:
        tipo = inventario_services.tipo_de_imagen(contenido)
    except inventario_services.DatosInventarioInvalidos:
        raise DatosPedidoInvalidos("La foto debe ser JPG, PNG o WebP.") from None
    with transaction.atomic():
        bloqueado = obtener_pedido_bloqueado_por_codigo(pedido.codigo)
        if FotoPedido.objects.filter(pedido=bloqueado).count() >= MAX_FOTOS_PEDIDO:
            raise PedidoNoEditable(
                f"El pedido ya tiene {MAX_FOTOS_PEDIDO} fotos; quita una para agregar otra."
            )
        return FotoPedido.objects.create(
            pedido=bloqueado,
            imagen=contenido,
            imagen_tipo=tipo,
            estado_pedido=bloqueado.estado,
            nota=(nota or "").strip()[:200],
            subida_por=usuario,
        )


def obtener_foto(pedido: Pedido, foto_id: int):
    from .models import FotoPedido

    foto = FotoPedido.objects.filter(pedido=pedido, pk=foto_id).first()
    if foto is None:
        raise FotoNoEncontrada
    return foto


def foto_como_data_url(foto) -> str:
    import base64

    codificada = base64.b64encode(bytes(foto.imagen)).decode("ascii")
    return f"data:{foto.imagen_tipo};base64,{codificada}"


def quitar_foto(pedido: Pedido, foto_id: int, usuario) -> None:
    foto = obtener_foto(pedido, foto_id)
    rol = getattr(usuario, "rol", None)
    if rol != "administradora" and foto.subida_por_id != usuario.pk:
        raise PermissionError("Solo quien tomó la foto puede quitarla.")
    if pedido.estado == Pedido.ENTREGADO:
        raise PedidoNoEditable("El pedido ya se entregó; sus fotos se conservan.")
    foto.delete()


def listar_servicios_pedido(pedido: Pedido):
    from .models import ServicioPedido

    return ServicioPedido.objects.filter(pedido=pedido).select_related("servicio")


def agregar_servicio_pedido(
    codigo: str, servicio_id: int, cantidad: int, detalle: str, usuario
):
    from servicios import services as servicios_services

    from .models import ServicioPedido

    if cantidad < 1:
        raise DatosPedidoInvalidos("La cantidad debe ser al menos 1.")
    try:
        servicio = servicios_services.obtener_servicio(servicio_id)
    except servicios_services.ServicioNoEncontrado:
        raise DatosPedidoInvalidos("El servicio no existe en el catálogo.") from None
    if not servicio.activo:
        raise DatosPedidoInvalidos("El servicio no está activo en el catálogo.")
    if servicio.tarifa_base is None:
        raise DatosPedidoInvalidos(
            "El servicio no tiene tarifa en el catálogo; pide a la administradora "
            "que la configure."
        )
    with transaction.atomic():
        pedido = obtener_pedido_bloqueado_por_codigo(codigo)
        if pedido.total_cerrado_en is not None:
            raise TotalYaCerrado("El total del pedido ya está cerrado.")
        return ServicioPedido.objects.create(
            pedido=pedido,
            servicio=servicio,
            cantidad=cantidad,
            precio_unitario=servicio.tarifa_base,
            detalle=(detalle or "").strip(),
            registrado_por=usuario,
        )


def quitar_servicio_pedido(codigo: str, linea_id: int) -> None:
    from .models import ServicioPedido

    with transaction.atomic():
        pedido = obtener_pedido_bloqueado_por_codigo(codigo)
        if pedido.total_cerrado_en is not None:
            raise TotalYaCerrado("El total del pedido ya está cerrado.")
        borradas, _ = ServicioPedido.objects.filter(pedido=pedido, pk=linea_id).delete()
        if not borradas:
            raise DatosPedidoInvalidos("La prenda no pertenece a este pedido.")


def editar_servicio_pedido(codigo: str, linea_id: int, datos: dict):
    """Cambia la cantidad o el detalle de una prenda cotizada.

    Pedido de la cliente (01/12/2026). Solo mientras el total siga abierto; el
    precio unitario se conserva tal como se cotizó.
    """
    from .models import ServicioPedido

    with transaction.atomic():
        pedido = obtener_pedido_bloqueado_por_codigo(codigo)
        if pedido.total_cerrado_en is not None:
            raise TotalYaCerrado("El total del pedido ya está cerrado.")
        linea = ServicioPedido.objects.filter(pedido=pedido, pk=linea_id).first()
        if linea is None:
            raise DatosPedidoInvalidos("La prenda no pertenece a este pedido.")
        campos = []
        if "cantidad" in datos:
            if datos["cantidad"] < 1:
                raise DatosPedidoInvalidos("La cantidad debe ser al menos 1.")
            linea.cantidad = datos["cantidad"]
            campos.append("cantidad")
        if "detalle" in datos:
            linea.detalle = (datos["detalle"] or "").strip()
            campos.append("detalle")
        if not campos:
            raise DatosPedidoInvalidos("Indica la cantidad o el detalle.")
        linea.save(update_fields=campos)
        return linea


def cerrar_total(codigo: str, usuario) -> Pedido:
    from .models import ServicioPedido

    with transaction.atomic():
        pedido = obtener_pedido_bloqueado_por_codigo(codigo)
        if pedido.total_cerrado_en is not None:
            raise TotalYaCerrado("El total del pedido ya está cerrado.")
        lineas = list(ServicioPedido.objects.filter(pedido=pedido))
        if not lineas:
            raise DatosPedidoInvalidos(
                "Agrega al menos una prenda del catálogo antes de cerrar el total."
            )
        pedido.total = sum(
            (linea.precio_unitario * linea.cantidad for linea in lineas),
            start=Decimal("0.00"),
        )
        pedido.total_cerrado_en = timezone.now()
        pedido.total_cerrado_por = usuario
        pedido.save(update_fields=["total", "total_cerrado_en", "total_cerrado_por"])
        return pedido
