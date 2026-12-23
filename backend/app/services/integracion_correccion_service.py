"""
Rúbricas, entregas, correcciones y publicación para Active Buddy (/integracion).

La clave de servicio no es una persona: donde la acción es de alguien viaja
`tutor_id` y se hace con los permisos, la clave de IA y las credenciales de
Moodle de esa cuenta. Todo lo demás reusa los servicios de siempre.
"""

from decimal import Decimal

from fastapi import HTTPException, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import ContextoUniversidad
from app.core.permissions import verificar_acceso_comision, verificar_acceso_entrega
from app.models.enums import RolEnum, TipoActividadEnum
from app.models.usuario import Usuario
from app.repositories.comision_repository import ComisionRepository
from app.repositories.correccion_repository import CorreccionRepository
from app.repositories.entrega_repository import EntregaRepository
from app.repositories.materia_repository import MateriaRepository
from app.repositories.moodle_sync_repository import MoodleSyncRepository
from app.repositories.rubrica_repository import RubricaRepository
from app.repositories.universidad_repository import UniversidadRepository
from app.repositories.usuario_repository import UsuarioRepository
from app.schemas.correccion import CorreccionResponse, CorreccionUpdate
from app.schemas.entrega import EntregaCreate
from app.schemas.integracion_correccion import (
    CorreccionEdicion,
    CorreccionExternaIntegracion,
    PreviewIntegracion,
    PublicacionEntrada,
    PublicacionSalida,
)
from app.schemas.rubrica import RubricaCreate, RubricaResponse, RubricaUpdate
from app.services.actividad_service import ActividadService
from app.services.correccion_service import CorreccionService
from app.services.entrega_service import EntregaService
from app.services.moodle_grade_service import MoodleGradeService
from app.services.reemplazo_de_nota_service import ReemplazoDeNotaService
from app.services.rubrica_service import RubricaService

_SIN_LIMITE = 10_000


def _no_encontrado(detalle: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detalle)


