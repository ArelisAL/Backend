"""Reglas del portal del cliente (pedido de la cliente, 07/12/2026).

Regla central: un cliente SOLO ve sus propios datos. Cada función de lectura
recibe el ``Cliente`` dueño de la cuenta y filtra por él; un pedido de otro
cliente se trata como inexistente (404) para no revelar que existe.

Decisiones que siguen pendientes (A2.0) y que aquí NO se inventan: impuestos,
descuentos, redondeo, anticipo y qué ocurre después de aceptar o rechazar una
cotización. El portal muestra lo que el taller ya registró y guarda la
respuesta del cliente para que recepción la vea.
"""

import base64
import logging
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Prefetch
from django.utils import timezone
from django.utils.html import escape

from clientes import services as clientes_services
from clientes.models import Cliente
from flujo import services as flujo_services
from inventario import services as inventario_services
from pagos import services as pagos_services
from pedidos import services as pedidos_services
from pedidos.models import Pedido
from servicios import services as servicios_services
from usuarios import correo
from usuarios import services as usuarios_services

from .models import FotoSolicitud, RespuestaCotizacion, SolicitudCliente

logger = logging.getLogger("usuarios")

MAX_BYTES_FOTO_SOLICITUD = 2 * 1024 * 1024


class SinPerfilCliente(PermissionError):
    """La cuenta no está ligada a ningún cliente (403)."""


class NoEncontrado(Exception):
    """El recurso no existe o no es del cliente (404)."""


class DatosInvalidos(Exception):
    """Datos con formato correcto que no cumplen la regla (400)."""


class Conflicto(Exception):
    """El estado actual no permite la acción (409)."""


# --- Cuenta del portal (la gestiona recepción o administración) --------------


def estado_acceso(cliente) -> dict:
    usuario = cliente.usuario
    return {
        "tiene_acceso": bool(usuario and usuario.activo),
        "correo": usuario.email if usuario else cliente.correo,
        "tiene_contrasena": bool(usuario and usuario.has_usable_password()),
        "debe_cambiar_contrasena": bool(
            usuario and usuario.activo and usuario.debe_cambiar_contraseña
        ),
    }


def dar_acceso_portal(cliente, password_temporal: str | None = None) -> dict:
    """Crea o reactiva la cuenta del portal; opcionalmente fija una temporal.

    No se envía ningún correo. El cliente entra con Google usando el correo de
    su ficha. Si recepción define una contraseña temporal (como la
    administradora con el personal), se la entrega en persona y el cliente debe
    cambiarla en su primer ingreso; si ya tenía cuenta, eso la restablece.
    """
    if not cliente.correo:
        raise DatosInvalidos(
            "Registra el correo del cliente antes de darle acceso al portal."
        )
    try:
        with transaction.atomic():
            usuario = cliente.usuario
            if usuario is None:
                usuario = usuarios_services.crear_cuenta_cliente(
                    cliente.nombre, cliente.correo, password_temporal
                )
                clientes_services.vincular_usuario(cliente, usuario)
            elif password_temporal:
                usuarios_services.asignar_contrasena_temporal_cliente(
                    usuario, password_temporal
                )
            else:
                usuarios_services.reactivar_cuenta_cliente(usuario)
    except usuarios_services.CorreoDuplicado:
        raise Conflicto("Ese correo ya lo usa otra cuenta del sistema.") from None
    except usuarios_services.DatosInvalidos as exc:
        raise DatosInvalidos(str(exc)) from None
    return estado_acceso(cliente)


# --- Registro propio del cliente (pedido de Arelis, 08/12/2026) --------------
#
# Antes solo recepción daba acceso al portal; ahora el cliente también puede
# crear su cuenta él mismo («Crear cuenta») o entrar con Google. Google es solo
# para clientes. Regla de seguridad propuesta (para confirmar con Arelis): una
# ficha que el taller ya registró con ese correo solo se liga a la cuenta nueva
# cuando Google verificó el correo; con correo y contraseña (correo sin
# verificar) se rechaza, para que nadie vea pedidos ajenos escribiendo un correo.


class AccesoGoogleSoloClientes(PermissionError):
    """El correo de Google es de una cuenta del personal (403)."""


def _ficha_por_correo(email: str):
    return Cliente.objects.filter(correo__iexact=email).first()


def _nombre_desde_correo(email: str) -> str:
    return email.split("@", 1)[0][:100] or "Cliente"


