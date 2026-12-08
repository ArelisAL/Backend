"""Reglas de clientes y tomas de medidas (DERCAS RF-01/RF-02)."""

from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.db.models import Q

from catalogo import services as catalogo_services
from usuarios import services as usuarios_services

from .models import Cliente, Medida


class ClienteDuplicado(Exception):
    """El teléfono o el correo ya pertenece a otro cliente."""


class ClienteNoEncontrado(Exception):
    """No existe el cliente solicitado."""


class DatosClienteInvalidos(Exception):
    """Los datos del cliente no cumplen el contrato de registro."""


class DatosDeMedidaInvalidos(Exception):
    """La categoría, prenda o valores no coinciden con el catálogo."""


class MedidaSinPermiso(PermissionError):
    """Solo la costurera toma medidas (decisión de la cliente, 01/12/2026)."""


class ClienteConPedidos(Exception):
    """El cliente tiene pedidos y no se puede eliminar."""


def _normalizar_contacto(valor: str | None) -> str | None:
    limpio = (valor or "").strip()
    return limpio or None


def crear_cliente(datos: dict) -> Cliente:
    nombre = datos["nombre"].strip()
    if not nombre:
        raise DatosClienteInvalidos("El nombre del cliente es obligatorio.")
    telefono = _normalizar_contacto(datos.get("telefono"))
    correo = _normalizar_contacto(datos.get("correo"))
    if correo:
        correo = correo.lower()

    if telefono and Cliente.objects.filter(telefono=telefono).exists():
        raise ClienteDuplicado("Cliente ya registrado")
    if correo and Cliente.objects.filter(correo__iexact=correo).exists():
        raise ClienteDuplicado("Cliente ya registrado")

    try:
        with transaction.atomic():
            return Cliente.objects.create(
                nombre=nombre,
                telefono=telefono,
                correo=correo,
                genero=datos.get("genero") or None,
            )
    except IntegrityError as exc:
        # También cubre una colisión concurrente protegida por UNIQUE en BD.
        if (telefono and Cliente.objects.filter(telefono=telefono).exists()) or (
            correo and Cliente.objects.filter(correo__iexact=correo).exists()
        ):
            raise ClienteDuplicado("Cliente ya registrado") from exc
        raise


def listar_clientes(busqueda: str | None = None):
    clientes = Cliente.objects.all()
    termino = (busqueda or "").strip()
    if termino:
        clientes = clientes.filter(
            Q(nombre__icontains=termino)
            | Q(telefono__icontains=termino)
            | Q(correo__icontains=termino)
        )
    return clientes.order_by("nombre", "id")


def obtener_cliente(cliente_id: int) -> Cliente:
    cliente = Cliente.objects.filter(pk=cliente_id).first()
    if cliente is None:
        raise ClienteNoEncontrado
    return cliente


def editar_cliente(cliente: Cliente, datos: dict) -> Cliente:
    """Corrige nombre, teléfono, correo o género; mantiene la regla de no duplicados."""
    if "nombre" in datos:
        nombre = (datos["nombre"] or "").strip()
        if not nombre:
            raise DatosClienteInvalidos("El nombre del cliente es obligatorio.")
        cliente.nombre = nombre
    if "telefono" in datos:
        cliente.telefono = _normalizar_contacto(datos["telefono"])
    if "correo" in datos:
        correo = _normalizar_contacto(datos["correo"])
        cliente.correo = correo.lower() if correo else None
    if "genero" in datos:
        cliente.genero = datos["genero"] or None

    otros = Cliente.objects.exclude(pk=cliente.pk)
    if cliente.telefono and otros.filter(telefono=cliente.telefono).exists():
        raise ClienteDuplicado("Cliente ya registrado")
    if cliente.correo and otros.filter(correo__iexact=cliente.correo).exists():
        raise ClienteDuplicado("Cliente ya registrado")
    if cliente.usuario_id and not cliente.correo:
        raise DatosClienteInvalidos(
            "El cliente tiene acceso al portal: quita el acceso antes de borrar su correo."
        )
    try:
        with transaction.atomic():
            cliente.save(update_fields=["nombre", "telefono", "correo", "genero"])
            if cliente.usuario_id:
                # Portal del cliente: el correo de acceso sigue al de la ficha.
                usuarios_services.cambiar_correo_cuenta_cliente(
                    cliente.usuario, cliente.correo
                )
    except IntegrityError as exc:
        raise ClienteDuplicado("Cliente ya registrado") from exc
    except usuarios_services.CorreoDuplicado as exc:
        raise ClienteDuplicado("Ese correo ya lo usa otra cuenta") from exc
    return cliente


def eliminar_cliente(cliente: Cliente) -> None:
    """Borra un cliente sin pedidos (AGENTS.md §5).

    Con pedidos activos no se puede eliminar; con pedidos entregados tampoco,
    porque los pedidos entregados y su historial no se borran (§4.1.5).
    Sus tomas de medidas se borran con él.
    """
    from pedidos import services as pedidos_services

    activos, entregados = pedidos_services.contar_pedidos_de_cliente(cliente.pk)
    if activos:
        raise ClienteConPedidos(
            "No se puede eliminar: el cliente tiene pedidos activos."
        )
    if entregados:
        raise ClienteConPedidos(
            "No se puede eliminar: el cliente tiene pedidos entregados en su historial."
        )
    with transaction.atomic():
        if cliente.usuario_id:
            # Portal del cliente: la cuenta se desactiva (no se borra).
            usuarios_services.desactivar_cuenta_cliente(cliente.usuario)
        cliente.medidas.all().delete()
        cliente.delete()


