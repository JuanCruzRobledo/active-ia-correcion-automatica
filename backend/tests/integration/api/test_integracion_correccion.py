"""
/integracion: rúbricas, entregas, correcciones y publicación en nombre de un tutor.

Ni Moodle ni la IA son reales: se reemplazan sus llamadas.
"""

import uuid
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import JSON, select

from app.core.config import settings
from app.core.security import encrypt_api_key
from app.models.correccion import Correccion
from app.models.moodle_sync import MoodleSync
from app.models.usuario import Usuario
from app.models.usuario_universidad import UsuarioUniversidad
from app.services.correccion_service import CorreccionService
from app.services.moodle_service import MoodleService
from app.services.pdf_service import PDFService
from tests.integration.api.test_integracion import (
    AUTH,
    BASE,
    _jerarquia,
    _persona,
    _put,
    cliente,
)

pytestmark = pytest.mark.asyncio
__all__ = ["cliente"]

CRITERIOS = [
    {
        "id": "C1",
        "nombre": "Funciona",
        "descripcion": "El programa hace lo pedido",
        "peso": 100,
        "orden": 1,
        "subcriterios": [
            {
                "id": "C1.1",
                "nombre": "Salida",
                "descripcion": "Imprime lo pedido",
                "peso": 100,
                "orden": 1,
                "evidencias": ["Imprime lo pedido"],
            }
        ],
    }
]


def _rubrica(materia_id, numero=1):
    return {
        "materia_id": materia_id,
        "tipo": "TP",
        "numero": numero,
        "anio": 2026,
        "titulo": "TP1",
        "descripcion": "Primer trabajo",
        "criterios_json": CRITERIOS,
        "fuente": "manual",
    }


@pytest.fixture(autouse=True)
def clave_de_cifrado(monkeypatch):
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", Fernet.generate_key().decode())


@pytest.fixture(autouse=True)
def listas_en_sqlite(monkeypatch):
    """Las columnas ARRAY de Postgres vuelven como texto en SQLite."""
    for nombre in ("fortalezas", "recomendaciones", "penalizaciones_aplicadas"):
        monkeypatch.setattr(Correccion.__table__.c[nombre], "type", JSON())


async def _escenario(cliente, db_session):
    """Universidad con materia, comisión, rúbrica publicada y un tutor listo."""
    u, materia, comision = await _jerarquia(cliente)
    await _put(
        cliente,
        f"/universidades/{u}/materias",
        {"codigo": "PROG1", "nombre": "Programación I", "moodle_course_id": 7},
    )
    tutor = (await _persona(cliente, u))["id"]
    await _put(cliente, f"/universidades/{u}/comisiones/{comision}/tutores/{tutor}")
    cuenta = await db_session.get(Usuario, tutor)
    cuenta.gemini_api_key_encrypted = encrypt_api_key("clave-de-gemini-de-prueba")
    membresia = (
        await db_session.execute(
            select(UsuarioUniversidad).where(UsuarioUniversidad.usuario_id == tutor)
        )
    ).scalar_one()
    membresia.moodle_username = "ana"
    membresia.moodle_password_encrypted = encrypt_api_key("no-se-usa")
    await db_session.commit()

    r = await cliente.post(
        f"{BASE}/universidades/{u}/materias/{materia}/rubricas",
        json=_rubrica(materia),
        headers=AUTH,
    )
    assert r.status_code == 201, r.text
    return SimpleNamespace(
        u=u, materia=materia, comision=comision, tutor=tutor, rubrica=r.json()["id"]
    )


async def _subir(cliente, e, contenido=b"print('hola')\n", **cambios):
    datos = {
        "comision_id": e.comision,
        "rubrica_id": e.rubrica,
        "tutor_id": e.tutor,
        "alumno_nombre": "Alumno 0123456789ab",
        "moodle_user_id": 99,
        "sobrescribir": "true",
        **cambios,
    }
    return await cliente.post(
        f"{BASE}/universidades/{e.u}/entregas",
        data={k: str(v) for k, v in datos.items()},
        files={"archivo": ("tp.txt", contenido, "text/plain")},
        headers=AUTH,
    )


