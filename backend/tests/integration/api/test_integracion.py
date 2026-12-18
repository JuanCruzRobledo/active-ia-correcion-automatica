"""
Integración servidor a servidor (/api/v1/integracion) con clave de servicio.

La clave sólo vincula, crea y suma: nunca borra, pisa datos, ni da ADMIN.
"""

import hashlib
import re

import pytest
import pytest_asyncio
from app.core.config import settings
from app.core.dependencies import get_db
from app.main import app
from app.models.actividad import Actividad
from app.models.comision import ComisionTutor
from app.models.enums import RolEnum, TipoActividadEnum
from app.models.materia import Materia
from app.models.usuario import Usuario
from app.models.usuario_universidad import UsuarioUniversidad
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

CLAVE = "clave-de-prueba-suficientemente-larga"
BASE = "/api/v1/integracion"
AUTH = {"X-Clave-Servicio": CLAVE}

pytestmark = pytest.mark.asyncio


def _hash(clave: str) -> str:
    return hashlib.sha256(clave.encode()).hexdigest()


@pytest_asyncio.fixture
async def cliente(db_session, monkeypatch):
    # El orden natural de comisiones usa regexp_replace (Postgres).
    conexion = await db_session.connection()
    cruda = await conexion.get_raw_connection()
    await cruda.driver_connection.create_function(
        "regexp_replace", 3, lambda s, p, r: None if s is None else re.sub(p, r, s)
    )
    monkeypatch.setattr(settings, "SERVICE_KEY_HASHES", _hash(CLAVE))

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.pop(get_db, None)


async def _put(cliente, ruta, cuerpo=None):
    r = await cliente.put(f"{BASE}{ruta}", json=cuerpo, headers=AUTH)
    assert r.status_code == 200, r.text
    return r.json()


async def _jerarquia(cliente):
    uni = await _put(cliente, "/universidades", {"nombre": "TUP", "moodle_host": "tup.example"})
    u = uni["id"]
    materia = await _put(cliente, f"/universidades/{u}/materias",
                         {"codigo": "PROG1", "nombre": "Programación I"})
    comision = await _put(cliente, f"/universidades/{u}/materias/{materia['id']}/comisiones",
                          {"nombre": "C1", "anio": 2026})
    return u, materia["id"], comision["id"]


async def _persona(cliente, u, username="ana", email="ana@example.com", rol="TUTOR"):
    return await _put(cliente, f"/universidades/{u}/usuarios",
                      {"username": username, "nombre": "Ana Pérez", "email": email, "rol": rol})


# --- Clave ---

async def test_sin_clave_configurada_el_router_no_existe(cliente, monkeypatch):
    monkeypatch.setattr(settings, "SERVICE_KEY_HASHES", "")
    r = await cliente.get(f"{BASE}/estado", headers=AUTH)
    assert r.status_code == 404


@pytest.mark.parametrize("headers", [{}, {"X-Clave-Servicio": "otra"}])
async def test_sin_la_clave_correcta_responde_401(cliente, headers):
    r = await cliente.get(f"{BASE}/estado", headers=headers)
    assert r.status_code == 401


async def test_admite_dos_hashes_para_rotar(cliente, monkeypatch):
    monkeypatch.setattr(settings, "SERVICE_KEY_HASHES", f"{_hash('vieja')}, {_hash(CLAVE)}")
    for clave in ("vieja", CLAVE):
        r = await cliente.get(f"{BASE}/estado", headers={"X-Clave-Servicio": clave})
        assert r.status_code == 200


async def test_la_clave_no_sirve_en_los_otros_endpoints(cliente):
    r = await cliente.get("/api/v1/usuarios/", headers=AUTH)
    assert r.status_code in (401, 403)


# --- Jerarquía ---

async def test_crea_y_al_repetir_no_duplica(cliente, db_session):
    primero = await _jerarquia(cliente)
    segundo = await _jerarquia(cliente)
    assert primero == segundo
    r = await cliente.get(f"{BASE}/universidades/{primero[0]}/comisiones", headers=AUTH)
    assert [c["nombre"] for c in r.json()] == ["C1"]


async def test_no_pisa_un_nombre_distinto_lo_informa(cliente, db_session):
    u, m, _ = await _jerarquia(cliente)
    res = await _put(cliente, f"/universidades/{u}/materias",
                     {"codigo": "PROG1", "nombre": "Otra cosa"})
    assert (res["estado"], res["id"]) == ("conflicto", m)
    assert (await db_session.get(Materia, m)).nombre == "Programación I"


async def test_completa_el_id_de_moodle_solo_si_estaba_vacio(cliente, db_session):
    u, m, _ = await _jerarquia(cliente)
    cuerpo = {"codigo": "PROG1", "nombre": "Programación I", "moodle_course_id": 7}
    assert (await _put(cliente, f"/universidades/{u}/materias", cuerpo))["estado"] == "existente"
    assert (await db_session.get(Materia, m)).moodle_course_id == 7
    otro = await _put(cliente, f"/universidades/{u}/materias", {**cuerpo, "moodle_course_id": 8})
    assert otro["estado"] == "conflicto"
    assert (await db_session.get(Materia, m)).moodle_course_id == 7


