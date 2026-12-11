"""Pruebas del servicio y endpoint del modelo de análisis de empleabilidad (RF-71, ADR-019, ADR-021).

Usan SQLite en memoria y trayectorias sintéticas: nunca la base configurada en `.env`.
"""

import unittest

import numpy as np
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from application.auth_service import get_password_hash
from application.model_cache import prediccion_model_cache
from application.prediccion_service import (
    benchmark_sedes_servicio,
    calcular_pesos_balanceados,
    extraer_trayectorias_longitudinales,
    generar_excel_prediccion,
    preparar_matriz_features,
    predecir_empleabilidad_servicio,
)
from domain.models import Base, Carga, Egresado, Medicion, Sede, Usuario
from infrastructure.database import get_db
from main import app

CLAVE = "ClaveSegura2026"


def poblar_trayectorias(db, coordinador_id: int, cantidad: int = 60) -> None:
    """Crea `cantidad` egresados con mediciones M0 y M1 de la cohorte 2023 en la sede 1."""
    cargas = {}
    for momento in (0, 1):
        cargas[momento] = Carga(
            nombre_archivo=f"m{momento}.xlsx", hash_archivo=str(momento) * 64, usuario_id=coordinador_id,
            sede_id=1, momento=momento, anio_grado=2023, estado="vigente", version=1, registros=cantidad,
        )
        db.add(cargas[momento])
    db.flush()
    for i in range(cantidad):
        documento = str(800000 + i)
        db.add(Egresado(numero_documento=documento, primer_nombre=f"E{i}", programa=("Derecho", "Medicina", "Psicología")[i % 3]))
        db.flush()
        db.add(Medicion(
            carga_id=cargas[0].id, egresado_documento=documento, momento=0, anio=2023, sede_id=1,
            respuestas={"¿Aparte de estudiar, usted se dedica a trabajar?": "Sí" if i % 3 else "No",
                        "En este trabajo usted es:": "Empleado de empresa particular"},
        ))
        db.add(Medicion(
            carga_id=cargas[1].id, egresado_documento=documento, momento=1, anio=2023, sede_id=1,
            respuestas={"¿Realiza alguna actividad remunerada?": "Sí" if i % 4 else "No",
                        "La actividad remunerada que usted realiza actualmente es:": ("Empleado de empresa particular", "Trabajador independiente")[i % 2],
                        "Ingreso mensual en SMLV": ("Entre 1 y 2 SMLV", "Entre 2 y 4 SMLV")[i % 2]},
        ))
    db.commit()


class PrediccionEmpleabilidadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        cls.Session = sessionmaker(bind=cls.engine)

    def setUp(self):
        Base.metadata.drop_all(bind=self.engine)
        Base.metadata.create_all(bind=self.engine)
        db = self.Session()
        db.add(Sede(id=1, codigo="BUC", nombre="Bucaramanga"))
        coordinador = Usuario(nombre="Coord", correo="coord@upb.edu.co", contrasena_hash=get_password_hash(CLAVE), rol="Coordinador_Sede", sede_id=1)
        db.add(coordinador)
        db.commit()
        poblar_trayectorias(db, coordinador.id)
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
        prediccion_model_cache.clear()

    def predecir(self, momento_destino: int) -> dict:
        db = self.Session()
        try:
            return predecir_empleabilidad_servicio(
                mediciones=db.query(Medicion).all(), egresados=db.query(Egresado).all(),
                momento_origen=0, momento_destino=momento_destino,
            )
        finally:
            db.close()

    def test_servicio_entrena_y_reporta_robustez(self):
        resultado = self.predecir(1)
        self.assertEqual(resultado["estado"], "exitoso")
        self.assertGreaterEqual(resultado["total_trayectorias"], 30)
        self.assertGreater(resultado["precision_modelo"], 0)
        self.assertGreaterEqual(resultado["f1_score"], 0)
        self.assertTrue(resultado["predicciones_programas"])
        self.assertTrue(resultado["importancia_factores"])
        self.assertIn("clases", resultado["matriz_confusion"])
        robustez = resultado["indicadores_robustez"]
        self.assertIn(robustez["nivel_general"], ("Alta", "Media", "Baja"))
        self.assertIn(robustez["color_general"], ("verde", "amarillo", "rojo"))
        for clave in ("muestra", "balance_clases", "precision"):
            self.assertIn(clave, robustez)
        self.assertTrue(robustez["observaciones"])
        self.assertIn("disponible", resultado["validacion_temporal"])

    def test_servicio_informa_datos_insuficientes(self):
        # No hay mediciones M5: el horizonte de 5 años no alcanza las 30 trayectorias.
        resultado = self.predecir(5)
        self.assertEqual(resultado["estado"], "insuficiente_datos")
        self.assertLess(resultado["total_trayectorias"], 30)
        self.assertIn("mínimo de 30", resultado["mensaje"])

    def test_endpoint_responde_con_esquema_completo(self):
        token = self.client.post("/api/auth/login", json={"correoInstitucional": "coord@upb.edu.co", "contrasena": CLAVE}).json()["token"]
        respuesta = self.client.get(
            "/api/ia/prediccion-empleabilidad", params={"momento_origen": 0, "momento_destino": 1},
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(respuesta.status_code, 200, respuesta.text[:300])
        datos = respuesta.json()
        self.assertEqual(datos["estado"], "exitoso")
        for clave in ("total_trayectorias", "precision_modelo", "predicciones_programas", "validacion_temporal"):
            self.assertIn(clave, datos)
        self.assertIn("Cost-Sensitive", datos.get("estrategia_balanceo") or "")

    def test_pesos_compensan_el_desbalance_de_clases(self):
        y = np.array(["A"] * 80 + ["B"] * 15 + ["C"] * 5)
        pesos = calcular_pesos_balanceados(y, factor_suavizado=0.65)
        self.assertEqual(len(pesos), len(y))
        self.assertAlmostEqual(float(np.mean(pesos)), 1.0, places=5)
        self.assertGreater(pesos[y == "C"][0], pesos[y == "B"][0])
        self.assertGreater(pesos[y == "B"][0], pesos[y == "A"][0])

    def test_servicio_declara_la_estrategia_de_balanceo(self):
        resultado = self.predecir(1)
        self.assertIn("Cost-Sensitive", resultado["estrategia_balanceo"])
        self.assertIn("Cost-Sensitive", resultado["indicadores_robustez"]["estrategia_balanceo"])


    def test_mensaje_e_informe_no_lo_presentan_como_predictivo(self):
        # ADR-021: es un modelo de análisis retrospectivo, no un modelo predictivo.
        from openpyxl import load_workbook
        resultado = self.predecir(1)
        self.assertNotIn("predictiv", resultado["mensaje"].lower())
        libro = load_workbook(generar_excel_prediccion(resultado))
        textos = " ".join(str(c.value) for hoja in libro.worksheets for fila in hoja.iter_rows() for c in fila if c.value is not None).lower()
        self.assertNotIn("predictiv", textos)
        self.assertIn("factor explicativo", textos)

    def test_trayectorias_usan_ultimo_intento_y_respetan_cohorte_filtrada(self):
        db = self.Session()
        try:
            coord = db.query(Usuario).one()
            carga = Carga(
                nombre_archivo="extra.xlsx", hash_archivo="9" * 64, usuario_id=coord.id,
                sede_id=1, momento=1, anio_grado=2024, estado="vigente", version=1, registros=4,
            )
            db.add(carga)
            db.flush()
            egresado = Egresado(numero_documento="999001", primer_nombre="Camila", programa="Derecho")
            db.add(egresado)
            db.flush()
            # Doble cohorte (2021 y 2024) y dos intentos en M1 2024 (intento 1 sin empleo, intento 2 empleado)
            db.add_all([
                Medicion(carga_id=carga.id, egresado_documento="999001", momento=0, anio=2021, sede_id=1, intento=1,
                         respuestas={"¿Aparte de estudiar, usted se dedica a trabajar?": "No"}),
                Medicion(carga_id=carga.id, egresado_documento="999001", momento=1, anio=2021, sede_id=1, intento=1,
                         respuestas={"¿Realiza alguna actividad remunerada?": "No"}),
                Medicion(carga_id=carga.id, egresado_documento="999001", momento=0, anio=2024, sede_id=1, intento=1,
                         respuestas={"¿Aparte de estudiar, usted se dedica a trabajar?": "No"}),
                Medicion(carga_id=carga.id, egresado_documento="999001", momento=1, anio=2024, sede_id=1, intento=1,
                         respuestas={"¿Realiza alguna actividad remunerada?": "No"}),
                Medicion(carga_id=carga.id, egresado_documento="999001", momento=1, anio=2024, sede_id=1, intento=2,
                         respuestas={"¿Realiza alguna actividad remunerada?": "Sí",
                                     "La actividad remunerada que usted realiza actualmente es:": "Empleado de empresa particular"}),
            ])
            db.commit()

            meds = db.query(Medicion).filter(Medicion.egresado_documento == "999001").all()
            egr_dict = {"999001": egresado}

            tray_2024 = extraer_trayectorias_longitudinales(
                mediciones=meds, egresados_dict=egr_dict, momento_origen=0, momento_destino=1, filtro_anio=2024
            )
            self.assertEqual(len(tray_2024), 1)
            self.assertEqual(tray_2024[0]["anio_origen"], 2024)
            self.assertEqual(tray_2024[0]["estado_destino"], "empleado")
        finally:
            db.close()

    def test_trayectorias_anonimizan_pii_antes_de_cachear_habilidades(self):
        from application.ia_service import _extraer_habilidades_cached
        _extraer_habilidades_cached.cache_clear()
        db = self.Session()
        try:
            coord = db.query(Usuario).one()
            carga = db.query(Carga).filter(Carga.momento == 0).first()
            egr = Egresado(numero_documento="888777", primer_nombre="Ana", primer_apellido="Ríos", programa="Derecho")
            db.add(egr)
            db.flush()
            m0 = Medicion(
                carga_id=carga.id, egresado_documento="888777", momento=0, anio=2023, sede_id=1,
                respuestas={
                    "¿Aparte de estudiar, usted se dedica a trabajar?": "Sí",
                    "En este trabajo usted es:": "Empleado de empresa particular",
                    "Describa brevemente la principal tarea": "Soy Ana Ríos y realizo análisis de datos",
                },
            )
            m1 = Medicion(
                carga_id=carga.id, egresado_documento="888777", momento=1, anio=2023, sede_id=1,
                respuestas={
                    "¿Realiza alguna actividad remunerada?": "Sí",
                    "La actividad remunerada que usted realiza actualmente es:": "Empleado de empresa particular",
                },
            )
            db.add_all([m0, m1])
            db.commit()

            trays = extraer_trayectorias_longitudinales([m0, m1], {"888777": egr}, 0, 1)
            self.assertEqual(len(trays), 1)
            self.assertEqual(trays[0]["habs_duras_origen"], 1)  # "Análisis de datos" conservada pese a llamarse "Ana"
        finally:
            db.close()

    def test_filtro_programa_con_menos_de_30_usa_modelo_entrenado_de_la_sede(self):
        # En setUp cada uno de los 3 programas tiene 20 trayectorias (< 30), pero la sede suma 60 (>= 30).
        db = self.Session()
        try:
            res = predecir_empleabilidad_servicio(
                mediciones=db.query(Medicion).all(),
                egresados=db.query(Egresado).all(),
                momento_origen=0,
                momento_destino=1,
                filtro_programa="Psicología",
                sede_id=1,
            )
            self.assertEqual(res["estado"], "exitoso")
            self.assertEqual(res["programas_analizados"], 1)
            self.assertEqual(res["total_trayectorias"], 20)
            self.assertEqual(res["predicciones_programas"][0]["programa"], "Psicología")
            # La robustez muestral refleja las 60 trayectorias con las que se entrenó el modelo de la sede
            self.assertEqual(res["indicadores_robustez"]["muestra"]["trayectorias"], 60)
        finally:
            db.close()

    def test_calibracion_probabilidades_evita_falsas_alertas_por_pesos_de_clase(self):
        # Sede sintética con 12.5% de desempleo real uniforme (10 de 80) y features idénticas.
        # Sin calibrar el prior, sample_weight (balanced^0.65) inflaría P(sin_empleo) por encima del 18%-30%.
        db = self.Session()
        try:
            Base.metadata.drop_all(bind=self.engine)
            Base.metadata.create_all(bind=self.engine)
            db.add(Sede(id=1, codigo="BUC", nombre="Bucaramanga"))
            coord = Usuario(nombre="C", correo="c@upb.edu.co", contrasena_hash="h", rol="Coordinador_Sede", sede_id=1)
            db.add(coord)
            db.flush()
            c0 = Carga(nombre_archivo="m0.xlsx", hash_archivo="1" * 64, usuario_id=coord.id, sede_id=1, momento=0, anio_grado=2023, estado="vigente", version=1, registros=80)
            c1 = Carga(nombre_archivo="m1.xlsx", hash_archivo="2" * 64, usuario_id=coord.id, sede_id=1, momento=1, anio_grado=2023, estado="vigente", version=1, registros=80)
            db.add_all([c0, c1])
            db.flush()
            for i in range(80):
                doc = f"CAL{i:04d}"
                db.add(Egresado(numero_documento=doc, primer_nombre="E", programa="Ingeniería Industrial"))
                db.flush()
                db.add(Medicion(
                    carga_id=c0.id, egresado_documento=doc, momento=0, anio=2023, sede_id=1,
                    respuestas={"¿Aparte de estudiar, usted se dedica a trabajar?": "No"},
                ))
                es_desempleado = (i < 10)  # 12.5% exacto
                resp_m1 = (
                    {"¿Realiza alguna actividad remunerada?": "No"}
                    if es_desempleado
                    else {
                        "¿Realiza alguna actividad remunerada?": "Sí",
                        "La actividad remunerada que usted realiza actualmente es:": "Empleado de empresa particular",
                    }
                )
                db.add(Medicion(carga_id=c1.id, egresado_documento=doc, momento=1, anio=2023, sede_id=1, respuestas=resp_m1))
            db.commit()

            res = predecir_empleabilidad_servicio(
                mediciones=db.query(Medicion).all(),
                egresados=db.query(Egresado).all(),
                momento_origen=0,
                momento_destino=1,
                sede_id=1,
            )
            self.assertEqual(res["estado"], "exitoso")
            prog_item = res["predicciones_programas"][0]
            suma_probs = (
                prog_item["probabilidad_empleado"]
                + prog_item["probabilidad_independiente"]
                + prog_item["probabilidad_estudiante"]
                + prog_item["probabilidad_sin_empleo"]
            )
            self.assertAlmostEqual(suma_probs, 100.0, delta=0.5)
            self.assertLess(prog_item["probabilidad_sin_empleo"], 18.0)
            self.assertEqual(prog_item["nivel_riesgo"], "Bajo")
            self.assertEqual(res["alertas_riesgo"], [])
        finally:
            db.close()

    def test_one_hot_estado_inicial_y_ponderacion_benchmark_con_independientes(self):
        import pandas as pd
        df_dummy = pd.DataFrame([
            {"programa": "Derecho", "estado_origen": "estudiante", "salario_origen": 0.0, "satisfaccion_origen": 4.0, "habs_blandas_origen": 1, "habs_duras_origen": 0, "anio_origen": 2023},
            {"programa": "Derecho", "estado_origen": "empleado", "salario_origen": 2.0, "satisfaccion_origen": 4.5, "habs_blandas_origen": 1, "habs_duras_origen": 1, "anio_origen": 2023},
        ])
        X, cols, _ = preparar_matriz_features(df_dummy)
        self.assertNotIn("estado_origen_num", cols)
        self.assertTrue(any(c.startswith("est_orig_") for c in cols))
        self.assertEqual(X.dtype, np.float64)

        db = self.Session()
        try:
            meds = db.query(Medicion).all()
            egrs = db.query(Egresado).all()
            res_full = predecir_empleabilidad_servicio(meds, egrs, 0, 1, sede_id=1)
            bench = benchmark_sedes_servicio({1: meds}, [{"id": 1, "nombre": "Bucaramanga"}], egrs, 0, 1)
            progs = res_full["predicciones_programas"]
            tot_n = sum(p["total_egresados"] for p in progs)
            esperado = round(
                sum((p["probabilidad_empleado"] + p["probabilidad_independiente"]) * p["total_egresados"] for p in progs) / tot_n,
                1,
            )
            self.assertEqual(bench[0]["probabilidad_empleo_promedio"], esperado)
        finally:
            db.close()

if __name__ == "__main__":
    unittest.main()
