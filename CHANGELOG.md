# Changelog

Este es el historial global del producto y el código del monorepo. Los cambios exclusivos de documentación se registran en [`OEUPB-Docs/CHANGELOG.md`](OEUPB-Docs/CHANGELOG.md).

## [Unreleased] - 2026-08-30
### Mejorado y corregido (2026-12-10, robustez y precisión del módulo de IA y NLP)
- **Política de intentos y canastas en `/api/ia/*`:** todos los endpoints de habilidades, reglas, comparativa, exportación y empleabilidad aplican `seleccionar_intentos()` para no duplicar intentos anteriores. `GET /api/ia/reglas-asociacion` unifica su construcción de canastas por egresado identificado (excluyendo anónimos) con la exportación a Excel (`_canastas_por_egresado`).
- **Anonimización sin truncar vocabulario técnico:** `nlp_service.anonimizar` aplica límites de palabra e insensibilidad a tildes (`_patron_pii_palabra`), evitando que nombres cortos (*Ana*, *Mar*, *Gil*) rompan términos como *análisis*, *marketing* o *ágiles*. Los marcadores `[PERSONA]`, `[CORREO]` y `[DATO_NUMERICO]` se eliminan antes de tokenizar y `_contar_habilidades` anonimiza antes de cachear.
- **TF-IDF disperso, máscara combinada y curaduría:** `_extraer_emergentes_tfidf` opera sobre matrices dispersas CSR (`scipy.sparse`) sin expandir `X.toarray()`, filtra respuestas vacías, prioriza términos recurrentes (`df >= 2`) frente a errores de tipeo aislados y respeta términos descartados con o sin tildes incluso en el fallback Python. `_construir_residual_combinado` enmascara los aciertos de ambas pasadas (lematizada y cruda).
- **Caché con huella SQL ligera e invalidación cruzada:** los endpoints verifican `habilidades_cache` y `prediccion_model_cache` consultando solo `COUNT(id)` y `MAX(id)` antes de descargar `mediciones.respuestas`. `prediccion_model_cache` incluye la firma de curadurías en su clave y se invalida al aprobar o revertir habilidades.
- **Precisión léxica y evolución temporal M5:** `_normalizar_tokens_tecnicos` conserva tecnologías con símbolos y lenguajes cortos en contexto (`C#`, `C++`, `F#`, `.NET`, `Node.js`, `React.js`, `Vue.js`, `Next.js`, `RStudio`, `UI/UX`, `Figma`, `R` y `C`). `nlp_service.clasificar` exige límites de palabra y descarta negaciones directas en alertas de texto. `comparar_habilidades_temporales` evalúa la evolución hacia M5 y evita marcar descenso cuando una cohorte solo tiene encuestas en M0.
- **Rigor estadístico en el modelo de análisis de empleabilidad:** `prediccion_service` codifica `estado_origen` con One-Hot (consolidando su importancia en *"Estado laboral inicial (M0)"*), construye la matriz de confusión y las probabilidades por programa con predicciones *out-of-fold* recalibradas al prior empírico mediante el teorema de Bayes (evitando falsas alertas por `sample_weight`), entrena con toda la sede (`>= 30`) antes de filtrar por programa y pondera `prediccion-benchmark-sedes` por egresados sumando `empleado + independiente`.

### Añadido (2026-10-06, diccionario de ubicación DIVIPOLA)
- **Diccionario DIVIPOLA:** `application/data/divipola.json` contiene 33 departamentos (DANE 2012) y 1.121 municipios (DIVIPOLA 2007 más Norosí). `application/divipola.py` normaliza los códigos que Excel deja sin cero inicial o con `.0`.
- **Explorador y publicaciones:** las preguntas de lugar (residencia actual, durante la carrera, al graduarse del colegio, al primer empleo, nacimiento de la madre, ubicación de la empresa) muestran "Bucaramanga (Santander)" o "Santander" en lugar del código; el umbral k = 5 se mantiene. La ficha del egresado recibe las mismas etiquetas. Los datos guardados no cambian y un código desconocido se muestra tal cual.

