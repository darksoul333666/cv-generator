# Hechos desde tus commits (14 dic 2026)

Fuente: 10 repos de la organización UffPago (8 clonados en `~/Desktop/uffpay`, 2 clonados aparte: identity-verification y reports) y 9 repos personales. Sin OpenAI.

Tus correos en git: darkdevil333666@gmail.com, 48527711+darksoul333666@users.noreply, jcamarillo@grainchain.io, jairocamarillo@uffpay.com, jcamarillo@lumston.com, j.camarillo@lidcorp.mx. GitHub solo liga dos de ellos a tu cuenta: por eso te atribuye 2 commits en 2025–2026 cuando son 300+.

## Qué hay

| Repo | Tus commits / total | Tus fechas | Qué tocaste |
|---|---|---|---|
| UffPagoApp (React Native) | 169 / 2578 | ago 2024 → dic 2026 | tarjetas físicas, historial con filtros, Crashlytics, Analytics, geolocalización, política de contraseñas, límites, rediseño home, 42 archivos de prueba |
| uffpay-blackeagle-service (NestJS) | 53 / 491 | mar → nov 2026 | contabilidad, conciliación Dock, tarjetas, límites, 56 archivos de prueba |
| UffPayService (AdonisJS) | 46 / 1236 | sep 2025 → dic 2026 | 26 migraciones, límites semanales, política de contraseñas, mTLS, app links, 19 pruebas |
| uffpay-blackeagle-app (Next.js) | 39 / 358 | oct 2025 → nov 2026 | contabilidad, tarjetas, mapa, i18n, 98 archivos de prueba |
| uffpay-notifications-service (Python) | 10 / 97 | jun → nov 2026 | plantillas SendGrid y registro de alarmas |
| uffpay-identity-verification (Python) | 9 / 142 | abr → ago 2026 | nombres por tokens vs RENAP, DPI en dos líneas, modelo Gemini |
| UffPayInfrastructure (CDK) | 7 / 490 | jun → nov 2026 | colas, pipeline S3→SQS, alarmas CloudWatch |
| UffPayTransactionsEngine (Lambdas Python) | 4 / 532 | oct → nov 2026 | límites, confirmación diferida de compras |
| uffpay-reports (NestJS) | 3 / 145 | ago 2026 | exportación CSV contable por SQS |
| uffpay-dock-authorizer (Fastify) | 1 / 111 | nov 2026 | publicador SQS |

PRs en UffPago: **129 abiertos, 118 fusionados, 13 revisados por ti** (14 en 2025, 115 en 2026).

## 1. Lo que el perfil ya tiene (no hace falta tocar)

Casi todo. El perfil de UffPay ya se escribió a partir de estos repos: tarjetas físicas, contabilidad, conciliación S3→SQS, límites AML, KYC por tokens, CDK y alarmas, mTLS, Crashlytics/Analytics, deep links, plantillas de correo, mapa, i18n, sesión de 8 h. Los commits lo confirman punto por punto.

## 2. Hechos nuevos que los commits sí sostienen (confirma cada uno)

Son los huecos que piden las vacantes y hoy no están en ningún hecho. Propuesta de redacción; tú corriges lo que no sea exacto.