def registrar_cliente(nombre: str, email: str, password: str) -> dict:
    """«Crear cuenta» con correo y contraseña: ficha nueva + cuenta del portal.

    - Correo de otra cuenta → Conflicto (409): que inicie sesión o recupere.
    - Correo de una ficha ya registrada en el taller → Conflicto (409): debe
      entrar con Google (correo verificado) o pedir acceso en recepción.
    - Contraseña según SEG-03 → DatosInvalidos (400).
    Devuelve el par de tokens para entrar de una vez.
    """
    nombre = (nombre or "").strip()
    email = (email or "").strip().lower()
    if not nombre:
        raise DatosInvalidos("Escribe tu nombre.")
    if usuarios_services.Usuario.objects.filter(email=email).exists():
        raise Conflicto(
            "Ya existe una cuenta con ese correo. Inicia sesión o recupera tu "
            "contraseña."
        )
    if _ficha_por_correo(email) is not None:
        raise Conflicto(
            "Ese correo ya está registrado en el taller. Para proteger tus "
            "datos, entra con Google usando ese correo o pide acceso en "
            "recepción."
        )
    try:
        with transaction.atomic():
            usuario = usuarios_services.registrar_cuenta_cliente(
                nombre, email, password
            )
            ficha = clientes_services.crear_cliente({"nombre": nombre, "correo": email})
            clientes_services.vincular_usuario(ficha, usuario)
    except usuarios_services.DatosInvalidos as exc:
        raise DatosInvalidos(str(exc)) from None
    except (usuarios_services.CorreoDuplicado, clientes_services.ClienteDuplicado):
        raise Conflicto("Ya existe una cuenta con ese correo.") from None
    except clientes_services.DatosClienteInvalidos as exc:
        raise DatosInvalidos(str(exc)) from None
    logger.info("Cliente registrado desde el portal")
    return usuarios_services.emitir_tokens(usuario)


def entrar_con_google(credential: str) -> dict:
    """«Iniciar sesión con Google», solo para clientes.

    - Cuenta de cliente existente y activa → entra.
    - Cuenta del personal → AccesoGoogleSoloClientes (403).
    - Sin cuenta: si el taller ya tiene una ficha con ese correo (verificado por
      Google) y sin cuenta, se crea la cuenta y se liga a esa ficha; si no hay
      ficha, se crea una ficha nueva con el nombre de Google. Sin contraseña:
      podrá crearla luego con «Recuperar con Google».
    Errores de Google (credencial inválida, 503) se propagan desde usuarios.
    """
    datos = usuarios_services.verificar_credencial_google(credential)
    email = datos["email"]
    try:
        usuario = usuarios_services.cuenta_de_cliente_para_google(email)
    except usuarios_services.GoogleSoloClientes as exc:
        raise AccesoGoogleSoloClientes(str(exc)) from None
    if usuario is not None:
        return usuarios_services.emitir_tokens(usuario)

    try:
        with transaction.atomic():
            ficha = _ficha_por_correo(email)
            if ficha is not None and ficha.usuario_id is not None:
                raise Conflicto(
                    "Tu ficha ya tiene una cuenta con otro correo. Consulta en "
                    "recepción."
                )
            nombre = datos["nombre"] or (
                ficha.nombre if ficha else _nombre_desde_correo(email)
            )
            usuario = usuarios_services.registrar_cuenta_cliente(nombre, email, None)
            if ficha is None:
                ficha = clientes_services.crear_cliente(
                    {"nombre": nombre, "correo": email}
                )
            clientes_services.vincular_usuario(ficha, usuario)
    except (usuarios_services.CorreoDuplicado, clientes_services.ClienteDuplicado):
        raise Conflicto("Ya existe una cuenta con ese correo.") from None
    logger.info("Cliente registrado con Google")
    return usuarios_services.emitir_tokens(usuario)


def quitar_acceso_portal(cliente) -> dict:
    if cliente.usuario is None:
        raise Conflicto("El cliente no tiene acceso al portal.")
    usuarios_services.desactivar_cuenta_cliente(cliente.usuario)
    return estado_acceso(cliente)


def cliente_de(usuario):
    """Cliente dueño de la cuenta; sin cliente ligado → SinPerfilCliente."""
    cliente = clientes_services.obtener_cliente_de_usuario(usuario)
    if cliente is None:
        raise SinPerfilCliente("Tu cuenta no está ligada a ningún cliente.")
    return cliente


