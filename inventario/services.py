"""Reglas de telas y descuento atómico al iniciar confección (RF-13/14)."""

import base64
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import F, Prefetch
from django.utils import timezone

from pedidos.models import Pedido

from .models import ColorTela, Tela, UsoTela


class DatosInventarioInvalidos(Exception):
    """Datos de tela o consumo inválidos."""


class StockInsuficiente(Exception):
    """No hay metros suficientes para iniciar el pedido."""


class TelaNoEncontrada(Exception):
    """Una tela solicitada no está en inventario."""


class TelaSinImagen(Exception):
    """La tela todavía no tiene foto."""


class ColorNoEncontrado(Exception):
    """El color no existe o no pertenece a la tela."""


MAX_COLORES = 20
MAX_LARGO_COLOR = 40
MAX_BYTES_IMAGEN = 2 * 1024 * 1024
# Firmas de archivo aceptadas; se revisan los bytes, no el nombre ni el tipo
# que declara el cliente.
_FIRMAS_IMAGEN = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
)


def normalizar_colores(colores) -> list[str]:
    """Limpia la lista de colores: sin vacíos ni repetidos (sin distinguir mayúsculas)."""
    if colores is None:
        return []
    if not isinstance(colores, (list, tuple)):
        raise DatosInventarioInvalidos("Los colores deben enviarse como una lista.")
    resultado: list[str] = []
    vistos: set[str] = set()
    for color in colores:
        if not isinstance(color, str):
            raise DatosInventarioInvalidos("Cada color debe ser un texto.")
        limpio = " ".join(color.split())
        if not limpio:
            continue
        if len(limpio) > MAX_LARGO_COLOR:
            raise DatosInventarioInvalidos(
                f"Cada color puede tener hasta {MAX_LARGO_COLOR} caracteres."
            )
        clave = limpio.casefold()
        if clave in vistos:
            continue
        vistos.add(clave)
        resultado.append(limpio)
    if len(resultado) > MAX_COLORES:
        raise DatosInventarioInvalidos(
            f"Una tela puede tener hasta {MAX_COLORES} colores disponibles."
        )
    return resultado


def tipo_de_imagen(contenido: bytes) -> str:
    for firma, tipo in _FIRMAS_IMAGEN:
        if contenido.startswith(firma):
            return tipo
    if len(contenido) >= 12 and contenido[:4] == b"RIFF" and contenido[8:12] == b"WEBP":
        return "image/webp"
    raise DatosInventarioInvalidos("La imagen debe ser JPG, PNG o WebP.")


def _validar_imagen(contenido: bytes) -> str:
    if not contenido:
        raise DatosInventarioInvalidos("Selecciona una imagen.")
    if len(contenido) > MAX_BYTES_IMAGEN:
        raise DatosInventarioInvalidos("La imagen no puede superar 2 MB.")
    return tipo_de_imagen(contenido)


def guardar_imagen_tela(tela: Tela, contenido: bytes) -> Tela:
    tela.imagen_tipo = _validar_imagen(contenido)
    tela.imagen = contenido
    tela.imagen_actualizada_en = timezone.now()
    tela.save(update_fields=["imagen", "imagen_tipo", "imagen_actualizada_en"])
    return tela


def quitar_imagen_tela(tela: Tela) -> Tela:
    tela.imagen = None
    tela.imagen_tipo = ""
    tela.imagen_actualizada_en = None
    tela.save(update_fields=["imagen", "imagen_tipo", "imagen_actualizada_en"])
    return tela


def imagen_como_data_url(tela) -> str:
    """Data URL de la foto de una tela o de uno de sus colores."""
    if not tela.imagen:
        raise TelaSinImagen
    codificada = base64.b64encode(bytes(tela.imagen)).decode("ascii")
    return f"data:{tela.imagen_tipo};base64,{codificada}"


def _sincronizar_colores(tela: Tela, nombres: list[str]) -> None:
    """Deja un ColorTela por nombre, en el mismo orden.

    Un color que solo cambia de mayúsculas conserva su foto; un color quitado
    de la lista se borra junto con su foto.
    """
    existentes = {
        color.nombre.casefold(): color
        for color in ColorTela.objects.filter(tela=tela).defer("imagen")
    }
    conservar = []
    for orden, nombre in enumerate(nombres):
        color = existentes.get(nombre.casefold())
        if color is None:
            color = ColorTela.objects.create(tela=tela, nombre=nombre, orden=orden)
        elif color.nombre != nombre or color.orden != orden:
            color.nombre = nombre
            color.orden = orden
            color.save(update_fields=["nombre", "orden"])
        conservar.append(color.pk)
    ColorTela.objects.filter(tela=tela).exclude(pk__in=conservar).delete()