### Cambiado (2026-10-06, modelo de análisis de empleabilidad, ADR-021)
- **Pantalla Analítica:** "Modelo de Análisis de Empleabilidad" en lugar de "Modelo Predictivo". El tooltip de exactitud habla de clasificaciones correctas, el eje de la matriz de confusión dice "Estimado" y la validación temporal mide la capacidad de generalización. También se corrigieron el mensaje de error y el nombre del archivo descargado. Las referencias a proyecciones se conservan.
- **Backend:** el mensaje del servicio, el informe Excel ("Factor Explicativo"), los docstrings y las descripciones del OpenAPI dejan de presentar el modelo como predictivo. El archivo del informe se llama `informe_analisis_empleabilidad_oeupb.xlsx`. Rutas e identificadores `prediccion_*` sin cambios.

### Cambiado (2026-10-06, reorganización de archivos sueltos)
- **Backend:** `seed_db.py`, `backup_database.py` y `restore_database.py` pasan a `scripts/ops/`. Los diagnósticos manuales de IA (`test_diagnostico.py`, `test_ia_pipeline.py`, `test_reglas_asociacion.py`) pasan a `scripts/dev/diagnostico_ia/` como `diagnostico_*.py`, porque no son pruebas.
- **Pruebas de predicción:** `test_prediccion_empleabilidad.py` pasa a `tests/` y usa SQLite en memoria con trayectorias sintéticas. Antes se conectaba a la base de `.env` y su prueba de endpoint podía cambiar el rol de un usuario real.
- **Raíz:** se elimina `package-lock.json`, que estaba vacío y no tenía `package.json`.

### Corregido (2026-10-06, integración de 46921d7)
- **Badge de balanceo de clases:** el servicio predictivo devolvía `estrategia_balanceo`, pero el `response_model` del endpoint lo descartaba y la interfaz nunca mostraba el badge. El campo se declara en `PrediccionEmpleabilidadResponse`, con una prueba sobre el endpoint.

### Corregido (2026-10-04, auditoría funcional del despliegue 08)
- **Arranque del backend en producción:** `ia_service.py` usaba `Any` sin importarlo; en Python 3.13 (imagen Docker) el proceso moría al iniciar.
- **Administrar Usuarios detrás del proxy:** el cliente llamaba a `/api/usuarios` sin barra final y la redirección 307 de FastAPI apuntaba a `http://` sin puerto. El cliente usa `/api/usuarios/` y Uvicorn confía en las cabeceras del proxy interno. `validate_contracts.py` comprueba que cada ruta de los clientes exista tal cual en el OpenAPI.
- **Cargas de más de 1 MB:** el proxy las rechazaba con 413; ahora admite 26 MB y espera 180 s en `/api/`.
- **Curadurías revertidas:** seguían aplicándose hasta reiniciar, y cada worker tenía su propia taxonomía y caché. La taxonomía se reconstruye a partir de la BD según su firma.
- **Exportación de habilidades:** respondía 500 por un argumento posicional mal pasado.
- **Modelo de spaCy:** la imagen no lo instalaba y la IA perdía la lematización sin avisar; ahora se instala con `requirements.txt`.
- **Mi Perfil:** mostraba "Sin Sede Asignada"; el nombre de la sede vive en un signal.
- **Habilidades:** el filtro de año ofrece las cohortes con datos en lugar de 2022 a 2026 fijos, y los errores de curaduría (409/403) muestran su motivo.
- **Caché del frontend:** `index.csr.html` se sirve con `Cache-Control: no-cache` para que un redespliegue no deje la versión anterior en los navegadores.

### Corregido (2026-10-03, auditoría de requerimientos 07)
- **Benchmark de IA sin datos de otras sedes:** `GET /api/ia/prediccion-benchmark-sedes` entregaba a `Admin_CTIC` las métricas predictivas de todas las sedes. Ahora es solo para coordinadores y evalúa únicamente la sede del JWT (ADR-020).
- **Curaduría de habilidades:** `Admin_CTIC` ya no lista, cura ni revierte términos. Un coordinador no puede sobrescribir (409) ni revertir (403) la curaduría de otro. `creado_por_correo` se guardaba como "desconocido"; ahora guarda el correo del autor.
- **Anonimización en la IA:** el texto libre que analizan `/api/ia/*` (habilidades, reglas, comparativa, exportación y variables de la predicción) no se anonimizaba. Ahora se retiran correos, números largos, documento, nombre y apellido antes del análisis (RN-04).
- **Título de publicaciones:** `POST /api/publicaciones/` rechaza con 422 los títulos con correos, enlaces o secuencias de 5 o más dígitos.
- **Inicio del usuario de consulta:** el login lo enviaba a `/mi-perfil`; ahora va a `/publicaciones`, igual que los guards y el mapa de pantallas.
- **Política de mediciones:** `medicion_policy.py` declara que Tendencias y Explorador usan solo mediciones identificadas, como ya hacía el cálculo.

