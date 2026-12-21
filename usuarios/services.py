"""
Reglas de negocio del módulo usuarios (AGENTS.md §4.1, DERCAS §2 y §5.1).

Todo lo de reglas de negocio está aquí: vistas y serializers solo validan el
formato. Funciones (2.2): login, refresh, logout, cambiar contraseña
temporal, crear usuario, listar, editar, desactivar.

Referencias:
- DERCAS §2 (usuarios y roles), DERCAS §5.1 (SEG-01..07).
- Plan M0 §1: C3 (cambio obligatorio) y C4 (RF-M0-01..05).
- AGENTS.md §4.1 (capas), AGENTS.md §10.2 (Backend).
"""

import logging
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import password_validation
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as ValidationErrorDjango
from django.db import IntegrityError, transaction
from django.utils.encoding import force_bytes, force_str
from django.utils.html import escape
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from google.auth.exceptions import TransportError
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from rest_framework_simplejwt.settings import api_settings as simplejwt_settings
from rest_framework_simplejwt.token_blacklist.models import (
    BlacklistedToken,
    OutstandingToken,
)
from rest_framework_simplejwt.tokens import RefreshToken

from . import correo
from .models import (
    ROL_ADMINISTRADORA,
    ROL_CLIENTE,
    ROL_COSTURERA,
    ROL_RECEPCIONISTA,
    Usuario,
)

logger = logging.getLogger("usuarios")


class CredencialesInvalidas(Exception):
    """Usuario inexistente, inactivo o contraseña incorrecta (401)."""


class CuentaEnRevision(Exception):
    """Cuenta creada por el cliente que recepción aún no aprueba (403)."""


class CuentaRechazada(Exception):
    """Cuenta creada por el cliente que recepción rechazó (403)."""


MENSAJE_CUENTA_EN_REVISION = (
    "Tu cuenta está en revisión. Recepción debe aprobarla antes de que "
    "puedas entrar; inténtalo más tarde."
)
MENSAJE_CUENTA_RECHAZADA = (
    "Recepción no aprobó tu cuenta. Si crees que es un error, consulta en el taller."
)


def _revisar_solicitud_de_cuenta(usuario: Usuario) -> None:
    """Cuenta inactiva: si es una cuenta creada por el cliente (portal), explica
    que está en revisión o rechazada; si no, no dice nada (la vista responde 401).

    Solo se llama cuando ya se probó que la persona es dueña de la cuenta
    (contraseña correcta o Google), para no revelar datos a terceros.
    """
    solicitud = getattr(usuario, "solicitud_cuenta", None)
    if solicitud is None:
        return
    if solicitud.estado == "PENDIENTE":
        raise CuentaEnRevision(MENSAJE_CUENTA_EN_REVISION)
    if solicitud.estado == "RECHAZADA":
        raise CuentaRechazada(MENSAJE_CUENTA_RECHAZADA)


class ProveedorGoogleNoDisponible(Exception):
    """La verificación Google no está configurada o no responde (503)."""


class ContrasenaNoObligatoria(Exception):
    """El usuario ya cambió su contraseña; no puede llamar al endpoint (400)."""


class DatosInvalidos(Exception):
    """Datos inválidos para una regla de negocio (400)."""


class CorreoDuplicado(Exception):
    """Ya existe un usuario con ese correo (409, RF-M0-01)."""


class AutoCambioRol(Exception):
    """La administradora intenta cambiarse el rol a sí misma (403, RF-M0-03)."""


class UltimaAdministradora(Exception):
    """Se intenta desactivar a la única administradora activa (409, RF-M0-04)."""


class UsuarioYaInactivo(Exception):
    """El usuario ya estaba desactivado (409)."""


class TokenAjeno(Exception):
    """El refresh enviado pertenece a otro usuario (403, SEG-04)."""


def _normalizar_email(email: str | None) -> str:
    """Normaliza el email a minúsculas para búsquedas y unicidad (DERCAS §2)."""
    return (email or "").strip().lower()


def _buscar_usuario(email: str) -> Usuario | None:
    return Usuario.objects.filter(email=_normalizar_email(email)).first()


def _contrasena_correcta(usuario: Usuario, password: str | None) -> bool:
    return bool(password) and usuario.check_password(password)