# --- Pedidos del cliente ----------------------------------------------------


def listar_pedidos(cliente):
    return (
        Pedido.objects.filter(cliente=cliente)
        .select_related("prenda")
        .order_by("-creado_en", "-id")
    )


def obtener_pedido(cliente, codigo: str) -> Pedido:
    pedido = (
        Pedido.objects.select_related("prenda")
        .filter(cliente=cliente, codigo__iexact=codigo)
        .first()
    )
    if pedido is None:
        raise NoEncontrado("El pedido no existe.")
    return pedido


def historial_publico(pedido) -> list[dict]:
    """Cambios de estado sin decir quién los hizo (dato interno del taller)."""
    return [
        {
            "estado_anterior": cambio.estado_anterior,
            "estado_nuevo": cambio.estado_nuevo,
            "fecha_hora": cambio.fecha_hora,
        }
        for cambio in flujo_services.listar_historial(pedido)
    ]


def listar_fotos(pedido):
    return pedidos_services.listar_fotos(pedido)


def foto_de_pedido(pedido, foto_id: int) -> dict:
    try:
        foto = pedidos_services.obtener_foto(pedido, foto_id)
    except pedidos_services.FotoNoEncontrada:
        raise NoEncontrado("La foto no existe.") from None
    return {
        "imagen": pedidos_services.foto_como_data_url(foto),
        "tipo": foto.imagen_tipo,
    }


# --- Cotización -------------------------------------------------------------


def _respuesta(pedido):
    return RespuestaCotizacion.objects.filter(pedido=pedido).first()


def cotizacion(pedido) -> dict:
    """Prendas cotizadas y total. Mientras recepción no cierre el total, el
    importe es provisional y el cliente todavía no puede responder."""
    lineas = [
        {
            "servicio": linea.servicio.nombre,
            "detalle": linea.detalle,
            "cantidad": linea.cantidad,
            "precio_unitario": linea.precio_unitario,
            "subtotal": linea.precio_unitario * linea.cantidad,
        }
        for linea in pedidos_services.listar_servicios_pedido(pedido)
    ]
    cerrada = pedido.total_cerrado_en is not None
    total = (
        pedido.total
        if cerrada
        else sum((linea["subtotal"] for linea in lineas), start=Decimal("0.00"))
    )
    respuesta = _respuesta(pedido)
    return {
        "codigo": pedido.codigo,
        "lineas": lineas,
        "total": total,
        "cerrada": cerrada,
        "puede_responder": cerrada
        and respuesta is None
        and pedido.estado != Pedido.ENTREGADO,
        "respuesta": (
            {
                "decision": respuesta.decision,
                "comentario": respuesta.comentario,
                "total_respondido": respuesta.total_respondido,
                "respondida_en": respuesta.respondida_en,
            }
            if respuesta
            else None
        ),
        "nota": settings.PORTAL_NOTA_COTIZACION,
    }


def responder_cotizacion(
    cliente, codigo: str, decision: str, comentario: str, usuario
) -> RespuestaCotizacion:
    """Guarda la respuesta del cliente. Supuesto (pendiente de A2.0): se
    responde una sola vez; cambiarla o cancelar el pedido lo hace recepción."""
    if decision not in (RespuestaCotizacion.ACEPTADA, RespuestaCotizacion.RECHAZADA):
        raise DatosInvalidos("La respuesta debe ser ACEPTADA o RECHAZADA.")
    with transaction.atomic():
        pedido = obtener_pedido(cliente, codigo)
        pedido = pedidos_services.obtener_pedido_bloqueado_por_codigo(pedido.codigo)
        if pedido.total_cerrado_en is None:
            raise Conflicto("La cotización todavía no está lista.")
        if pedido.estado == Pedido.ENTREGADO:
            raise Conflicto("El pedido ya fue entregado.")
        if _respuesta(pedido) is not None:
            raise Conflicto("Ya respondiste esta cotización.")
        try:
            return RespuestaCotizacion.objects.create(
                pedido=pedido,
                decision=decision,
                comentario=(comentario or "").strip()[:500],
                total_respondido=pedido.total,
                respondida_por=usuario,
            )
        except IntegrityError:
            raise Conflicto("Ya respondiste esta cotización.") from None


