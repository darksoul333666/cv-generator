"""El modelo solo ve los empleos que salen en el CV: no puede citar uno que el CV esconde."""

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
    assert [m["company"] for m in profile["metrics"]] == ["UffPay"]


def test_lane_job_shows_in_its_lane():
    profile = profile_for_prompt(_master(), ANGULAR)
    assert "Grainchain Inc" in [job["company"] for job in profile["experience"]]


def test_stale_job_shows_when_vacancy_asks_for_its_stack():
    visible = visible_companies(_master(), "Delphi Developer\nDelphi legacy.", vacancy_lane_for("Delphi Developer"))
    assert "viejo sa" in visible


def test_without_vacancy_prompt_keeps_every_job():
    assert len(profile_for_prompt(_master())["experience"]) == 3
