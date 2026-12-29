"""Selección de hechos por relevancia y presupuesto de viñetas por recencia (2026-12-14).

Lo que se medía antes en 281 CVs: 30 % de las tecnologías pedidas en viñetas, UffPay con «equipo
de 4 personas» + «25 %» + «8 s → 3 s» en cualquier vacante, y la mitad del CV en empleos de 2019–2022.
"""

from app.compact_master import profile_for_prompt
from app.llm.cv_bullets import _bullets_for_job
from app.llm.fact_rank import bullet_budgets, rank_job_facts
from app.title_policy import decide_title, lane_title

AI_VACANCY = (
    "Desarrollador IA Backend\n"
    "Desarrollo Backend relacionado a agentes e Inteligencia Artificial. Desarrollo e integración de APIs. "
    "Pruebas automatizadas. Deseable: Python (FastAPI), Node.js o similar, LLM, RAG, Docker, BD vectoriales."
)
REACT_VACANCY = "Senior Frontend Engineer (React)\nReact, Next.js, TypeScript, TailwindCSS, state management."


def _master() -> dict:
    uffpay = {
        "company": "UffPay", "current": True, "start_date": "2024-08", "positions": ["Full Stack Developer"],
        "technologies": ["NestJS", "Next.js", "Python", "FastAPI", "React Native", "AWS CDK"],
        "scope": {"team_size": 4, "highlights": ["Lideré de punta a punta el backoffice de operaciones"]},
        "responsibilities": [
            "Lideré de punta a punta el backoffice de operaciones (NestJS + TypeORM, Next.js)",
            "Automaticé la conciliación diaria con el procesador de tarjetas con un pipeline de S3 a SQS",
            "Eliminé falsos positivos en la verificación de identidad (KYC, Python/FastAPI) con coincidencia de nombres",
            "Uso Claude Code para diseño de sistemas y delego en agentes las tareas repetitivas y la automatización de pruebas",
        ],
        "achievements": [
            {"description": "Reduje los errores en los flujos de pago", "metric": {"value": 25, "unit": "percent"},
             "detail": {"action": "Validaciones, mejoras de UX y depuración de fallas en producción"}},
        ],
        "lane_variants": {
            "react_native": {"position": "Full Stack Developer (React Native)",
                             "responsibilities": ["Desarrollé módulos de la app móvil en React Native con Redux Toolkit"],
                             "technologies": ["React Native", "Redux Toolkit"]},
            "react": {"position": "Full Stack Developer (React / Node.js)",
                      "responsibilities": ["Desarrollé en Next.js 15 y React 19 módulos del backoffice con TailwindCSS"],
                      "technologies": ["Next.js", "React", "TailwindCSS"]},
            "ai": {"position": "Full Stack Developer (IA)",
                   "responsibilities": ["Mejoré el servicio de verificación de identidad en Python (InsightFace y OCR con Gemini)"],
                   "technologies": ["Python", "InsightFace", "Gemini"]},
        },
    }
    lumston = {
        "company": "Lumston", "start_date": "2023-05", "end_date": "2026-04", "positions": ["Senior Full Stack Developer"],
        "technologies": ["Angular", "React", "NestJS", "Amazon SageMaker"],
        "responsibilities": [
            "Fui el desarrollador frontend principal de Volaris Manifest (Angular 16) con formularios dinámicos",
            "Desarrollé un chatbot legal que consulta cientos de documentos vectorizados, con entrenamiento en Amazon SageMaker",
            "Desarrollé aplicaciones web con React y Next.js (SSR, routing, performance)",
        ],
        "achievements": [{"description": "Reduje el tiempo de carga de vuelos en Volaris Manifest de 10 s a 3 s",
                          "metric": {"value": 70, "unit": "percent"}, "detail": {"action": "Lazy loading y paginación"}}],
    }
    monkey = {
        "company": "Monkey Cave", "start_date": "2022-01", "end_date": "2023-05", "positions": ["Technical Leader"],
        "technologies": ["React Native", "Express.js", "MongoDB"],
        "responsibilities": ["Desarrollé la app Hoppi en React Native CLI con backend en Express.js y MongoDB",
                             "Definí la arquitectura, el stack y los estándares de desarrollo del equipo"],
    }
    deva = {
        "company": "Deva Software", "start_date": "2021-06", "end_date": "2022-01",
        "positions": ["Full Stack Developer (React Native, Node.js)"], "technologies": ["React Native", "Node.js"],
        "responsibilities": ["Desarrollé el módulo de navegación (navbar) con categorías y productos",
                             "Desarrollé módulos de API REST y pruebas unitarias en Node.js"],
    }
    return {
        "name": "Test", "years_experience": 7,
        "skill_inventory": ["Python", "FastAPI", "Node.js", "NestJS", "React", "Next.js", "TypeScript", "TailwindCSS",
                            "React Native", "Docker", "RAG", "LLM", "Inteligencia Artificial", "BD vectoriales", "Angular"],
        "experience": [uffpay, lumston, monkey, deva],
        "allowed_companies": ["UffPay", "Lumston", "Monkey Cave", "Deva Software"],
        "projects": [], "metrics": [],
    }


