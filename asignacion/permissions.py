"""Permisos del módulo de asignación."""

from rest_framework.permissions import BasePermission


class PuedeAsignar(BasePermission):
    """Administradora y recepcionista (decisión de la cliente, 01/12/2026)."""

    message = "Solo la administradora o la recepcionista pueden asignar pedidos."

    def has_permission(self, request, view):
        return bool(
            request.user.is_authenticated
            and getattr(request.user, "rol", None)
            in {"administradora", "recepcionista"}
        )