class IntegracionCorreccionService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def _auditar(
        self, descripcion: str, entidad_id: int, usuario_id: int | None = None
    ):
        await ActividadService(self.db).registrar_actividad(
            tipo=TipoActividadEnum.INTEGRACION_CAMBIO,
            descripcion=f"Integración: {descripcion}"[:500],
            entidad_id=entidad_id,
            entidad_nombre=descripcion[:100],
            usuario_id=usuario_id,
        )

    # --- Pertenencia ---

    async def _universidad(self, universidad_id: int) -> None:
        if (
            await UniversidadRepository(self.db).get_activa_by_id(universidad_id)
            is None
        ):
            raise _no_encontrado("Universidad no encontrada")

    async def _materia(self, universidad_id: int, materia_id: int) -> None:
        await self._universidad(universidad_id)
        materia = await MateriaRepository(self.db).get_by_id(materia_id)
        if (
            materia is None
            or materia.universidad_id != universidad_id
            or not materia.activa
        ):
            raise _no_encontrado("Materia no encontrada")

    async def tutor(
        self, universidad_id: int, tutor_id: int
    ) -> tuple[Usuario, ContextoUniversidad]:
        """La cuenta en cuyo nombre se actúa, sólo si es de esta universidad."""
        await self._universidad(universidad_id)
        repo = UsuarioRepository(self.db)
        cuenta = await repo.get_by_id_light(tutor_id)
        rol = None
        if cuenta is not None and cuenta.activo and not cuenta.es_superadmin:
            rol = await repo.get_rol_en_universidad(tutor_id, universidad_id)
        if rol is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Esa cuenta no puede actuar en esta universidad",
            )
        return cuenta, ContextoUniversidad(
            universidad_id=universidad_id, rol=rol, es_superadmin=False
        )

    async def tutor_sobre_entrega(
        self, universidad_id: int, entrega_id: int, tutor_id: int
    ) -> Usuario:
        cuenta, ctx = await self.tutor(universidad_id, tutor_id)
        entrega = await EntregaRepository(self.db).get_by_id(entrega_id)
        if entrega is None or entrega.universidad_id != universidad_id:
            raise _no_encontrado("Entrega no encontrada")
        await verificar_acceso_entrega(self.db, cuenta, ctx, entrega_id)
        return cuenta

    async def _tutor_sobre_correccion(
        self, universidad_id: int, correccion_id: int, tutor_id: int
    ) -> tuple[Usuario, ContextoUniversidad]:
        cuenta, ctx = await self.tutor(universidad_id, tutor_id)
        correccion = await CorreccionRepository(self.db).get_by_id_with_relations(
            correccion_id
        )
        if correccion is None or correccion.universidad_id != universidad_id:
            raise _no_encontrado("Corrección no encontrada")
        await verificar_acceso_comision(
            self.db, cuenta, ctx, correccion.entrega.comision_id
        )
        return cuenta, ctx

    # --- Rúbricas ---

    async def listar_rubricas(
        self, universidad_id: int, materia_id: int
    ) -> list[RubricaResponse]:
        """Con las inactivas, para que el otro lado no repita números."""
        await self._materia(universidad_id, materia_id)
        filas, _ = await RubricaRepository(self.db).get_all(
            materia_id=materia_id,
            include_inactive=True,
            per_page=_SIN_LIMITE,
            universidad_id=universidad_id,
        )
        return [RubricaResponse.model_validate(r) for r in filas]

    async def obtener_rubrica(self, universidad_id: int, rubrica_id: int):
        await self._universidad(universidad_id)
        return await RubricaService(self.db).obtener_rubrica(
            rubrica_id, universidad_id=universidad_id
        )

    async def crear_rubrica(
        self, universidad_id: int, materia_id: int, data: RubricaCreate
    ) -> RubricaResponse:
        await self._materia(universidad_id, materia_id)
        if data.materia_id != materia_id:
            raise HTTPException(
                status_code=400, detail="La materia no coincide con la ruta"
            )
        creada = await RubricaService(self.db).crear_rubrica(
            data,
            current_user=None,
            universidad_id=universidad_id,
            rol=RolEnum.ADMIN,
        )
        await self._auditar(f"rúbrica creada «{creada.titulo}»", creada.id)
        return creada

    async def actualizar_rubrica(
        self, universidad_id: int, rubrica_id: int, data: RubricaUpdate
    ) -> RubricaResponse:
        await self._universidad(universidad_id)
        cambiada = await RubricaService(self.db).actualizar_rubrica(
            rubrica_id,
            data,
            current_user=None,
            universidad_id=universidad_id,
            rol=RolEnum.ADMIN,
        )
        await self._auditar(f"rúbrica editada «{cambiada.titulo}»", cambiada.id)
        return cambiada

    # --- Entregas y correcciones ---

    async def subir_entrega(
        self,
        universidad_id: int,
        *,
        comision_id: int,
        rubrica_id: int,
        tutor_id: int,
        alumno_nombre: str,
        moodle_user_id: int,
        sobrescribir: bool,
        archivo: UploadFile,
    ) -> int:
        cuenta, ctx = await self.tutor(universidad_id, tutor_id)
        comision = await ComisionRepository(self.db).get_active_by_id(comision_id)
        if comision is None or comision.universidad_id != universidad_id:
            raise _no_encontrado("Comisión no encontrada")
        rubrica = await RubricaRepository(self.db).get_active_by_id(rubrica_id)
        if (
            rubrica is None
            or rubrica.universidad_id != universidad_id
            or rubrica.materia_id != comision.materia_id
        ):
            raise _no_encontrado("Rúbrica no encontrada")
        await verificar_acceso_comision(self.db, cuenta, ctx, comision_id)
        entrega = await EntregaService(self.db).crear_entrega_individual(
            EntregaCreate(
                comision_id=comision_id,
                rubrica_id=rubrica_id,
                alumno_nombre=alumno_nombre,
            ),
            archivo,
            subido_por_id=tutor_id,
            sobrescribir=sobrescribir,
            moodle_user_id=moodle_user_id,
        )
        await self._auditar(f"entrega {entrega.id} subida", entrega.id, tutor_id)
        return entrega.id

    async def obtener_correccion(
        self, universidad_id: int, entrega_id: int
    ) -> CorreccionResponse:
        await self._universidad(universidad_id)
        return await CorreccionService(self.db).obtener_por_entrega(
            entrega_id, universidad_id=universidad_id
        )

    async def cargar_externa(
        self, universidad_id: int, entrega_id: int, data: CorreccionExternaIntegracion
    ) -> CorreccionResponse:
        await self.tutor_sobre_entrega(universidad_id, entrega_id, data.tutor_id)
        correccion = await CorreccionService(self.db).cargar_correccion_externa(
            entrega_id=entrega_id,
            data=data,
            corregido_por_id=data.tutor_id,
            # A mano no hay desglose que validar: la nota la puso el tutor.
            nota_decidida_por_tutor=data.ia_proveedor == "manual"
            and not data.criterios,
        )
        await self._auditar(
            f"corrección {data.ia_proveedor} de la entrega {entrega_id}",
            entrega_id,
            data.tutor_id,
        )
        return correccion

    async def editar_correccion(
        self, universidad_id: int, correccion_id: int, data: CorreccionEdicion
    ) -> CorreccionResponse:
        await self._tutor_sobre_correccion(universidad_id, correccion_id, data.tutor_id)
        servicio = CorreccionService(self.db)
        await servicio.editar_correccion(
            correccion_id,
            CorreccionUpdate(
                nota=data.nota, comentario_general=data.comentario_general
            ),
            data.tutor_id,
        )
        # Los topes automáticos no pisan la nota que decidió el tutor.
        repo = CorreccionRepository(self.db)
        correccion = await repo.get_by_id(correccion_id)
        if correccion.nota != data.nota:
            correccion.nota = Decimal(data.nota)
            await repo.update(correccion)
        await self._auditar(
            f"corrección {correccion_id} editada", correccion_id, data.tutor_id
        )
        return await servicio.obtener_correccion(
            correccion_id, universidad_id=universidad_id
        )

    # --- Publicación en Moodle ---

    async def preview(
        self,
        universidad_id: int,
        correccion_id: int,
        tutor_id: int,
        base_url: str,
        nota: float | None = None,
    ) -> PreviewIntegracion:
        cuenta, ctx = await self._tutor_sobre_correccion(
            universidad_id, correccion_id, tutor_id
        )
        previa = await MoodleGradeService(self.db).preview_correccion(
            correccion_id=correccion_id,
            usuario=cuenta,
            ctx=ctx,
            base_url=base_url,
            nota=nota,
        )
        enviada = await MoodleSyncRepository(self.db).get_ultimo_enviado(correccion_id)
        return PreviewIntegracion(
            **vars(previa), clave_envio=enviada.clave_envio if enviada else None
        )

    async def publicar(
        self,
        universidad_id: int,
        correccion_id: int,
        data: PublicacionEntrada,
        base_url: str,
    ) -> PublicacionSalida:
        cuenta, ctx = await self._tutor_sobre_correccion(
            universidad_id, correccion_id, data.tutor_id
        )
        clave = str(data.clave_envio)
        enviada = await MoodleSyncRepository(self.db).get_ultimo_enviado(correccion_id)
        if enviada is None or enviada.clave_envio != clave:
            envio = dict(
                correccion_id=correccion_id,
                comentario_final=data.comentario,
                usuario=cuenta,
                ctx=ctx,
                base_url=base_url,
                forzar=data.forzar,
                clave_envio=clave,
                nombre_para_devolucion=data.nombre_para_devolucion,
            )
            if data.reemplazo is None:
                enviada = await MoodleGradeService(self.db).subir_correccion(**envio)
                hecho = "publicada"
            else:
                enviada = await ReemplazoDeNotaService(self.db).reemplazar(
                    data.reemplazo, universidad_id=universidad_id, envio=envio
                )
                hecho = "publicada reemplazando la nota"
            await self._auditar(
                f"corrección {correccion_id} {hecho}", correccion_id, data.tutor_id
            )
        return PublicacionSalida(
            estado="ENVIADO", nota_enviada=enviada.nota_enviada, intento=enviada.intento
        )