def test_ai_vacancy_puts_kyc_first_and_the_tool_fact_last():
    ranked = rank_job_facts(_master()["experience"][0], _master(), AI_VACANCY)
    top = [f.id for f in ranked[:3]]
    assert "uffpay.ai.r0" in top and "uffpay.r2" in top  # el KYC en Python/FastAPI, por los dos ids
    assert ranked[0].score > ranked[-1].score
    ids = [f.id for f in ranked]
    # «Uso Claude Code…» es un hecho de proceso: va al final aunque la vacante hable de agentes;
    # la cifra de pagos (resultado) va en segundo lugar, detrás del KYC (desde el 28 dic: antes
    # quedaba fuera del presupuesto y el empleo actual salía sin cifra en 19 de 31 CVs).
    assert ids[0] == "uffpay.ai.r0" and ids[1] == "uffpay.a0"
    assert ids[-1] == "uffpay.r3" and ranked[-1].strength == "process"
    assert not any(i.startswith("uffpay.react_native.") or i.startswith("uffpay.react.") for i in ids)


def test_react_vacancy_prefers_the_react_lane_and_drops_the_ai_lane():
    ids = [f.id for f in rank_job_facts(_master()["experience"][0], _master(), REACT_VACANCY)]
    assert ids[0] == "uffpay.react.r0"
    assert "uffpay.ai.r0" not in ids


def test_budgets_follow_recency_and_old_jobs_get_two_bullets():
    assert bullet_budgets(_master(), AI_VACANCY) == {"uffpay": 5, "lumston": 4, "monkey cave": 3, "deva software": 2}


def test_prompt_sends_exactly_budget_ranked_facts_and_no_team_size():
    profile = profile_for_prompt(_master(), AI_VACANCY)
    uff = next(j for j in profile["experience"] if j["company"] == "UffPay")
    assert uff["bullets_required"] == 5 and "team_size" not in uff
    assert "lane_variants" not in uff and "scope" not in uff and "metrics" not in profile
    ids = [f["id"] if isinstance(f, dict) else f.split("]")[0][1:] for f in uff["facts"]]
    assert "uffpay.ai.r0" in ids[:2]
    assert len(uff["facts"]) == 5  # ni uno más: el modelo no elige, solo redacta
    metric = next(f for f in uff["facts"] if isinstance(f, dict) and f["id"] == "uffpay.a0")
    assert metric["metric"] == "25%" and metric["how"].startswith("Validaciones")
    deva = next(j for j in profile["experience"] if j["company"] == "Deva Software")
    assert deva["bullets_required"] == 2
    assert deva["facts"][0].startswith("[deva_software.r1] ")  # la API REST con Node.js primero, luego el navbar; una línea por hecho


def test_lane_fact_duplicated_in_main_list_enters_once():
    lumston = {
        "company": "Lumston", "technologies": [], "positions": ["Dev"],
        "responsibilities": ["Desarrollé un chatbot legal que consulta cientos de documentos vectorizados"],
        "lane_variants": {"ai": {"responsibilities": ["Desarrollé un chatbot legal que consulta cientos de documentos vectorizados"]}},
    }
    ids = [f.id for f in rank_job_facts(lumston, _master(), AI_VACANCY)]
    assert ids == ["lumston.ai.r0"]


def test_filler_follows_relevance_and_budget():
    master = _master()
    bullets = _bullets_for_job(master["experience"][0], [], AI_VACANCY, "Full Stack Developer", "es",
                               master=master, budget=3)
    assert len(bullets) == 3
    assert any("verificación de identidad" in b for b in bullets)
    assert not any("Claude Code" in b for b in bullets)  # la herramienta no entra mientras haya hechos de entrega
    two = _bullets_for_job(master["experience"][3], [], AI_VACANCY, "Full Stack Developer", "es", master=master, budget=2)
    assert len(two) == 2 and "API REST" in two[0]