- [ ] **Pruebas.** «Escribí pruebas unitarias y de integración para cada módulo que entregué: Jest en la app React Native y en los servicios NestJS, Vitest en el backoffice Next.js y pytest en los servicios Python; y mantuve los flujos end-to-end de Maestro de la app móvil.» (255 archivos de prueba tocados; commits `test(maestro)` del 7 dic.)
- [ ] **Arquitectura limpia.** «Apliqué arquitectura limpia con inyección de dependencias (InversifyJS) en la app móvil y el backoffice: casos de uso, repositorios con implementación real y mock, y view-models probados por separado.» (`src/config/di`, `src/core/ioc`, `refactor(clean architecture added)`, `*-repository-axios.ts` / `*-repository-mock.ts`.)
- [ ] **Flujo de trabajo en GitHub.** «Entregué el trabajo en 129 pull requests (118 fusionados) con conventional commits, commitlint y husky, releases con standard-version, y revisé pull requests de otros desarrolladores.» (Cifras de GitHub; `chore(release): 0.25.0`.)
- [ ] **TypeScript explícito.** Hoy aparece solo en tecnologías. Propuesta: meter «TypeScript» en el texto del hecho del backoffice y del de la app, por ejemplo «backoffice de operaciones (NestJS + TypeORM, Next.js, TypeScript)».
- [ ] **Migraciones y modelo de datos.** «Diseñé el modelo de datos de contabilidad, conciliación, tarjetas físicas y límites con 26 migraciones en PostgreSQL (Lucid/Knex y TypeORM).»
- [ ] **Internacionalización.** «Internacionalicé la app móvil y el backoffice (i18next, español e inglés).» (120 toques a traducciones.) Ya está en el carril React; propongo subirlo a hecho general.
- [ ] **Autenticación.** «Integré AWS Cognito y el inicio de sesión con Google en el backoffice, con cierre automático de sesión a las 8 h.» (`feat: sing with google seted`, `amazon-cognito-identity-js`, `aws-jwt-verify`.)
- [ ] **Observabilidad.** «Instrumenté la app con Firebase Crashlytics (interceptores HTTP, error boundary) y publiqué métricas y alarmas de CloudWatch desde la API, enrutadas al servicio de notificaciones.» Une dos hechos que hoy están separados por carril.

## 3. Lo que los commits NO sostienen (no lo pongas aunque lo pidan)

- **Docker y CI/CD.** Dockerfiles, docker-compose, workflows y buildspec son de David (davidalejandro23). Tú tocaste un Dockerfile una vez. Puedes decir «trabajé con servicios en Docker» como contexto, no como logro.
- **Agile/Scrum.** Ningún rastro en commits ni PRs. Si hubo sprints, es un hecho tuyo de palabra.
- **Swagger/OpenAPI.** Está en las dependencias de NestJS y Fastify, pero ninguno de tus commits lo toca.
- **Claude Code en UffPay.** Los AGENTS.md, CLAUDE.md, `openspec/` y `skills/` de los repos son de David. Tu hecho «Uso Claude Code desde abril de 2026» se sostiene por el estilo de tus commits desde noviembre (mensajes largos, PRs en español, `docs(pr-393): add home redesign evidence`), no por archivos tuyos. Lo dejo como está porque es tu palabra, pero que sepas que en los repos no hay prueba tuya.

## 4. Contradicciones con el perfil actual

- **«Lideré de punta a punta el backoffice de operaciones».** En Blackeagle tienes el 11 % de los commits (92 de 849); Víctor y David tienen más. Lo que sí es tuyo de punta a punta: contabilidad, conciliación, tarjetas físicas y límites. Propuesta: «Desarrollé de punta a punta los módulos de contabilidad, conciliación y tarjetas físicas del backoffice de operaciones (NestJS + TypeORM, Next.js)».
- **«Definí infraestructura en AWS con CDK».** Son 7 commits que registran colas, plantillas y alarmas en stacks que ya existían. Propuesta: «Agregué a la infraestructura (AWS CDK) las colas SQS, el pipeline S3→SQS y las alarmas de CloudWatch de mis módulos».
- **Hueco de fechas.** El perfil dice UffPay ago 2024 → hoy, continuo. En git: 20 commits en ago–oct 2024, **nada entre nov 2024 y sep 2025**, y 291 desde entonces. Coincide con Grainchain (jun 2025 → abr 2026) solo en parte. Un reclutador no lo ve; en entrevista te pueden preguntar qué hiciste en UffPay en 2025. Decide si UffPay se parte en dos periodos o si de verdad hubo trabajo sin commits.

## 5. Lo que no se puede minar

- **Lumston (may 2023 → jun 2025) y Grainchain (jun 2025 → abr 2026):** sin acceso a sus repos. `drizline` en tu cuenta está vacío. Quedan manuales.
- **Cifras y tamaño de equipo:** ningún commit las da.

## 6. Repos personales → proyectos