### Corregido (2026-10-01, integración de dev-gio)
- **Migración de habilidades curadas:** `habilidades_curadas` no tenía migración de Alembic. La migración `k8a26e3b5c74` la crea con las restricciones del esquema (tipo `blanda`/`dura`, estado `aprobada`/`descartada`) o, si ya existía por un `create_all`, le añade solo las restricciones. El modelo `HabilidadCurada` declara las mismas restricciones.
- **Pruebas aisladas:** `test_curaduria_habilidades.py` escribía en la base configurada en `.env` (creaba la tabla con `create_all` y un coordinador de prueba). Ahora usa SQLite en memoria como el resto de la suite.
- **Build:** el límite de error de estilos por componente pasa de 16 kB a 20 kB, porque Analítica y Habilidades lo superaban y `ng build` fallaba. El aviso se mantiene en 10 kB.

### Añadido (2026-10-01, barra lateral colapsable, menú móvil drawer y escudo institucional)
- **Panel lateral expandible y contraíble:** barra lateral interactiva con botón visible (`.sidebar-toggle-btn`), alternancia entre estado expandido (280 px) y modo rail (72 px), y transición suave sincronizada con el desplazamiento del contenido principal (`.content`).
- **Tooltips informativos en estado contraído:** despliegue de tooltips flotantes (`.sidebar-floating-tooltip`) al pasar el cursor sobre los iconos de navegación y cierre de sesión en estado contraído (rail 72 px).
- **Menú móvil desplegable tipo drawer:** menú móvil off-canvas (`transform: translateX(-100%)`) accesible con botón de hamburguesa (`.menu-toggle-btn`) en barra superior fija (`.mobile-header`, 56 px) con escudo institucional UPB.
- **Fondo semitransparente (backdrop) interactivo:** capa superpuesta (`.sidebar-backdrop`) con desenfoque suave para oscurecer la interfaz y facilitar el cierre táctil al presionar fuera del menú.
- **Mecanismos integrales de cierre:** botón de cierre (`.sidebar-close-btn` con icono X), cierre automático al seleccionar una opción de navegación y soporte para la tecla Escape.
- **Bloqueo de desplazamiento de fondo (`mobile-nav-open`):** clase aplicada al contenedor `body` para congelar el scroll del fondo y evitar desplazamiento no deseado mientras el menú drawer permanezca abierto.
- **Optimización ergonómica para interacción táctil:** dimensionamiento mínimo de 44 px en todos los touch targets (botones de apertura y cierre, enlaces del menú lateral y botón de cierre de sesión) para garantizar accesibilidad y ergonomía táctil en pantallas móviles (< 768 px).
- **Escudo institucional UPB:** integración del escudo institucional oficial (`escudo-upb.png`) de forma limpia y sin recuadro rojo de fondo en la marca, adaptativo a ambos estados del panel lateral y a la cabecera móvil.
- **Persistencia del estado de navegación:** almacenamiento del estado en `localStorage` (`oeupb_sidebar_collapsed`) para conservar la vista preferida entre recargas y navegación.
- **Rediseño canónico de la pantalla de inicio de sesión (Login):** tarjeta dual integrada (`width: min(880px, 100%)`) con lienzo dividido (Split Dual-Zone a 105° en escritorio y 180° en móvil), jerarquía de marca institucional UPB depurada y eliminación de bordes innecesarios.
- **Alternancia de visibilidad de contraseña:** botón interactivo (`.btn-toggle-password`) con accesibilidad ARIA (`aria-label`, `aria-pressed`), iconos Lucide (`eye` / `eye-off`) y espaciado de seguridad en el campo.
- **Adaptabilidad móvil en autenticación:** cabecera de marca compacta que preserva el escudo institucional UPB y garantiza la visibilidad directa del formulario de credenciales en pantallas móviles sin desplazamiento inicial.