async def test_una_materia_de_otra_universidad_es_404(cliente):
    _, m, _ = await _jerarquia(cliente)
    otra = await _put(cliente, "/universidades", {"nombre": "Otra"})
    r = await cliente.put(f"{BASE}/universidades/{otra['id']}/materias/{m}/comisiones",
                          json={"nombre": "C9", "anio": 2026}, headers=AUTH)
    assert r.status_code == 404


async def test_el_mismo_campus_escrito_distinto_no_es_conflicto(cliente):
    await _put(cliente, "/universidades", {"nombre": "TUPaD", "moodle_host": "http://tup.example/"})
    res = await _put(cliente, "/universidades",
                     {"nombre": "TUPaD", "moodle_host": "https://TUP.example"})
    assert res["estado"] == "existente"
    otro = await _put(cliente, "/universidades",
                      {"nombre": "TUPaD", "moodle_host": "https://otro.example"})
    assert otro["estado"] == "conflicto"


# --- Personas ---

async def test_crea_un_tutor_sin_devolver_contrasena(cliente):
    u, _, _ = await _jerarquia(cliente)
    res = await _persona(cliente, u)
    assert res["estado"] == "creado"
    assert "password" not in str(res).lower()
    assert (await _persona(cliente, u))["estado"] == "existente"


@pytest.mark.parametrize("rol", ["ADMIN", "GESTOR"])
async def test_no_puede_dar_admin_ni_gestor(cliente, rol):
    u, _, _ = await _jerarquia(cliente)
    r = await cliente.put(
        f"{BASE}/universidades/{u}/usuarios",
        json={"username": "x_1", "nombre": "Equis", "email": "x@example.com", "rol": rol},
        headers=AUTH,
    )
    assert r.status_code == 422


async def test_no_cambia_el_rol_de_quien_ya_existe(cliente, db_session):
    u, _, _ = await _jerarquia(cliente)
    creado = await _persona(cliente, u)
    res = await _persona(cliente, u, rol="COORDINADOR")
    assert (res["estado"], res["id"]) == ("conflicto", creado["id"])
    rol = await db_session.scalar(
        select(UsuarioUniversidad.rol).where(UsuarioUniversidad.usuario_id == creado["id"])
    )
    assert rol == RolEnum.TUTOR


async def test_username_ocupado_por_otra_persona_es_conflicto(cliente):
    u, _, _ = await _jerarquia(cliente)
    await _persona(cliente, u)
    res = await _persona(cliente, u, email="otra@example.com")
    assert res["estado"] == "conflicto"


async def test_no_toca_cuentas_superadmin_ni_de_otra_universidad(cliente, db_session):
    u, _, c = await _jerarquia(cliente)
    creado = await _persona(cliente, u)
    otra = await _put(cliente, "/universidades", {"nombre": "Otra"})
    assert (await _persona(cliente, otra["id"]))["estado"] == "conflicto"

    cuenta = await db_session.get(Usuario, creado["id"])
    cuenta.es_superadmin = True
    await db_session.commit()
    assert (await _persona(cliente, u))["estado"] == "conflicto"
    res = await _put(cliente, f"/universidades/{u}/comisiones/{c}/tutores/{creado['id']}")
    assert res["estado"] == "conflicto"


# --- Asignaciones ---

async def test_sumar_un_tutor_no_quita_los_que_estaban(cliente, db_session):
    u, _, c = await _jerarquia(cliente)
    ana = await _persona(cliente, u)
    beto = await _persona(cliente, u, username="beto", email="beto@example.com")
    for persona in (ana, beto, ana):
        await _put(cliente, f"/universidades/{u}/comisiones/{c}/tutores/{persona['id']}")
    filas = (await db_session.scalars(select(ComisionTutor.tutor_id))).all()
    assert sorted(filas) == sorted([ana["id"], beto["id"]])


async def test_asignar_un_tutor_como_coordinador_es_conflicto(cliente):
    u, m, _ = await _jerarquia(cliente)
    ana = await _persona(cliente, u)
    res = await _put(cliente, f"/universidades/{u}/materias/{m}/coordinadores/{ana['id']}")
    assert res["estado"] == "conflicto"


async def test_los_cambios_quedan_auditados(cliente, db_session):
    u, _, c = await _jerarquia(cliente)
    ana = await _persona(cliente, u)
    await _put(cliente, f"/universidades/{u}/comisiones/{c}/tutores/{ana['id']}")
    tipos = (await db_session.scalars(select(Actividad.tipo))).all()
    assert TipoActividadEnum.INTEGRACION_CAMBIO in tipos
    assert TipoActividadEnum.USUARIO_CREADO in tipos