def respuesta_para_personal(codigo: str):
    """Respuesta del cliente para recepción/administración (None si no hay)."""
    pedido = Pedido.objects.filter(codigo__iexact=codigo).first()
    if pedido is None:
        raise NoEncontrado("El pedido no existe.")
    return _respuesta(pedido)


# --- Saldo y pagos ----------------------------------------------------------


def _abonos_validos(pedido):
    return [
        pago
        for pago in pagos_services.listar_pagos(pedido.codigo, None)
        if not pago.anulado
    ]


def estado_cuenta(pedido) -> dict:
    """Total, abonado y saldo. El anticipo no se calcula: su política sigue
    pendiente (A2.0), así que solo se listan los abonos registrados."""
    abonos = _abonos_validos(pedido)
    cerrado = pedido.total_cerrado_en is not None
    pagado = sum((pago.monto for pago in abonos), start=Decimal("0.00"))
    return {
        "codigo": pedido.codigo,
        "total_cerrado": cerrado,
        "total": pedido.total if cerrado else None,
        "pagado": pagado,
        "saldo": pagos_services.saldo_pedido(pedido) if cerrado else None,
        "anticipo_definido": False,
        "abonos": [
            {"id": pago.id, "monto": pago.monto, "fecha": pago.fecha} for pago in abonos
        ],
    }


def comprobante(cliente, pedido, pago_id: int) -> dict:
    abonos = _abonos_validos(pedido)
    elegido = next((pago for pago in abonos if pago.id == pago_id), None)
    if elegido is None:
        raise NoEncontrado("El abono no existe.")
    acumulado = sum(
        (
            pago.monto
            for pago in abonos
            if (pago.fecha, pago.id) <= (elegido.fecha, elegido.id)
        ),
        start=Decimal("0.00"),
    )
    return {
        "numero": f"{pedido.codigo}-{elegido.id:05d}",
        "codigo_pedido": pedido.codigo,
        "cliente": cliente.nombre,
        "prenda": pedido.prenda.nombre,
        "monto": elegido.monto,
        "fecha": elegido.fecha,
        "total_pedido": pedido.total,
        "pagado_a_la_fecha": acumulado,
        "saldo_despues": pedido.total - acumulado,
    }


# --- Medidas y catálogo -----------------------------------------------------


def listar_medidas(cliente) -> list[dict]:
    """Tomas de medidas del cliente (solo lectura), con el nombre de cada medida."""
    from catalogo.models import TipoMedida

    tomas = list(clientes_services.listar_medidas(cliente.pk))
    codigos = {codigo for toma in tomas for codigo in (toma.valores_cm or {})}
    nombres = {
        (tipo.categoria_id, tipo.codigo): tipo.nombre
        for tipo in TipoMedida.objects.filter(codigo__in=codigos)
    }
    resultado = []
    for toma in tomas:
        resultado.append(
            {
                "id": toma.id,
                "fecha": toma.fecha,
                "categoria": toma.categoria.get_nombre_display(),
                "prenda": toma.prenda.nombre if toma.prenda_id else None,
                "valores": [
                    {
                        "codigo": codigo,
                        "nombre": nombres.get((toma.categoria_id, codigo), codigo),
                        "valor_cm": valor,
                    }
                    for codigo, valor in (toma.valores_cm or {}).items()
                ],
            }
        )
    return resultado


def catalogo_referencial():
    """Servicios activos del taller. Los marcados «requiere valoración» se
    muestran como precio «desde»: el valor final lo da el taller."""
    return [
        servicio
        for servicio in servicios_services.listar_servicios()
        if servicio.activo
        and (servicio.tarifa_base is not None or servicio.requiere_valoracion)
    ]


# --- Solicitudes de cita, pedido nuevo o cotización -------------------------

MAX_FOTOS_SOLICITUD = 5


def _validar_foto(contenido: bytes) -> str:
    if len(contenido) > MAX_BYTES_FOTO_SOLICITUD:
        raise DatosInvalidos("Cada imagen puede pesar hasta 2 MB.")
    try:
        return inventario_services.tipo_de_imagen(contenido)
    except inventario_services.DatosInventarioInvalidos:
        raise DatosInvalidos("Las imágenes deben ser JPG, PNG o WebP.") from None


