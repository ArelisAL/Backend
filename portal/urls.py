"""Rutas del portal del cliente (DERCAS §7.2: bajo /api/v1/)."""

from django.urls import path

from . import views

app_name = "portal"

urlpatterns = [
    # Cuenta propia del cliente (08/12/2026): crear cuenta y Google (solo clientes).
    path("auth/registro/", views.RegistroClienteView.as_view(), name="registro"),
    path("auth/google/", views.LoginGoogleView.as_view(), name="auth_google"),
    # Cliente (rol cliente): solo sus propios datos.
    path("portal/perfil/", views.PerfilView.as_view(), name="perfil"),
    path("portal/pedidos/", views.MisPedidosView.as_view(), name="pedidos"),
    path("portal/pedidos/<str:codigo>/", views.MiPedidoView.as_view(), name="pedido"),
    path(
        "portal/pedidos/<str:codigo>/fotos/",
        views.MisFotosPedidoView.as_view(),
        name="pedido_fotos",
    ),
    path(
        "portal/pedidos/<str:codigo>/fotos/<int:foto_id>/",
        views.MiFotoPedidoView.as_view(),
        name="pedido_foto",
    ),
    path(
        "portal/pedidos/<str:codigo>/cotizacion/",
        views.MiCotizacionView.as_view(),
        name="cotizacion",
    ),
    path(
        "portal/pedidos/<str:codigo>/cotizacion/respuesta/",
        views.ResponderCotizacionView.as_view(),
        name="cotizacion_respuesta",
    ),
    path(
        "portal/pedidos/<str:codigo>/pagos/",
        views.MiEstadoCuentaView.as_view(),
        name="pagos",
    ),
    path(
        "portal/pedidos/<str:codigo>/pagos/<int:pago_id>/comprobante/",
        views.MiComprobanteView.as_view(),
        name="comprobante",
    ),
    path("portal/medidas/", views.MisMedidasView.as_view(), name="medidas"),
    path(
        "portal/servicios/",
        views.CatalogoReferencialView.as_view(),
        name="servicios",
    ),
    path("portal/solicitudes/", views.MisSolicitudesView.as_view(), name="solicitudes"),
    path(
        "portal/solicitudes/<int:solicitud_id>/",
        views.MiSolicitudView.as_view(),
        name="solicitud",
    ),
    path(
        "portal/solicitudes/<int:solicitud_id>/completar/",
        views.CompletarSolicitudView.as_view(),
        name="solicitud_completar",
    ),
    path(
        "portal/solicitudes/<int:solicitud_id>/fotos/<int:foto_id>/",
        views.MiFotoSolicitudView.as_view(),
        name="solicitud_foto_id",
    ),
    path(
        "portal/solicitudes/<int:solicitud_id>/foto/",
        views.MiFotoSolicitudView.as_view(),
        name="solicitud_foto",
    ),
    # Personal del taller (recepción y administradora).
    path(
        "solicitudes-cuenta/",
        views.SolicitudesCuentaView.as_view(),
        name="solicitudes_cuenta",
    ),
    path(
        "solicitudes-cuenta/<int:solicitud_id>/aprobar/",
        views.AprobarSolicitudCuentaView.as_view(),
        name="aprobar_solicitud_cuenta",
    ),
    path(
        "solicitudes-cuenta/<int:solicitud_id>/rechazar/",
        views.RechazarSolicitudCuentaView.as_view(),
        name="rechazar_solicitud_cuenta",
    ),
    path(
        "clientes/<int:cliente_id>/acceso-portal/",
        views.AccesoPortalView.as_view(),
        name="acceso_portal",
    ),
    path(
        "solicitudes-cliente/",
        views.SolicitudesPersonalView.as_view(),
        name="solicitudes_personal",
    ),
    path(
        "solicitudes-cliente/<int:solicitud_id>/fotos/<int:foto_id>/",
        views.SolicitudFotoPersonalView.as_view(),
        name="solicitud_foto_personal_id",
    ),
    path(
        "solicitudes-cliente/<int:solicitud_id>/foto/",
        views.SolicitudFotoPersonalView.as_view(),
        name="solicitud_foto_personal",
    ),
    path(
        "solicitudes-cliente/<int:solicitud_id>/revisar/",
        views.RevisarSolicitudView.as_view(),
        name="revisar_solicitud",
    ),
    path(
        "pedidos/<str:codigo>/respuesta-cotizacion/",
        views.RespuestaCotizacionPersonalView.as_view(),
        name="respuesta_cotizacion_personal",
    ),
]