### Corregido (2026-10-01, carga de datos)
- **Filas sin documento:** la carga de un Excel con mediciones anónimas (filas sin `NUMERO_DOCUMENTO`) respondía 500 y el navegador lo mostraba como error de CORS. Con pandas 3 el documento vacío se convertía en NaN y la validación fallaba. La columna normalizada conserva ahora `None`. Se agregó 1 prueba de backend.

### Agregado (2026-09-30, ID del estudiante)
- **ID del estudiante:** nueva columna `egresados.id_estudiante` (migración `j7f15d2a4b63`), tomada de la columna `USUARIO` de las encuestas y completada para los egresados existentes. El Directorio busca también por ID, aunque se escriba con los ceros a la izquierda que Excel elimina, y la ficha del egresado muestra el ID debajo de la cédula. `PerfilEgresadoResponse` incluye `id_estudiante`.
- **Directorio y ficha en signals (parte de UI-03):** la tabla del Directorio y la ficha se refrescaban con un `ChangeDetectorRef` y podían quedar con el resultado anterior o en "Cargando perfil…". Se agregaron 2 pruebas de backend y 3 de frontend.

### Corregido (2026-09-30, Explorador)
- **Preguntas largas:** el Explorador respondía 422 al graficar o publicar 40 de las 309 preguntas del cuestionario (por ejemplo, la Pregunta 9, de 304 caracteres), porque `pregunta` admitía como máximo 300 caracteres y los enunciados llegan a 399. El límite pasa a 500 (`LONGITUD_MAXIMA_PREGUNTA`) en `/api/reportes/explorador` y en `definicion.pregunta` de las publicaciones. Se agregó 1 prueba de backend.
- **Orden de las preguntas:** el selector del Explorador ordenaba las preguntas como texto ("Pregunta 6" después de "Pregunta 69"). Ahora usa orden natural: primero las variables sin número y después las preguntas por número, con sus subítems en orden. Se agregó 1 prueba de backend.

### Cambiado (2026-09-30, catálogo de publicaciones del coordinador)
- **Gráficas publicadas (ADR-018):** el coordinador ve la sección "Mis publicaciones", desde la que puede retirar cada una, y la sección "Publicadas por otros coordinadores", que ahora incluye a los demás coordinadores de su sede además de los de otras sedes. Antes la vista excluía toda su sede y aparecía vacía justo después de publicar. `GET /api/publicaciones/` excluye para el coordinador solo sus propias publicaciones. Se agregaron 1 prueba de backend y 3 de frontend.

### Corregido (2026-09-25, auditoría UI)
- **Desbordes:** Reporte General (gráficas), Administración de usuarios, Carga de datos y Explorador ya no desbordan en 1440, 1024 ni 375 px.
- **Alineación con los mockups:** controles de la cabecera de gráfica, casillas de permisos, grilla de 4 KPI, filtros analíticos con el patrón canónico, paleta de gráficas de `design.md` (frontend y publicaciones) y eliminación del pictograma "✕".
- **Rendimiento:** la inicialización del Explorador baja de 20 s a menos de 1 s, la Analítica de 9 s a 0,7 s y el Reporte General de 2,1 s a menos de 1,4 s, gracias a la memoización de la normalización y a una sola consulta por reporte.

### Cambiado (2026-09-25, P3)
- **Contrato de errores (API-02):** esquema `ErrorResponse` con 401/403 en toda ruta protegida y códigos propios por endpoint; `DELETE /api/usuarios/{id}` queda marcado como obsoleto; patrón de correo institucional en el contrato.
- **Programas (PRG-01):** la audiencia de publicaciones y las asignaciones comparan por clave normalizada; los programas sin datos actuales se conservan y se muestran en la administración de cuentas.
- **Alertas (ANA-02):** por programa y momento de seguimiento, con la taxonomía laboral, muestra mínima de 5 y severidad enumerada.
- **Formulario de cuentas:** acepta documentos alfanuméricos según ADR-017.