def crear_solicitud(cliente, datos: dict, fotos: list[bytes]) -> SolicitudCliente:
    """Cita, pedido nuevo o solicitud de cotización (con imágenes del diseño).

    - Hasta 5 imágenes JPG/PNG/WebP de 2 MB; la cotización exige al menos una.
    - El servicio del catálogo es opcional y debe estar activo.
    """
    descripcion = (datos.get("descripcion") or "").strip()
    if not descripcion:
        raise DatosInvalidos("Cuéntanos qué necesitas.")
    fecha = datos.get("fecha_preferida")
    if fecha and fecha < timezone.localdate():
        raise DatosInvalidos("La fecha preferida no puede ser anterior a hoy.")
    fotos = [contenido for contenido in fotos if contenido]
    if len(fotos) > MAX_FOTOS_SOLICITUD:
        raise DatosInvalidos(f"Puedes enviar hasta {MAX_FOTOS_SOLICITUD} imágenes.")
    if datos["tipo"] == SolicitudCliente.COTIZACION and not fotos:
        raise DatosInvalidos("Adjunta al menos una imagen del diseño que deseas.")
    tipos = [_validar_foto(contenido) for contenido in fotos]
    servicio = None
    servicio_id = datos.get("servicio")
    if servicio_id:
        try:
            servicio = servicios_services.obtener_servicio(servicio_id)
        except servicios_services.ServicioNoEncontrado:
            servicio = None
        if servicio is None or not servicio.activo:
            raise DatosInvalidos("El servicio elegido no está disponible.")
    with transaction.atomic():
        solicitud = SolicitudCliente.objects.create(
            cliente=cliente,
            tipo=datos["tipo"],
            descripcion=descripcion[:1000],
            fecha_preferida=fecha,
            servicio=servicio,
        )
        for contenido, tipo in zip(fotos, tipos, strict=True):
            FotoSolicitud.objects.create(
                solicitud=solicitud, imagen=contenido, imagen_tipo=tipo
            )
    return solicitud


def _con_fotos(consulta):
    return consulta.select_related("cliente", "servicio").prefetch_related(
        Prefetch("fotos", queryset=FotoSolicitud.objects.defer("imagen"))
    )


def listar_solicitudes_de(cliente):
    return _con_fotos(SolicitudCliente.objects.filter(cliente=cliente))


def obtener_solicitud_de(cliente, solicitud_id: int) -> SolicitudCliente:
    solicitud = SolicitudCliente.objects.filter(
        cliente=cliente, pk=solicitud_id
    ).first()
    if solicitud is None:
        raise NoEncontrado("La solicitud no existe.")
    return solicitud


def foto_solicitud(solicitud, foto_id: int | None = None) -> dict:
    """Imagen de la solicitud como data URL; sin id, la primera."""
    fotos = FotoSolicitud.objects.filter(solicitud=solicitud)
    foto = fotos.filter(pk=foto_id).first() if foto_id else fotos.first()
    if foto is None:
        raise NoEncontrado("La imagen no existe.")
    codificada = base64.b64encode(bytes(foto.imagen)).decode("ascii")
    return {
        "imagen": f"data:{foto.imagen_tipo};base64,{codificada}",
        "tipo": foto.imagen_tipo,
    }


def listar_solicitudes(estado: str | None = None, tipo: str | None = None):
    solicitudes = _con_fotos(SolicitudCliente.objects.all())
    if estado:
        solicitudes = solicitudes.filter(estado=estado)
    if tipo:
        solicitudes = solicitudes.filter(tipo=tipo)
    return solicitudes


def obtener_solicitud(solicitud_id: int) -> SolicitudCliente:
    solicitud = _con_fotos(SolicitudCliente.objects.filter(pk=solicitud_id)).first()
    if solicitud is None:
        raise NoEncontrado("La solicitud no existe.")
    return solicitud


def _monto_cotizado(valor) -> Decimal | None:
    if valor in (None, ""):
        return None
    try:
        monto = Decimal(str(valor))
    except (InvalidOperation, ValueError):
        raise DatosInvalidos("El monto cotizado debe ser un número.") from None
    if not monto.is_finite() or monto <= 0 or monto.quantize(Decimal("0.01")) != monto:
        raise DatosInvalidos(
            "El monto cotizado debe ser mayor que cero y tener hasta dos decimales."
        )
    return monto


