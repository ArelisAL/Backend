"""Catálogo inicial de telas con precios referenciales por metro (USD).

Fuente: «TelasConPrecios.md» (precios orientativos, editables en AdminWeb).
El stock inicial NO viene del archivo: lo inventó el equipo a pedido de la
cliente (01/12/2026) para tener datos de demostración; varias telas quedan en
o por debajo del stock mínimo para que se vea la alerta de stock bajo.
El proveedor tampoco viene en el archivo, por eso queda «Por definir».
"""

PROVEEDOR_POR_DEFINIR = "Por definir"
STOCK_MINIMO = "5.00"

# Cada fila: (nombre, colores, precio por metro, metros iniciales inventados).
_TELAS = [
    # 1. Vestidos, blusas y prendas femeninas
    ("Popelina", "Blanco, Negro, Rosa, Azul, Rojo, Beige", "4.50", "42.50"),
    ("Viscosa", "Negro, Vino, Verde, Azul, Estampado", "5.50", "28.00"),
    ("Chiffón", "Blanco, Negro, Nude, Rosado, Lavanda", "5.00", "18.50"),
    ("Crepé", "Negro, Blanco, Beige, Vino, Azul", "6.50", "3.50"),
    ("Satín", "Champagne, Rojo, Negro, Blanco, Rosa", "5.50", "22.00"),
    ("Organza", "Blanco, Ivory, Rosado, Celeste, Lila", "4.00", "12.00"),
    ("Lino", "Natural, Blanco, Beige, Verde, Azul", "8.00", "4.00"),
    ("Gabardina liviana", "Negro, Beige, Azul, Café", "7.00", "16.50"),
    ("Encaje", "Blanco, Ivory, Negro, Rosa, Rojo", "8.00", "2.50"),
    ("Tul", "Blanco, Negro, Rosado, Nude, Lila", "3.50", "35.00"),
    # 2. Pantalones, chaquetas y ropa formal
    ("Denim / Jean", "Azul claro, Azul medio, Azul oscuro, Negro", "9.00", "48.00"),
    ("Dril", "Azul, Negro, Beige, Verde", "7.00", "26.00"),
    ("Gabardina", "Negro, Gris, Beige, Azul marino", "8.00", "31.50"),
    ("Pantalonera", "Negro, Gris, Café, Azul marino", "7.50", "19.00"),
    ("Casimir", "Negro, Gris, Azul marino, Café", "12.00", "4.50"),
    ("Corduroy / Pana", "Café, Beige, Vino, Verde, Azul", "9.00", "9.50"),
    ("Bengalina", "Negro, Beige, Blanco, Vino, Azul", "6.50", "14.00"),
    ("Poliéster", "Blanco, Negro, Gris, Colores variados", "4.00", "55.00"),
    ("Scuba", "Negro, Blanco, Rojo, Azul, Rosa", "7.00", "20.00"),
    ("Jersey", "Blanco, Negro, Gris, Rosa, Azul", "5.00", "24.50"),
    # 3. Ropa deportiva y casual
    ("Lycra", "Negro, Blanco, Rojo, Azul, Rosa", "6.50", "21.00"),
    ("Licra deportiva", "Negro, Fucsia, Morado, Azul, Verde", "8.00", "3.00"),
    ("Rib", "Blanco, Negro, Beige, Rosa, Gris", "5.50", "13.50"),
    ("Algodón jersey", "Blanco, Negro, Gris, Colores variados", "6.00", "38.00"),
    ("French Terry", "Gris, Negro, Beige, Verde, Rosa", "8.00", "7.50"),
    ("Fleece", "Blanco, Negro, Gris, Azul, Rosa", "7.00", "11.00"),
    ("Malla deportiva", "Negro, Blanco, Rojo, Azul", "5.00", "1.50"),
    ("Microfibra", "Negro, Azul, Gris, Vino, Verde", "5.50", "17.00"),
    # 4. Niños y uniformes
    ("Tela escolar", "Blanco, Azul, Gris, Beige", "5.50", "64.00"),
    ("Piqué", "Blanco, Azul, Rojo, Verde, Amarillo", "6.00", "15.50"),
    ("Oxford", "Blanco, Celeste, Azul, Rosa", "6.50", "27.00"),
    ("Bramante", "Blanco, Beige, Azul", "5.00", "4.00"),
    ("Popelina escolar", "Blanco, Celeste, Azul, Rosa", "4.50", "45.00"),
    ("Franela", "Blanco, Gris, Rojo, Azul, Estampados", "5.00", "10.00"),
    ("Polar infantil", "Rosa, Celeste, Amarillo, Lila", "7.00", "2.00"),
    (
        "Tela estampada infantil",
        "Personajes, Animales, Flores, Multicolor",
        "6.00",
        "8.50",
    ),
]


def telas_referenciales() -> list[dict]:
    """Datos listos para ``inventario.services.crear_tela``."""
    telas = []
    for nombre, colores, precio, metros in _TELAS:
        lista = [color.strip() for color in colores.split(",")]
        telas.append(
            {
                "nombre": nombre,
                "color": lista[0],
                "colores_disponibles": lista,
                "precio_metro": precio,
                "metros_disponibles": metros,
                "stock_minimo": STOCK_MINIMO,
                "proveedor": PROVEEDOR_POR_DEFINIR,
            }
        )
    return telas