def obtener_color(tela_id: int, color_id: int) -> ColorTela:
    color = (
        ColorTela.objects.select_related("tela")
        .filter(tela_id=tela_id, pk=color_id)
        .first()
    )
    if color is None:
        if not Tela.objects.filter(pk=tela_id).exists():
            raise TelaNoEncontrada
        raise ColorNoEncontrado
    return color


def guardar_imagen_color(color: ColorTela, contenido: bytes) -> ColorTela:
    color.imagen_tipo = _validar_imagen(contenido)
    color.imagen = contenido
    color.imagen_actualizada_en = timezone.now()
    color.save(update_fields=["imagen", "imagen_tipo", "imagen_actualizada_en"])
    return color


def quitar_imagen_color(color: ColorTela) -> ColorTela:
    color.imagen = None
    color.imagen_tipo = ""
    color.imagen_actualizada_en = None
    color.save(update_fields=["imagen", "imagen_tipo", "imagen_actualizada_en"])
    return color


def _con_colores(consulta):
    # Las fotos no se cargan en los listados: se piden aparte por color.
    return consulta.prefetch_related(
        Prefetch("colores", queryset=ColorTela.objects.defer("imagen"))
    )


def _decimal_positivo(valor, etiqueta: str) -> Decimal:
    if isinstance(valor, bool):
        raise DatosInventarioInvalidos(f"{etiqueta} debe ser numérico.")
    try:
        decimal = Decimal(str(valor))
    except (InvalidOperation, ValueError):
        raise DatosInventarioInvalidos(
            f"{etiqueta} debe ser un número válido."
        ) from None
    if (
        not decimal.is_finite()
        or decimal <= 0
        or decimal.quantize(Decimal("0.01")) != decimal
    ):
        raise DatosInventarioInvalidos(
            f"{etiqueta} debe ser mayor que cero y usar hasta dos decimales."
        )
    return decimal


def listar_telas():
    # La foto no se carga en los listados: se pide aparte en /telas/{id}/imagen/.
    return _con_colores(Tela.objects.defer("imagen")).order_by("nombre", "id")


def listar_telas_stock_bajo():
    return (
        _con_colores(Tela.objects.defer("imagen"))
        .filter(metros_disponibles__lte=F("stock_minimo"))
        .order_by("metros_disponibles", "nombre", "id")
    )


def crear_tela(datos: dict) -> Tela:
    metros = Decimal(str(datos["metros_disponibles"]))
    precio = _decimal_positivo(datos["precio_metro"], "El precio por metro")
    minimo = Decimal(str(datos.get("stock_minimo", 5)))
    if (
        not metros.is_finite()
        or metros < 0
        or metros.quantize(Decimal("0.01")) != metros
    ):
        raise DatosInventarioInvalidos(
            "Los metros disponibles no pueden ser negativos ni superar dos decimales."
        )
    if (
        not minimo.is_finite()
        or minimo < 0
        or minimo.quantize(Decimal("0.01")) != minimo
    ):
        raise DatosInventarioInvalidos(
            "El stock mínimo no puede ser negativo ni superar dos decimales."
        )
    colores = normalizar_colores(datos.get("colores_disponibles"))
    with transaction.atomic():
        tela = Tela.objects.create(
            nombre=datos["nombre"].strip(),
            color=datos["color"].strip(),
            metros_disponibles=metros,
            precio_metro=precio,
            proveedor=datos["proveedor"].strip(),
            stock_minimo=minimo,
            colores_disponibles=colores,
        )
        _sincronizar_colores(tela, colores)
    return obtener_tela(tela.pk)


def obtener_tela(tela_id: int) -> Tela:
    tela = _con_colores(Tela.objects.filter(pk=tela_id)).first()
    if tela is None:
        raise TelaNoEncontrada
    return tela


