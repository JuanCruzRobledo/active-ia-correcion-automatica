"""Schemas de corrección y publicación por la integración (/integracion)."""

from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.schemas.correccion import CorreccionExternaCreate, CriterioGeminiSchema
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
    # Lo que hace falta para confirmar un reemplazo.
    nota_publicada: str | None = None
    nota_en_campus: str | None = None
    campus_coincide: bool = False
    huella_campus: str


class ReemplazoNota(BaseModel):
    """La nota nueva de una ya publicada, confirmada por una persona.

    `huella_campus` es la del preview que esa persona vio: si en el campus cambió
    algo desde entonces, no se escribe nada. Sin `criterios` quedan los que había.
    """

    nota: Decimal = Field(ge=0, le=100)
    comentario_general: str
    huella_campus: str = Field(min_length=1, max_length=64)
    criterios: list[CriterioGeminiSchema] | None = None
    penalizaciones_aplicadas: list[str] = Field(default_factory=list)
    condicion_desaprobacion_aplicada: str | None = None


class PublicacionEntrada(TutorEntrada):
    comentario: str
    # Pisar una nota lo decide una persona: sólo con `reemplazo`, que dice qué vio.
    forzar: bool = False
    reemplazo: ReemplazoNota | None = None
    clave_envio: UUID
    nombre_para_devolucion: str | None = Field(None, min_length=1, max_length=150)

    @model_validator(mode="after")
    def _forzar_solo_con_reemplazo(self):
        if self.forzar != (self.reemplazo is not None):
            raise ValueError("`forzar` y `reemplazo` van juntos")
        return self


class PublicacionSalida(BaseModel):
    estado: str
    nota_enviada: str | None = None
    intento: int
