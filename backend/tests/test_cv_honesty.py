"""El CV solo dice lo que el perfil respalda: skills, resumen, métricas e idioma."""

from app.language_guard import translation_problem
from app.llm.cv_claims import _drop_terms, _strip_equivalence, repeated_before_after
from app.skill_stack import missing_vacancy_skills


def _master(*skills):
    return {"skills": {"backend": list(skills)}, "skill_inventory": list(skills)}


def test_missing_skills_detects_unbacked_terms():
    master = _master("AWS Lambda", "AWS S3", "OAuth2", "Next.js", "PostgreSQL")
    missing = missing_vacancy_skills(master, ["Power BI", "AWS", "OAuth 2.0", "OAuth", "Next.js", "Vitest"])
    assert missing == ["Power BI", "Vitest"]  # «AWS» paraguas y «OAuth 2.0» sí están


def test_drop_terms_keeps_the_list_readable():
    assert _drop_terms("Backend engineer with Node.js, NestJS and .NET.", [".NET"]) == (
        "Backend engineer with Node.js and NestJS.",
        [".NET"],
    )
    assert _drop_terms("Ingeniero con React, Power BI, Node.js y AWS.", ["Power BI"])[0] == (
        "Ingeniero con React, Node.js y AWS."
    )
    assert _drop_terms("React (Vitest) developer.", ["Vitest"])[0] == "React developer."
    text = "7+ years building web apps. Experience in Kubernetes at scale. Reduced load from 8 s to 3 s."
    assert _drop_terms(text, ["Kubernetes"])[0] == "7+ years building web apps. Reduced load from 8 s to 3 s."
    assert _drop_terms("Built apps with React.", ["Vue"]) == ("Built apps with React.", [])
    assert _drop_terms("Despliegues en AWS/Azure y GCP.", ["Azure"])[0] == "Despliegues en AWS y GCP."


def test_strip_equivalence_notes():
    assert _strip_equivalence("Engineer with React, NestJS-equivalents and Docker.")[0] == (
        "Engineer with React, NestJS and Docker."
    )
    assert _strip_equivalence("Strong in NestJS (Spring equivalent) and React.")[0] == "Strong in NestJS and React."
    assert _strip_equivalence("Trabajo con Java o equivalente.")[0] == "Trabajo con Java."
    assert _strip_equivalence("Built a style guide.") == ("Built a style guide.", False)
    assert _strip_equivalence(
        "Strong in NestJS and backend APIs, with experience equivalent to Go for backend services. Led X."
    )[0] == "Strong in NestJS and backend APIs. Led X."


def test_same_before_after_in_two_jobs_is_reported():
    jobs = [
        ("UffPay", ["Reduced load from 8 s to 3 s with caching"]),
        ("Grainchain", ["Cut table load from 8 s to 3 s"]),
        ("Lumston", ["Reduje la carga de 10 s a 3 s"]),
    ]
    assert repeated_before_after(jobs) == [("8 s → 3 s", ["UffPay", "Grainchain"])]


def test_translated_generic_terms_are_accepted():
    source = "Developed the React Native mobile app for payments, transfers and top-ups."
    good = "Desarrollé la app móvil en React Native para pagos, transferencias y recargas."
    assert translation_problem(source, good, "es", ["React Native", "payments"]) is None
    dropped = "Desarrollé la app móvil para pagos, transferencias y recargas."
    assert translation_problem(source, dropped, "es", ["React Native", "payments"]).startswith("terms_missing")


def test_confirmed_distinct_metric_is_not_reported():
    from app.llm.cv_builder import _confirmed_distinct

    master = {"experience": [{"achievements": [
        {"detail": {"before": {"value": 8, "unit": "s"}, "after": {"value": 3, "unit": "s"}, "distinct": True}},
        {"detail": {"before": {"value": 10, "unit": "s"}, "after": {"value": 3, "unit": "s"}}},
    ]}]}
    assert _confirmed_distinct(master) == {"8 s → 3 s"}


def test_stack_has_ai_and_databases_rows():
    from app.skill_stack import _guess_overlay_row, _spelling_key, build_stack_from_master

    master = {"skills": {
        "backend": ["Node.js", "FastAPI"],
        "databases": ["PostgreSQL", "Pinecone", "Experiencia SQL"],
        "cloud": ["AWS Lambda", "Amazon SageMaker"],
        "ai": ["Claude Code", "AI", "LLM", "OpenAI", "LangChain", "RAG"],
    }}
    stack = build_stack_from_master(master, "Desarrollador de IA con bases de datos")
    assert stack.ai.split(", ")[:4] == ["OpenAI", "LangChain", "RAG", "Pinecone"]
    assert "Amazon SageMaker" in stack.ai and "Claude Code" in stack.ai
    assert "AI" not in stack.ai.split(", ") and "LLM" not in stack.ai.split(", ")  # etiquetas genéricas fuera
    assert stack.databases == "PostgreSQL"  # sin Pinecone (va en IA) ni «Experiencia SQL»
    assert "PostgreSQL" not in stack.backend and "SageMaker" not in stack.cloud
    assert _guess_overlay_row("LlamaIndex") == "ai" and _guess_overlay_row("MySQL") == "databases"
    assert _spelling_key("JavaScript ES6+") == _spelling_key("JavaScript (ES6+)")


def test_spanish_zar_verbs_are_spelled_right():
    from app.locale_util import polish_spanish_wording

    assert polish_spanish_wording("Automatizé la conciliación y optimizé tablas.") == (
        "Automaticé la conciliación y optimicé tablas."
    )


def test_generic_ai_label_from_the_vacancy_stays_out_of_the_stack():
    from app.skill_stack import build_stack_from_master

    master = {"skills": {"ai": ["OpenAI"]}}
    stack = build_stack_from_master(master, "Inteligencia Artificial", overlay=["Inteligencia Artificial", "LlamaIndex"])
    assert "Inteligencia Artificial" not in stack.ai and "OpenAI" in stack.ai


def test_ai_row_keeps_rag_when_vacancy_names_coding_assistants():
    from app.skill_stack import build_stack_from_master

    master = {"skills": {"ai": ["OpenAI", "LangChain", "RAG", "embeddings", "Claude Code", "GitHub Copilot"],
                         "databases": ["Pinecone"]}}
    stack = build_stack_from_master(master, "Uso de GitHub Copilot, Claude Code y OpenAI Codex")
    for name in ("RAG", "embeddings", "Pinecone", "LangChain"):
        assert name in stack.ai


def test_personal_ai_project_shows_when_vacancy_values_it():
    from app.llm.cv_projects import _freelance_projects

    master = {"projects": [
        {"name": "CV Generator", "engagement": "personal", "cv_line": "Plataforma propia de IA.",
         "technologies": ["Python", "FastAPI", "OpenAI"], "relevant_when": ["Claude Code", "agentes de IA"]},
        {"name": "Interno", "engagement": "employment", "cv_line": "x", "technologies": ["OpenAI", "Claude Code"]},
    ]}
    shown = _freelance_projects(master, "Desarrolla agentes de IA con Claude Code o GitHub Copilot")
    assert [p.name for p in shown] == ["CV Generator"]  # los proyectos de un empleo no salen aquí
    assert _freelance_projects(master, "Senior Angular developer") == []
