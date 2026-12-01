"""Rutas REST del módulo pedidos bajo /api/v1/."""

from django.urls import path

from . import views

app_name = "pedidos"

urlpatterns = [
    path("pedidos/", views.PedidoListView.as_view(), name="pedido_list"),
    path("mis-pedidos/", views.MisPedidosView.as_view(), name="mis_pedidos"),
    path(
        "pedidos/<str:codigo>/notas/",
        views.PedidoNotaView.as_view(),
        name="pedido_notas",
    ),
    path(
        "pedidos/<str:codigo>/servicios/",
        views.PedidoServiciosView.as_view(),
        name="pedido_servicios",
    ),
    path(
        "pedidos/<str:codigo>/servicios/<int:linea_id>/",
        views.PedidoServicioDetalleView.as_view(),
        name="pedido_servicio_detalle",
    ),
    path(
        "pedidos/<str:codigo>/cerrar-total/",
        views.PedidoCerrarTotalView.as_view(),
        name="pedido_cerrar_total",
    ),
    path(
        "pedidos/<str:codigo>/fotos/",
        views.PedidoFotosView.as_view(),
        name="pedido_fotos",
    ),
    path(
        "pedidos/<str:codigo>/fotos/<int:foto_id>/",
        views.PedidoFotoDetalleView.as_view(),
        name="pedido_foto_detalle",
    ),
    path(
        "pedidos/<str:codigo>/",
        views.PedidoDetailView.as_view(),
        name="pedido_detail",
    ),
]
