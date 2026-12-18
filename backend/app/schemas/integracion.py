"""Schemas de la integración servidor a servidor (/integracion)."""

from typing import Literal

from pydantic import BaseModel, Field

from app.models.enums import RolEnum
from app.schemas.comision import ComisionBase
from app.schemas.materia import MateriaBase
from app.schemas.universidad import UniversidadCreate
from app.schemas.usuario import UsuarioBase

RolSincronizable = Literal[RolEnum.TUTOR, RolEnum.COORDINADOR]


class Resultado(BaseModel):
    """Qué pasó con un pedido idempotente."""

    id: int
    estado: Literal["creado", "existente", "conflicto"]
    detalle: str | None = None


class UniversidadEntrada(UniversidadCreate):
    pass


class MateriaEntrada(MateriaBase):
    moodle_course_id: int | None = Field(default=None, gt=0)


class ComisionEntrada(ComisionBase):
    moodle_group_id: int | None = Field(default=None, gt=0)


class UsuarioEntrada(UsuarioBase):
    email: str = Field(..., min_length=3, max_length=150)
    rol: RolSincronizable


class UniversidadSalida(BaseModel):
    id: int
    nombre: str
    moodle_host: str | None
    activa: bool


class MateriaSalida(BaseModel):
    id: int
    codigo: str
    nombre: str
    moodle_course_id: int | None
    activa: bool


class ComisionSalida(BaseModel):
    id: int
    materia_id: int
    nombre: str
    anio: int
    moodle_group_id: int | None
    activa: bool


class UsuarioSalida(BaseModel):
    id: int
    username: str
    nombre: str
    email: str | None
    rol: RolEnum
