import re
import unicodedata
from functools import lru_cache
from collections import Counter

PII = [
    (re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I), "[CORREO]"),
    (re.compile(r"\b\+?\d[\d\s().-]{6,}\d\b"), "[DATO_NUMERICO]"),
]
COMPETENCIAS = {
    "Comunicación": ("comunicacion", "comunicar", "presentacion"),
    "Liderazgo": ("liderazgo", "liderar", "lider"),
    "Trabajo en equipo": ("trabajo en equipo", "colaboracion", "equipo"),
    "Tecnología y datos": ("python", "programacion", "datos", "analitica", "tecnologia"),
    "Idiomas": ("ingles", "idioma", "bilingue"),
    "Gestión de proyectos": ("proyecto", "gestion", "planificacion"),
    "Adaptabilidad": ("adaptacion", "adaptabilidad", "cambio"),
}
NEGATIVOS = ("desemple", "sin empleo", "no encuentro", "dificil conseguir", "pocas oportunidades", "salario bajo", "inestabilidad")
CLAVES_ABIERTAS = ("coment", "observ", "competenc", "habilidad", "suger", "porque", "por que", "abierta")


_VOCALES_EQUIV = {
    "a": "[aáàäâ]",
    "e": "[eéèëê]",
    "i": "[iíìïî]",
    "o": "[oóòöô]",
    "u": "[uúùüû]",
}


# Los nombres de pregunta se repiten en cada medición; memoizar evita normalizarlos miles de veces.
@lru_cache(maxsize=16384)
def normalizar(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn")


@lru_cache(maxsize=4096)
def _patron_pii_palabra(termino: str) -> re.Pattern:
    """Compila un patrón de palabra completa insensible a mayúsculas y tildes."""
    partes = []
    for ch in unicodedata.normalize("NFC", termino):
        if ch.lower() == "ñ":
            partes.append("[ñÑ]")
            continue
        base = "".join(c for c in unicodedata.normalize("NFD", ch) if unicodedata.category(c) != "Mn")
        low = base.lower()
        if low in _VOCALES_EQUIV:
            partes.append(_VOCALES_EQUIV[low])
        elif ch.isspace():
            partes.append(r"\s+")
        else:
            partes.append(re.escape(base or ch))
    cuerpo = "".join(partes)
    return re.compile(rf"(?<!\w){cuerpo}(?!\w)", re.I)


def anonimizar(texto: str, datos_personales: list[str] | None = None) -> str:
    resultado = texto
    for patron, reemplazo in PII:
        resultado = patron.sub(reemplazo, resultado)
    terminos_limpios = sorted(
        {d.strip() for d in (datos_personales or []) if d and len(d.strip()) >= 3},
        key=len,
        reverse=True,
    )
    for dato in terminos_limpios:
        resultado = _patron_pii_palabra(dato).sub("[PERSONA]", resultado)
    return resultado


def extraer_textos(respuestas: dict, datos_personales: list[str] | None = None) -> list[str]:
    textos = []
    for clave, valor in (respuestas or {}).items():
        if isinstance(valor, str) and any(fragmento in normalizar(str(clave)) for fragmento in CLAVES_ABIERTAS):
            limpio = anonimizar(valor.strip(), datos_personales)
            if limpio:
                textos.append(limpio)
    return textos


PATRONES_COMPETENCIAS = {
    "Comunicación": re.compile(r"\b(?:comunicacion(?:es)?|comunicar(?:se|nos)?|presentacion(?:es)?|expresion\s+oral)\b"),
    "Liderazgo": re.compile(r"\b(?:liderazgo|liderar|lider(?:es)?)\b"),
    "Trabajo en equipo": re.compile(
        r"\b(?:trabajo\s+en\s+equipo|trabajar\s+en\s+equipo|trabajo\s+colaborativo|colaboracion|colaborar|"
        r"equipos?\s+de\s+trabajo|equipos?\s+(?:inter|multi)disciplinarios?)\b"
    ),
    "Tecnología y datos": re.compile(r"\b(?:python|programacion|datos|analitica|tecnologias?|sql|software)\b"),
    "Idiomas": re.compile(r"\b(?:ingles|idiomas?|bilingu(?:e|ismo))\b"),
    "Gestión de proyectos": re.compile(r"\b(?:proyectos?|gestion\s+de\s+proyectos?|planificacion|planeacion|scrum)\b"),
    "Adaptabilidad": re.compile(
        r"\b(?:adaptacion|adaptabilidad|adaptarse|adaptable|flexibilidad(?:\s+laboral)?|"
        r"adaptabilidad\s+al\s+cambio|gestion\s+del\s+cambio)\b"
    ),
}
_PATRON_NO_ENCUENTRO = re.compile(r"\bno\s+encuentro(?:\s+empleo|\s+trabajo|\s+oportunidades)?\b")
_PATRONES_NEGATIVOS_NEGABLES = re.compile(
    r"\b(?:desemple(?:o|ado|ada|ados|adas)?|sin\s+empleo|dificil\s+conseguir|"
    r"pocas\s+oportunidades|salarios?\s+bajos?|bajos?\s+salarios?|inestabilidad(?:\s+laboral)?)\b"
)
_PREFIJO_NEGACION = re.compile(r"\b(?:no|nunca|jamas|sin|ningun|ninguna|cero|tampoco)\b")


def _tiene_alerta_negativa(texto_normalizado: str) -> bool:
    """Detecta expresiones de dificultad laboral descartando negaciones directas en la misma cláusula."""
    if _PATRON_NO_ENCUENTRO.search(texto_normalizado):
        return True
    for m in _PATRONES_NEGATIVOS_NEGABLES.finditer(texto_normalizado):
        prefijo = texto_normalizado[max(0, m.start() - 30):m.start()]
        prefijo_clausula = re.split(r"[.,;:!?]", prefijo)[-1]
        if not _PREFIJO_NEGACION.search(prefijo_clausula):
            return True
    return False


def clasificar(textos: list[str]) -> tuple[Counter, int]:
    conteo = Counter()
    negativos = 0
    for texto in textos:
        normal = normalizar(texto)
        for categoria, patron in PATRONES_COMPETENCIAS.items():
            if patron.search(normal):
                conteo[categoria] += 1
        if _tiene_alerta_negativa(normal):
            negativos += 1
    return conteo, negativos
