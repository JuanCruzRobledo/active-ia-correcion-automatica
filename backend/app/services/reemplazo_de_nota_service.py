"""
Reemplazar en Moodle una nota ya publicada, con lo que confirmó una persona.

Orden: se mira el campus (tiene que estar como lo vio quien confirmó), se deja la
corrección con la nota nueva, se publica y, si no se pudo, vuelve a como estaba.
La anterior queda en el historial de la corrección.
"""

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.correccion import Correccion
from app.models.moodle_sync import MoodleSync
from app.repositories.correccion_historial_repository import CorreccionHistorialRepository
from app.repositories.correccion_repository import CorreccionRepository
from app.schemas.integracion_correccion import ReemplazoNota
from app.services.correccion_service import _snapshot_de_correccion
from app.services.moodle_grade_service import MoodleGradeService

# Lo que puede cambiar un reemplazo, y que vuelve atrás si no se publica.
_CAMPOS = (
    "nota",
    "nota_antes_penalizaciones",
    "comentario_general",
    "criterios_json",
    "penalizaciones_aplicadas",
    "condicion_desaprobacion_aplicada",
    "fortalezas",
    "recomendaciones",
    "editado_manualmente",
    "corregido_por_id",
)


def _cambios(data: ReemplazoNota, correccion: Correccion, tutor_id: int) -> dict:
    cambios: dict = {
        "nota": data.nota,
        "comentario_general": data.comentario_general,
        "editado_manualmente": True,
        "corregido_por_id": tutor_id,
    }
    if data.criterios is None:
        return cambios
    # Otra corrección: el desglose del PDF tiene que ser el de la nota nueva.
    documento = correccion.criterios_json or {}
    cambios["criterios_json"] = {
        **documento,
        "criterios": [
            {
                **c.model_dump(mode="json"),
                "id": c.id if c.id is not None else str(i),
            }
            for i, c in enumerate(data.criterios)
        ],
    }
    cambios["nota_antes_penalizaciones"] = None
    cambios["penalizaciones_aplicadas"] = data.penalizaciones_aplicadas
    cambios["condicion_desaprobacion_aplicada"] = data.condicion_desaprobacion_aplicada
    cambios["fortalezas"] = []
    cambios["recomendaciones"] = []
    return cambios


class ReemplazoDeNotaService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.correcciones = CorreccionRepository(db)
        self.moodle = MoodleGradeService(db)

    async def reemplazar(
        self, data: ReemplazoNota, *, universidad_id: int, envio: dict
    ) -> MoodleSync:
        """`envio`: los argumentos de `MoodleGradeService.subir_correccion`."""
        correccion_id = envio["correccion_id"]
        previa = await self.moodle.preview_correccion(
            correccion_id=correccion_id,
            usuario=envio["usuario"],
            ctx=envio["ctx"],
            base_url=envio["base_url"],
            nota=float(data.nota),
        )
        if previa.huella_campus != data.huella_campus:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "error_code": "NOTA_CAMBIO",
                    "message": "La nota del campus cambió desde que se confirmó",
                },
            )

        correccion = await self.correcciones.get_by_id(correccion_id)
        # Con el crudo cargado (es diferido): la foto de la anterior lo copia.
        await self.correcciones.get_by_entrega_id(correccion.entrega_id, load_raw=True)
        tutor_id = envio["usuario"].id
        anterior = {campo: getattr(correccion, campo) for campo in _CAMPOS}
        snapshot = _snapshot_de_correccion(correccion, reemplazada_por_id=tutor_id)
        for campo, valor in _cambios(data, correccion, tutor_id).items():
            setattr(correccion, campo, valor)
        await self.correcciones.update(correccion)

        try:
            enviada = await self.moodle.subir_correccion(**envio)
        except Exception:
            # El campus no confirmó: acá no queda una nota que allá no está.
            correccion = await self.correcciones.get_by_id(correccion_id)
            for campo, valor in anterior.items():
                setattr(correccion, campo, valor)
            await self.correcciones.update(correccion)
            raise

        await CorreccionHistorialRepository(self.db).create(snapshot)
        return enviada
