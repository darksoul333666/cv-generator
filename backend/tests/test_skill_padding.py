"""Habilidades: solo lo que pide la vacante o lo que aparece en los empleos y proyectos del CV.

Decisión del usuario (2026-12-10): el resto del perfil es relleno. Línea base: 81 habilidades por
CV, ~45 de relleno (SAP, Kotlin, SageMaker en vacantes de React).
"""

from __future__ import annotations

from app.skill_stack import build_stack_from_master

MASTER = {
    "skills": {
        "frontend": ["React", "Angular", "Vue"],
        "mobile": ["React Native", "Kotlin"],
        "architecture": ["Ecosistema SAP", "Clean Architecture"],
        "backend": ["Node.js", "NestJS", "Laravel"],
        "cloud": ["AWS S3", "AWS SQS", "Amazon SageMaker"],
    },
    "skill_inventory": [],
}
VACANCY = "Senior React Developer\nReact, TypeScript y Node.js."


def _all(stack) -> list[str]:
    return [s.strip() for name in type(stack).model_fields for s in str(getattr(stack, name) or "").split(",") if s.strip()]


def test_without_shown_text_nothing_changes():
    stack = build_stack_from_master(MASTER, VACANCY)
    assert "Kotlin" in _all(stack)


def test_only_asked_or_shown_skills_stay():
    shown = "React | Node.js | NestJS | Automaticé la conciliación con un pipeline S3→SQS en NestJS. | AWS SQS"
    skills = _all(build_stack_from_master(MASTER, VACANCY, shown_text=shown))
    assert {"React", "Node.js", "NestJS"} <= set(skills)
    for padding in ("Kotlin", "Ecosistema SAP", "Amazon SageMaker", "Laravel", "Vue", "Clean Architecture"):
        assert padding not in skills, padding
    assert any("SQS" in s for s in skills)


def test_row_without_matches_is_empty():
    stack = build_stack_from_master(MASTER, VACANCY, shown_text="React | Node.js")
    assert stack.mobile == ""
    assert stack.architecture == ""


def test_vacancy_skill_stays_even_if_no_job_shows_it():
    stack = build_stack_from_master(MASTER, "Angular Developer\nAngular y RxJS.", shown_text="React")
    assert "Angular" in _all(stack)


def test_aws_lists_services_shown_in_the_cv():
    shown = "React | Automaticé la conciliación con un pipeline S3→SQS. | AWS SQS | AWS S3"
    stack = build_stack_from_master(MASTER, VACANCY, shown_text=shown)
    assert "SQS" in stack.cloud and "S3" in stack.cloud
    assert "SQS" not in stack.frontend


def test_mobile_row_only_when_vacancy_wants_mobile():
    master = {**MASTER, "skills": {**MASTER["skills"], "mobile": ["React Native", "Firebase", "Google Maps"]}}
    shown = "React | Firebase | Google Maps | React Native"
    web = build_stack_from_master(master, "Angular Developer\nAngular y RxJS.", shown_text=shown)
    assert web.mobile == ""
    mobile = build_stack_from_master(master, "Mobile Developer\nApps iOS y Android.", shown_text=shown)
    assert "Firebase" in mobile.mobile


def test_mobile_first_is_not_a_mobile_vacancy():
    master = {**MASTER, "skills": {**MASTER["skills"], "mobile": ["Firebase"]}}
    stack = build_stack_from_master(master, "Frontend\nDiseño responsive con enfoque Mobile First.", shown_text="Firebase")
    assert stack.mobile == ""


def test_a_skill_shows_only_the_vacancy_wording_without_the_profile_name_in_parentheses():
    from app.skill_stack import _alias_index, _display_name, _norm

    master = {"skills": {"backend": ["REST APIs"], "ai": ["function calling"]}, "skill_inventory": []}
    aliases = _alias_index(master)
    aliases.setdefault("REST APIs", []).append("APIs REST")
    aliases.setdefault("function calling", []).append("tool calling")
    vacancy = "Buscamos experiencia con APIs REST y tool calling."
    assert _display_name("REST APIs", _norm(vacancy), aliases, vacancy) == "APIs REST"
    assert _display_name("function calling", _norm(vacancy), aliases, vacancy) == "tool calling"
    assert _display_name("REST APIs", _norm("Nada relacionado"), aliases, "Nada relacionado") == "REST APIs"


def test_redux_toolkit_and_context_share_the_state_row_with_redux():
    from app.skill_stack import _collect_by_row

    rows = _collect_by_row({"skills": {"frontend": ["React", "Redux", "Redux Toolkit", "Context API"]}})
    assert rows["state"] == ["Redux", "Redux Toolkit", "Context API"]
    assert rows["frontend"] == ["React"]
