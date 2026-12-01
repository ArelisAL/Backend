"""Permisos por rol del módulo clientes."""

from rest_framework.permissions import BasePermission


class EsAdministradoraORecepcionista(BasePermission):
    message = "Solo la administradora o la recepcionista pueden acceder a clientes."

    def has_permission(self, request, view):
        usuario = request.user
        return bool(
            usuario
            and usuario.is_authenticated
            and usuario.rol in {"administradora", "recepcionista"}
        )


class AccesoMedidasCliente(BasePermission):
    """Consulta: administración, recepción y la costurera de sus pedidos.

    Registro: solo la costurera, y solo para clientes con pedidos asignados a
    ella (decisión de la cliente, 01/12/2026: solo la costurera toma medidas).
    """

    message = (
        "Solo la costurera puede tomar medidas, y solo de clientes con "
        "pedidos asignados a ella."
    )

    def has_permission(self, request, view):
        usuario = request.user
        rol = getattr(usuario, "rol", None)
        if rol in {"administradora", "recepcionista"}:
            return request.method == "GET"
        if rol != "costurera":
            return False
        from pedidos import services as pedidos_services

        cliente_id = view.kwargs.get("cliente_id")
        if not cliente_id:
            return False
        if request.method == "GET":
            return bool(
                pedidos_services.prendas_asignadas_de_cliente(usuario, cliente_id)
            )
        if request.method == "POST":
            prenda_id = request.data.get("prenda")
            try:
                prenda_id = int(prenda_id) if prenda_id not in (None, "") else None
            except (TypeError, ValueError):
                return False
            return pedidos_services.puede_trabajar_con_medidas(
                usuario, cliente_id, prenda_id
            )
        return False
