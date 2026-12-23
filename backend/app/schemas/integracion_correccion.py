"""Schemas de corrección y publicación por la integración (/integracion)."""

from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.correccion import CorreccionExternaCreate
from app.schemas.moodle_grade import PreviewCorreccionMoodleResponse


class Identificador(BaseModel):
    id: int


class TutorEntrada(BaseModel):
    tutor_id: int = Field(gt=0)


class CorreccionExternaIntegracion(CorreccionExternaCreate):
    tutor_id: int = Field(gt=0)


class CorreccionEdicion(TutorEntrada):
    nota: Decimal = Field(ge=0, le=100)
    comentario_general: str


class PreviewIntegracion(PreviewCorreccionMoodleResponse):
    clave_envio: str | None = None


class PublicacionEntrada(TutorEntrada):
    comentario: str
    # Pisar una nota lo decide una persona, en Active-IA o en el campus.
    forzar: bool = Field(False, le=False)
    clave_envio: UUID
    nombre_para_devolucion: str | None = Field(None, min_length=1, max_length=150)


class PublicacionSalida(BaseModel):
    estado: str
    nota_enviada: str | None = None
    intento: int
