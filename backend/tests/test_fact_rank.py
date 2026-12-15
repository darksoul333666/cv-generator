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


def test_ai_vacancy_puts_kyc_and_agents_first_not_payments_metric():
    ranked = rank_job_facts(_master()["experience"][0], _master(), AI_VACANCY)
    top = [f.id for f in ranked[:3]]
    assert "uffpay.ai.r0" in top and "uffpay.r2" in top  # KYC en Python/FastAPI y agentes con Claude Code
    assert ranked[0].score > ranked[-1].score
    ids = [f.id for f in ranked]
    assert ids.index("uffpay.a0") > ids.index("uffpay.r3")  # la cifra de pagos ya no va primero
    assert not any(i.startswith("uffpay.react_native.") or i.startswith("uffpay.react.") for i in ids)


def test_react_vacancy_prefers_the_react_lane_and_drops_the_ai_lane():
    ids = [f.id for f in rank_job_facts(_master()["experience"][0], _master(), REACT_VACANCY)]
    assert ids[0] == "uffpay.react.r0"
    assert "uffpay.ai.r0" not in ids


def test_budgets_follow_recency_and_old_jobs_get_one_bullet():
    assert bullet_budgets(_master(), AI_VACANCY) == {"uffpay": 5, "lumston": 4, "monkey cave": 3, "deva software": 1}


def test_prompt_sends_only_ranked_facts_with_budget_and_team_size():
    profile = profile_for_prompt(_master(), AI_VACANCY)
    uff = next(j for j in profile["experience"] if j["company"] == "UffPay")
    assert uff["bullets_required"] == 5 and uff["team_size"] == 4
    assert "lane_variants" not in uff and "scope" not in uff and "metrics" not in profile
    assert [f["id"] for f in uff["facts"]][:2] == ["uffpay.ai.r0", "uffpay.r2"] or "uffpay.ai.r0" in [f["id"] for f in uff["facts"][:2]]
    assert len(uff["facts"]) <= 7
    metric = next(f for f in uff["facts"] if f["id"] == "uffpay.a0")
    assert metric["metric"] == "25%" and metric["how"].startswith("Validaciones")
    deva = next(j for j in profile["experience"] if j["company"] == "Deva Software")
    assert deva["bullets_required"] == 1
    assert deva["facts"][0]["id"] == "deva_software.r1"  # la API REST con Node.js, no el navbar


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
    assert not any("flujos de pago" in b for b in bullets)
    one = _bullets_for_job(master["experience"][3], [], AI_VACANCY, "Full Stack Developer", "es", master=master, budget=1)
    assert len(one) == 1 and "API REST" in one[0]


def test_mid_level_is_dropped_from_a_copied_title_and_lane_title_stays_senior():
    decision = decide_title("Mid Fullstack Developer (React+Node)", _master())
    assert decision.title == "Fullstack Developer (React+Node)"
    assert any("Mid" in c for c in decision.changes)
    assert lane_title("Mid Frontend Developer", "React, TypeScript")[1] == "Senior Frontend Engineer"
    assert lane_title("Desarrollador Frontend Semi Senior", "React")[1].startswith("Ingeniero Frontend Semi Senior")