- **Sortalia** (ya está): 76 commits, jun → nov 2026. Los commits agregan Stripe, Apple Sign In, Google Sign In, Firebase Admin, throttling, Prisma 7, Next.js 16 con App Router, React Native con NativeWind. Propongo sumar Stripe y los dos inicios de sesión a sus tecnologías.
- [ ] **Aprendiendo con Olmos** (NO está): 66 commits, jul 2025 → jun 2026. Plataforma de cursos para un instructor: Express + Mongoose + JWT con roles, compra de cursos con Stripe, videos en Bunny CDN con miniaturas, evaluaciones, tickets, promociones; frontend Next.js + MUI con Google OAuth. ¿Es un cliente o personal? ¿Está en producción?
- [ ] **English Engineering Lab** (NO está): nov 2026, Next.js + Prisma + PostgreSQL, Playwright y Vitest, transcripciones con yt-dlp. Herramienta personal con IA para entrenar inglés técnico. Vale como proyecto de IA si está funcionando.
- **api-haru (2023)**: LangChain + OpenAI + Pinecone + FastAPI. Es el Stebot de Steren que ya está en el perfil.
- **NeuroAcompaña**: 1 commit, prototipo navegacional. No suma.

## Decisiones (14 dic 2026)

Confirmados y metidos al perfil: los 8 hechos de la sección 2, los 3 proyectos de la sección 6. Se mantienen «Lideré el backoffice» y «Definí infraestructura con CDK»; el periodo nov 2024 – sep 2025 cuenta como trabajo continuo. Pendiente: si Aprendiendo con Olmos fue cliente y si está en producción.

Medido sin API sobre 90 vacantes: techo de cobertura 49 % → 62 %; hechos seleccionados 46 % → 56 %.

## Siguiente paso (ya hecho)

Marca las casillas de 2 y 6 que sean ciertas y corrige la redacción. Decide las dos contradicciones de 4 y el hueco de fechas. Con eso meto los hechos al perfil con id, carril y tecnologías, y vuelvo a correr la simulación para ver cuánto sube el techo del 49 %.

## Lumston desde las copias de Volaris y Drizline (15 dic 2026)

Copias sin historial git en `~/Desktop/Volaris` y `~/Desktop/Drizline`; la organización lumston en GitHub no es accesible. Lo que el código y el changelog confirman: Volaris Manifest es Angular 15 (246 releases, oct 2023 – abr 2025, 57 archivos de prueba, 362 commits de pruebas con cobertura 80–95 %), Drizline es Angular 17 (142 releases, mar 2024 – jul 2025, 88 archivos de prueba, NgRx, standalone, Cognito con Microsoft, MFA TOTP, DiDi/Uber Eats/Rappi, QR, 16 idiomas de plantilla). pdfmake no está en Volaris: el PDF viene de la API.

Decisiones del usuario: entran 7 hechos (cobertura, roles y permisos, push con Firebase, Gantt y dashboard, Angular moderno, i18n, releases y CI/CD), se corrigen las versiones de Angular y el PDF, sprints con Jira, Docker usado sin configurarlo. Pendiente: qué herramienta de CI/CD configuró.

Medido sin API: techo 62 % → 68 %; seleccionados 58 % → 60 %. Lo que sigue sin hecho: Azure, GCP, Java, Vue (no los tiene), Cursor y Copilot (solo en Grainchain y CV Generator).

## Cierre de contexto (15 dic 2026)

- Grainchain: sigue solo en Angular. Entran pruebas con Jest y Jasmine/Karma, pipelines en CodePipeline/CodeBuild configurados por él, Agile Release Train (SAFe) con sprints en Jira, revisión de PRs y referente técnico.
- Lumston: CI/CD en AWS CodePipeline.
- Aprendiendo con Olmos: cliente freelance, en producción.
- UffPay: 2,000 usuarios activos; comparó Gemini, OpenAI y Qwen (Ollama) para el OCR del KYC con function calling. Bedrock sin lugar: solo skills.
- Monkey Cave: equipo de 5, líder técnico (ya estaba). Deva y Multiplica siguen sin tamaño.

## Empleos que salen del CV (15 dic 2026)

El usuario aclaró que no trabajó en Centro Tecnológico Zongolica (venía de un CV viejo), y que en Multiplica estuvo una semana y en Deva Software dos (renunció; era muy junior). Los tres quedan con `showInCv: false`; el registro se conserva. Años de experiencia: 6.9 desde Nano Degree (ene 2020). Queda un hueco de marzo a diciembre de 2021 entre Nano Degree y Monkey Cave. Postman (UffPay, Lumston, Grainchain) y Swagger (Baker Tilly) entraron como hechos.

