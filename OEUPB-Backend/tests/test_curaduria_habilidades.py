"""
Pruebas de la API de Curaduría de Habilidades Emergentes (IA-15 / Human-in-the-Loop).
"""

import unittest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from main import app
from infrastructure.database import Base, get_db
from domain.models import Sede, Usuario
from application.auth_service import create_access_token
from application.ia_service import (
    analizar_habilidades_demandadas,
    extraer_habilidades_por_respuesta,
    _extraer_emergentes_tfidf,
    invalidar_cache_taxonomia,
)


class TestCuraduriaHabilidades(unittest.TestCase):
    # Base en memoria: las pruebas nunca deben escribir en la base configurada en .env.

    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        cls.Session = sessionmaker(bind=cls.engine)

    def setUp(self):
        Base.metadata.drop_all(bind=self.engine)
        Base.metadata.create_all(bind=self.engine)
        db = self.Session()
        db.add(Sede(id=1, codigo="BUC", nombre="Bucaramanga"))
        coordinador = Usuario(
            nombre="Coordinador Curador",
            correo="coord_curador@upb.edu.co",
            contrasena_hash="fakehash",
            rol="Coordinador_Sede",
            sede_id=1,
            activo=True,
            version_autorizacion=1,
        )
        db.add(coordinador)
        db.commit()
        self.coord_token = create_access_token({
            "sub": coordinador.correo,
            "usuario_id": coordinador.id,
            "rol": coordinador.rol,
            "sede_id": coordinador.sede_id,
            "version_autorizacion": coordinador.version_autorizacion,
        })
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

    def test_aprobar_habilidad_emergente(self):
        # 1. Enviar solicitud de aprobación por Coordinador_Sede
        response = self.client.post(
            "/api/ia/habilidades/curar",
            json={
                "termino_original": "docker_test",
                "etiqueta_canonica": "Docker y Contenedores Test",
                "tipo": "dura",
                "variantes": ["docker_test", "contenedores docker_test"],
                "estado": "aprobada",
            },
            headers={"Authorization": f"Bearer {self.coord_token}"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertIn("curada", data)
        self.assertEqual(data["curada"]["estado"], "aprobada")
        self.assertEqual(data["curada"]["etiqueta_canonica"], "Docker y Contenedores Test")

        # 2. Verificar que el motor de IA ahora la detecta en un texto
        texto_prueba = "El trabajo exige manejo de docker_test para despliegues"
        habs_detectadas = extraer_habilidades_por_respuesta(texto_prueba)
        self.assertIn("Docker y Contenedores Test", habs_detectadas)

    def test_descartar_termino_ruido(self):
        # 1. Descartar un término de ruido
        response = self.client.post(
            "/api/ia/habilidades/curar",
            json={
                "termino_original": "ruido_test",
                "etiqueta_canonica": "Ruido",
                "tipo": "dura",
                "variantes": ["ruido_test"],
                "estado": "descartada",
            },
            headers={"Authorization": f"Bearer {self.coord_token}"},
        )
        self.assertEqual(response.status_code, 200, response.text)

        # 2. Verificar que TF-IDF lo excluye
        textos = ["este es un texto con ruido_test y conceptos varios"]
        emergentes = _extraer_emergentes_tfidf(textos, top_n=10)
        terminos = [e["termino"] for e in emergentes]
        self.assertNotIn("ruido_test", terminos)

    def test_listar_y_eliminar_curaduria(self):
        # Crear curaduría
        post_resp = self.client.post(
            "/api/ia/habilidades/curar",
            json={
                "termino_original": "docker_test",
                "etiqueta_canonica": "Docker Test",
                "tipo": "dura",
                "variantes": ["docker_test"],
                "estado": "aprobada",
            },
            headers={"Authorization": f"Bearer {self.coord_token}"},
        )
        curada_id = post_resp.json()["curada"]["id"]

        # Listar
        list_resp = self.client.get(
            "/api/ia/habilidades/curadas",
            headers={"Authorization": f"Bearer {self.coord_token}"},
        )
        self.assertEqual(list_resp.status_code, 200)
        items = list_resp.json()
        self.assertTrue(any(i["id"] == curada_id for i in items))

        # Eliminar
        del_resp = self.client.delete(
            f"/api/ia/habilidades/curar/{curada_id}",
            headers={"Authorization": f"Bearer {self.coord_token}"},
        )
        self.assertEqual(del_resp.status_code, 200)

    def test_descartar_termino_con_tildes_y_en_fallback_python(self):
        from unittest.mock import patch
        import application.ia_service as ia_mod

        resp = self.client.post(
            "/api/ia/habilidades/curar",
            json={
                "termino_original": "Práctica universitaria",
                "etiqueta_canonica": "Ruido práctica",
                "tipo": "dura",
                "variantes": ["Pasantías internas", "Relleno"],
                "estado": "descartada",
            },
            headers={"Authorization": f"Bearer {self.coord_token}"},
        )
        self.assertEqual(resp.status_code, 200, resp.text)

        # Texto ya preprocesado (sin tildes, minúsculas) como llega desde el pipeline
        textos_res = [
            "practica universitaria terraform",
            "pasantias internas pasantia interna terraform",
        ]
        emergentes_sklearn = _extraer_emergentes_tfidf(textos_res, top_n=10)
        terminos_sklearn = [e["termino"] for e in emergentes_sklearn]
        self.assertNotIn("practica universitaria", terminos_sklearn)
        self.assertNotIn("pasantias internas", terminos_sklearn)
        self.assertIn("terraform", terminos_sklearn)

        # Si el único texto contiene exclusivamente unigramas descartados/stopwords, debe devolver [] sin caer al fallback
        self.assertEqual(_extraer_emergentes_tfidf(["relleno considerar"], top_n=5), [])

        # En modo fallback Python (sin TfidfVectorizer), también debe respetar las stopwords dinámicas
        with patch.object(ia_mod, "TfidfVectorizer", None):
            emergentes_fb = _extraer_emergentes_tfidf(textos_res, top_n=10)
            terminos_fb = [e["termino"] for e in emergentes_fb]
            self.assertNotIn("practica universitaria", terminos_fb)
            self.assertNotIn("pasantias internas", terminos_fb)
            self.assertIn("terraform", terminos_fb)

    def test_residual_combina_mascaras_de_pasada_lema_y_cruda(self):
        # Curamos una variante plural cuyo lema difiere de su forma cruda o viceversa,
        # junto a "soluciones a problemas" (que solo coincide en la pasada lematizada: "solucion problema")
        # y "estadística" (que spaCy lematiza a "estadistico", coincidiendo solo en la pasada cruda).
        textos = [
            "Aplicamos soluciones a problemas complejos con estadística descriptiva y terraform",
            "Generamos soluciones a problemas reales mediante estadística aplicada y terraform",
        ]
        res = analizar_habilidades_demandadas(textos, top_emergentes=15)
        reconocidas = {h["habilidad"] for h in res["habilidades_reconocidas"]}
        self.assertIn("Resolución de problemas", reconocidas)
        self.assertIn("Análisis de datos", reconocidas)

        emergentes_str = " ".join(e["termino"] for e in res["candidatas_emergentes"])
        # Ninguno de los tokens de habilidades ya reconocidas debe fugarse al TF-IDF
        self.assertNotIn("solucion", emergentes_str)
        self.assertNotIn("soluciones", emergentes_str)
        self.assertNotIn("problema", emergentes_str)
        self.assertNotIn("problemas", emergentes_str)
        self.assertNotIn("estadistica", emergentes_str)
        self.assertNotIn("estadistico", emergentes_str)
        self.assertIn("terraform", emergentes_str)

    def test_emergentes_filtra_respuestas_vacias_y_prioriza_recurrencia(self):
        textos = [
            "No aplica",
            "Ninguno",
            "Ninguna por el momento",
            "Sin comentarios adicionales",
            "excwl",  # error de tipeo aislado de 1 sola palabra (TF-IDF L2 = 1.0)
            "Manejo diario de terraform en despliegues regionales",
            "Implementación continua con terraform en infraestructura",
            "Automatización operativa apoyada en terraform corporativo",
            "Operación técnica mediante terraform multiambiente",
        ]
        res = analizar_habilidades_demandadas(textos, top_emergentes=10)
        terminos = [e["termino"] for e in res["candidatas_emergentes"]]
        for vacio in ("aplicar", "aplica", "ninguno", "ninguna", "momento", "comentario"):
            self.assertNotIn(vacio, terminos)
        self.assertTrue(terminos, "Debe sugerir términos emergentes válidos")
        self.assertEqual(terminos[0], "terraform")


if __name__ == "__main__":
    unittest.main()
