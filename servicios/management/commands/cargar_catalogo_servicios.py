"""Carga idempotente del catálogo de servicios con precios referenciales.

Uso:
    python manage.py cargar_catalogo_servicios
    python manage.py cargar_catalogo_servicios --usuario <correo de la administradora>
    python manage.py cargar_catalogo_servicios --inactivos   # como borrador

Solo crea los códigos que aún no existen: no duplica ni sobrescribe precios
que la administradora ya haya editado. Cada alta queda en el historial.
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from servicios import services
from servicios.catalogo_referencial import servicios_referenciales
from servicios.models import Servicio


class Command(BaseCommand):
    help = "Carga el catálogo de servicios con precios referenciales (idempotente)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--usuario",
            help="Correo de la administradora que queda como autora del alta.",
        )
        parser.add_argument(
            "--inactivos",
            action="store_true",
            help="Crea los servicios inactivos para revisarlos antes de usarlos.",
        )

    def handle(self, *args, **opciones):
        administradoras = get_user_model().objects.filter(
            rol="administradora", activo=True
        )
        if opciones["usuario"]:
            administradoras = administradoras.filter(email=opciones["usuario"])
        autora = administradoras.order_by("id").first()
        if autora is None:
            raise CommandError("No hay una administradora activa para el alta.")

        referenciales = servicios_referenciales()
        existentes = set(Servicio.objects.values_list("codigo", flat=True))
        creados = 0
        for datos in referenciales:
            if datos["codigo"] in existentes:
                continue
            services.crear_servicio(
                {**datos, "activo": not opciones["inactivos"]}, autora
            )
            creados += 1
        self.stdout.write(
            self.style.SUCCESS(
                f"Servicios creados: {creados}. "
                f"Ya existían (sin cambios): {len(referenciales) - creados}."
            )
        )
