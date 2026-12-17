"""
Servicio de la integración servidor a servidor.

Todo pedido es idempotente y sólo vincula, crea o suma: nunca borra, nunca
quita asignaciones y nunca pisa un dato distinto (lo informa como conflicto).
"""

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.moodle_config import normalizar_host
from app.models.enums import RolEnum, TipoActividadEnum
from app.repositories.comision_repository import (
    ComisionRepository,
    ComisionTutorRepository,
)
from app.repositories.materia_repository import (
    CoordinadorMateriaRepository,
    MateriaRepository,
)
from app.repositories.universidad_repository import UniversidadRepository
from app.repositories.usuario_repository import UsuarioRepository
from app.schemas.comision import ComisionCreate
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
from app.schemas.materia import MateriaCreate
from app.schemas.usuario import UsuarioCreate
from app.services.actividad_service import ActividadService
from app.services.comision_service import ComisionService
from app.services.materia_service import MateriaService
from app.services.universidad_service import UniversidadService
from app.services.usuario_service import UsuarioService

_SIN_LIMITE = 10_000
_ROLES = (RolEnum.TUTOR, RolEnum.COORDINADOR)


def _igual(a: str, b: str) -> bool:
    return a.strip().casefold() == b.strip().casefold()


def _no_encontrado(que: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{que} no encontrada")


def _conflicto(entidad_id: int, detalle: str) -> Resultado:
    return Resultado(id=entidad_id, estado="conflicto", detalle=detalle)


class IntegracionService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.universidades = UniversidadRepository(db)
        self.materias = MateriaRepository(db)
        self.comisiones = ComisionRepository(db)
        self.usuarios = UsuarioRepository(db)

    async def _auditar(self, descripcion: str, entidad_id: int, nombre: str) -> None:
        await ActividadService(self.db).registrar_actividad(
            tipo=TipoActividadEnum.INTEGRACION_CAMBIO,
            descripcion=f"Integración: {descripcion}"[:500],
            entidad_id=entidad_id,
            entidad_nombre=nombre,
        )

    async def _universidad(self, universidad_id: int):
        universidad = await self.universidades.get_activa_by_id(universidad_id)
        if universidad is None:
            raise _no_encontrado("Universidad")
        return universidad

    async def _materia(self, universidad_id: int, materia_id: int):
        await self._universidad(universidad_id)
        materia = await self.materias.get_by_id(materia_id)
        if materia is None or materia.universidad_id != universidad_id or not materia.activa:
            raise _no_encontrado("Materia")
        return materia

    # --- Lectura ---

    async def listar_universidades(self) -> list[UniversidadSalida]:
        filas, _ = await self.universidades.get_all(
            include_inactive=True, search=None, page=1, per_page=_SIN_LIMITE
        )
        return [UniversidadSalida.model_validate(u, from_attributes=True) for u in filas]

    async def listar_materias(self, universidad_id: int) -> list[MateriaSalida]:
        await self._universidad(universidad_id)
        filas, _ = await self.materias.get_all(
            include_inactive=True, universidad_id=universidad_id, per_page=_SIN_LIMITE
        )
        return [MateriaSalida.model_validate(m, from_attributes=True) for m in filas]

    async def listar_comisiones(self, universidad_id: int) -> list[ComisionSalida]:
        await self._universidad(universidad_id)
        filas, _ = await self.comisiones.get_all(
            include_inactive=True, universidad_id=universidad_id, per_page=_SIN_LIMITE
        )
        return [ComisionSalida.model_validate(c, from_attributes=True) for c in filas]

    async def listar_usuarios(self, universidad_id: int) -> list[UsuarioSalida]:
        """Sólo tutores y coordinadores activos: lo necesario para vincular."""
        await self._universidad(universidad_id)
        salida: list[UsuarioSalida] = []
        for rol in _ROLES:
            filas, _ = await self.usuarios.get_all(
                universidad_id=universidad_id, rol=rol, activo=True, per_page=_SIN_LIMITE
            )
            salida += [
                UsuarioSalida(
                    id=u.id, username=u.username, nombre=u.nombre, email=u.email, rol=rol
                )
                for u in filas
                if not u.es_superadmin
            ]
        return salida

    # --- Vincular o crear ---

    async def universidad(self, data: UniversidadEntrada) -> Resultado:
        actual = await self.universidades.get_by_nombre(data.nombre)
        if actual is None:
            creada = await UniversidadService(self.db).crear(data)
            await self._auditar("universidad creada", creada.id, creada.nombre)
            return Resultado(id=creada.id, estado="creado")
        if not actual.activa:
            return _conflicto(actual.id, "La universidad está dada de baja")
        if data.moodle_host:
            if actual.moodle_host and normalizar_host(actual.moodle_host) != normalizar_host(
                data.moodle_host
            ):
                return _conflicto(actual.id, "Tiene otro campus configurado")
            if not actual.moodle_host:
                actual.moodle_host = data.moodle_host
                await self.universidades.update(actual)
                await self._auditar("campus completado", actual.id, actual.nombre)
        return Resultado(id=actual.id, estado="existente")

    async def materia(self, universidad_id: int, data: MateriaEntrada) -> Resultado:
        await self._universidad(universidad_id)
        actual = await self.materias.get_by_codigo(data.codigo, universidad_id=universidad_id)
        if actual is None:
            creada = await MateriaService(self.db).crear_materia(
                MateriaCreate(codigo=data.codigo, nombre=data.nombre),
                universidad_id=universidad_id,
            )
            if data.moodle_course_id:
                nueva = await self.materias.get_by_id(creada.id)
                nueva.moodle_course_id = data.moodle_course_id
                await self.materias.update(nueva)
            await self._auditar("materia creada", creada.id, creada.nombre)
            return Resultado(id=creada.id, estado="creado")
        if not actual.activa:
            return _conflicto(actual.id, "La materia está dada de baja")
        if not _igual(actual.nombre, data.nombre):
            return _conflicto(actual.id, f"Ese código ya es de «{actual.nombre}»")
        return await self._completar_moodle(
            actual, "moodle_course_id", data.moodle_course_id, self.materias
        )

    async def comision(
        self, universidad_id: int, materia_id: int, data: ComisionEntrada
    ) -> Resultado:
        await self._materia(universidad_id, materia_id)
        actual = await self.comisiones.get_by_materia_nombre_anio(
            materia_id=materia_id,
            nombre=data.nombre,
            anio=data.anio,
            universidad_id=universidad_id,
        )
        if actual is None:
            creada = await ComisionService(self.db).crear_comision(
                ComisionCreate(materia_id=materia_id, nombre=data.nombre, anio=data.anio),
                universidad_id=universidad_id,
            )
            if data.moodle_group_id:
                nueva = await self.comisiones.get_by_id(creada.id)
                nueva.moodle_group_id = data.moodle_group_id
                await self.comisiones.update(nueva)
            await self._auditar("comisión creada", creada.id, creada.nombre)
            return Resultado(id=creada.id, estado="creado")
        if not actual.activa:
            return _conflicto(actual.id, "La comisión está dada de baja")
        return await self._completar_moodle(
            actual, "moodle_group_id", data.moodle_group_id, self.comisiones
        )

    async def _completar_moodle(self, entidad, campo: str, valor: int | None, repo) -> Resultado:
        actual = getattr(entidad, campo)
        if valor and actual and actual != valor:
            return _conflicto(entidad.id, f"Ya tiene otro id de Moodle ({actual})")
        if valor and not actual:
            entidad_id, nombre = entidad.id, entidad.nombre
            setattr(entidad, campo, valor)
            await repo.update(entidad)
            await self._auditar(f"{campo} completado", entidad_id, nombre)
            return Resultado(id=entidad_id, estado="existente")
        return Resultado(id=entidad.id, estado="existente")

    async def usuario(self, universidad_id: int, data: UsuarioEntrada) -> Resultado:
        await self._universidad(universidad_id)
        con_correo = await self.usuarios.get_by_email(data.email)
        if len(con_correo) > 1:
            return _conflicto(con_correo[0].id, "Hay varias cuentas con ese correo")
        if con_correo:
            return await self._vincular(con_correo[0], universidad_id, data.rol)

        ocupado = await self.usuarios.get_by_username(data.username.lower())
        if ocupado is not None:
            return _conflicto(ocupado.id, "Ese nombre de usuario es de otra cuenta")
        # La contraseña temporal se descarta a propósito: nunca sale por la integración.
        creado = await UsuarioService(self.db).crear_usuario(
            UsuarioCreate(**data.model_dump()),
            current_user_id=None,
            universidad_id=universidad_id,
        )
        return Resultado(id=creado.usuario.id, estado="creado")

    async def _vincular(self, cuenta, universidad_id: int, rol: RolEnum) -> Resultado:
        problema = await self._problema_de_cuenta(cuenta, universidad_id, rol)
        if problema:
            return _conflicto(cuenta.id, problema)
        return Resultado(id=cuenta.id, estado="existente")

    async def _problema_de_cuenta(self, cuenta, universidad_id: int, rol: RolEnum) -> str | None:
        if cuenta.es_superadmin:
            return "Es una cuenta de superadmin: se administra en Active-IA"
        if not cuenta.activo:
            return "La cuenta está dada de baja"
        actual = await self.usuarios.get_rol_en_universidad(cuenta.id, universidad_id)
        if actual is None:
            return "La cuenta no es miembro de esta universidad"
        if actual != rol:
            return f"En esta universidad tiene el rol {actual.value}"
        return None

    # --- Asignaciones (sólo suman) ---

    async def sumar_tutor(
        self, universidad_id: int, comision_id: int, usuario_id: int
    ) -> Resultado:
        await self._universidad(universidad_id)
        comision = await self.comisiones.get_active_by_id(comision_id)
        if comision is None or comision.universidad_id != universidad_id:
            raise _no_encontrado("Comisión")
        return await self._sumar(
            universidad_id, usuario_id, RolEnum.TUTOR,
            ComisionTutorRepository(self.db), comision_id, comision.nombre,
        )

    async def sumar_coordinador(
        self, universidad_id: int, materia_id: int, usuario_id: int
    ) -> Resultado:
        materia = await self._materia(universidad_id, materia_id)
        return await self._sumar(
            universidad_id, usuario_id, RolEnum.COORDINADOR,
            CoordinadorMateriaRepository(self.db), materia_id, materia.nombre,
        )

    async def _sumar(
        self, universidad_id, usuario_id, rol, repo, destino_id, destino_nombre
    ) -> Resultado:
        cuenta = await self.usuarios.get_by_id_light(usuario_id)
        if cuenta is None:
            raise _no_encontrado("Cuenta")
        problema = await self._problema_de_cuenta(cuenta, universidad_id, rol)
        if problema:
            return _conflicto(usuario_id, problema)
        if await repo.exists(usuario_id, destino_id):
            return Resultado(id=usuario_id, estado="existente")
        username = cuenta.username
        await repo.create(usuario_id, destino_id)
        await self._auditar(
            f"{username} sumado como {rol.value} a {destino_nombre}", destino_id, destino_nombre
        )
        return Resultado(id=usuario_id, estado="creado")
