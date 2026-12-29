"""El titular del CV: el de la vacante si tu experiencia lo respalda; si no, el de tu carril."""


import pytest

from app.title_policy import clean_title, cv_title, decide_title

MASTER = {
    "experience": [
        {"domain": ["fintech", "payments"], "technologies": ["React", "Angular", "Node.js", "NestJS", "React Native",
                                                            "Python", "FastAPI", "AWS", "OpenAI", "TypeScript"]},
    ],
    "projects": [],
}


@pytest.mark.parametrize("vacancy,expected", [
    ("Senior Fullstack Developer", "Senior Fullstack Developer"),
    ("Desarrollador(a) Full Stack | Cardic Automotriz", "Desarrollador Full Stack"),
    ("Semi Senior React Native Developer at BairesDev", "Semi Senior React Native Developer"),
    ("¡Estamos buscando Desarrollador React Native Senior!", "Desarrollador React Native Senior"),
    ("Senior Software Engineer - React / Typescript (4066)", "Senior Software Engineer - React / Typescript"),
    ("Staff Software Engineer", "Senior Software Engineer"),
    ("Arquitecto de Software (AWS, NodeJS) - Latinoamérica, Remoto", "Ingeniero de Software Senior (AWS, NodeJS)"),
    ("Senior Software Engineer, Treasury (LATAM)", "Senior Software Engineer"),
    ("Mobile App Developer (Flutter / React Native)", "Mobile App Developer (React Native)"),
    ("Senior Backend Engineer (Node.js)", "Senior Backend Engineer (Node.js)"),
    ("AI-First Senior Software Engineer", "AI-First Senior Software Engineer"),
    ("Senior Fintech Frontend Engineer", "Senior Fintech Frontend Engineer"),
])
def test_backed_titles_are_copied_or_adjusted(vacancy, expected):
    assert decide_title(vacancy, MASTER).title == expected


@pytest.mark.parametrize("vacancy", ["Head de Ingeniería de Soluciones", "Desarrollador React Jr",
                                     "Software Engineer I (entry level)", "Engineering Manager"])
def test_out_of_level_titles_are_rejected(vacancy):
    assert decide_title(vacancy, MASTER).action == "reject"


@pytest.mark.parametrize("vacancy,expected", [
    ("Desarrollador Fullstack Java + Angular", "Ingeniero Full Stack Senior"),  # Java es requisito, no tuyo
    ("Forward Deployed Engineer", "Senior Software Engineer"),
    ("Senior Vue Developer", "Senior Software Engineer"),
])
def test_unbacked_titles_use_the_lane_title(vacancy, expected):
    decision = cv_title(vacancy, "", MASTER)
    assert decision.action == "lane" and decision.title == expected


def test_noise_is_removed():
    assert clean_title("Full Stack Developer - REMOTE ONLY MEXICO") == "Full Stack Developer"
    assert clean_title("Front-End Developer (Flex-Time) (Remote/Global)") == "Front-End Developer (Flex-Time)"


def test_skills_without_a_job_do_not_back_a_title():
    master = {**MASTER, "skills": {"languages": ["Java"]}, "skill_inventory": ["Java"]}
    assert decide_title("Java Developer", master).action == "lane"  # Java está en skills, no en un empleo


def test_summary_never_claims_a_role_above_your_level():
    from app.title_policy import fix_summary_role

    text = "7+ años como Head de Ingeniería de Soluciones y líder técnico orientado al delivery."
    assert fix_summary_role(text, "Full Stack Engineer")[0] == (
        "7+ años como Full Stack Engineer y líder técnico orientado al delivery."
    )
    ok = "7 años de experiencia como ingeniero full stack con enfoque en IA."
    assert fix_summary_role(ok, "Full Stack Engineer") == (ok, False)
    assert fix_summary_role("8 years as a Staff Engineer, building APIs.", "Full Stack Engineer")[0] == (
        "8 years as a Full Stack Engineer, building APIs."
    )


@pytest.mark.parametrize("title,text,lane", [
    ("Desarrollador React Sr (React JS + React Native)", "", "react_native"),
    ("Senior Frontend Developer", "Buscamos experiencia en Angular, NgRx y RxJS. Angular 17.", "angular"),
    ("Senior Frontend Developer", "React, Next.js y TypeScript", "react"),
    ("Senior Backend Engineer (Node.js)", "", "fullstack"),
    ("AI Engineer", "", "ai"),
])
def test_vacancy_lane(title, text, lane):
    from app.title_policy import vacancy_lane

    assert vacancy_lane(title, text) == lane


def test_job_takes_the_position_of_the_vacancy_lane():
    from app.llm.cv_builder import _lane_position

    source = {"lane_variants": {"react_native": {"position": "Full Stack Developer (React Native)"}}}
    assert _lane_position(source, "react_native") == "Full Stack Developer (React Native)"
    assert _lane_position(source, "angular") == ""  # sin variante: se queda el puesto de siempre


def test_lane_restricted_job_and_lane_dates():
    from app.llm.cv_builder import _build_cv
    from app.models import CvDocument

    master = {
        "experience": [
            {"id": "u", "company": "UffPay", "positions": ["Full Stack Developer"], "start_date": "2024-08",
             "current": True, "dates_verified": True, "lane_dates": {"angular": {"startDate": "2026-04"}},
             "lane_variants": {"react_native": {"position": "Full Stack Developer (React Native)"}},
             "responsibilities": ["Desarrollé la app en React Native."], "technologies": ["React Native", "Angular"]},
            {"id": "g", "company": "Grainchain", "positions": ["Senior Angular Developer"], "start_date": "2025-06",
             "end_date": "2026-04", "dates_verified": True, "show_only_for_lanes": ["angular"],
             "responsibilities": ["Desarrollé el frontend en Angular."], "technologies": ["Angular"]},
        ],
        "skills": {"frontend": ["Angular", "React Native"]}, "skill_inventory": ["Angular", "React Native"],
    }
    data = {"summary": "Desarrollador.", "experience": [
        {"company": "UffPay", "position": "Full Stack Developer", "bullets": ["Desarrollé la app en React Native."]},
        {"company": "Grainchain", "position": "Senior Angular Developer", "bullets": ["Desarrollé el frontend en Angular."]},
    ]}
    base = CvDocument(id="b", name="x", email="")
    angular, _ = _build_cv(data, base, master, "es", "Desarrollador Frontend Angular\nAngular y RxJS.")
    assert [j.company for j in angular.experience] == ["UffPay", "Grainchain"]
    assert angular.experience[0].period.startswith("Abr 2026")
    mobile, _ = _build_cv(data, base, master, "es", "Senior React Native Developer\nReact Native y Redux.")
    assert [j.company for j in mobile.experience] == ["UffPay"]  # Grainchain solo en Angular
    assert mobile.experience[0].period.startswith("Ago 2024")
    assert mobile.experience[0].role == "Full Stack Developer (React Native)"