def test_mid_level_is_dropped_from_a_copied_title_and_lane_title_stays_senior():
    decision = decide_title("Mid Fullstack Developer (React+Node)", _master())
    assert decision.title == "Fullstack Developer (React+Node)"
    assert any("Mid" in c for c in decision.changes)
    assert lane_title("Mid Frontend Developer", "React, TypeScript")[1] == "Senior Frontend Engineer"
    assert lane_title("Desarrollador Frontend Semi Senior", "React")[1].startswith("Ingeniero Frontend Semi Senior")


def test_team_size_or_leadership_without_a_fact_is_rejected():
    from app.llm.cv_claims import _scope_problem

    uff = {"company": "UffPay", "responsibilities": ["Lideré de punta a punta el backoffice de operaciones"],
           "scope": {"team_size": 4, "highlights": []}}
    assert "equipo de 4" in _scope_problem("Led a 4-person team building the operations backoffice with NestJS.", uff)
    assert _scope_problem("Led the operations backoffice end to end with NestJS.", uff) == ""
    assert "liderazgo" in _scope_problem("Led a team building the backoffice.", {"company": "X", "responsibilities": ["Construí el backoffice"]})
    monkey = {"company": "Monkey Cave", "responsibilities": ["Lideré técnicamente al equipo de 5 personas"]}
    assert _scope_problem("Led a 5-person team: architecture, sprints and code reviews.", monkey) == ""
    assert "equipo de 6-8" in _scope_problem("Built, in a 6–8-person team, a task platform.", {"company": "L", "responsibilities": ["Construí la plataforma"]})
    nano = {"company": "Nano Degree", "responsibilities": ["Desarrollé la app en un equipo de 2 a 3 desarrolladores"]}
    assert _scope_problem("Built the Saldo HVAC app in a 2–3 developer team with Ionic.", nano) == ""


def test_a_fact_shared_by_two_jobs_goes_only_to_the_most_recent():
    master = _master()
    uff = next(j for j in master["experience"] if j["company"] == "UffPay")
    lum = next(j for j in master["experience"] if j["company"] == "Lumston")
    shared = "Construí las pantallas a partir de diseños de Figma, con estilos responsive y componentes reutilizables"
    uff["responsibilities"].insert(0, shared)
    lum["responsibilities"].insert(0, shared)
    profile = profile_for_prompt(master, "Buscamos Frontend con Figma, pantallas responsive y componentes reutilizables")
    texts = {j["company"]: [f if isinstance(f, str) else f.get("result", "") for f in j["facts"]] for j in profile["experience"]}
    assert any("Figma" in f for f in texts["UffPay"])
    assert not any("Figma" in f for f in texts["Lumston"])  # el mismo hecho no va dos veces en el CV
    assert len(texts["Lumston"]) == profile["experience"][1]["bullets_required"]  # y el empleo no queda corto


def test_fill_skips_facts_already_used_by_a_more_recent_job():
    from app.llm.cv_bullets import _bullets_for_job

    master = _master()
    lum = next(j for j in master["experience"] if j["company"] == "Lumston")
    shared = "Construí las pantallas a partir de diseños de Figma, con estilos responsive y componentes reutilizables"
    lum["responsibilities"].insert(0, shared)
    taken = ["Construí las pantallas a partir de diseños de Figma, con estilos responsive y componentes reutilizables."]
    out = _bullets_for_job(lum, [], "Frontend con Figma y pantallas responsive", "Frontend", "es", master=master, budget=2, taken=taken)
    assert len(out) == 2 and not any("Figma" in b for b in out)
    assert len(taken) == 3  # las dos elegidas se suman a lo ya tomado


# --- Tipo de hecho: resultado, entrega o proceso (2026-12-22) ---------------------------------------

BACKEND_VACANCY = (
    "Senior Backend Engineer\n"
    "NestJS, Node.js, PostgreSQL. Documentación de APIs con Postman y Swagger. Pruebas automatizadas."
)