def _manual(e, nota=72):
    return {
        "tutor_id": e.tutor,
        "nota": nota,
        "comentario_general": "Bien",
        "criterios": [],
        "ia_proveedor": "manual",
    }


async def _entrega_corregida(cliente, e):
    entrega = (await _subir(cliente, e)).json()["id"]
    r = await cliente.post(
        f"{BASE}/universidades/{e.u}/entregas/{entrega}/cargar-externa",
        json=_manual(e),
        headers=AUTH,
    )
    assert r.status_code == 200, r.text
    return entrega, r.json()["id"]


@pytest.fixture
def moodle(monkeypatch):
    """Campus de mentira: recuerda lo que se le escribe."""
    notas: dict[int, dict] = {}
    escrituras: list[dict] = []

    async def token(self, **kw):
        return "token"

    async def config(self, *a, **kw):
        return SimpleNamespace(
            instance_id=5, grade_type="points", max_grade=100.0, scale=[]
        )

    async def guardar(self, **kw):
        escrituras.append(kw)
        notas[kw["moodle_user_id"]] = {"grade": "72", "timemodified": 1}

    async def leer(self, *a, **kw):
        return notas

    from app.services.moodle_grade_service import MoodleGradeService

    monkeypatch.setattr(MoodleService, "get_token", token)
    monkeypatch.setattr(MoodleService, "get_assignment_grade_config", config)
    monkeypatch.setattr(MoodleService, "save_grade", guardar)
    monkeypatch.setattr(MoodleService, "get_grades_full", leer)
    monkeypatch.setattr(
        MoodleGradeService, "_mapear_nota", lambda self, t, nota, c, **kw: nota
    )
    monkeypatch.setattr(
        MoodleGradeService, "_nota_texto", staticmethod(lambda g, c, **kw: str(g))
    )
    return escrituras


async def test_sin_clave_no_entra(cliente):
    r = await cliente.get(f"{BASE}/universidades/1/materias/1/rubricas")
    assert r.status_code == 401


async def test_rubricas_alta_lectura_edicion_y_repetida(cliente, db_session):
    e = await _escenario(cliente, db_session)
    ruta = f"{BASE}/universidades/{e.u}"
    repetida = await cliente.post(
        f"{ruta}/materias/{e.materia}/rubricas", json=_rubrica(e.materia), headers=AUTH
    )
    assert repetida.status_code == 409
    r = await cliente.put(
        f"{ruta}/rubricas/{e.rubrica}", json={"moodle_assign_id": 41}, headers=AUTH
    )
    assert r.status_code == 200, r.text
    assert r.json()["moodle_assign_id"] == 41
    r = await cliente.get(f"{ruta}/rubricas/{e.rubrica}", headers=AUTH)
    assert r.json()["criterios_json"][0]["id"] == "C1"
    lista = await cliente.get(f"{ruta}/materias/{e.materia}/rubricas", headers=AUTH)
    assert [x["id"] for x in lista.json()] == [e.rubrica]
    r = await cliente.put(
        f"{ruta}/rubricas/{e.rubrica}", json={"moodle_assign_id": None}, headers=AUTH
    )
    assert r.json()["moodle_assign_id"] is None


async def test_no_cruza_universidades(cliente, db_session):
    e = await _escenario(cliente, db_session)
    otra = (await _put(cliente, "/universidades", {"nombre": "OTRA"}))["id"]
    r = await cliente.get(
        f"{BASE}/universidades/{otra}/rubricas/{e.rubrica}", headers=AUTH
    )
    assert r.status_code == 404
    r = await _subir(cliente, SimpleNamespace(**{**vars(e), "u": otra}))
    assert r.status_code == 403
    entrega = (await _subir(cliente, e)).json()["id"]
    ajeno = (await _persona(cliente, e.u, "beto", "beto@example.com"))["id"]
    r = await cliente.post(
        f"{BASE}/universidades/{e.u}/entregas/{entrega}/corregir",
        json={"tutor_id": ajeno},
        headers=AUTH,
    )
    assert r.status_code == 403


