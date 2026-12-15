"""El modelo solo ve los empleos que salen en el CV: no puede citar uno que el CV esconde."""

import json

from app.compact_master import profile_for_prompt
from app.llm.cv_facts import vacancy_lane_for, visible_companies


def _master() -> dict:
    return {
        "experience": [
            {"company": "UffPay", "current": True, "start_date": "2024-08", "technologies": ["NestJS"]},
            {
                "company": "Grainchain Inc",
                "start_date": "2022-01",
                "end_date": "2023-01",
                "show_only_for_lanes": ["angular"],
                "technologies": ["Angular"],
            },
            {"company": "Viejo SA", "start_date": "2010-01", "end_date": "2012-01", "technologies": ["Delphi"]},
        ],
        "metrics": [
            {"description": "8 s → 3 s", "company": "Grainchain Inc", "value": 62},
            {"description": "10 s → 3 s", "company": "UffPay", "value": 70},
        ],
    }


REACT = "Senior React Developer\nBuscamos experiencia en React y TypeScript."
ANGULAR = "Senior Angular Developer\nBuscamos experiencia en Angular y RxJS."


def test_prompt_hides_lane_only_and_stale_jobs():
    profile = profile_for_prompt(_master(), REACT)
    assert [job["company"] for job in profile["experience"]] == ["UffPay"]
    # Con vacante no va el bloque de métricas aparte: cada cifra viaja dentro de su hecho.
    assert "metrics" not in profile
    assert "Grainchain" not in json.dumps(profile)


def test_lane_job_shows_in_its_lane():
    profile = profile_for_prompt(_master(), ANGULAR)
    assert "Grainchain Inc" in [job["company"] for job in profile["experience"]]


def test_stale_job_shows_when_vacancy_asks_for_its_stack():
    visible = visible_companies(_master(), "Delphi Developer\nDelphi legacy.", vacancy_lane_for("Delphi Developer"))
    assert "viejo sa" in visible


def test_without_vacancy_prompt_keeps_every_job():
    assert len(profile_for_prompt(_master())["experience"]) == 3


# --- qué empleo cuenta como relacionado (3 viñetas en vez de 2) ----------------------------


def test_framework_implies_its_platform():
    from app.llm.cv_facts import _matches_vacancy

    job = {"technologies": ["Express.js", "MongoDB"], "positions": ["Technical Leader"]}
    assert _matches_vacancy(job, "Desarrollador Backend\nDeseable: Node.js o similar")
    assert not _matches_vacancy(job, "Desarrollador Angular\nAngular 16, RxJS")


def test_job_with_work_in_the_vacancy_lane_matches():
    from app.llm.cv_facts import _matches_vacancy

    job = {"technologies": ["Amazon SageMaker"], "positions": ["Senior Full Stack Developer"],
           "lane_variants": {"ai": {"responsibilities": ["chatbot con documentos vectorizados"]}}}
    vacancy = ("Desarrollador IA BackEnd\nDesarrollo Backend, relacionados a iniciativas de agentes e "
               "Inteligencia Artificial.\nDesarrollo de agentes y plataformas agenticas\nDeseable: LLM, RAG, BD vectoriales")
    assert _matches_vacancy(job, vacancy)
    assert not _matches_vacancy({**job, "lane_variants": {"angular": {}}}, vacancy)


# --- título real de la vacante ---------------------------------------------------------------


def test_button_label_is_not_the_vacancy_title():
    from app.llm.cv_facts import vacancy_heading, vacancy_lane_for
    from app.vacancy_clean import parse_pasted_vacancy

    raw = ("Mostrar los detalles\n\nRole: Software Engineer (Human Data Platforms)\n\nLocation: Remote\n\n"
           "Ship backend, frontend, and data-pipeline features across Python, FastAPI, React, Next.js, and TypeScript.\n"
           "Hands-on Python with FastAPI and React experience. Comfort with APIs and SQL.")
    text = parse_pasted_vacancy(raw)["text"]
    assert vacancy_heading(text) == "Software Engineer (Human Data Platforms)"
    assert vacancy_lane_for(text) == "fullstack"  # pide React y backend: no es «Frontend Engineer (React)»


def test_intro_sentence_is_not_a_title():
    from app.llm.cv_facts import vacancy_heading

    assert vacancy_heading("Before you apply, please get familiar with Luxoft:\nProject Description") == ""