Corrección final el mismo día: Nano Degree fue del 29 sep 2020 a ene 2022, y de ahí Monkey Cave (ene 2022). Ahí empezó la carrera: 6 años de experiencia (6.2), no 7. Sin huecos.

## Monkey Cave desde los repos (15 dic 2026)

Hoppi (desarollo-hoppi/hoppi-app 408/1,409 commits; hoppi-wallet 236/621; ene 2022 – may 2023, mantenimiento freelance hasta nov 2023) y Desansiedad (dos repos propios, 100 % suyos, oct 2022 – abr 2023, cliente de Monkey Cave). 15 hechos concretos: mapa y cercanía, chat y push, stories y media, grupos, API Express, migración a Mongo, releases, Redux; videollamada WebRTC con señalización por Firebase, botón de atención con push, Stripe. Sin confirmar: 3,000 usuarios de Desansiedad, cobros reales, login social operando. Pendiente: Nano Degree (sin repo).

## Nano Degree por preguntas (15 dic 2026)

Sin repo. 7 hechos: app Saldo HVAC en Ionic/Angular/Capacitor con API de otro equipo, inventario por cámara y códigos, e-commerce y subida de archivos, login y roles, UX, publicación en tiendas, versión web en Angular. Equipo de 2 a 3. Sin confirmar: P&L (no lo marcó), qué e-commerce, qué otros proyectos.

## Huecos medidos en 90 vacantes (15 dic 2026)

Script `flaqueo.py`: 150 términos contra las vacantes históricas. Lo más pedido sin hecho era Node.js (33), seguridad (39, solo inventario), mentoría (21), microservicios (14), GitHub Actions (7). Añadidos con confirmación del usuario: Node.js nombrado en UffPay, Lumston y Monkey Cave; microservicios y GitHub Actions en UffPay (los workflows no los escribió él; corren en sus PRs); seguridad en UffPay, Lumston y Monkey Cave; mentoría en UffPay y Monkey Cave; hooks y HTML. Postman, Jira, Figma y Adobe XD casi no aparecen en las vacantes (Figma 7, ya cubierto). Sin respaldo y que no tiene: .NET, Java, Go, Django/Flask, Kubernetes, Terraform, accesibilidad.

## Cambio B (15 dic 2026)

El prompt manda exactamente el presupuesto de hechos por empleo (antes presupuesto + 2) y el modelo escribe una viñeta por hecho, en orden; el relleno completa hasta el presupuesto con esos mismos hechos. Ya no se manda `team_size` ni se pide el alcance en la viñeta principal; `cv_claims._scope_problem` rechaza toda viñeta con tamaño de equipo o «Led a team» que ningún hecho del empleo diga (8 viñetas en los 6 CVs regenerados hoy). Título: `full[\s-]*stack` acepta «Full- stack». Variantes móviles: Monkey Cave (react_native, lead) y Nano Degree (angular). Prompt medio: 19.8k chars.

Medido con B (6 CVs, 12:49): 84 de media, veracidad 100 y título 100, pero cobertura 77→71 porque la compuerta quitaba viñetas repetidas entre empleos (el hecho de Figma está en cuatro) sin reponerlas. Arreglo: el prompt y el relleno no repiten un hecho ya usado por un empleo más reciente (`taken`), ni dos del mismo tema en un empleo.

## 2026-12-22: Nano Degree ampliado por preguntas

El repo de Saldo HVAC sigue perdido, así que los hechos nuevos salen de respuestas del usuario (botones, tres rondas):

- App offline first: inventario en SQLite con sincronización a la API al recuperar la conexión (el usuario corrigió el mismo día: sí hubo sincronización).
- Módulo de activos y catálogo de productos (altas, bajas, fichas con fotos).
- Panel de administración del e-commerce en Angular: productos y precios, estado de pedidos, métricas de ventas. Era la «otra web Angular» pendiente del 2026-12-15.
- Dashboard con Chart.js (ng2-charts); exportación a Excel/CSV y PDF con jsPDF (no recordó la librería del Excel; se dejó sin nombrar).
- Versión web y panel desplegados en Firebase Hosting.
- Sprints en Trello, PRs y code review en Git. Sin pruebas unitarias.
- Fue 100% app/frontend: no tocó la API en Laravel ni la base de datos.
- Sigue sin confirmar el P&L; se queda como función del producto.

