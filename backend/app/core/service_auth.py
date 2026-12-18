"""
Autenticación servidor a servidor por clave de servicio.

Sólo se guarda el SHA-256 de la clave (`SERVICE_KEY_HASHES`, separados por coma
para poder rotar). Sin hashes configurados la integración no existe (404).
La clave es aleatoria y larga, por eso alcanza con un hash rápido.
"""

import hashlib
import hmac

from fastapi import Header, HTTPException, status

from app.core.config import settings


def exigir_clave_servicio(
    x_clave_servicio: str | None = Header(default=None),
) -> None:
    hashes = [h.strip().lower() for h in settings.SERVICE_KEY_HASHES.split(",") if h.strip()]
    if not hashes:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")

    recibido = hashlib.sha256((x_clave_servicio or "").encode()).hexdigest()
    validas = [hmac.compare_digest(recibido, h) for h in hashes]
    if not x_clave_servicio or not any(validas):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Clave de servicio inválida",
        )