def revisar_solicitud(
    solicitud_id: int, decision: str, respuesta: str, actor, monto_cotizado=None
) -> SolicitudCliente:
    """Recepción o administración aprueba o rechaza. Aprobar NO crea el pedido:
    recepción lo registra como siempre, con prenda, fecha y prendas cotizadas.

    En una solicitud de cotización, al aprobar, recepción puede escribir el
    monto que cotiza (lo decide ella; el sistema no lo calcula)."""
    if decision not in (SolicitudCliente.APROBADA, SolicitudCliente.RECHAZADA):
        raise DatosInvalidos("La decisión debe ser APROBADA o RECHAZADA.")
    monto = _monto_cotizado(monto_cotizado)
    with transaction.atomic():
        solicitud = (
            SolicitudCliente.objects.select_for_update().filter(pk=solicitud_id).first()
        )
        if solicitud is None:
            raise NoEncontrado("La solicitud no existe.")
        if solicitud.estado != SolicitudCliente.PENDIENTE:
            raise Conflicto("La solicitud ya fue revisada.")
        if monto is not None and (
            solicitud.tipo != SolicitudCliente.COTIZACION
            or decision != SolicitudCliente.APROBADA
        ):
            raise DatosInvalidos(
                "El monto solo se indica al aprobar una solicitud de cotización."
            )
        solicitud.monto_cotizado = monto
        solicitud.estado = decision
        solicitud.respuesta = (respuesta or "").strip()[:500]
        solicitud.revisada_por = actor
        solicitud.revisada_en = timezone.now()
        solicitud.save(
            update_fields=[
                "estado",
                "respuesta",
                "monto_cotizado",
                "revisada_por",
                "revisada_en",
            ]
        )
    return obtener_solicitud(solicitud_id)


# --- Avisos por correo ------------------------------------------------------

MENSAJES_ESTADO = {
    Pedido.EN_PROCESO: (
        "Tu pedido {codigo} está en proceso",
        "Ya empezamos a trabajar en tu {prenda}.",
    ),
    Pedido.TERMINADO: (
        "Tu pedido {codigo} está listo para retirar",
        (
            "Tu {prenda} está terminada y lista para retirar en el taller. "
            "Revisa tu saldo en el portal antes de venir."
        ),
    ),
    Pedido.ENTREGADO: (
        "Tu pedido {codigo} fue entregado",
        "Registramos la entrega de tu {prenda}. ¡Gracias por confiar en Fran-Costuras!",
    ),
}


def avisar_cambio_estado(pedido_id: int, estado_nuevo: str) -> bool:
    """Envía al cliente el aviso del nuevo estado de su pedido.

    Solo si los avisos están encendidos (AVISOS_CLIENTE_CORREO) y el cliente
    tiene acceso activo al portal. Se llama después de confirmar la
    transacción (on_commit robusto): un fallo de correo no deshace el cambio.
    """
    if not settings.AVISOS_CLIENTE_CORREO or estado_nuevo not in MENSAJES_ESTADO:
        return False
    pedido = (
        Pedido.objects.select_related("cliente__usuario", "prenda")
        .filter(pk=pedido_id)
        .first()
    )
    usuario = pedido.cliente.usuario if pedido else None
    if usuario is None or not usuario.activo:
        return False
    asunto, cuerpo = MENSAJES_ESTADO[estado_nuevo]
    datos = {"codigo": pedido.codigo, "prenda": pedido.prenda.nombre.lower()}
    asunto = asunto.format(**datos)
    cuerpo = cuerpo.format(**datos)
    enlace = f"{settings.URL_PORTAL_CLIENTE}/pedidos/{pedido.codigo}"
    html = (
        '<div style="font-family:Arial,sans-serif;color:#45405A;max-width:520px">'
        '<h2 style="color:#7250B5">Fran-Costuras</h2>'
        f"<p>Hola {escape(pedido.cliente.nombre)}:</p>"
        f"<p>{escape(cuerpo)}</p>"
        f'<p><a href="{escape(enlace)}" style="display:inline-block;'
        "padding:12px 20px;background:#7250B5;color:#FFFFFF;border-radius:8px;"
        'text-decoration:none">Ver mi pedido</a></p>'
        "</div>"
    )
    texto = f"Hola {pedido.cliente.nombre}:\n\n{cuerpo}\n\nVer mi pedido: {enlace}\n"
    enviado = correo.enviar_correo(usuario.email, asunto, html, texto)
    logger.info(
        "Aviso de estado al cliente: %s", "enviado" if enviado else "no enviado"
    )
    return enviado