### Añadido (2026-09-25, P2)
- **Dashboard analítico (ANA-01):** taxonomía laboral de cuatro estados, tasa formal/informal, rango salarial y gráfica publicable de estado laboral; filtros de selección múltiple de programa y cohorte en Reporte General y Tendencias; comparación de momentos con los mismos egresados y un mínimo de 5 pares.
- **Explorador (EXP-03):** varias gráficas simultáneas e independientes.
- **Datos (DB-03, ETL-01):** restricción de sede por rol en la base; normalización del documento de identidad en cargas, directorio y cuentas; límites de 25 MB y 50.000 filas; rechazo de cargas con 422 y detalle por fila. Migraciones `h5d93b0e2f41` e `i6e04c1f3a52`.

### Corregido (2026-09-25, P2)
- **Salario del momento 0:** la pregunta de ingreso en "SMMLV" se ignoraba y los rangos se tomaban por su límite inferior.
- **Tendencias:** el componente no declaraba el proveedor `PublicacionControl` y fallaba al abrirse.
- **Ficha del egresado:** muestra el estado laboral y el ingreso reales en lugar de "No informa".
- **Catálogo RN-31:** excluye además `USUARIO` y las columnas `Unnamed`.

### Cambiado (2026-09-25)
- **Gobierno de UI:** `OEUPB-Docs/design/design.md` pasa a ser la fuente canónica para mockups y frontend; todo cambio visual requiere un mockup previo y la actualización del mapa de pantallas.
- **Iconografía:** se prohíben emojis en la interfaz, se adopta Lucide como librería estándar y se retiró el emoji heredado de la pantalla de carga.
- **Publicaciones recalculadas en backend:** `POST /api/publicaciones` ignora métricas y programas del cliente, los recalcula con los datos de la sede del JWT y agrupa u omite las celdas con menos de 5 observaciones (ADR-015). El reporte general exige `definicion.indicador`.
- **Catálogo analítico del Explorador (RN-31):** documentos, nombres, correos, teléfonos, fechas, identificadores y códigos administrativos ya no se ofrecen ni se aceptan (422).
- **Cargas:** serialización por sede, 409 ante un archivo idéntico a la versión vigente, rango de año 1900-2200 y protección de egresados con corrección manual auditada (ADR-014).
- **Retiro de publicaciones:** otro coordinador de la sede puede retirar la publicación si el propietario está inactivo o fue reasignado.

### Corregido (2026-09-25)
- **Publicación de gráficas (PUB-01/PUB-02):** publicar, retirar y consultar el catálogo ya no quedan cargando. La aplicación es zoneless y el estado pasó a signals mediante `PublicacionControl`; se bloquean envíos duplicados y los errores HTTP o de red se muestran con reintento. Se agregaron 8 pruebas de frontend y 1 de backend.
- **Eliminación de cargas:** ya no borra los egresados del directorio manual de ninguna sede. Antes, en MySQL, cualquier eliminación fallaba mientras existiera un registro manual.
- **Privacidad en logs:** el documento de identidad se enmascara en las rutas del directorio y la imagen Docker desactiva el access log de Uvicorn.


### Añadido (2026-09-24)
- **Higiene del repositorio:** se retiraron 73 scripts históricos ad hoc, se organizó un generador Excel reproducible y se cerraron la trazabilidad RF y las decisiones documentales pendientes.
- **Autenticación endurecida:** secreto obligatorio y robusto fuera de desarrollo, credenciales temporales con expiración, recuperación RBAC auditada y modo inicial aleatorio obligatorio en producción.
- **Directorio manual:** CRUD por sede con auditoría, motivo obligatorio, control de conflictos y exportación Excel.
- **Exportación visual:** Reporte General, Tendencias y Explorador descargan sus gráficas como PNG.
- **Analítica NLP:** clasificación local de competencias sobre texto anonimizado y alertas descriptivas de empleabilidad por programa.
- **Preparación productiva:** contenedores, proxy HTTPS, CORS por entorno, health checks, observabilidad, backup, restauración y runbook de rollback.
- **Arquitectura Angular:** El acceso HTTP se movió a clientes tipados de Data y las rutas ahora aplican guards de sesión y rol.
- **Design system:** Se consolidaron tokens CSS globales y una paleta única para Chart.js, con validación automática en CI.
- **Operación reproducible:** Dependencias Python fijadas, `.env.example`, migraciones, lockfile y procedimiento de inicialización desde cero.
- **Publicación de gráficas:** Los coordinadores pueden publicar o retirar instantáneas agregadas desde Reporte General, Tendencias y Explorador; coordinadores y usuarios de consulta disponen de una vista separada filtrada por audiencia.
- **Privacidad de publicaciones:** Las instantáneas son inmutables y versionadas, requieren aprobación explícita y contienen únicamente etiquetas y métricas numéricas, nunca datos fuente.
- **Contratos API:** OpenAPI genera los modelos TypeScript consumidos por Angular y una validación automática evita divergencias entre rutas, respuestas y clientes.
- **Datos:** Se añadió el catálogo persistente de sedes, relaciones obligatorias y soporte explícito de intentos de medición con política de selección por indicador.
- **Auditoría de cargas:** La eliminación física exige motivo, conserva un evento inmutable y evita reutilizar números de versión borrados.
- **Calidad:** Se consolidaron 19 pruebas de backend y 11 de frontend, más validaciones de contratos, documentación y compilación en CI.