async def test_corrige_con_ia_y_responde_la_correccion(
    cliente, db_session, monkeypatch
):
    e = await _escenario(cliente, db_session)
    entrega = (await _subir(cliente, e)).json()["id"]

    async def ia(self, payload, entrega, rubrica, provider, corregido_por_id):
        respuesta = {
            "nota": 80,
            "comentario_general": "Muy bien",
            "criterios": [
                {
                    "id": "C1",
                    "nombre": "Funciona",
                    "puntaje_obtenido": 80,
                    "puntaje_maximo": 100,
                    "estado": "OK",
                    "feedback": "Anda",
                }
            ],
        }
        return {"success": True, "correccion": respuesta}, provider

    monkeypatch.setattr(CorreccionService, "_corregir_codigo_con_failover", ia)
    base = f"{BASE}/universidades/{e.u}/entregas/{entrega}"
    assert (await cliente.get(f"{base}/correccion", headers=AUTH)).status_code == 404
    r = await cliente.post(f"{base}/corregir", json={"tutor_id": e.tutor}, headers=AUTH)
    assert r.status_code == 200, r.text
    assert float(r.json()["nota"]) == 80
    assert (await cliente.get(f"{base}/correccion", headers=AUTH)).json()[
        "id"
    ] == r.json()["id"]


async def test_manual_conserva_la_nota_y_se_puede_editar(cliente, db_session):
    e = await _escenario(cliente, db_session)
    entrega, correccion = await _entrega_corregida(cliente, e)
    base = f"{BASE}/universidades/{e.u}"
    r = await cliente.get(f"{base}/entregas/{entrega}/correccion", headers=AUTH)
    assert float(r.json()["nota"]) == 72
    r = await cliente.put(
        f"{base}/correcciones/{correccion}",
        json={"tutor_id": e.tutor, "nota": 65, "comentario_general": "Revisado"},
        headers=AUTH,
    )
    assert r.status_code == 200, r.text
    assert float(r.json()["nota"]) == 65


async def test_publica_una_sola_vez_y_el_nombre_va_solo_al_pdf(
    cliente, db_session, moodle
):
    e = await _escenario(cliente, db_session)
    base = f"{BASE}/universidades/{e.u}"
    await cliente.put(
        f"{base}/rubricas/{e.rubrica}", json={"moodle_assign_id": 41}, headers=AUTH
    )
    entrega, correccion = await _entrega_corregida(cliente, e)
    previa = f"{base}/correcciones/{correccion}/moodle/preview?tutor_id={e.tutor}"
    r = await cliente.get(previa, headers=AUTH)
    assert r.status_code == 200, r.text
    assert (r.json()["ya_enviada"], r.json()["clave_envio"]) == (False, None)

    clave = str(uuid.uuid4())
    cuerpo = {
        "tutor_id": e.tutor,
        "comentario": "Aprobado",
        "forzar": False,
        "clave_envio": clave,
        "nombre_para_devolucion": "Juana Prueba",
    }
    ruta = f"{base}/correcciones/{correccion}/moodle"
    for _ in range(2):
        r = await cliente.post(ruta, json=cuerpo, headers=AUTH)
        assert r.status_code == 200, r.text
        assert r.json()["estado"] == "ENVIADO"
    assert len(moodle) == 1
    r = await cliente.get(previa, headers=AUTH)
    assert (r.json()["ya_enviada"], r.json()["clave_envio"]) == (True, clave)

    otro = await cliente.post(
        ruta, json={**cuerpo, "clave_envio": str(uuid.uuid4())}, headers=AUTH
    )
    assert otro.status_code == 409
    forzado = await cliente.post(ruta, json={**cuerpo, "forzar": True}, headers=AUTH)
    assert forzado.status_code == 422

    vistos = []
    pdf = PDFService(db_session)
    armar = pdf._render_pdf_bytes

    def espiar(snapshot):
        vistos.append(snapshot.entrega.alumno_nombre)
        return armar(snapshot)

    pdf._render_pdf_bytes = espiar
    assert (await pdf.generar_pdf_devolucion(correccion)).startswith(b"%PDF")
    assert vistos == ["Juana Prueba"]
    envio = (await db_session.execute(select(MoodleSync))).scalars().one()
    assert envio.clave_envio == clave