def _validar_contrasena_nueva(usuario: Usuario, nueva_contrasena: str | None) -> None:
    """Valida la contraseña por los validadores de Django (SEG-03).

    Longitud mínima 10 + validadores configurados en settings.
    """
    contrasena = nueva_contrasena or ""
    if len(contrasena) < 10:
        raise DatosInvalidos("La contraseña debe tener al menos 10 caracteres")
    try:
        password_validation.validate_password(contrasena, user=usuario)
    except ValidationErrorDjango as exc:
        raise DatosInvalidos("; ".join(exc.messages)) from exc


def _emitir_tokens(usuario: Usuario) -> dict:
    refresh_token = RefreshToken.for_user(usuario)
    return {"access": str(refresh_token.access_token), "refresh": str(refresh_token)}


def _invalidar_refresh_del_usuario(usuario: Usuario) -> None:
    """Pone en blacklist todos los refresh emitidos al usuario (SEG-01)."""
    for pendiente in OutstandingToken.objects.filter(user=usuario):
        BlacklistedToken.objects.get_or_create(token=pendiente)


def login(email: str, password: str | None) -> dict:
    """Autentica al usuario y devuelve los tokens {access, refresh} (2.2, 2.4).

    - Rechaza si el usuario no existe, no está activo o la contraseña es
      incorrecta → CredencialesInvalidas (401).
    - Registra en el log los inicios de sesión fallidos sin datos personales
      (SEG-07).
    """
    usuario = _buscar_usuario(email)
    if usuario is None or not _contrasena_correcta(usuario, password):
        logger.info("Inicio de sesión fallido: credenciales inválidas")
        raise CredencialesInvalidas("Credenciales inválidas")
    if not usuario.activo:
        # Cuenta del portal pendiente o rechazada por recepción (08/12/2026).
        _revisar_solicitud_de_cuenta(usuario)
        logger.info("Inicio de sesión fallido: credenciales inválidas")
        raise CredencialesInvalidas("Credenciales inválidas")
    return _emitir_tokens(usuario)


class GoogleSoloClientes(Exception):
    """El personal del taller intenta usar Google (403, pedido de Arelis 08/12/2026).

    Google es solo para clientes: administradora, recepción y costura entran
    con su correo y contraseña.
    """


MENSAJE_GOOGLE_SOLO_CLIENTES = (
    "El acceso con Google es solo para clientes. "
    "El personal del taller entra con su correo y contraseña."
)


def verificar_credencial_google(credential: str) -> dict:
    """Verifica el ID token de Google y devuelve {"email", "nombre"} verificados.

    La firma, audiencia y expiración se verifican con la biblioteca oficial;
    además se exige correo verificado por Google.
    """
    client_id = getattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "")
    if not client_id:
        raise ProveedorGoogleNoDisponible("El acceso con Google no está configurado")
    solicitud = google_requests.Request()

    def solicitud_limitada(url, method="GET", body=None, headers=None):
        return solicitud(url, method=method, body=body, headers=headers, timeout=5)

    try:
        datos = id_token.verify_oauth2_token(
            credential, solicitud_limitada, audience=client_id
        )
    except TransportError as exc:
        logger.warning("No se pudo contactar al verificador de Google")
        raise ProveedorGoogleNoDisponible(
            "El acceso con Google no está disponible temporalmente"
        ) from exc
    except ValueError as exc:
        logger.info("Verificación Google fallida: credencial inválida")
        raise CredencialesInvalidas("Credenciales inválidas") from exc

    if datos.get("email_verified") is not True or not datos.get("email"):
        logger.info("Verificación Google fallida: correo no verificado")
        raise CredencialesInvalidas("Credenciales inválidas")
    return {
        "email": _normalizar_email(datos["email"]),
        "nombre": str(datos.get("name") or "").strip()[:100],
    }


def cuenta_de_cliente_para_google(email: str) -> Usuario | None:
    """Cuenta del correo verificado por Google, solo si es de un cliente.

    - Sin cuenta → None (el portal crea la cuenta del cliente).
    - Cuenta del personal → GoogleSoloClientes (403).
    - Cuenta de cliente desactivada por el taller → CredencialesInvalidas (401).
    """
    usuario = _buscar_usuario(email)
    if usuario is None:
        return None
    if usuario.rol != ROL_CLIENTE:
        logger.info("Google rechazado: la cuenta es del personal")
        raise GoogleSoloClientes(MENSAJE_GOOGLE_SOLO_CLIENTES)
    if not usuario.activo:
        _revisar_solicitud_de_cuenta(usuario)
        logger.info("Verificación Google fallida: cuenta no disponible")
        raise CredencialesInvalidas("Credenciales inválidas")
    return usuario