def _job_with_tool():
    return {
        "company": "UffPay", "current": True, "start_date": "2024-08", "positions": ["Backend Developer"],
        "technologies": ["NestJS", "PostgreSQL", "Postman"],
        "responsibilities": [
            "Probé y documenté las APIs REST con colecciones de Postman por ambiente",
            "Automaticé la conciliación diaria con el procesador de tarjetas con un pipeline de S3 a SQS en NestJS",
            "Diseñé el modelo de datos de contabilidad y tarjetas con 26 migraciones en PostgreSQL",
        ],
        "achievements": [],
    }


def _tool_master():
    master = _master()
    master["skill_inventory"] += ["Postman", "PostgreSQL", "Claude Code", "Swagger"]
    master["experience"][0] = _job_with_tool()
    return master


def test_a_tool_fact_goes_last_even_when_the_vacancy_asks_for_the_tool():
    ranked = rank_job_facts(_job_with_tool(), _tool_master(), BACKEND_VACANCY)
    assert ranked[-1].id == "uffpay.r0" and ranked[-1].strength == "process"
    assert "Postman" in ranked[-1].hits  # la vacante lo pide, y aun así no desplaza a la conciliación
    assert {f.strength for f in ranked[:-1]} == {"delivery"}


def test_a_tool_fact_competes_when_the_role_itself_is_about_it():
    master = _tool_master()
    job = master["experience"][0]
    job["responsibilities"].append("Uso Claude Code para diseño de sistemas y delego en agentes las tareas repetitivas")
    vacancy = "AI-Native Developer (Claude Code)\nBuscamos quien construya con Claude Code y agentes a diario. NestJS."
    ids = [f.id for f in rank_job_facts(job, master, vacancy)]
    assert ids[0] == "uffpay.r3"  # la herramienta está en el título: es el trabajo, no un accesorio
    assert ids[-1] == "uffpay.r0"  # Postman sigue siendo accesorio


def test_a_result_with_a_metric_outranks_a_generic_delivery_with_the_same_hits():
    job = _job_with_tool()
    job["responsibilities"] = ["Desarrollé la API de pagos en NestJS con PostgreSQL"]
    job["achievements"] = [{"description": "Reduje de 8 s a 3 s la carga de pagos en NestJS con índices en PostgreSQL",
                            "metric": {"value": 62, "unit": "percent"}, "detail": {"action": "Índices y paginación"}}]
    ranked = rank_job_facts(job, _tool_master(), BACKEND_VACANCY)
    assert ranked[0].id == "uffpay.a0" and ranked[0].strength == "result"
    assert ranked[0].score - ranked[1].score >= 2.0


def test_the_profile_can_fix_the_kind_of_a_fact():
    job = _job_with_tool()
    job["fact_kinds"] = {job["responsibilities"][2]: "process"}  # el usuario decide que las migraciones son rutina
    ranked = rank_job_facts(job, _tool_master(), BACKEND_VACANCY)
    assert [f.id for f in ranked][-2:] == ["uffpay.r2", "uffpay.r0"] or [f.id for f in ranked][-2:] == ["uffpay.r0", "uffpay.r2"]
    assert next(f for f in ranked if f.id == "uffpay.r2").strength == "process"


def test_the_gate_refills_a_job_that_lost_a_bullet():
    from app.llm.cv_bullets import refill_job

    master = _tool_master()
    job = master["experience"][0]
    kept = ["Automaticé la conciliación diaria con el procesador de tarjetas con un pipeline de S3 a SQS en NestJS."]
    new = refill_job(job, kept, 2, BACKEND_VACANCY, "Backend Developer", "es", master, elsewhere=[])
    assert len(new) == 1 and "26 migraciones" in new[0]  # el siguiente de entrega, no el de Postman
    # Lo que ya está en otro empleo del CV no se repite.
    none = refill_job(job, kept, 2, BACKEND_VACANCY, "Backend Developer", "es", master,
                      elsewhere=["Diseñé el modelo de datos de contabilidad y tarjetas con 26 migraciones en PostgreSQL."])
    assert none == ["Probé y documenté las APIs REST con colecciones de Postman por ambiente."]


# --- Línea de descripción del empleo y hechos «overview» (2026-12-23) ------------------------------