### Añadido (2026-09-23)
- **RBAC:** Se implementaron `Admin_CTIC`, `Coordinador_Sede` y `Usuario_Consulta` con administración jerárquica y denegaciones 403.
- **Permisos:** Los usuarios de consulta almacenan etiqueta informativa, cuatro permisos y programas validados contra cargas visibles de su sede.
- **Cuentas:** Se añadieron desactivación/reactivación, borrado físico excepcional auditado y revocación inmediata mediante versión de autorización.
- **Aislamiento:** Directorio, perfiles, reportes, explorador y cargas restringen los datos privados al coordinador y a su sede.

### Añadido (2026-09-12)
- **Módulo de IA (Habilidades Demandadas)**: Pipeline de PLN para extracción y clasificación de habilidades blandas y duras desde texto libre de encuestas con spaCy (`es_core_news_md`) y descubrimiento de emergentes con TF-IDF (`/api/ia/habilidades-demandadas`).
- **Módulo de IA (Reglas de Asociación / Co-relaciones)**: Análisis de canasta (Market Basket Analysis) con `mlxtend` (`apriori` + `association_rules`) para identificar co-ocurrencias de habilidades con métricas de soporte, confianza, lift y filtro por ocurrencias mínimas (`/api/ia/reglas-asociacion`).
- **Frontend (Co-relaciones)**: Nueva interfaz interactiva para visualización de co-ocurrencias laborales, KPIs, filtros dinámicos por momentos/años y gráficos de habilidades blandas y duras (`/habilidades`).
- **Configuración**: Nota de instalación del modelo `es_core_news_md` de spaCy (`python -m spacy download es_core_news_md`) en la documentación.
- **Explorador de Datos**: Nuevo módulo de Business Intelligence (Generador de Reportes Dinámico) que permite cruzar cualquiera de las 53 preguntas del instrumento SNIES y visualizar los resultados en Barras, Dona, Pie o Líneas.
- **Tendencias**: Rediseño completo de la gráfica histórica implementando paletas vibrantes, áreas bajo la curva (Fill) y suavizado de líneas para una apariencia más profesional.
- **Backend (Tendencias)**: El endpoint de tendencias fue reconstruido para soportar y calcular matemáticamente la Empleabilidad, el Promedio Salarial y el Promedio de Satisfacción General de forma dinámica.

### Arreglado (2026-09-12)
- **Seguridad (Historial de Cargas)**: Se parchó una fuga de datos en la tabla del historial donde los Coordinadores podían ver archivos subidos por otras sedes. 
- **Seguridad (Carga de Datos)**: Se corrigió la regla de validación de duplicidad (HTTP 409 Conflict) para que esté aislada por Sedes (Multitenancy).
- **Reporte General**: Se reparó un Error Interno del Servidor (HTTP 500) causado por una variable no inicializada (`query_med`) durante la reestructuración de la base de datos.
- **Autenticación**: Se programó un manejador de excepciones (HTTP 401 Unauthorized) en el `jwt.interceptor.ts` del Frontend para que, al caducar el token JWT, el sistema limpie el caché de forma segura y redirija automáticamente a la pantalla de Login sin romper la interfaz gráfica.

