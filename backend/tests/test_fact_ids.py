"""Ids de hechos: el modelo dice qué hecho usa cada viñeta; el código no repite hechos.

Línea base (10 dic 2026): las 17 viñetas repetidas de 30 CVs estaban en empleos donde el código
rellenó con hechos del perfil que el modelo ya había contado con otras palabras.
"""

from __future__ import annotations

from app.llm.cv_bullets import _bullets_for_job
from app.llm.fact_ids import split_fact_ids, tag_job_facts

DEVA = {
    "company": "Deva Software",
    "positions": ["Full Stack Developer"],
    "technologies": ["React Native", "Node.js"],
    "responsibilities": [
        "Desarrollé el módulo de navegación (navbar) con categorías y productos",
        "Escribí pruebas unitarias y desplegué actualizaciones a producción",
        "Creé pantallas a partir de diseños UX para la app de comercio",
    ],
}
VACANCY = "React Native Developer\nReact Native y Node.js."


def test_split_fact_ids():
    assert split_fact_ids("Built the backoffice. [uffpay.r0, uffpay.a1]") == (
        "Built the backoffice.", {"uffpay.r0", "uffpay.a1"})
    assert split_fact_ids("Built X [deva_software.r2]") == ("Built X.", {"deva_software.r2"})
    assert split_fact_ids("Sin ids.") == ("Sin ids.", set())
    assert "[" not in split_fact_ids("Built [uffpay.r0] the app.")[0]


def test_tag_job_facts():
    tagged = tag_job_facts({**DEVA, "achievements": [{}, {"result": "x"}], "scope": {"highlights": ["Lideré"]}})
    assert tagged["responsibilities"][0].startswith("[deva_software.r0] ")
    assert tagged["achievements"] == [{"id": "deva_software.a1", "result": "x"}]
    assert tagged["scope"]["highlights"] == ["[deva_software.s0] Lideré"]


def test_refill_skips_fact_the_model_already_used():
    model = ["Developed the navigation module with categories and products in React Native."]
    bullets = _bullets_for_job(DEVA, model, VACANCY, "Full Stack Developer", "en",
                               model_ids=[{"deva_software.r0"}])
    assert len(bullets) == 3
    assert not any("navbar" in b for b in bullets)


def test_model_bullet_repeating_a_fact_is_dropped():
    model = ["Developed the navigation module with categories.", "Built the navbar with categories and products.",
             "Wrote unit tests and deployed to production."]
    bullets = _bullets_for_job(DEVA, model, VACANCY, "Full Stack Developer", "en",
                               model_ids=[{"deva_software.r0"}, {"deva_software.r0"}, {"deva_software.r1"}])
    assert "Built the navbar with categories and products." not in bullets


def test_refill_skips_near_duplicate_without_ids():
    model = ["Desarrollé el módulo de navegación con categorías y productos en React Native."]
    bullets = _bullets_for_job(DEVA, model, VACANCY, "Full Stack Developer", "es")
    assert not any("navbar" in b for b in bullets)


def test_ids_never_reach_the_summary():
    from app.llm.fact_ids import strip_ids_except_bullets
    out = strip_ids_except_bullets({"summary": "Reduje errores 25%. [uffpay.a0]",
                                    "experience": [{"company": "UffPay", "bullets": ["X. [uffpay.r0]"]}]})
    assert out["summary"] == "Reduje errores 25%."
    assert out["experience"][0]["bullets"] == ["X. [uffpay.r0]"]


def test_model_bullets_restating_overlapping_profile_facts():
    model = ["Led development of the end-to-end operations backoffice using NestJS and Next.js.",
             "Led end-to-end operations backoffice in a 4-person team."]
    src = {**DEVA, "company": "UffPay"}
    bullets = _bullets_for_job(src, model, VACANCY, "Dev", "en", model_ids=[{"uffpay.r0"}, {"uffpay.s0"}])
    assert "Led end-to-end operations backoffice in a 4-person team." not in bullets
