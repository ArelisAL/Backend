"""Permisos del portal del cliente (SEG-04: rol y dueño del dato)."""

from rest_framework.permissions import BasePermission

from usuarios.models import ROL_ADMINISTRADORA, ROL_CLIENTE, ROL_RECEPCIONISTA


class EsCliente(BasePermission):
    """Solo cuentas con rol cliente. El dueño del dato se comprueba en cada
    consulta, que siempre filtra por el cliente ligado a la cuenta."""

    message = "Esta sección es solo para clientes del taller."

    def has_permission(self, request, view):
        usuario = request.user
        return bool(
            usuario
            and usuario.is_authenticated
            and getattr(usuario, "rol", None) == ROL_CLIENTE
        )


class EsRecepcionOAdministradora(BasePermission):
    message = "Solo recepción o la administradora pueden hacer esto."

    def has_permission(self, request, view):
        usuario = request.user
        return bool(
            usuario
            and usuario.is_authenticated
            and getattr(usuario, "rol", None) in (ROL_ADMINISTRADORA, ROL_RECEPCIONISTA)
        )