def emitir_tokens(usuario: Usuario) -> dict:
    """Par de tokens {access, refresh} para una cuenta ya autenticada."""
    return _emitir_tokens(usuario)


def recuperar_contrasena_con_google(
    credential: str, nueva_contrasena: str | None
) -> None:
    """El cliente crea una contraseña nueva probando con Google que es dueño del
    correo de su cuenta. No necesita correo de Resend.

    - Credencial inválida, correo no verificado o sin cuenta → CredencialesInvalidas.
    - Google es solo para clientes (08/12/2026): cuentas del personal →
      GoogleSoloClientes. La administradora recupera con el enlace por correo;
      recepción y costura las restablece la administradora.
    - Contraseña nueva según SEG-03 → DatosInvalidos.
    - Quita el cambio obligatorio pendiente y cierra las sesiones anteriores.
    """
    datos = verificar_credencial_google(credential)
    usuario = cuenta_de_cliente_para_google(datos["email"])
    if usuario is None:
        logger.info("Verificación Google fallida: cuenta no disponible")
        raise CredencialesInvalidas("Credenciales inválidas")
    _validar_contrasena_nueva(usuario, nueva_contrasena)
    with transaction.atomic():
        usuario.set_password(nueva_contrasena)
        usuario.debe_cambiar_contraseña = False
        usuario.save(update_fields=["password", "debe_cambiar_contraseña"])
        _invalidar_refresh_del_usuario(usuario)
    logger.info("Contraseña restablecida con verificación de Google")


def refresh(refresh_token: str) -> dict:
    """Intercambia el refresh por un nuevo par de tokens (2.2, 2.4, SEG-01).

    - Token inválido, vencido o en blacklist → TokenError → 401 (SEG-01).
    - Rota el refresh (ROTATE_REFRESH_TOKENS) y invalida el anterior.
    """
    token = RefreshToken(refresh_token)
    usuario_id = token.get(simplejwt_settings.USER_ID_CLAIM)
    usuario = Usuario.objects.filter(pk=usuario_id).first() if usuario_id else None
    if usuario is None or not usuario.activo:
        raise CredencialesInvalidas("Usuario no activo")

    access_token = str(token.access_token)
    if simplejwt_settings.ROTATE_REFRESH_TOKENS:
        if simplejwt_settings.BLACKLIST_AFTER_ROTATION:
            token.blacklist()
        token.set_jti()
        token.set_exp()
        token.set_iat()
        token.outstand()
        return {"access": access_token, "refresh": str(token)}
    return {"access": access_token, "refresh": str(refresh_token)}  # pragma: no cover


def logout(refresh_token: str, usuario: Usuario | None = None) -> None:
    """Invalida el refresh (blacklist) sin borrar datos (2.2, 2.4, SEG-01).

    - Token inválido o ya invalidado → TokenError → 401.
    - Si se indica el usuario, el refresh debe ser suyo → TokenAjeno (SEG-04).
    """
    token = RefreshToken(refresh_token)
    if usuario is not None:
        dueno_id = token.get(simplejwt_settings.USER_ID_CLAIM)
        if str(dueno_id) != str(usuario.pk):
            raise TokenAjeno("El token de refresco no pertenece a tu sesión")
    token.blacklist()


def cambiar_contrasena_temporal(
    usuario: Usuario, contrasena_actual: str | None, nueva_contrasena: str | None
) -> dict:
    """Cambia la contraseña temporal del primer ingreso (2.2, SEG-03, C3).

    - Requiere que debe_cambiar_contraseña esté activo (ContrasenaNoObligatoria).
    - Exige la contraseña actual (CredencialesInvalidas si no coincide).
    - Valida la nueva con los validadores de Django (mínimo 10).
    - Marca debe_cambiar_contraseña=False, invalida los refresh anteriores y
      devuelve un par de tokens nuevo (rotación del refresh).
    """
    if not usuario.debe_cambiar_contraseña:
        raise ContrasenaNoObligatoria(
            "Ya cambiaste tu contraseña; no hay nada pendiente de cambiar"
        )
    if not _contrasena_correcta(usuario, contrasena_actual):
        logger.info("Cambio de contraseña rechazado: contraseña actual incorrecta")
        raise CredencialesInvalidas("La contraseña actual no es correcta")
    if contrasena_actual == nueva_contrasena:
        raise DatosInvalidos("La contraseña nueva debe ser distinta de la temporal")
    _validar_contrasena_nueva(usuario, nueva_contrasena)
    with transaction.atomic():
        usuario.set_password(nueva_contrasena)
        usuario.debe_cambiar_contraseña = False
        usuario.save(update_fields=["password", "debe_cambiar_contraseña"])
        _invalidar_refresh_del_usuario(usuario)
        return _emitir_tokens(usuario)