def editar_tela(tela: Tela, datos: dict) -> Tela:
    for campo in ("nombre", "color", "proveedor"):
        if campo in datos:
            setattr(tela, campo, datos[campo].strip())
    if "metros_disponibles" in datos:
        try:
            metros = Decimal(str(datos["metros_disponibles"]))
        except (InvalidOperation, ValueError):
            raise DatosInventarioInvalidos(
                "Los metros disponibles deben ser un número válido."
            ) from None
        if (
            not metros.is_finite()
            or metros < 0
            or metros.quantize(Decimal("0.01")) != metros
        ):
            raise DatosInventarioInvalidos(
                "Los metros disponibles no pueden ser negativos ni superar dos decimales."
            )
        tela.metros_disponibles = metros
    if "precio_metro" in datos:
        tela.precio_metro = _decimal_positivo(
            datos["precio_metro"], "El precio por metro"
        )
    if "stock_minimo" in datos:
        try:
            minimo = Decimal(str(datos["stock_minimo"]))
        except (InvalidOperation, ValueError):
            raise DatosInventarioInvalidos(
                "El stock mínimo debe ser un número válido."
            ) from None
        if (
            not minimo.is_finite()
            or minimo < 0
            or minimo.quantize(Decimal("0.01")) != minimo
        ):
            raise DatosInventarioInvalidos(
                "El stock mínimo no puede ser negativo ni superar dos decimales."
            )
        tela.stock_minimo = minimo
    with transaction.atomic():
        if "colores_disponibles" in datos:
            tela.colores_disponibles = normalizar_colores(datos["colores_disponibles"])
            _sincronizar_colores(tela, tela.colores_disponibles)
        tela.save()
    return obtener_tela(tela.pk)


def registrar_consumos(pedido, usos: list[dict], usuario) -> list[UsoTela]:
    """Guarda el consumo propuesto sin descontar stock; recepción o admin."""
    if getattr(usuario, "rol", None) not in {"administradora", "recepcionista"}:
        raise PermissionError(
            "Solo administración o recepción puede registrar consumos."
        )
    if pedido.estado != "PENDIENTE":
        raise DatosInventarioInvalidos(
            "Los consumos solo se pueden registrar mientras el pedido está pendiente."
        )
    if not usos:
        raise DatosInventarioInvalidos("Indica al menos una tela y sus metros usados.")

    requeridos: dict[int, Decimal] = {}
    for uso in usos:
        tela_id = uso.get("tela")
        if isinstance(tela_id, bool) or not isinstance(tela_id, int) or tela_id < 1:
            raise DatosInventarioInvalidos("Cada uso debe indicar una tela válida.")
        metros = _decimal_positivo(uso.get("metros_usados"), "Los metros usados")
        requeridos[tela_id] = requeridos.get(tela_id, Decimal(0)) + metros

    with transaction.atomic():
        pedido = Pedido.objects.select_for_update().get(pk=pedido.pk)
        if pedido.estado != "PENDIENTE":
            raise DatosInventarioInvalidos(
                "Los consumos solo se pueden registrar mientras el pedido está pendiente."
            )
        telas = {
            tela.pk: tela for tela in Tela.objects.filter(pk__in=sorted(requeridos))
        }
        if len(telas) != len(requeridos):
            raise TelaNoEncontrada
        existentes = UsoTela.objects.select_for_update().filter(
            pedido=pedido, vigente=True
        )
        if existentes.filter(confirmado=True).exists():
            raise DatosInventarioInvalidos(
                "El consumo ya fue confirmado y no se puede modificar."
            )
        existentes.filter(confirmado=False).update(
            vigente=False, reemplazado_por=usuario, reemplazado_en=timezone.now()
        )
        return [
            UsoTela.objects.create(
                pedido=pedido,
                tela=telas[tela_id],
                metros_usados=metros,
                registrado_por=usuario,
            )
            for tela_id, metros in requeridos.items()
        ]


def confirmar_consumos(pedido) -> list[UsoTela]:
    """Descuenta atómicamente los consumos guardados al iniciar producción."""
    consumos = list(
        UsoTela.objects.select_for_update()
        .filter(pedido=pedido, confirmado=False, vigente=True)
        .order_by("tela_id", "id")
    )
    if not consumos:
        raise DatosInventarioInvalidos(
            "Recepción debe registrar los consumos antes de iniciar el pedido."
        )

    requeridos: dict[int, Decimal] = {}
    for consumo in consumos:
        requeridos[consumo.tela_id] = (
            requeridos.get(consumo.tela_id, Decimal(0)) + consumo.metros_usados
        )
    telas = {
        tela.pk: tela
        for tela in Tela.objects.select_for_update()
        .filter(pk__in=sorted(requeridos))
        .order_by("pk")
    }
    for tela_id, metros in requeridos.items():
        if tela_id not in telas:
            raise TelaNoEncontrada
        if telas[tela_id].metros_disponibles < metros:
            raise StockInsuficiente(
                f"Stock insuficiente de {telas[tela_id].nombre}: disponibles {telas[tela_id].metros_disponibles} m, solicitados {metros} m."
            )
    for tela_id, metros in requeridos.items():
        tela = telas[tela_id]
        tela.metros_disponibles -= metros
        tela.save(update_fields=["metros_disponibles"])
    UsoTela.objects.filter(pk__in=[item.pk for item in consumos]).update(
        confirmado=True
    )
    return consumos