def test_the_job_description_fact_leaves_the_bullets_when_the_job_has_a_context_line():
    job = _job_with_tool()
    job["responsibilities"].insert(0, "Diseñé, desarrollé y desplegué la app móvil de pagos (NestJS, PostgreSQL, React Native, TypeScript)")
    job["fact_kinds"] = {job["responsibilities"][0]: "overview"}
    without = [f.id for f in rank_job_facts(job, _tool_master(), BACKEND_VACANCY)]
    assert without[0] == "uffpay.r0"  # sin línea de descripción, el hecho que describe el puesto compite (nombra 4 tecnologías)
    job["cv_context"] = "Fintech de pagos: app móvil y backoffice en NestJS."
    ranked = rank_job_facts(job, _tool_master(), BACKEND_VACANCY)
    ids = [f.id for f in ranked]
    assert ids[0] != "uffpay.r0" and ids.index("uffpay.r0") > ids.index("uffpay.r3")  # después de las entregas…
    assert ids[-1] == "uffpay.r1"  # …y antes que Postman (proceso)
    assert next(f for f in ranked if f.id == "uffpay.r0").strength == "overview"


def test_a_fact_that_restates_the_context_line_is_inferred_as_overview():
    job = _job_with_tool()
    job["cv_context"] = "Automaticé la conciliación diaria con el procesador de tarjetas con un pipeline de S3 a SQS"
    ranked = rank_job_facts(job, _tool_master(), BACKEND_VACANCY)
    assert next(f for f in ranked if f.id == "uffpay.r1").strength == "overview"


def test_the_cv_shows_the_context_line_under_the_role_and_translates_it():
    from app.llm.cv_builder import _build_cv
    from app.models import CvDocument

    master = _tool_master()
    master["experience"][0]["cv_context"] = "Fintech de billetera y tarjetas: backoffice de operaciones y app móvil"
    data = {"target_role": "Backend Developer", "summary": "Backend developer con NestJS.", "experience": []}
    cv, _report = _build_cv(data, CvDocument(id="b", name="x", email=""), master, "es", BACKEND_VACANCY)
    uff = next(j for j in cv.experience if j.company == "UffPay")
    assert uff.context == "Fintech de billetera y tarjetas: backoffice de operaciones y app móvil."
    assert not any("Fintech de billetera" in b for b in uff.bullets)  # es contexto, no viñeta

    def translator(texts, locale):
        return ["Card and wallet fintech: operations back office and mobile app." if "Fintech" in t else t for t in texts]

    cv_en, _ = _build_cv(data, CvDocument(id="b", name="x", email=""), master, "en", BACKEND_VACANCY, translator)
    uff_en = next(j for j in cv_en.experience if j.company == "UffPay")
    assert uff_en.context.startswith("Card and wallet fintech")


# --- Resumen: solo tecnologías que alguna viñeta respalda (2026-12-24) ------------------------------


def test_the_summary_drops_a_tech_no_bullet_backs_and_keeps_the_rest():
    from app.llm.cv_builder import _summary_without_unbacked_tech
    from app.models import CvDocument, ExperienceItem

    master = {**_tool_master(), "skills": {"backend": ["NestJS"], "databases": ["PostgreSQL"], "devops": ["Docker"], "testing": ["Jest"], "payments": ["payments"]}}
    cv = CvDocument(
        id="s", name="x", email="",
        summary="Backend developer con NestJS, PostgreSQL y Docker. Pruebas con Jest. Foco en payments.",
        experience=[ExperienceItem(company="UffPay", role="Backend", period="", context="Fintech de pagos.",
                                   bullets=["Modelé la base en PostgreSQL con 26 migraciones.", "Construí la API en NestJS."])],
    )
    out, fixed = _summary_without_unbacked_tech(cv, master)
    assert out.summary == "Backend developer con NestJS y PostgreSQL. Foco en payments."
    assert fixed[0]["part"] == "summary" and "Docker" in fixed[0]["action"] and "Jest" in fixed[0]["action"]
    assert "payments" not in fixed[0]["action"]  # concepto, no producto: se queda


def test_the_summary_keeps_a_tech_the_context_line_or_a_project_backs():
    from app.llm.cv_builder import _summary_without_unbacked_tech
    from app.models import CvDocument, ExperienceItem

    master = {**_tool_master(), "skills": {"cloud": ["AWS"], "backend": ["NestJS"]}}
    cv = CvDocument(
        id="s", name="x", email="", summary="Backend con NestJS y microservicios en AWS.",
        experience=[ExperienceItem(company="UffPay", role="Backend", period="", context="Fintech: microservicios en AWS.",
                                   bullets=["Construí la API en NestJS."])],
    )
    out, fixed = _summary_without_unbacked_tech(cv, master)
    assert out.summary == cv.summary and fixed == []


