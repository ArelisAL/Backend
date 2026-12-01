"""Carga idempotente del catálogo de telas con precios referenciales.

Uso:
    python manage.py cargar_catalogo_telas

- Una tela que no existe (por nombre, sin distinguir mayúsculas) se crea con
  su precio, colores y el stock inicial de demostración.
- Una tela que ya existe solo actualiza su precio por metro y suma los colores
  que le falten. No cambia su stock, stock mínimo, proveedor ni color
  principal, y conserva sus fotos (de la tela y de cada color) y sus consumos.
- No borra nada.
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from inventario import services
from inventario.catalogo_referencial import telas_referenciales
from inventario.models import Tela


class Command(BaseCommand):
    help = "Carga el catálogo de telas con precios referenciales (idempotente)."

    def handle(self, *args, **opciones):
        creadas = actualizadas = sin_cambios = 0
        with transaction.atomic():
            for datos in telas_referenciales():
                tela = Tela.objects.filter(nombre__iexact=datos["nombre"]).first()
                if tela is None:
                    services.crear_tela(datos)
                    creadas += 1
                    continue
                cambios = {}
                actuales = list(tela.colores_disponibles or [])
                claves = {color.casefold() for color in actuales}
                faltantes = [
                    color
                    for color in datos["colores_disponibles"]
                    if color.casefold() not in claves
                ]
                if faltantes:
                    cambios["colores_disponibles"] = actuales + faltantes
                if str(tela.precio_metro) != datos["precio_metro"]:
                    cambios["precio_metro"] = datos["precio_metro"]
                if cambios:
                    services.editar_tela(tela, cambios)
                    actualizadas += 1
                else:
                    sin_cambios += 1
        self.stdout.write(
            self.style.SUCCESS(
                f"Telas creadas: {creadas}. Actualizadas: {actualizadas}. "
                f"Sin cambios: {sin_cambios}."
            )
        )
