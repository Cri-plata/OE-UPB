"""Alcance del módulo de IA: sede propia, curaduría por autor y anonimización (auditoría 07, ADR-020)."""

import unittest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from application.auth_service import get_password_hash
from application.ia_service import extraer_habilidades_por_respuesta, invalidar_cache_taxonomia, sincronizar_curadurias_bd
from application.model_cache import habilidades_cache, prediccion_model_cache
from domain.models import Base, Carga, Egresado, HabilidadCurada, Medicion, Sede, Usuario
from infrastructure.database import get_db
from main import app
from presentation.ia_router import _extraer_textos_libres

CLAVE = "ClaveSegura2026"


class IaAlcanceTest(unittest.TestCase):
    # Base en memoria: las pruebas nunca deben escribir en la base configurada en .env.

    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        cls.Session = sessionmaker(bind=cls.engine)

    def setUp(self):
        Base.metadata.drop_all(bind=self.engine)
        Base.metadata.create_all(bind=self.engine)
        db = self.Session()
        db.add_all([Sede(id=1, codigo="BUC", nombre="Bucaramanga"), Sede(id=2, codigo="MED", nombre="Medellín")])
        db.add_all([
            Usuario(nombre="CTIC", correo="ctic@upb.edu.co", contrasena_hash=get_password_hash(CLAVE), rol="Admin_CTIC"),
            Usuario(nombre="Coord 1", correo="coord1@upb.edu.co", contrasena_hash=get_password_hash(CLAVE), rol="Coordinador_Sede", sede_id=1),
            Usuario(nombre="Coord 2", correo="coord2@upb.edu.co", contrasena_hash=get_password_hash(CLAVE), rol="Coordinador_Sede", sede_id=2),
        ])
        db.commit()
        db.close()

        def override_db():
            session = self.Session()
            try:
                yield session
            finally:
                session.close()

        app.dependency_overrides[get_db] = override_db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        invalidar_cache_taxonomia()
        habilidades_cache.clear()
        prediccion_model_cache.clear()

    def login(self, correo: str) -> dict:
        respuesta = self.client.post("/api/auth/login", json={"correoInstitucional": correo, "contrasena": CLAVE})
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        return {"Authorization": f"Bearer {respuesta.json()['token']}"}

    def curar(self, headers: dict, estado: str = "aprobada"):
        return self.client.post(
            "/api/ia/habilidades/curar",
            headers=headers,
            json={"termino_original": "kubernetes_alcance", "etiqueta_canonica": "Kubernetes", "tipo": "dura", "estado": estado},
        )

    def test_benchmark_solo_coordinador_y_sede_propia(self):
        self.assertEqual(self.client.get("/api/ia/prediccion-benchmark-sedes", headers=self.login("ctic@upb.edu.co")).status_code, 403)
        respuesta = self.client.get("/api/ia/prediccion-benchmark-sedes", headers=self.login("coord1@upb.edu.co"))
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        self.assertTrue(all(item["sede_id"] == 1 for item in respuesta.json()))

    def test_admin_ctic_no_cura_ni_consulta_curadurias(self):
        ctic = self.login("ctic@upb.edu.co")
        self.assertEqual(self.curar(ctic).status_code, 403)
        self.assertEqual(self.client.get("/api/ia/habilidades/curadas", headers=ctic).status_code, 403)

    def test_solo_el_autor_modifica_o_revierte_su_curaduria(self):
        coord1, coord2 = self.login("coord1@upb.edu.co"), self.login("coord2@upb.edu.co")
        creada = self.curar(coord1)
        self.assertEqual(creada.status_code, 200, creada.text)
        self.assertEqual(creada.json()["curada"]["creado_por_correo"], "coord1@upb.edu.co")

        self.assertEqual(self.curar(coord2, estado="descartada").status_code, 409)
        curada_id = creada.json()["curada"]["id"]
        self.assertEqual(self.client.delete(f"/api/ia/habilidades/curar/{curada_id}", headers=coord2).status_code, 403)

        db = self.Session()
        curada = db.get(HabilidadCurada, curada_id)
        self.assertEqual((curada.estado, curada.creado_por_correo), ("aprobada", "coord1@upb.edu.co"))
        db.close()

        self.assertEqual(self.curar(coord1, estado="descartada").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/ia/habilidades/curar/{curada_id}", headers=coord1).status_code, 200)

    def test_revertir_curaduria_la_retira_de_la_taxonomia(self):
        coord1 = self.login("coord1@upb.edu.co")
        texto = "En el cargo uso kubernetes_alcance a diario"
        creada = self.curar(coord1)
        self.assertIn("Kubernetes", extraer_habilidades_por_respuesta(texto))

        self.client.delete(f"/api/ia/habilidades/curar/{creada.json()['curada']['id']}", headers=coord1)
        self.assertNotIn("Kubernetes", extraer_habilidades_por_respuesta(texto))

    def test_otro_worker_alinea_la_taxonomia_con_la_base(self):
        # Simula un segundo proceso: la curaduría se borra en la BD sin pasar por esta memoria.
        coord1 = self.login("coord1@upb.edu.co")
        self.curar(coord1)
        db = self.Session()
        db.query(HabilidadCurada).delete()
        db.commit()
        sincronizar_curadurias_bd(db)
        db.close()
        self.assertNotIn("Kubernetes", extraer_habilidades_por_respuesta("uso kubernetes_alcance"))

    def test_exportacion_de_habilidades_genera_excel(self):
        db = self.Session()
        coord = db.query(Usuario).filter(Usuario.correo == "coord1@upb.edu.co").one()
        carga = Carga(nombre_archivo="m1.xlsx", hash_archivo="b" * 64, usuario_id=coord.id, sede_id=1, momento=1, anio_grado=2023, estado="vigente", version=1, registros=8)
        db.add(carga)
        db.flush()
        for i in range(8):
            documento = str(500000 + i)
            db.add(Egresado(numero_documento=documento, primer_nombre=f"Egresado{i}", programa="Derecho"))
            db.flush()
            # Dos mediciones anónimas y seis identificadas, con varias habilidades por respuesta.
            db.add(Medicion(
                carga_id=carga.id, egresado_documento=documento if i < 6 else None, momento=1, anio=2023, sede_id=1,
                respuestas={"Sugerencia para mejorar el programa": "Más Python, liderazgo y trabajo en equipo"},
            ))
        db.commit()
        db.close()
        respuesta = self.client.get("/api/ia/habilidades-export", headers=self.login("coord1@upb.edu.co"))
        self.assertEqual(respuesta.status_code, 200, respuesta.text[:300])
        self.assertEqual(respuesta.content[:2], b"PK")

    def test_prediccion_expone_la_estrategia_de_balanceo(self):
        # Trayectorias sintéticas M0 -> M1 (mínimo 30, ADR-019) para que el modelo entrene.
        db = self.Session()
        coord = db.query(Usuario).filter(Usuario.correo == "coord1@upb.edu.co").one()
        cargas = {}
        for momento in (0, 1):
            cargas[momento] = Carga(nombre_archivo=f"m{momento}.xlsx", hash_archivo=str(momento) * 64, usuario_id=coord.id,
                                    sede_id=1, momento=momento, anio_grado=2023, estado="vigente", version=1, registros=60)
            db.add(cargas[momento])
        db.flush()
        for i in range(60):
            documento = str(700000 + i)
            db.add(Egresado(numero_documento=documento, primer_nombre=f"E{i}", programa=("Derecho", "Medicina")[i % 2]))
            db.flush()
            db.add(Medicion(carga_id=cargas[0].id, egresado_documento=documento, momento=0, anio=2023, sede_id=1,
                            respuestas={"¿Aparte de estudiar, usted se dedica a trabajar?": "Sí" if i % 3 else "No",
                                        "En este trabajo usted es:": "Empleado de empresa particular"}))
            db.add(Medicion(carga_id=cargas[1].id, egresado_documento=documento, momento=1, anio=2023, sede_id=1,
                            respuestas={"¿Realiza alguna actividad remunerada?": "Sí" if i % 4 else "No",
                                        "La actividad remunerada que usted realiza actualmente es:": "Empleado de empresa particular",
                                        "Ingreso mensual en SMLV": "Entre 2 y 4 SMLV"}))
        db.commit()
        db.close()
        respuesta = self.client.get("/api/ia/prediccion-empleabilidad", headers=self.login("coord1@upb.edu.co"))
        self.assertEqual(respuesta.status_code, 200, respuesta.text[:300])
        self.assertEqual(respuesta.json()["estado"], "exitoso")
        # La interfaz muestra el badge de balanceo con este campo; el response_model no debe descartarlo.
        self.assertIn("Cost-Sensitive", respuesta.json().get("estrategia_balanceo") or "")

    def test_textos_libres_se_anonimizan_antes_del_analisis(self):
        respuestas = {"Sugerencia para la universidad": "Soy Laura Pérez, escriban a laura@mail.com o al 3001234567"}
        texto = " ".join(_extraer_textos_libres(respuestas, ["1098765432", "Laura", "Pérez"]))
        for dato in ("Laura", "Pérez", "laura@mail.com", "3001234567"):
            self.assertNotIn(dato, texto)

    def test_ia_toma_solo_el_ultimo_intento_por_egresado(self):
        db = self.Session()
        coord = db.query(Usuario).filter(Usuario.correo == "coord1@upb.edu.co").one()
        carga = Carga(
            nombre_archivo="m1.xlsx", hash_archivo="c" * 64, usuario_id=coord.id,
            sede_id=1, momento=1, anio_grado=2024, estado="vigente", version=1, registros=2,
        )
        db.add(carga)
        db.flush()
        db.add(Egresado(numero_documento="9001", primer_nombre="Carlos", programa="Derecho"))
        db.flush()
        db.add_all([
            Medicion(
                carga_id=carga.id, egresado_documento="9001", momento=1, anio=2024, sede_id=1, intento=1,
                respuestas={"Sugerencia para mejorar el programa": "Requiero manejo de excel avanzado"},
            ),
            Medicion(
                carga_id=carga.id, egresado_documento="9001", momento=1, anio=2024, sede_id=1, intento=2,
                respuestas={"Sugerencia para mejorar el programa": "Uso python y liderazgo en el cargo"},
            ),
        ])
        db.commit()
        db.close()

        headers = self.login("coord1@upb.edu.co")
        habs = self.client.get("/api/ia/habilidades-demandadas", headers=headers).json()
        reconocidas = {item["habilidad"]: item["menciones"] for item in habs["habilidades_reconocidas"]}
        self.assertNotIn("Manejo de Excel / Office", reconocidas)
        self.assertEqual(reconocidas.get("Programación y desarrollo"), 1)
        self.assertEqual(reconocidas.get("Liderazgo"), 1)
        self.assertEqual(habs["estadisticas"]["total_respuestas_analizadas"], 1)

        comp = self.client.get("/api/ia/habilidades-comparativa", headers=headers).json()
        nombres_comp = {row["habilidad"] for row in comp["comparativa"]}
        self.assertNotIn("Manejo de Excel / Office", nombres_comp)
        self.assertIn("Programación y desarrollo", nombres_comp)

    def test_reglas_asociacion_agrupa_por_egresado_identificado_e_ignora_anonimos(self):
        db = self.Session()
        coord = db.query(Usuario).filter(Usuario.correo == "coord1@upb.edu.co").one()
        carga0 = Carga(nombre_archivo="m0.xlsx", hash_archivo="d" * 64, usuario_id=coord.id, sede_id=1, momento=0, anio_grado=2023, estado="vigente", version=1, registros=2)
        carga1 = Carga(nombre_archivo="m1.xlsx", hash_archivo="e" * 64, usuario_id=coord.id, sede_id=1, momento=1, anio_grado=2023, estado="vigente", version=1, registros=5)
        db.add_all([carga0, carga1])
        db.flush()
        db.add_all([
            Egresado(numero_documento="9101", primer_nombre="Luis", programa="Ingeniería de Sistemas"),
            Egresado(numero_documento="9102", primer_nombre="Marta", programa="Ingeniería de Sistemas"),
        ])
        db.flush()
        # Egresado 9101 menciona Python en M0 y Liderazgo en M1 -> canasta unificada {Programación, Liderazgo}
        db.add_all([
            Medicion(carga_id=carga0.id, egresado_documento="9101", momento=0, anio=2023, sede_id=1,
                     respuestas={"Principal tarea que usted realiza": "Desarrollo de software en python"}),
            Medicion(carga_id=carga1.id, egresado_documento="9101", momento=1, anio=2023, sede_id=1,
                     respuestas={"Principal tarea que usted realiza": "Dirección de equipos y liderazgo"}),
            Medicion(carga_id=carga1.id, egresado_documento="9102", momento=1, anio=2023, sede_id=1,
                     respuestas={"Principal tarea que usted realiza": "Desarrollo en python y liderazgo"}),
        ])
        # Tres mediciones anónimas con Contabilidad + Inglés: no deben formar canastas en reglas de asociación
        for _ in range(3):
            db.add(Medicion(
                carga_id=carga1.id, egresado_documento=None, momento=1, anio=2023, sede_id=1,
                respuestas={"Sugerencia": "Reforzar contabilidad y también inglés conversacional"},
            ))
        db.commit()
        db.close()

        headers = self.login("coord1@upb.edu.co")
        res = self.client.get("/api/ia/reglas-asociacion", headers=headers).json()
        self.assertEqual(res["total_respuestas"], 2)
        self.assertEqual(res["transacciones_validas"], 2)
        pares = {(r["si_menciona"], r["tambien_menciona"]) for r in res["reglas"]}
        self.assertIn(("Programación y desarrollo", "Liderazgo"), pares)
        for ant, con in pares:
            self.assertNotIn("Contabilidad", ant)
            self.assertNotIn("Contabilidad", con)

    def test_curar_habilidad_actualiza_clave_e_invalida_cache_de_prediccion(self):
        db = self.Session()
        coord = db.query(Usuario).filter(Usuario.correo == "coord1@upb.edu.co").one()
        cargas = {}
        for momento in (0, 1):
            cargas[momento] = Carga(
                nombre_archivo=f"m{momento}.xlsx", hash_archivo=str(momento + 3) * 64,
                usuario_id=coord.id, sede_id=1, momento=momento, anio_grado=2023,
                estado="vigente", version=1, registros=36,
            )
            db.add(cargas[momento])
        db.flush()
        for i in range(36):
            doc = str(950000 + i)
            db.add(Egresado(numero_documento=doc, primer_nombre=f"Egr{i}", programa="Ingeniería de Sistemas"))
            db.flush()
            tiene_hab = (i % 2 == 0)
            db.add(Medicion(
                carga_id=cargas[0].id, egresado_documento=doc, momento=0, anio=2023, sede_id=1,
                respuestas={
                    "¿Aparte de estudiar, usted se dedica a trabajar?": "No",
                    "Describa brevemente la principal tarea": "Despliegue con rust_curado_test" if tiene_hab else "Tareas generales",
                },
            ))
            db.add(Medicion(
                carga_id=cargas[1].id, egresado_documento=doc, momento=1, anio=2023, sede_id=1,
                respuestas={
                    "¿Realiza alguna actividad remunerada?": "Sí" if tiene_hab else "No",
                    "La actividad remunerada que usted realiza actualmente es:": "Empleado de empresa particular",
                },
            ))
        db.commit()
        db.close()

        headers = self.login("coord1@upb.edu.co")
        antes = self.client.get("/api/ia/prediccion-empleabilidad", headers=headers).json()
        self.assertEqual(antes["estado"], "exitoso")
        imp_duras_antes = next(
            (f["importancia"] for f in antes["importancia_factores"] if "técnicas/duras" in f["factor"]),
            0.0,
        )
        self.assertEqual(imp_duras_antes, 0.0)

        # Aprobar la habilidad debe invalidar prediccion_model_cache y cambiar la firma de caché
        curada = self.client.post(
            "/api/ia/habilidades/curar",
            headers=headers,
            json={"termino_original": "rust_curado_test", "etiqueta_canonica": "Rust Systems", "tipo": "dura", "estado": "aprobada"},
        )
        self.assertEqual(curada.status_code, 200, curada.text)

        despues = self.client.get("/api/ia/prediccion-empleabilidad", headers=headers).json()
        imp_duras_despues = next(
            (f["importancia"] for f in despues["importancia_factores"] if "técnicas/duras" in f["factor"]),
            0.0,
        )
        self.assertGreater(imp_duras_despues, 0.0)

    def test_cache_hit_no_descarga_json_de_respuestas_desde_sql(self):
        from sqlalchemy import event

        db = self.Session()
        coord = db.query(Usuario).filter(Usuario.correo == "coord1@upb.edu.co").one()
        c0 = Carga(nombre_archivo="m0.xlsx", hash_archivo="7" * 64, usuario_id=coord.id, sede_id=1, momento=0, anio_grado=2023, estado="vigente", version=1, registros=32)
        c1 = Carga(nombre_archivo="m1.xlsx", hash_archivo="8" * 64, usuario_id=coord.id, sede_id=1, momento=1, anio_grado=2023, estado="vigente", version=1, registros=32)
        db.add_all([c0, c1])
        db.flush()
        for i in range(32):
            doc = str(960000 + i)
            db.add(Egresado(numero_documento=doc, primer_nombre=f"P{i}", programa="Derecho"))
            db.flush()
            db.add(Medicion(
                carga_id=c0.id, egresado_documento=doc, momento=0, anio=2023, sede_id=1,
                respuestas={"¿Aparte de estudiar, usted se dedica a trabajar?": "No", "Sugerencia": "Reforzar liderazgo y python"},
            ))
            db.add(Medicion(
                carga_id=c1.id, egresado_documento=doc, momento=1, anio=2023, sede_id=1,
                respuestas={"¿Realiza alguna actividad remunerada?": "Sí" if i % 3 else "No",
                            "La actividad remunerada que usted realiza actualmente es:": "Empleado de empresa particular",
                            "Sugerencia": "Más trabajo en equipo y python"},
            ))
        db.commit()
        db.close()

        headers = self.login("coord1@upb.edu.co")
        rutas = [
            "/api/ia/habilidades-demandadas",
            "/api/ia/reglas-asociacion",
            "/api/ia/habilidades-comparativa",
            "/api/ia/prediccion-empleabilidad",
        ]
        # Primera pasada: calienta la caché
        for ruta in rutas:
            self.assertEqual(self.client.get(ruta, headers=headers).status_code, 200)

        consultas_sql: list[str] = []

        def registrar_sql(_conn, _cursor, statement, _params, _context, _executemany):
            consultas_sql.append(statement.lower())

        event.listen(self.engine, "before_cursor_execute", registrar_sql)
        try:
            # Segunda pasada: en cache hit ninguna consulta debe leer mediciones.respuestas
            for ruta in rutas:
                self.assertEqual(self.client.get(ruta, headers=headers).status_code, 200)
        finally:
            event.remove(self.engine, "before_cursor_execute", registrar_sql)

        consultas_con_json = [sql for sql in consultas_sql if "mediciones.respuestas" in sql]
        self.assertEqual(consultas_con_json, [], f"No debía leer JSON de mediciones en cache hit: {consultas_con_json}")


if __name__ == "__main__":
    unittest.main()