def test_dropping_a_term_leaves_no_oxford_comma_double_conjunction_or_dangling_preposition():
    from app.llm.cv_claims import _drop_terms

    assert _drop_terms("Focused on Angular, Python, and AWS Lambda.", ["Python"])[0] == "Focused on Angular and AWS Lambda."
    assert _drop_terms("Implemented APIs, clean architecture, and scalable flows with Docker.", ["Docker"])[0] == (
        "Implemented APIs, clean architecture, and scalable flows."  # la coma de Oxford de una lista de 3 se queda
    )
    assert _drop_terms("Reduced load time, while testing with Jest and debugging with Sentry.", ["Jest"])[0] == (
        "Reduced load time, while debugging with Sentry."
    )
    assert _drop_terms("Skills: React. Pruebas con Jest. Foco en pagos.", ["Jest"])[0] == "Skills: React. Foco en pagos."
    assert _drop_terms("Integrated Figma designs, REST APIs, and responsive UI patterns.", ["REST APIs"])[0] == (
        "Integrated Figma designs and responsive UI patterns."
    )
    assert _drop_terms("Construí flujos con APIs, Docker, CI/CD y OpenAPI.", ["Docker", "OpenAPI"])[0] == "Construí flujos con APIs y CI/CD."


def test_being_in_the_lane_adds_no_points_so_a_result_beats_a_lane_responsibility():
    """Nano Degree: las 12 responsabilidades están en el carril angular y el logro con cifra no. Con el
    +2 por carril (hasta el 24 dic) «Desarrollé la versión web en Angular» le ganaba a «5 días → 1 día»
    en una vacante Angular; el carril solo desempata."""
    vacancy = "Desarrollador Angular\nAngular, TypeScript, Firebase, inventarios."
    web = "Desarrollé después la versión web de la app en Angular y la desplegué en Firebase Hosting"
    job = {
        "company": "Nano Degree", "technologies": ["Angular", "Ionic", "Firebase"], "positions": ["Dev"],
        "responsibilities": [web],
        "lane_variants": {"angular": {"responsibilities": [web]}},
        "achievements": [{"description": "Reduje el tiempo de inventario de 5 días a 1 día con la app Saldo HVAC en Angular",
                          "metric": {"value": 80, "unit": "percent"}, "detail": {"action": "Inventario por cámara"}}],
    }
    ranked = rank_job_facts(job, _master(), vacancy, "angular")
    assert [f.id for f in ranked] == ["nano_degree.a0", "nano_degree.angular.r0"]
    assert ranked[1].kind == "lane"
    as_main = rank_job_facts({**job, "lane_variants": {}}, _master(), vacancy, "angular")
    assert ranked[1].score == next(f.score for f in as_main if f.id == "nano_degree.r0")  # el carril no suma puntos


def test_the_best_result_goes_second_even_when_tech_rich_facts_outscore_it():
    job = {
        "company": "UffPay", "technologies": ["NestJS", "Next.js", "PostgreSQL", "Docker"], "positions": ["Dev"],
        "responsibilities": [
            "Lideré el backoffice de operaciones en NestJS y Next.js con PostgreSQL",
            "Diseñé el modelo de datos con 26 migraciones en PostgreSQL y lo desplegué con Docker",
            "Configuré pipelines de Docker y GitHub Actions para NestJS",
        ],
        "achievements": [{"description": "Reduje los errores en los flujos de pago", "metric": {"value": 25, "unit": "percent"},
                          "detail": {"action": "Validaciones y depuración en producción"}}],
    }
    vacancy = "Backend Developer\nNestJS, Next.js, PostgreSQL, Docker, GitHub Actions."
    ids = [f.id for f in rank_job_facts(job, _master(), vacancy)]
    assert ids[1] == "uffpay.a0" and ids[0] != "uffpay.a0"  # el más relevante primero, la cifra segunda


def test_a_job_without_results_keeps_its_order():
    job = {"company": "Acme", "technologies": ["React"], "positions": ["Dev"],
           "responsibilities": ["Desarrollé el frontend en React con hooks", "Construí el backend en Node.js y Express"]}
    ids = [f.id for f in rank_job_facts(job, _master(), REACT_VACANCY)]
    assert ids == ["acme.r0", "acme.r1"]