Resultado: 7 → 12 hechos. Inventario de habilidades: + Chart.js, jsPDF, SQLite, Firebase Hosting, Trello.

## 2026-12-22: ranking por tipo de hecho y reposición tras la compuerta

Medido en los 17 CVs del 21 y 22 de diciembre (rúbrica offline, promedio 80): 19 viñetas de
herramienta (Claude Code, Cursor, Codeium, Postman) en 17 CVs, 14 de ellas en UffPay; Nano Degree
con «Diseñé, desarrollé y desplegué…» en 15 de 17; la compuerta quitó viñetas sin reponer en 2.

Causa: el puntaje de un hecho era solo cuántas palabras de la vacante contiene. No existía una
noción de cuánto vale el hecho por sí mismo.

Cambios (`app/llm/fact_rank.py`, `app/llm/cv_bullets.py`, `app/llm/cv_builder.py`):

- `fact_kind(text, has_metric, override)` clasifica cada hecho: `result` (logro con cifra, +3),
  `delivery` (construí, lideré, diseñé; +0) o `process` (usé X, probé con Y, sprints, mentoría; −2
  y al final de la lista). Se infiere del texto; `factKinds` en el empleo del perfil (texto → tipo)
  lo fija a mano. Hoy no hay overrides: la inferencia clasificó bien los 90 hechos (13 de proceso).
- Un hecho de proceso compite sin castigo solo cuando la vacante nombra esa herramienta en su
  título («AI-Native Developer», «Ingeniero de Software Aumentado por IA»): ahí es el trabajo.
  Postman nunca está en un título, así que nunca desplaza a la conciliación o al KYC.
- `_cover_first` (cubrir términos pedidos) solo reordena los hechos que no son de proceso.
- `fact_scores` devuelve el orden del ranking (no el puntaje crudo), para que el relleno respete
  el nivel de proceso.
- `refill_job` + `_refill_after_gate`: si la compuerta quita una viñeta y el empleo queda bajo su
  presupuesto, entra el siguiente hecho del ranking que no esté ya en el CV (ningún empleo, ningún
  idioma); en CVs en inglés se traduce y, si la traducción falla, no entra. Se vuelve a pasar la
  compuerta. Simulado sobre CyberPuerta (22 dic): UffPay 3 → 5.

Resultado offline en las 17 vacantes: Postman desaparece de todas; Claude Code queda solo en las 5
vacantes cuyo título es de IA; los logros con cifra entran más (resultado +3). Nano Degree sigue
con 1 viñeta (presupuesto de empleo viejo; pendiente) y con la genérica en 13 de 17 porque cubre
TypeScript/REST: con presupuesto 2 entra el logro de 5 días a 1.

Pruebas: 504.

## 2026-12-23: empleos viejos con 2 viñetas

`_OLD_BUDGET = 2` en `fact_rank.py` (era 1). Nano Degree sale con 2 en las 20 vacantes del 21 al 23
de diciembre: el logro de 5 días a 1 entra en 14; en las de carril Angular entran la app y el panel
de administración (los hechos del carril suman 2 y el logro no está en el carril). Pruebas: 504.

## 2026-12-23: línea de descripción por empleo y hechos «overview»

Por qué: Nano Degree salía con la misma viñeta en 15 de 17 CVs: «Diseñé, desarrollé y desplegué la
app móvil Saldo HVAC (Ionic, Angular, Capacitor, TypeScript)…» es la descripción del puesto
disfrazada de viñeta; nombra cuatro tecnologías y por eso coincide con cualquier vacante.

- `cvContext` por empleo en el perfil (escrito a mano para UffPay, Grainchain, Lumston, Monkey Cave
  y Nano Degree, 14–27 palabras, solo con hechos ya validados). Llega al CV como `context` de
  `ExperienceItem`, bajo el cargo, en HTML/PDF, DOCX y la vista previa; se traduce con el resto;
  cuenta como respaldo de tecnologías en la cobertura. Editable en Skills («Descripción para el
  CV»). El modelo no la escribe ni la ve como viñeta.
