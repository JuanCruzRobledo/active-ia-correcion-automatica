"""
Rúbricas, entregas, correcciones y publicación, servidor a servidor.

Misma clave de servicio que el resto de /integracion.
"""

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_db
from app.core.service_auth import exigir_clave_servicio
from app.routers.correcciones import _resolver_credenciales_ia
from app.schemas.correccion import CorreccionResponse
from app.schemas.integracion_correccion import (
    CorreccionEdicion,
    CorreccionExternaIntegracion,
    Identificador,
    PreviewIntegracion,
    PublicacionEntrada,
    PublicacionSalida,
    TutorEntrada,
)
from app.schemas.rubrica import (
    RubricaCreate,
    RubricaDetailResponse,
    RubricaResponse,
    RubricaUpdate,
)
from app.services.correccion_service import CorreccionService
from app.services.integracion_correccion_service import IntegracionCorreccionService

router = APIRouter(
    prefix="/integracion/universidades/{universidad_id}",
    tags=["integracion"],
    dependencies=[Depends(exigir_clave_servicio)],
)


def _servicio(db: AsyncSession = Depends(get_db)) -> IntegracionCorreccionService:
    return IntegracionCorreccionService(db)


@router.get("/materias/{materia_id}/rubricas", response_model=list[RubricaResponse])
async def listar_rubricas(
    universidad_id: int,
    materia_id: int,
    s: IntegracionCorreccionService = Depends(_servicio),
):
    return await s.listar_rubricas(universidad_id, materia_id)


@router.post(
    "/materias/{materia_id}/rubricas",
    response_model=RubricaResponse,
    status_code=status.HTTP_201_CREATED,
)
async def crear_rubrica(
    universidad_id: int,
    materia_id: int,
    data: RubricaCreate,
    s: IntegracionCorreccionService = Depends(_servicio),
):
    return await s.crear_rubrica(universidad_id, materia_id, data)


@router.get("/rubricas/{rubrica_id}", response_model=RubricaDetailResponse)
async def obtener_rubrica(
    universidad_id: int,
    rubrica_id: int,
    s: IntegracionCorreccionService = Depends(_servicio),
):
    return await s.obtener_rubrica(universidad_id, rubrica_id)


@router.put("/rubricas/{rubrica_id}", response_model=RubricaResponse)
async def actualizar_rubrica(
    universidad_id: int,
    rubrica_id: int,
    data: RubricaUpdate,
    s: IntegracionCorreccionService = Depends(_servicio),
):
    return await s.actualizar_rubrica(universidad_id, rubrica_id, data)


@router.post(
    "/entregas", response_model=Identificador, status_code=status.HTTP_201_CREATED
)
async def subir_entrega(
    universidad_id: int,
    comision_id: int = Form(..., gt=0),
    rubrica_id: int = Form(..., gt=0),
    tutor_id: int = Form(..., gt=0),
    alumno_nombre: str = Form(..., min_length=1, max_length=100),
    moodle_user_id: int = Form(..., gt=0),
    sobrescribir: bool = Form(False),
    archivo: UploadFile = File(...),
    s: IntegracionCorreccionService = Depends(_servicio),
):
    entrega_id = await s.subir_entrega(
        universidad_id,
        comision_id=comision_id,
        rubrica_id=rubrica_id,
        tutor_id=tutor_id,
        alumno_nombre=alumno_nombre,
        moodle_user_id=moodle_user_id,
        sobrescribir=sobrescribir,
        archivo=archivo,
    )
    return Identificador(id=entrega_id)


@router.post("/entregas/{entrega_id}/corregir", response_model=CorreccionResponse)
async def corregir(
    universidad_id: int,
    entrega_id: int,
    data: TutorEntrada,
    db: AsyncSession = Depends(get_db),
    s: IntegracionCorreccionService = Depends(_servicio),
):
    """Corrige y responde con la corrección hecha (acá no hay 202 ni segundo plano)."""
    tutor = await s.tutor_sobre_entrega(universidad_id, entrega_id, data.tutor_id)
    clave, proveedor = _resolver_credenciales_ia(tutor)
    return await CorreccionService(db).corregir_individual(
        entrega_id=entrega_id,
        api_key_encrypted=clave,
        corregido_por_id=data.tutor_id,
        provider=proveedor,
    )


@router.get("/entregas/{entrega_id}/correccion", response_model=CorreccionResponse)
async def obtener_correccion(
    universidad_id: int,
    entrega_id: int,
    s: IntegracionCorreccionService = Depends(_servicio),
):
    return await s.obtener_correccion(universidad_id, entrega_id)


@router.post("/entregas/{entrega_id}/cargar-externa", response_model=CorreccionResponse)
async def cargar_externa(
    universidad_id: int,
    entrega_id: int,
    data: CorreccionExternaIntegracion,
    s: IntegracionCorreccionService = Depends(_servicio),
):
    return await s.cargar_externa(universidad_id, entrega_id, data)


@router.put("/correcciones/{correccion_id}", response_model=CorreccionResponse)
async def editar_correccion(
    universidad_id: int,
    correccion_id: int,
    data: CorreccionEdicion,
    s: IntegracionCorreccionService = Depends(_servicio),
):
    return await s.editar_correccion(universidad_id, correccion_id, data)


@router.get(
    "/correcciones/{correccion_id}/moodle/preview", response_model=PreviewIntegracion
)
async def preview_publicacion(
    universidad_id: int,
    correccion_id: int,
    request: Request,
    tutor_id: int = Query(..., gt=0),
    nota: float | None = Query(None, ge=0, le=100),
    s: IntegracionCorreccionService = Depends(_servicio),
):
    return await s.preview(
        universidad_id, correccion_id, tutor_id, str(request.base_url), nota
    )


@router.post("/correcciones/{correccion_id}/moodle", response_model=PublicacionSalida)
async def publicar(
    universidad_id: int,
    correccion_id: int,
    data: PublicacionEntrada,
    request: Request,
    s: IntegracionCorreccionService = Depends(_servicio),
):
    return await s.publicar(universidad_id, correccion_id, data, str(request.base_url))
