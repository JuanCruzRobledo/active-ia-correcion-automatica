"""
API servidor a servidor para Active Buddy.

La clave de servicio sólo sirve acá; no da acceso a ningún otro endpoint.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_db
from app.core.service_auth import exigir_clave_servicio
from app.schemas.integracion import (
    ComisionEntrada,
    ComisionSalida,
    MateriaEntrada,
    MateriaSalida,
    Resultado,
    UniversidadEntrada,
    UniversidadSalida,
    UsuarioEntrada,
    UsuarioSalida,
)
from app.services.integracion_service import IntegracionService

router = APIRouter(
    prefix="/integracion",
    tags=["integracion"],
    dependencies=[Depends(exigir_clave_servicio)],
)


def _servicio(db: AsyncSession = Depends(get_db)) -> IntegracionService:
    return IntegracionService(db)


@router.get("/estado")
async def estado() -> dict[str, bool]:
    """Probar la conexión y la clave."""
    return {"ok": True}


@router.get("/universidades", response_model=list[UniversidadSalida])
async def listar_universidades(s: IntegracionService = Depends(_servicio)):
    return await s.listar_universidades()


@router.put("/universidades", response_model=Resultado)
async def universidad(data: UniversidadEntrada, s: IntegracionService = Depends(_servicio)):
    return await s.universidad(data)


@router.get("/universidades/{universidad_id}/materias", response_model=list[MateriaSalida])
async def listar_materias(universidad_id: int, s: IntegracionService = Depends(_servicio)):
    return await s.listar_materias(universidad_id)


@router.put("/universidades/{universidad_id}/materias", response_model=Resultado)
async def materia(
    universidad_id: int, data: MateriaEntrada, s: IntegracionService = Depends(_servicio)
):
    return await s.materia(universidad_id, data)


@router.get("/universidades/{universidad_id}/comisiones", response_model=list[ComisionSalida])
async def listar_comisiones(universidad_id: int, s: IntegracionService = Depends(_servicio)):
    return await s.listar_comisiones(universidad_id)


@router.put(
    "/universidades/{universidad_id}/materias/{materia_id}/comisiones",
    response_model=Resultado,
)
async def comision(
    universidad_id: int,
    materia_id: int,
    data: ComisionEntrada,
    s: IntegracionService = Depends(_servicio),
):
    return await s.comision(universidad_id, materia_id, data)


@router.get("/universidades/{universidad_id}/usuarios", response_model=list[UsuarioSalida])
async def listar_usuarios(universidad_id: int, s: IntegracionService = Depends(_servicio)):
    return await s.listar_usuarios(universidad_id)


@router.put("/universidades/{universidad_id}/usuarios", response_model=Resultado)
async def usuario(
    universidad_id: int, data: UsuarioEntrada, s: IntegracionService = Depends(_servicio)
):
    return await s.usuario(universidad_id, data)


@router.put(
    "/universidades/{universidad_id}/comisiones/{comision_id}/tutores/{usuario_id}",
    response_model=Resultado,
)
async def sumar_tutor(
    universidad_id: int,
    comision_id: int,
    usuario_id: int,
    s: IntegracionService = Depends(_servicio),
):
    return await s.sumar_tutor(universidad_id, comision_id, usuario_id)


@router.put(
    "/universidades/{universidad_id}/materias/{materia_id}/coordinadores/{usuario_id}",
    response_model=Resultado,
)
async def sumar_coordinador(
    universidad_id: int,
    materia_id: int,
    usuario_id: int,
    s: IntegracionService = Depends(_servicio),
):
    return await s.sumar_coordinador(universidad_id, materia_id, usuario_id)
