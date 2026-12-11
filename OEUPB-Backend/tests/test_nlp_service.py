import unittest
from application.nlp_service import anonimizar, clasificar
from application.ia_service import analizar_habilidades_demandadas, extraer_habilidades_por_respuesta


class NlpServiceTest(unittest.TestCase):
    def test_anonimiza_y_clasifica_sin_exponer_pii(self):
        texto = anonimizar("Carlos Ruiz 300 555 9988 carlos@example.com necesita liderazgo y trabajo en equipo; está sin empleo", ["Carlos", "Ruiz"])
        self.assertNotIn("Carlos", texto)
        self.assertNotIn("example.com", texto)
        conteo, negativos = clasificar([texto])
        self.assertEqual(conteo["Liderazgo"], 1)
        self.assertEqual(conteo["Trabajo en equipo"], 1)
        self.assertEqual(negativos, 1)

    def test_anonimizar_usa_limites_de_palabra_y_conserva_terminos_tecnicos(self):
        crudo = "Soy Ana Mar Gil y aplico análisis de datos, marketing digital y metodologías ágiles"
        limpio = anonimizar(crudo, ["1090111222", "Ana", "Mar", "Gil"])
        self.assertNotIn("Ana ", limpio)
        self.assertNotIn(" Mar ", limpio)
        self.assertNotIn(" Gil ", limpio)
        self.assertIn("análisis de datos", limpio)
        self.assertIn("marketing digital", limpio)
        self.assertIn("metodologías ágiles", limpio)

        habs = extraer_habilidades_por_respuesta(limpio)
        self.assertIn("Análisis de datos", habs)
        self.assertIn("Marketing y ventas", habs)
        self.assertIn("Gestión de proyectos", habs)

    def test_anonimizar_es_insensible_a_tildes(self):
        limpio = anonimizar("Contacto con Maria Perez sobre liderazgo", ["María", "Pérez"])
        self.assertNotIn("Maria", limpio)
        self.assertNotIn("Perez", limpio)
        limpio_inv = anonimizar("Contacto con María Pérez sobre liderazgo", ["MARIA", "PEREZ"])
        self.assertNotIn("María", limpio_inv)
        self.assertNotIn("Pérez", limpio_inv)

    def test_marcadores_pii_no_aparecen_en_emergentes_tfidf(self):
        textos = [
            anonimizar("Soy Laura Gómez, mi correo es laura@mail.com y mi cel 3001234567 en kubernetes", ["1098765432", "Laura", "Gómez"]),
            anonimizar("Escriban a pedro@empresa.co o al 3159876543, hablen con Pedro Ríos sobre kubernetes", ["1098111222", "Pedro", "Ríos"]),
        ]
        res = analizar_habilidades_demandadas(textos, top_emergentes=15)
        terminos_emergentes = " ".join(c["termino"] for c in res["candidatas_emergentes"])
        for ruido in ("persona", "correo", "numerico", "dato numerico"):
            self.assertNotIn(ruido, terminos_emergentes)
        self.assertTrue(any("kubernetes" in c["termino"] for c in res["candidatas_emergentes"]))

    def test_variantes_con_preposiciones_y_terminos_oov_no_se_mutilan_ni_fugan(self):
        res = analizar_habilidades_demandadas([
            "estadistica, analisis de datos, power bi y kubernetes",
            "presupuestos toma de decisiones y kubernetes",
        ], top_emergentes=10)
        reconocidas = {h["habilidad"] for h in res["habilidades_reconocidas"]}
        self.assertIn("Análisis de datos", reconocidas)
        self.assertIn("Toma de decisiones", reconocidas)

        emergentes = [c["termino"] for c in res["candidatas_emergentes"]]
        self.assertIn("kubernetes", emergentes)
        self.assertNotIn("kubernet", emergentes)
        emergentes_str = " ".join(emergentes)
        self.assertNotIn("analisi", emergentes_str)
        self.assertNotIn("tomar decision", emergentes_str)

    def test_preprocesamiento_preserva_simbolos_tecnicos_y_lenguajes_cortos(self):
        self.assertIn("Programación y desarrollo", extraer_habilidades_por_respuesta("Mantenimiento de servicios en C# y .NET"))
        self.assertIn("Programación y desarrollo", extraer_habilidades_por_respuesta("Motores de alto rendimiento en C++ y Node.js"))
        self.assertIn("Diseño gráfico y multimedia", extraer_habilidades_por_respuesta("Prototipado de interfaces UI/UX y Figma"))
        self.assertIn("Análisis de datos", extraer_habilidades_por_respuesta("Modelos en lenguaje R y RStudio"))
        # Iniciales comunes en español no deben disparar falsos positivos de R o C
        habs_ruido = extraer_habilidades_por_respuesta("Artículo 4 literal c revisado por Dr. R. Gómez")
        self.assertNotIn("Programación y desarrollo", habs_ruido)
        self.assertNotIn("Análisis de datos", habs_ruido)

    def test_clasificar_evita_falsos_positivos_por_subcadena_y_negaciones(self):
        falso_positivo = [
            "Mantenimiento de equipos médicos; hubo congestión en admisiones; en cambio llegaron nuevos candidatos"
        ]
        conteo_fp, neg_fp = clasificar(falso_positivo)
        self.assertEqual(dict(conteo_fp), {})
        self.assertEqual(neg_fp, 0)

        negado = [
            "Nunca estuve desempleado, no estuve sin empleo y tampoco tuve salario bajo"
        ]
        _, neg_negado = clasificar(negado)
        self.assertEqual(neg_negado, 0)

        real_negativo = ["Llevo meses sin empleo y hay pocas oportunidades en el sector"]
        _, neg_real = clasificar(real_negativo)
        self.assertEqual(neg_real, 1)


if __name__ == "__main__":
    unittest.main()
