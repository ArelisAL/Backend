"""
Envío de correos transaccionales con la API HTTP de Resend.

Se usa solo la biblioteca estándar (urllib) para no añadir dependencias
(AGENTS.md §2). La clave va por la variable de entorno RESEND_API_KEY y nunca
se registra en los logs (AGENTS.md §10.1).
"""

import json
import logging
import urllib.error
import urllib.request

from django.conf import settings

logger = logging.getLogger("usuarios")

URL_RESEND = "https://api.resend.com/emails"


def enviar_correo(destinatario: str, asunto: str, html: str, texto: str) -> bool:
    """Envía un correo con Resend. Devuelve True si Resend lo aceptó.

    Nunca lanza excepciones: quien llama responde igual al cliente para no
    revelar si el correo existe. Los fallos se registran sin datos personales.
    """
    clave = getattr(settings, "RESEND_API_KEY", "")
    if not clave:
        logger.warning("Correo no enviado: falta configurar RESEND_API_KEY")
        return False
    cuerpo = json.dumps(
        {
            "from": settings.CORREO_REMITENTE,
            "to": [destinatario],
            "subject": asunto,
            "html": html,
            "text": texto,
        }
    ).encode("utf-8")
    solicitud = urllib.request.Request(
        URL_RESEND,
        data=cuerpo,
        method="POST",
        headers={
            "Authorization": f"Bearer {clave}",
            "Content-Type": "application/json",
            "User-Agent": "fran-costuras-api",
        },
    )
    try:
        with urllib.request.urlopen(solicitud, timeout=10) as respuesta:
            return 200 <= respuesta.status < 300
    except urllib.error.HTTPError as exc:
        logger.warning("Resend rechazó el correo (HTTP %s)", exc.code)
    except (urllib.error.URLError, TimeoutError, OSError):
        logger.warning("No se pudo contactar a Resend")
    return False