def crear_usuario(datos: dict) -> Usuario:
    """Crea un usuario por la administradora (2.2, RF-M0-01).

    - Correo único → CorreoDuplicado (409).
    - Contraseña temporal válida según SEG-03 → DatosInvalidos (400).
    - Queda con debe_cambiar_contraseña=True.
    """
    email = _normalizar_email(datos["email"])
    if Usuario.objects.filter(email=email).exists():
        raise CorreoDuplicado("Ya existe un usuario con ese correo")
    candidato = Usuario(email=email, nombre=datos["nombre"], rol=datos["rol"])
    _validar_contrasena_nueva(candidato, datos["password"])
    try:
        with transaction.atomic():
            return Usuario.objects.create_user(
                email=email,
                password=datos["password"],
                nombre=datos["nombre"],
                rol=datos["rol"],
                debe_cambiar_contraseña=True,
            )
    except IntegrityError as exc:
        # La restricción única también debe traducir colisiones simultáneas
        # al contrato funcional 409 y no dejar escapar un 500.
        if Usuario.objects.filter(email=email).exists():
            raise CorreoDuplicado("Ya existe un usuario con ese correo") from exc
        raise


def listar_usuarios(rol: str | None = None):
    """Lista los usuarios (2.2, RF-M0-02); paginado en la vista, filtro por rol.

    Las cuentas del portal del cliente solo aparecen si se piden con
    ``rol=cliente``; se gestionan desde la ficha del cliente, no aquí.
    """
    usuarios = Usuario.objects.all().order_by("nombre", "pk")
    if rol:
        return usuarios.filter(rol=rol)
    return usuarios.exclude(rol=ROL_CLIENTE)


def obtener_costurera_activa(usuario_id: int) -> Usuario | None:
    return Usuario.objects.filter(pk=usuario_id, rol="costurera", activo=True).first()


def listar_costureras_activas():
    """Costureras que pueden recibir pedidos (solo id y nombre se exponen)."""
    return Usuario.objects.filter(rol="costurera", activo=True).order_by("nombre", "id")


def editar_usuario(usuario: Usuario, datos: dict, actor: Usuario) -> Usuario:
    """Edita nombre, correo o rol (2.2, RF-M0-03).

    - La administradora no puede cambiarse su propio rol → AutoCambioRol (403).
    - Correo de otro usuario → CorreoDuplicado (409).
    - La desactivación va por desactivar_usuario (RF-M0-04), no por aquí.
    """
    campos_editables = ("nombre", "email", "rol")
    actualizados = {c: v for c, v in datos.items() if c in campos_editables}
    nuevo_rol = actualizados.get("rol")
    if usuario.pk == actor.pk and nuevo_rol and nuevo_rol != usuario.rol:
        raise AutoCambioRol("No puedes cambiar tu propio rol")
    if "email" in actualizados:
        actualizados["email"] = _normalizar_email(actualizados["email"])
        duplicado = Usuario.objects.filter(email=actualizados["email"]).exclude(
            pk=usuario.pk
        )
        if duplicado.exists():
            raise CorreoDuplicado("Ya existe un usuario con ese correo")
    if actualizados:
        try:
            with transaction.atomic():
                for campo, valor in actualizados.items():
                    setattr(usuario, campo, valor)
                usuario.save(update_fields=list(actualizados))
        except IntegrityError as exc:
            if (
                "email" in actualizados
                and Usuario.objects.filter(email=actualizados["email"])
                .exclude(pk=usuario.pk)
                .exists()
            ):
                usuario.refresh_from_db()
                raise CorreoDuplicado("Ya existe un usuario con ese correo") from exc
            raise
    return usuario