- Tipo `overview` en `factKinds` para el hecho que describe el puesto entero (Nano r0, Grainchain
  r0, Monkey Cave «Fui el desarrollador principal de Hoppi»), y se infiere cuando un hecho repite
  la línea de descripción. Con línea de descripción va después de los hechos específicos y antes
  de los de proceso; sin ella compite normal.

Resultado en las 21 vacantes del 21 al 23: la primera viñeta de Nano Degree ya varía con la vacante
(panel admin en Angular 12, logro de 5 días a 1 en 4, offline first con SQLite 2, versión web 2,
envío al e-commerce 1) y el logro entra en 12 de 21. Pruebas: 507.

## 2026-12-23: dos CVs en inglés no se generaron («experience[0].context quedó en otro idioma»)

Causa: «Microservicios» es skill del perfil y por eso término protegido; la línea de descripción
de UffPay la trae, el traductor la pasó a «microservices» y el validador contó el término como
perdido. Ya pasaba con la sección de skills: los CVs en inglés del 15 al 17 llevan «Microservicios»
sin traducir. Arreglo: una sola tabla de skills en español → inglés (`_SKILL_PHRASES_EN` en
`locale_util.py`, con las 12 skills en español del perfil) que usan tanto la sección de skills como
el validador de traducciones. Prueba nueva en `test_cv_verification.py`. 508 pruebas.

Segunda vuelta del mismo día: al reenviar, Lumston falló por «Doña Tota» y «Tec de Monterrey»
(votaban como español y la traducción salía «mixta»). Arreglo: `clients` por empleo en el perfil
(Lumston, Grainchain), protegidos como las tecnologías. Al tercer envío los 2 CVs salieron. Restos
del mismo defecto cerrados con la misma tabla: «Microservicios» quedaba sin traducir en textos
traducidos (`localize_skill_terms` tras cada traducción) y la cobertura no reconocía «mentoring» o
«adaptability» como skills del perfil (`_alias_index` agrega el nombre en inglés). 510 pruebas.
Pendiente visto: `match_percent` 0 en los CVs nuevos (el modelo ya no lo devuelve; era solo referencia).

## 2026-12-24: el resumen solo nombra tecnologías que alguna viñeta respalda

Medido en 28 CVs del 21 al 23: 10 decían en el resumen Docker, Jest, GitHub Actions, PostgreSQL,
OpenAPI o NestJS sin una viñeta que lo mostrara. El prompt lo pedía; ahora lo hace el código
(`_summary_without_unbacked_tech`, tras la compuerta y la reposición): skills de categorías de
producto (lenguajes, frontend, backend, móvil, bases de datos, nube, devops, pruebas) que están en
el resumen y en ninguna viñeta, línea de descripción ni proyecto se quitan; una tecnología cuenta
como respaldada si otra la implica (TypeScript por Angular, Node.js por NestJS: la tabla `_IMPLIES`
del ranking). Conceptos (payments, Clean Architecture, liderazgo) no se tocan. Queda registrado en
`gate_fixed` con antes y después. `_drop_terms` ahora quita todas las apariciones y deja limpias
las listas (coma de Oxford, «and and», «with.», «testing with Jest and debugging with Sentry»,
oraciones que quedarían en una palabra). 513 pruebas.

## 2026-12-24: estar en el carril de la vacante ya no suma puntos en el ranking

El +2 por carril venía de cuando entraban los hechos de todos los carriles (el -3 a los ajenos era
lo que importaba); desde que los ajenos se filtran, el +2 solo premiaba estar en una lista. Y el
carril duplica la lista principal (Lumston 25 de 25, Monkey Cave 14 de 14, Nano Degree 12 de 12),
así que en la práctica iba a toda responsabilidad y a ningún logro. Medido en 90 vacantes guardadas:
cambiaba lo elegido en 40 de 368 empleos×vacante, y lo que metía era lo flojo del carril: plantillas
de correo sobre la seguridad con Cognito y mTLS o el KYC en Python (4 vacantes fullstack), la
certificación de Stripe sobre la cobertura de pruebas en un puesto de QA, las pantallas desde Figma
sobre el ciclo de vida de tarjetas, «versión web en Angular» sobre «5 días → 1 día» en Nano Degree.
Ahora el carril solo desempata (a igual puntaje va antes y conserva su id). Prueba nueva en
`test_fact_rank.py`. 514 pruebas.

