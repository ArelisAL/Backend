"""Catálogo inicial de servicios con precios referenciales (USD).

Fuente: «precios y demas.md» (estudio de precios del taller, propuesta inicial).
Son precios de referencia que la administradora puede editar en AdminWeb.
Los valores «Desde $X» se cargan con esa tarifa y ``requiere_valoracion``.
No se cargan los recargos porcentuales (urgencia +20 %), los adicionales por
complejidad de la fórmula ni «Material adicional según consumo», porque no son
tarifas fijas de un servicio.
"""

ARREGLOS = "Arreglos y reparaciones"
MUJER = "Confección mujer"
HOMBRE = "Confección hombre"
INFANTIL = "Confección infantil"
UNIFORMES = "Uniformes y prendas especiales"
ADICIONALES = "Servicios adicionales"

# Cada fila: (nombre, precio, ¿es «desde»?, unidad si difiere de la del grupo).
_GRUPOS = [
    (
        "ARR",
        ARREGLOS,
        "servicio",
        [
            ("Basta sencilla de pantalón", "4.00"),
            ("Basta de jean", "5.00"),
            ("Basta original de jean", "7.00"),
            ("Basta de pantalón formal", "5.00"),
            ("Ajustar cintura de pantalón", "7.00"),
            ("Reducir cadera de pantalón", "8.00"),
            ("Ajustar piernas de pantalón", "8.00"),
            ("Cambiar cierre de pantalón", "8.00"),
            ("Cambiar cierre de falda", "7.00"),
            ("Cambiar cierre de vestido sencillo", "10.00"),
            ("Cambiar cierre de vestido complejo", "15.00"),
            ("Ajustar cintura de falda", "6.00"),
            ("Reducir falda por los lados", "7.00"),
            ("Basta de falda sencilla", "5.00"),
            ("Basta de falda con forro", "8.00"),
            ("Basta de vestido sencillo", "8.00"),
            ("Basta de vestido largo o con forro", "12.00"),
            ("Ajustar vestido por los lados", "10.00"),
            ("Ajustar vestido en cintura", "10.00"),
            ("Ajustar vestido completo", "15.00"),
            ("Reducir camisa por los lados", "7.00"),
            ("Ajustar mangas de camisa", "6.00"),
            ("Reducir largo de mangas", "5.00"),
            ("Ajustar hombros", "10.00"),
            ("Cambiar botones (mano de obra)", "2.00"),
            ("Colocar botón individual", "0.50", False, "botón"),
            ("Reparar costura descosida", "3.00"),
            ("Reparar bolsillo", "4.00"),
            ("Poner parche sencillo", "3.00"),
            ("Poner parche decorativo", "5.00"),
            ("Reparar elástico", "4.00"),
            ("Cambiar elástico de cintura", "6.00"),
            ("Ajustar prenda de niño", "4.00"),
            ("Reparación sencilla de prenda delicada", "8.00"),
        ],
    ),
    (
        "MUJ",
        MUJER,
        "prenda",
        [
            ("Blusa sencilla", "18.00"),
            ("Blusa casual", "22.00"),
            ("Blusa con detalles", "28.00"),
            ("Blusa con mangas especiales", "30.00"),
            ("Top sencillo", "15.00"),
            ("Crop top", "16.00"),
            ("Camiseta personalizada", "18.00"),
            ("Falda sencilla", "18.00"),
            ("Falda recta", "20.00"),
            ("Falda con vuelo", "25.00"),
            ("Falda plisada", "30.00"),
            ("Falda larga", "28.00"),
            ("Falda con forro", "30.00"),
            ("Pantalón sencillo", "25.00"),
            ("Pantalón de vestir", "30.00"),
            ("Pantalón palazzo", "30.00"),
            ("Pantalón con bolsillos complejos", "35.00"),
            ("Short sencillo", "18.00"),
            ("Short con bolsillos", "22.00"),
            ("Vestido casual sencillo", "30.00"),
            ("Vestido recto", "35.00"),
            ("Vestido corto", "35.00"),
            ("Vestido largo sencillo", "45.00"),
            ("Vestido con forro", "50.00"),
            ("Vestido con vuelo", "55.00"),
            ("Vestido de fiesta básico", "70.00"),
            ("Vestido de fiesta elaborado", "100.00"),
            ("Vestido personalizado complejo", "120.00", True),
            ("Enterizo sencillo", "35.00"),
            ("Enterizo elaborado", "50.00"),
            ("Chaqueta sencilla", "45.00"),
            ("Chaqueta con forro", "60.00"),
            ("Chaleco femenino", "25.00"),
            ("Pijama de dos piezas", "28.00", False, "conjunto"),
            ("Bata sencilla", "25.00"),
        ],
    ),
    (
        "HOM",
        HOMBRE,
        "prenda",
        [
            ("Camiseta sencilla", "18.00"),
            ("Camiseta personalizada", "22.00"),
            ("Camisa casual", "25.00"),
            ("Camisa formal", "30.00"),
            ("Camisa con detalles especiales", "35.00"),
            ("Pantalón casual", "25.00"),
            ("Pantalón de vestir", "32.00"),
            ("Pantalón con bolsillos especiales", "38.00"),
            ("Pantalón tipo cargo", "40.00"),
            ("Short sencillo", "18.00"),
            ("Short con bolsillos", "22.00"),
            ("Bermuda", "25.00"),
            ("Chaleco sencillo", "28.00"),
            ("Chaleco formal", "35.00"),
            ("Chaqueta sencilla", "50.00"),
            ("Chaqueta formal", "70.00"),
            ("Chaqueta con forro", "80.00"),
            ("Terno (pantalón + saco)", "120.00", False, "conjunto"),
            ("Terno elaborado", "160.00", True, "conjunto"),
            ("Pijama de dos piezas", "30.00", False, "conjunto"),
            ("Bata", "28.00"),
        ],
    ),
    (
        "NIN",
        INFANTIL,
        "prenda",
        [
            ("Camiseta infantil", "12.00"),
            ("Blusa infantil", "14.00"),
            ("Camisa infantil", "16.00"),
            ("Short infantil", "12.00"),
            ("Pantalón infantil", "16.00"),
            ("Pantalón escolar", "18.00"),
            ("Falda infantil", "14.00"),
            ("Falda escolar", "16.00"),
            ("Vestido infantil sencillo", "20.00"),
            ("Vestido infantil con detalles", "28.00"),
            ("Vestido infantil de fiesta", "40.00"),
            ("Conjunto infantil de dos piezas", "25.00", False, "conjunto"),
            ("Pijama infantil", "18.00", False, "conjunto"),
            ("Chaqueta infantil", "25.00"),
            ("Chaleco infantil", "18.00"),
            ("Uniforme escolar básico (conjunto)", "25.00", False, "conjunto"),
            ("Uniforme deportivo (conjunto)", "28.00", False, "conjunto"),
            ("Bata infantil", "18.00"),
        ],
    ),
    (
        "UNI",
        UNIFORMES,
        "prenda",
        [
            ("Mandil sencillo", "15.00"),
            ("Mandil con bolsillos", "20.00"),
            ("Mandil personalizado", "25.00"),
            ("Uniforme de trabajo básico", "35.00", False, "conjunto"),
            ("Uniforme de trabajo completo", "45.00", False, "conjunto"),
            ("Uniforme de cocina", "35.00", False, "conjunto"),
            ("Uniforme médico sencillo", "35.00", False, "conjunto"),
            ("Uniforme escolar individual", "25.00"),
            ("Uniforme deportivo", "28.00", False, "conjunto"),
            ("Conjunto deportivo elaborado", "40.00", False, "conjunto"),
            ("Disfraz sencillo", "30.00"),
            ("Disfraz personalizado", "50.00"),
            ("Prenda para evento", "60.00", True),
            ("Prenda de diseño exclusivo", "80.00", True),
        ],
    ),
    (
        "ADI",
        ADICIONALES,
        "servicio",
        [
            ("Diseño personalizado", "5.00", True),
            ("Botones adicionales", "1.00", True),
            ("Bolsillo adicional", "3.00", True),
            ("Forro adicional", "8.00", True),
            ("Bordado pequeño", "5.00", True),
            ("Bordado mediano", "10.00", True),
            ("Bordado grande", "20.00", True),
            ("Ajuste especial", "5.00", True),
        ],
    ),
]


def servicios_referenciales():
    """Lista de diccionarios listos para ``servicios.services.crear_servicio``."""
    servicios = []
    for prefijo, categoria, unidad_base, filas in _GRUPOS:
        for numero, fila in enumerate(filas, start=1):
            nombre, precio = fila[0], fila[1]
            desde = fila[2] if len(fila) > 2 else False
            unidad = fila[3] if len(fila) > 3 else unidad_base
            descripcion = "Precio referencial."
            if desde:
                descripcion = (
                    f"Precio referencial desde ${precio}; "
                    "el valor final requiere valoración."
                )
            servicios.append(
                {
                    "codigo": f"{prefijo}-{numero:03d}",
                    "nombre": nombre,
                    "categoria": categoria,
                    "descripcion": descripcion,
                    "unidad": unidad,
                    "tarifa_base": precio,
                    "requiere_valoracion": desde,
                }
            )
    return servicios