def desactivar_usuario(usuario: Usuario) -> Usuario:
    """Desactiva un usuario sin borrarlo (2.2, RF-M0-04).

    - Ya inactivo → UsuarioYaInactivo (409).
    - Única administradora activa → UltimaAdministradora (409).
    - Invalida sus refresh; sus access dejan de valer porque está inactivo.
    """
    if not usuario.activo:
        raise UsuarioYaInactivo("El usuario ya está desactivado")
    with transaction.atomic():
        if usuario.rol == ROL_ADMINISTRADORA:
            otras_activas = (
                Usuario.objects.select_for_update()
                .filter(rol=ROL_ADMINISTRADORA, activo=True)
                .exclude(pk=usuario.pk)
            )
            if not otras_activas.exists():
                raise UltimaAdministradora(
                    "No se puede desactivar a la única administradora activa"
                )
        usuario.activo = False
        usuario.save(update_fields=["activo"])
        _invalidar_refresh_del_usuario(usuario)
    return usuario


def obtener_usuario_actual(usuario: Usuario) -> Usuario:
    """Devuelve el usuario autenticado (auth/yo/; 2.2)."""
    return usuario


# --- Recuperación y restablecimiento de contraseña ---------------------------


class EnlaceInvalido(Exception):
    """Enlace de recuperación inválido, vencido o ya usado (400)."""


class RestablecimientoNoPermitido(Exception):
    """La administradora solo restablece a recepcionistas y costureras (403)."""


ROLES_RESTABLECIBLES_POR_ADMIN = (ROL_RECEPCIONISTA, ROL_COSTURERA)


ROLES_CON_RECUPERACION = (ROL_ADMINISTRADORA, ROL_CLIENTE)


def _url_restablecer(usuario: Usuario) -> str:
    """La administradora vuelve a AdminWeb; el cliente, al portal del Frontend."""
    if usuario.rol == ROL_CLIENTE:
        return settings.URL_RESTABLECER_CONTRASENA_CLIENTE
    return settings.URL_RESTABLECER_CONTRASENA


def _enlace_contrasena(usuario: Usuario) -> str:
    uid = urlsafe_base64_encode(force_bytes(usuario.pk))
    token = default_token_generator.make_token(usuario)
    return f"{_url_restablecer(usuario)}?{urlencode({'uid': uid, 'token': token})}"