## 2026-12-28: el «match» del historial lo calcula el código (cobertura en viñetas)

Desde el 22 dic todos los CVs decían «Match: 0 %»: el número venía de un ``match_score`` que
devolvía el modelo y el prompt medido ya no lo pide. El código ya calculaba por CV la cobertura de
las tecnologías pedidas: la total (la palabra está en el CV) da casi siempre 100 porque la sección
de skills lo trae todo; la de viñetas (una viñeta o proyecto la respalda) es la que varía, 21–100 %
en los CVs del 21 al 25 dic. Ahora ``match_percent`` es esa cobertura en viñetas (`coverage_match`
en `result_pack.py`), la UI la llama «Cobertura en viñetas» y el campo muerto ``match_score`` salió
del esquema del optimizer. Los 100 CVs guardados se recalcularon desde la cobertura que ya tenían
(93 cambiaron; respaldo en `.cache/generated_cvs.json.bak-20261228`). Mediana 60 %. 515 pruebas.

## 2026-12-28: el mejor logro con cifra de cada empleo va en segundo lugar; skills sin paréntesis

Una evaluación externa del CV «Desarrollador Full Stack con IA» (23 dic) señaló UffPay sin ninguna
cifra. Causa: un hecho con dos o tres tecnologías pedidas (6–9 puntos) le gana siempre a un logro
con una (3 + 4); los dos logros de UffPay quedaban en las posiciones 8 y 9 con presupuesto 5.
Medido en 31 CVs del 21 al 28 dic: el empleo actual sin cifra en 19, y 65 de 130 empleos sin cifra.
Ahora `_result_second` pone el mejor logro con cifra del empleo, como tarde, en segundo lugar (el
presupuesto mínimo es 2). Simulado en 90 vacantes: empleos con cifra 240 → 368 de 368; empleo
actual 55 → 90 de 90.

De la misma evaluación, en la sección de skills: «REST APIs (APIs REST)», «function calling (tool
calling)» y «AI agents (agentes de IA)» salían con el nombre del perfil más la grafía de la vacante;
ahora solo la grafía de la vacante (`_display_name`). «Redux» iba solo en «Gestión de estado» y
«Redux Toolkit» en Frontend: Redux Toolkit y Context API pasan a la fila de estado. Scrum, Agile,
SOLID y patrones viven en la fila «Arquitectura», que ahora se llama «Arquitectura y prácticas»
(«Architecture & practices»). 519 pruebas.

## 2026-12-28: skills sin evidencia, decididas por el usuario; el KYC pasa a logro con cifra

De las 25 tecnologías que las vacantes pedían y ninguna viñeta respaldaba (30 CVs desde el 21 dic),
todas estaban en el perfil: el modelo no coló ninguna. Las que sí tienen respaldo con otras palabras
(Unit Testing ↔ pruebas unitarias, observabilidad ↔ Crashlytics y CloudWatch, Sass ↔ SCSS, BD
vectoriales ↔ Pinecone) quedan para la tabla única de evidencia. Las 12 sin ningún hecho se
preguntaron una por una. Salen del perfil: GitHub Copilot (el usuario no lo usa), ChatGPT, Zapier.
Se quedan sin viñeta, por decisión del usuario: DynamoDB, GraphQL, GCP (Firebase es producto de
Google Cloud), machine learning. Hechos nuevos: MySQL y PHP en Nano Degree (sí modificó la API en
Laravel), SQL Server en Volaris Manifest (consultas y stored procedures), OpenSearch en Stebot
(conversaciones y búsquedas; Pinecone guarda el catálogo). El chatbot de Baker Tilly ya no dice
«entrenamiento en SageMaker»: embeddings con un modelo desplegado en SageMaker y el pipeline
completo hecho por él. El hecho «Eliminé falsos positivos del KYC» pasa a logro con cifra: 70 %
menos falsos positivos, ajustando el umbral de InsightFace y los casos de borde. Con eso UffPay
tiene tres logros con cifra y en la vacante «Full Stack con IA» el KYC va primero. 519 pruebas.