### Añadido (2026-09-09)
- **Administración de Usuarios**: Se reestructuró la pestaña de Gestión de Accesos habilitándola también para los Coordinadores de Sede con un sistema de separación de deberes (Separation of Duties).
- **Seguridad (Creación de Usuarios)**: El rol CTIC ahora está estrictamente limitado a crear exclusivamente cuentas de `Coordinador_Sede`. Los Coordinadores, a su vez, son los únicos autorizados para crear `Directivos` y `Profesores` para su propia jurisdicción.
- **Seguridad (Invisibilidad CTIC)**: Las cuentas de nivel CTIC fueron removidas completamente de la tabla de visualización global (invisibles para todos, incluyendo para otros CTIC) para evitar manipulaciones operativas.
- **UX/UI (Formularios Dinámicos)**: El formulario de creación de usuarios ahora es reactivo a la sesión; autocompleta el rol para los CTIC y esconde la casilla de asignación de Sede para los Coordinadores, inyectándola por debajo para agilizar el registro.

- **Perfil de Usuario**: Nueva pestaña interactiva que muestra los datos de sesión, el rol, la sede asignada y los privilegios de seguridad del usuario autenticado.
- **Sedes**: Se añadió soporte oficial para la Seccional Bogotá (Sede 5) en los diccionarios internos de la aplicación.
- **Seguridad (Multitenancy)**: El sistema ahora cuenta con arquitectura multitenante. Todos los endpoints (Reportes, Directorio, Perfil, Carga) extraen la Sede del token JWT y limitan los datos mostrados exclusivamente a los de la jurisdicción del Coordinador que inicia sesión.

### Añadido (2026-09-04)
- **Directorio de Egresados**: Nuevo módulo de búsqueda, paginación y filtro de programas para inspeccionar la tabla de egresados.
- **Ficha del Egresado**: Nueva vista de perfil individual que muestra los detalles del estudiante y una línea de tiempo (Timeline) con su historial de encuestas y salarios en cada momento.
- **Carga de Datos**: La tabla del Historial de Cargas ahora se actualiza en tiempo real inmediatamente después de subir un archivo de Excel.

### Cambiado
- **Carga de Datos**: El algoritmo de extracción de Pandas fue flexibilizado para tolerar encuestas anónimas (estudiantes que no proveen documento) registrándolos en las métricas pero sin crear perfiles vacíos en el Directorio.
- **Carga de Datos**: El algoritmo ahora filtra e ignora automáticamente las filas basura o de "sumatorias/totales" ubicadas al final de los archivos Excel oficiales.
- **Enrutamiento**: Se migró de `RenderMode.Prerender` a `RenderMode.Client` en el servidor de Angular para prevenir errores de compilación con rutas paramétricas como `/perfil/:cedula`.

### Añadido
- **Reporte General**: Paleta de colores predeterminada dinámica (15 colores) para la gráfica de distribución por programa.
- **Reporte General**: El gráfico de *Nivel de Satisfacción* ahora permite personalizar el color de cada barra independientemente haciendo clic sobre ellas.
- **Tendencias**: Nuevo Panel de Control que permite cambiar el indicador a graficar (Empleabilidad, Salario, Satisfacción) y el tipo de gráfico (Líneas/Barras).
- **Tendencias**: Backend conectado para agrupar matemáticamente los resultados por Cohorte (Momento 0, 1 y 5).
- **Carga de Datos**: Tabla interactiva de *Historial de Cargas*, que muestra el número de egresados procesados por archivo.
- **Carga de Datos**: Nuevo selector obligatorio de **Año de Aplicación**, el cual se autogenera dinámicamente hasta el año actual, e incluye una opción para ingresar años antiguos manualmente.
- **Base de Datos**: Modificada la tabla `mediciones` para incluir la columna nativa `anio`.

### Cambiado
- **Reporte General**: El gráfico de radar fue sustituido por un gráfico de pastel para el *Nivel de Satisfacción*.
- **Carga de Datos**: El texto de las opciones de Momento de Medición fue simplificado visualmente (Ej. "Momento 0" en lugar de "Momento 0 (Grado)").

### Arreglado
- **Carga de Datos**: Prevención del error 500 al realizar consultas globales en la base de datos para el Historial.
- **Carga de Datos**: Botón de eliminación ahora desvincula los datos de forma exacta combinando el `momento` y el `anio`.