def _contenido_correo_recuperacion(usuario: Usuario, enlace: str) -> tuple[str, str]:
    minutos = max(1, settings.PASSWORD_RESET_TIMEOUT // 60)
    nombre = escape(usuario.nombre or "")
    enlace_html = escape(enlace)
    if usuario.rol == ROL_CLIENTE:
        motivo = (
            "Recibimos una solicitud para restablecer la contraseña de tu portal "
            "de cliente."
        )
        boton = "Crear una contraseña nueva"
    else:
        motivo = (
            "Recibimos una solicitud para restablecer la contraseña de tu cuenta "
            "de administración."
        )
        boton = "Crear una contraseña nueva"
    html = (
        '<div style="font-family:Arial,sans-serif;color:#45405A;max-width:520px">'
        '<h2 style="color:#7250B5">Fran-Costuras</h2>'
        f"<p>Hola {nombre}:</p>"
        f"<p>{escape(motivo)}</p>"
        f'<p><a href="{enlace_html}" style="display:inline-block;padding:12px 20px;'
        'background:#7250B5;color:#FFFFFF;border-radius:8px;text-decoration:none">'
        f"{boton}</a></p>"
        f"<p>El enlace vence en {minutos} minutos y solo se puede usar una vez.</p>"
        "<p>Si no fuiste tú, ignora este correo: tu contraseña no cambiará.</p>"
        "</div>"
    )
    texto = (
        f"Hola {usuario.nombre}:\n\n"
        f"{motivo}\n\n"
        f"Abre este enlace para crear tu contraseña:\n{enlace}\n\n"
        f"El enlace vence en {minutos} minutos y solo se puede usar una vez.\n"
        "Si no fuiste tú, ignora este correo: tu contraseña no cambiará.\n"
    )
    return html, texto


def solicitar_recuperacion_contrasena(
    email: str | None, solo_clientes: bool = False
) -> None:
    """Envía el enlace de recuperación SOLO si el correo es de una administradora
    o de un cliente del portal, activos. Nunca indica si el correo existe (la
    vista responde igual).

    ``solo_clientes`` (pedido de Arelis, 08/12/2026): desde el portal del
    cliente el enlace se envía únicamente a cuentas de cliente; la
    administradora recupera la suya desde AdminWeb.

    El token es el de Django (``default_token_generator``): firmado con
    SECRET_KEY, vence en PASSWORD_RESET_TIMEOUT y deja de servir apenas cambia
    la contraseña (un solo uso). No se guarda en la base ni en los logs.
    """
    usuario = _buscar_usuario(email or "")
    if (
        usuario is None
        or not usuario.activo
        or usuario.rol not in ROLES_CON_RECUPERACION
        or (solo_clientes and usuario.rol != ROL_CLIENTE)
    ):
        logger.info("Recuperación de contraseña solicitada para cuenta no apta")
        return
    html, texto = _contenido_correo_recuperacion(usuario, _enlace_contrasena(usuario))
    enviado = correo.enviar_correo(
        usuario.email, "Restablece tu contraseña · Fran-Costuras", html, texto
    )
    logger.info(
        "Recuperación de contraseña: correo %s",
        "enviado" if enviado else "no enviado",
    )


def restablecer_contrasena_con_enlace(
    uid: str | None, token: str | None, nueva_contrasena: str | None
) -> None:
    """Fija la contraseña nueva con el enlace del correo (administradora o cliente).

    - uid/token inválidos, vencidos o ya usados → EnlaceInvalido (400).
    - Contraseña nueva según SEG-03 → DatosInvalidos (400).
    - Invalida todas las sesiones anteriores de la cuenta.
    """
    try:
        usuario_id = force_str(urlsafe_base64_decode(uid or ""))
        usuario = Usuario.objects.filter(pk=int(usuario_id)).first()
    except (TypeError, ValueError, OverflowError):
        usuario = None
    if (
        usuario is None
        or not usuario.activo
        or usuario.rol not in ROLES_CON_RECUPERACION
        or not default_token_generator.check_token(usuario, token or "")
    ):
        logger.info("Restablecimiento rechazado: enlace inválido o vencido")
        raise EnlaceInvalido("El enlace no es válido o ya venció. Solicita uno nuevo.")
    _validar_contrasena_nueva(usuario, nueva_contrasena)
    with transaction.atomic():
        usuario.set_password(nueva_contrasena)
        usuario.debe_cambiar_contraseña = False
        usuario.save(update_fields=["password", "debe_cambiar_contraseña"])
        _invalidar_refresh_del_usuario(usuario)
    logger.info("Contraseña restablecida con enlace de recuperación")


def restablecer_contrasena_por_administradora(
    usuario: Usuario, password_temporal: str | None, actor: Usuario
) -> Usuario:
    """La administradora asigna una contraseña temporal a recepción o costura.

    - Solo cuentas con rol recepcionista o costurera → RestablecimientoNoPermitido.
    - La contraseña temporal cumple SEG-03 → DatosInvalidos (400).
    - La cuenta queda con debe_cambiar_contraseña=True y se cierran sus sesiones.
    - La contraseña nunca se devuelve ni se registra.
    """
    if actor.rol != ROL_ADMINISTRADORA:
        raise RestablecimientoNoPermitido(
            "Solo la administradora puede restablecer contraseñas"
        )
    if usuario.pk == actor.pk or usuario.rol not in ROLES_RESTABLECIBLES_POR_ADMIN:
        raise RestablecimientoNoPermitido(
            "Solo puedes restablecer la contraseña de recepcionistas y costureras"
        )
    _validar_contrasena_nueva(usuario, password_temporal)
    with transaction.atomic():
        usuario.set_password(password_temporal)
        usuario.debe_cambiar_contraseña = True
        usuario.save(update_fields=["password", "debe_cambiar_contraseña"])
        _invalidar_refresh_del_usuario(usuario)
    logger.info("Contraseña temporal asignada por la administradora")
    return usuario


# --- Cuentas del portal del cliente (07/12/2026) -----------------------------


def crear_cuenta_cliente(
    nombre: str, email: str, password_temporal: str | None = None
) -> Usuario:
    """Crea la cuenta del portal de un cliente. No envía correos.

    - Sin contraseña temporal: el cliente entra con Google (mismo correo de su
      ficha) y, si quiere, crea su contraseña con Google.
    - Con contraseña temporal: igual que las cuentas del personal, quien la crea
      la entrega en persona y el cliente debe cambiarla en su primer ingreso.
    - Correo ya usado por otra cuenta → CorreoDuplicado (409).
    - Contraseña temporal según SEG-03 → DatosInvalidos (400).
    """
    email = _normalizar_email(email)
    if not email:
        raise DatosInvalidos("El cliente necesita un correo para acceder al portal")
    if Usuario.objects.filter(email=email).exists():
        raise CorreoDuplicado("Ya existe una cuenta con ese correo")
    usuario = Usuario(
        email=email,
        nombre=(nombre or "")[:100],
        rol=ROL_CLIENTE,
        debe_cambiar_contraseña=bool(password_temporal),
        activo=True,
    )
    if password_temporal:
        _validar_contrasena_nueva(usuario, password_temporal)
        usuario.set_password(password_temporal)
    else:
        usuario.set_unusable_password()
    try:
        with transaction.atomic():
            usuario.save()
    except IntegrityError as exc:
        raise CorreoDuplicado("Ya existe una cuenta con ese correo") from exc
    logger.info("Cuenta del portal creada")
    return usuario


def registrar_cuenta_cliente(
    nombre: str, email: str, password: str | None, activo: bool = True
) -> Usuario:
    """El cliente crea su propia cuenta del portal (08/12/2026).

    - password=None: entra con Google (correo ya verificado), sin contraseña.
    - Con contraseña: la elige el propio cliente, según SEG-03; no es temporal.
    - Correo ya usado por otra cuenta → CorreoDuplicado (409).
    """
    email = _normalizar_email(email)
    if not email:
        raise DatosInvalidos("Escribe tu correo")
    if Usuario.objects.filter(email=email).exists():
        raise CorreoDuplicado("Ya existe una cuenta con ese correo")
    usuario = Usuario(
        email=email,
        nombre=(nombre or "")[:100],
        rol=ROL_CLIENTE,
        debe_cambiar_contraseña=False,
        activo=activo,
    )
    if password is None:
        usuario.set_unusable_password()
    else:
        _validar_contrasena_nueva(usuario, password)
        usuario.set_password(password)
    try:
        with transaction.atomic():
            usuario.save()
    except IntegrityError as exc:
        raise CorreoDuplicado("Ya existe una cuenta con ese correo") from exc
    logger.info("Cuenta del portal creada por el propio cliente")
    return usuario


def reactivar_cuenta_cliente(usuario: Usuario) -> Usuario:
    if usuario.rol != ROL_CLIENTE:
        raise DatosInvalidos("La cuenta no es de un cliente")
    if not usuario.activo:
        usuario.activo = True
        usuario.save(update_fields=["activo"])
    return usuario


def asignar_contrasena_temporal_cliente(
    usuario: Usuario, password_temporal: str
) -> Usuario:
    """Reactiva (si hacía falta) la cuenta del cliente con una contraseña temporal.

    Sirve para volver a dar acceso o para restablecer la contraseña: la cuenta
    queda activa, con debe_cambiar_contraseña=True y sus sesiones cerradas.
    La contraseña nunca se devuelve ni se registra.
    """
    if usuario.rol != ROL_CLIENTE:
        raise DatosInvalidos("La cuenta no es de un cliente")
    _validar_contrasena_nueva(usuario, password_temporal)
    with transaction.atomic():
        usuario.set_password(password_temporal)
        usuario.debe_cambiar_contraseña = True
        usuario.activo = True
        usuario.save(update_fields=["password", "debe_cambiar_contraseña", "activo"])
        _invalidar_refresh_del_usuario(usuario)
    logger.info("Contraseña temporal del portal asignada por el personal")
    return usuario


def desactivar_cuenta_cliente(usuario: Usuario) -> Usuario:
    """Quita el acceso al portal sin borrar la cuenta y cierra sus sesiones."""
    if usuario.rol != ROL_CLIENTE:
        raise DatosInvalidos("La cuenta no es de un cliente")
    with transaction.atomic():
        if usuario.activo:
            usuario.activo = False
            usuario.save(update_fields=["activo"])
        _invalidar_refresh_del_usuario(usuario)
    return usuario


def cambiar_correo_cuenta_cliente(usuario: Usuario, email: str) -> Usuario:
    """Mantiene el correo de acceso igual al correo de la ficha del cliente."""
    email = _normalizar_email(email)
    if usuario.rol != ROL_CLIENTE or email == usuario.email:
        return usuario
    if Usuario.objects.filter(email=email).exclude(pk=usuario.pk).exists():
        raise CorreoDuplicado("Ya existe una cuenta con ese correo")
    usuario.email = email
    usuario.save(update_fields=["email"])
    _invalidar_refresh_del_usuario(usuario)
    return usuario