## 2026-12-28: hechos de IA profundizados con el usuario

Tres rondas de preguntas sobre los huecos que el propio perfil tenía anotados. Baker Tilly: los
embeddings del modelo en SageMaker se indexaban en Amazon OpenSearch (k-NN) y la respuesta la
redactaba un LLM vía Amazon Bedrock (modelo no recordado; sin cifras). Stebot: catálogo de 600
productos; el agente usaba GPT-3.5 Turbo, pero en el CV se deja «API de OpenAI» sin el modelo para no
envejecer el proyecto. UffPay: la comparación Gemini/OpenAI/Qwen para el OCR fue sobre un lote de
documentos reales etiquetados, solo para elegir el modelo, sin cifra que recuerde; con agentes de
Claude Code también revisa los PRs del equipo y corre varios en paralelo en ramas distintas.
Blackeagle es UffPay y su reconocimiento facial es el mismo KYC. Esquema válido, 519 pruebas.

## 2026-12-28: los hechos que más entran, reescritos como acción, cambio y cómo

Medido simulando la selección actual sobre las 90 vacantes guardadas: los 24 hechos que más entran.
Tres rondas con el usuario. Cambios: «Reduje los tiempos de desarrollo con entrega continua» (80 de
90 CVs, sin cifra en el texto) → 20 % en Volaris y Drizline con CodePipeline, medido con story
points y DORA; la carga de vuelos 10 s → 3 s ya dice cómo (paginación, lazy loading, menos llamadas,
OnPush, virtualización); el Tec de Monterrey con 3,000 usuarios en 3 campus; los límites AML como
requisito regulatorio (PLD); los errores de pago con el 25 % y la medición (Sentry, CloudWatch);
«Trabajé en una arquitectura de microservicios» → «Desarrollé y mantuve servicios…»; el sprint con
el 25 % y la causa; el carrusel 28 s → 2 s con su causa (MongoDB, paginación, imágenes); la
publicación en tiendas y las 5,000 descargas juntas en un logro; el inventario 5 días → 1 nombra la
app offline first y su stack. Se quitaron el genérico «Desarrollé aplicaciones web con React y
Next.js» (era solo Acolyte) y la responsabilidad de publicar duplicada. Corregido el texto corrupto
«TailwindHTML y CSS y CSS». El ajuste a la API en Laravel se fija como proceso: por nombrar Laravel,
PHP, MySQL y REST entraba en 47 de 90 vacantes sobre el panel admin (ahora 52). Sin cifra: escala
de Volaris; el backoffice lo usan 6 personas y se anota pero no va en la viñeta. 519 pruebas.

## 2026-12-28: hechos bilingües, el CV en inglés deja de traducir en el momento

Hasta hoy un CV en inglés mandaba al modelo los hechos en español y traducía después, con otra
llamada al modelo, la línea de descripción de cada empleo, las líneas de proyecto, las viñetas
repuestas tras la compuerta y lo que el modelo dejara en español; de ahí salían frases torpes y dos
generaciones habían fallado por «perder» términos protegidos al traducir. Ahora el perfil guarda en
`translations.en` la versión en inglés de cada texto que un CV puede mostrar (129: hechos
principales y de carril, logros con su «cómo», líneas de descripción y líneas de proyecto de los
cinco empleos visibles), redactadas una vez y revisables en el JSON. El prompt en inglés lleva los
hechos ya en inglés con el mismo id; la línea de descripción y la de proyecto salen del perfil; y el
traductor del pipeline responde desde esa tabla (tolera el punto final y la forma compuesta
«resultado mediante cómo») y solo llama al modelo para lo que no está. Comprobado sin API: cuatro
CVs en inglés (React Native, Angular, IA, Full Stack) construidos solo con reposición y sin ningún
texto sin resolver. `backend/scripts/hechos_en.py` genera `docs/hechos-en.md` con la tabla y lista lo
que falte; una prueba exige que no falte nada de lo visible, en ningún carril. De paso se arregló un
bug de la reescritura de ayer: con «25 %» (con espacio) el código que teje la cifra no la reconocía y
repetía «Reduje en 25% 25 %». 526 pruebas, esquema OK, tsc limpio.