def listar_medidas(cliente_id: int, costurera=None):
    if not Cliente.objects.filter(pk=cliente_id).exists():
        raise ClienteNoEncontrado
    medidas = Medida.objects.filter(cliente_id=cliente_id)
    if costurera is not None:
        from pedidos import services as pedidos_services

        asignadas = pedidos_services.prendas_asignadas_de_cliente(costurera, cliente_id)
        ids_prendas = [prenda_id for prenda_id, _ in asignadas]
        consulta = Q(prenda_id__in=ids_prendas)
        if any(categoria == "BEBE" for _, categoria in asignadas):
            consulta |= Q(categoria__nombre="BEBE", prenda__isnull=True)
        if asignadas:
            # Lo que ella misma tomó, aunque haya elegido otra categoría o prenda.
            consulta |= Q(tomada_por=costurera)
        medidas = medidas.filter(consulta)
    return medidas.select_related("categoria", "prenda", "tomada_por")


def ultima_medida(cliente_id: int, prenda_id: int):
    return (
        Medida.objects.filter(cliente_id=cliente_id, prenda_id=prenda_id)
        .select_related("categoria")
        .order_by("-fecha", "-id")
        .first()
    )


def _normalizar_valor_cm(codigo: str, valor) -> float:
    if isinstance(valor, bool) or not isinstance(valor, (str, int, float, Decimal)):
        raise DatosDeMedidaInvalidos(
            f"La medida {codigo} debe ser un número mayor que 0 con hasta un decimal."
        )
    try:
        numero = Decimal(str(valor))
    except (InvalidOperation, ValueError):
        raise DatosDeMedidaInvalidos(
            f"La medida {codigo} debe ser un número mayor que 0 con hasta un decimal."
        ) from None
    if not numero.is_finite() or numero <= 0 or (numero * 10) % 1:
        raise DatosDeMedidaInvalidos(
            f"La medida {codigo} debe ser mayor que 0 y tener hasta un decimal."
        )
    return float(numero)


def registrar_medida(
    cliente: Cliente,
    categoria_codigo: str,
    valores_cm: dict,
    tomada_por,
    prenda_id: int | None = None,
) -> Medida:
    if getattr(tomada_por, "rol", None) != "costurera":
        raise MedidaSinPermiso("Solo la costurera puede tomar las medidas.")
    categoria = catalogo_services.obtener_categoria(categoria_codigo)
    if categoria is None:
        raise DatosDeMedidaInvalidos("La categoría no existe en el catálogo.")

    prenda = None
    if prenda_id is not None:
        try:
            prenda = catalogo_services.obtener_prenda(prenda_id)
        except catalogo_services.PrendaNoEncontrada:
            raise DatosDeMedidaInvalidos(
                "La prenda no existe en el catálogo."
            ) from None
        if prenda.categoria_id != categoria.id:
            raise DatosDeMedidaInvalidos(
                "La prenda no pertenece a la categoría seleccionada."
            )
        requeridas = catalogo_services.listar_medidas_prenda(prenda.id)
        permitidas = {item.tipo_medida.codigo: item for item in requeridas}
        obligatorias = {
            item.tipo_medida.codigo for item in requeridas if not item.opcional
        }
    else:
        if categoria_codigo != "BEBE":
            raise DatosDeMedidaInvalidos("Selecciona una prenda para esta categoría.")
        permitidas = {
            tipo.codigo: tipo
            for tipo in catalogo_services.obtener_tipos_categoria(categoria_codigo)
        }
        obligatorias = set(permitidas)

    if not isinstance(valores_cm, dict):
        raise DatosDeMedidaInvalidos("Envía las medidas como un objeto por código.")
    recibidas = set(valores_cm)
    desconocidas = recibidas - set(permitidas)
    if desconocidas:
        codigo = min(str(item) for item in desconocidas)
        raise DatosDeMedidaInvalidos(
            f"La medida {codigo} no corresponde a la prenda y categoría seleccionadas."
        )
    faltantes = obligatorias - recibidas
    if faltantes:
        codigo = min(faltantes)
        raise DatosDeMedidaInvalidos(f"La medida {codigo} es obligatoria.")

    valores_normalizados = {
        codigo: _normalizar_valor_cm(codigo, valor)
        for codigo, valor in valores_cm.items()
    }
    with transaction.atomic():
        return Medida.objects.create(
            cliente=cliente,
            categoria=categoria,
            prenda=prenda,
            valores_cm=valores_normalizados,
            tomada_por=tomada_por,
        )


def vincular_usuario(cliente: Cliente, usuario) -> Cliente:
    """Liga la cuenta del portal al cliente (portal del cliente, 07/12/2026)."""
    cliente.usuario = usuario
    cliente.save(update_fields=["usuario"])
    return cliente


def obtener_cliente_de_usuario(usuario) -> Cliente | None:
    """Cliente dueño de una cuenta del portal; None si no hay ninguno."""
    if usuario is None or not getattr(usuario, "pk", None):
        return None
    return Cliente.objects.filter(usuario_id=usuario.pk).first()
