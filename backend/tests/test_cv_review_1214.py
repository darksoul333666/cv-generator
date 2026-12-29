"""Arreglos de la revisión de los CVs del 2026-12-14 (sin llamar al modelo)."""

from __future__ import annotations

from app.compact_master import load_compact_profile
from app.cv_gate import gate_problems, run_gate
from app.llm.cv_bullets import _bullets_for_job
from app.llm.cv_facts import _fact_entries, _is_old
from app.llm.fact_owner import foreign_reason
from app.locale_util import drop_redundant_percent
from app.models import CvDocument, ExperienceItem
from app.text_quality import find_issues

MASTER = {
    "experience": [
        {"company": "UffPay", "dates": "Aug 2024 – Present",
         "responsibilities": ["Lideré el backoffice de operaciones: contabilidad, tesorería y conciliación de tarjetas"]},
        {"company": "Lumston", "dates": "May 2023 – Jun 2025",
         "responsibilities": ["Fui el desarrollador frontend principal de Volaris Manifest: manifiestos de vuelo"]},
    ]
}

AI_VACANCY = (
    "Desarrollador IA BackEnd\n"
    "Desarrollo Backend, relacionados a iniciativas de agentes e Inteligencia Artificial.\n"
    "Desarrollo de agentes y plataformas agenticas\nDeseable: Python, Node.js o similar, LLM, RAG, BD vectoriales"
)


def _cv(jobs: list[tuple[str, list[str]]], locale: str = "en") -> CvDocument:
    return CvDocument.model_validate({
        "id": "t", "label": "", "name": "Test", "title": "Engineer", "email": "a@b.c", "phone": "",
        "linkedin": "", "summary": "Built products.", "locale": locale,
        "experience": [ExperienceItem(company=c, role="Dev", period="2024", bullets=b).model_dump() for c, b in jobs],
        "stack": {}, "tech_skills": {}, "education": "", "certifications": [],
    })


def test_uffpay_work_under_lumston_is_flagged_and_removed():
    master = MASTER
    bullet = "Built React and Next.js backoffice modules for accounting, card reconciliation, and bulk document review."
    assert "UffPay" in foreign_reason(bullet, "Lumston", master)
    assert foreign_reason("Reduced Volaris Manifest load time from 10 s to 3 s.", "Lumston", master) == ""
    cv = _cv([("UffPay", ["Led the operations backoffice."]),
              ("Lumston", ["Led Volaris Manifest frontend.", bullet])])
    fixed, gate = run_gate(cv, master)
    assert not gate.blocked
    assert bullet not in fixed.experience[1].bullets


def test_fact_id_of_another_job_is_foreign():
    master = MASTER
    assert "uffpay.r2" in foreign_reason("Automated reconciliation.", "Lumston", master, {"uffpay.r2"})


def test_same_module_twice_in_a_job_keeps_the_one_with_the_number():
    master = load_compact_profile()
    cv = _cv([("Nano Degree", [
        "Built the HVAC mobile app, inventory features, and barcode flows in Ionic and Angular.",
        "Reduced inventory time from 5 days to 1 day for more than 1,100 products with a mobile app for inventory by barcode.",
    ])])
    problems = [p for p in gate_problems(cv, master) if p.code == "duplicate_bullet"]
    assert [p.part for p in problems] == ["experience[0].bullets[0]"]


def test_backoffice_named_in_two_different_uffpay_bullets_is_not_a_duplicate():
    master = load_compact_profile()
    cv = _cv([("UffPay", [
        "Led the operations backoffice end to end in a 4-person team.",
        "Built the operations backoffice with NestJS, TypeORM, and Next.js for accounting and treasury.",
    ])])
    assert not [p for p in gate_problems(cv, master) if p.code == "duplicate_bullet"]


def test_percent_goes_inside_the_sentence():
    assert drop_redundant_percent("Reduced inventory time from 5 days to 1 day (80%) for 1,100 products.") == \
        "Reduced inventory time from 5 days to 1 day for 1,100 products."
    assert drop_redundant_percent("Increased closed tasks by 25% with code reviews.") == \
        "Increased closed tasks by 25% with code reviews."
    codes = [i.code for i in find_issues("x", "Increased closed activities per sprint with SonarQube (25%).", "bullet", "en")]
    assert "trailing_metric" in codes
    monkey = {"company": "Monkey Cave", "achievements": [
        {"description": "Aumenté las actividades cerradas por sprint", "metric": {"value": 25, "unit": "percent"}},
        {"description": "Reduje el tiempo de carga del carrusel de 28 s a 2 s", "metric": {"value": 92, "unit": "percent"}},
    ]}
    facts = dict(_fact_entries(monkey))
    assert facts["monkey_cave.a0"] == "Aumenté en 25% las actividades cerradas por sprint"
    assert facts["monkey_cave.a1"] == "Reduje el tiempo de carga del carrusel de 28 s a 2 s"


def test_ai_vacancy_gets_the_ai_fact_of_the_job():
    master = {}
    uffpay = {
        "company": "UffPay", "technologies": ["NestJS", "Python"],
        "responsibilities": ["Lideré el backoffice de operaciones (NestJS, Next.js)"],
        "lane_variants": {
            "ai": {"responsibilities": ["Mejoré la verificación de identidad en Python con InsightFace y Gemini"],
                   "technologies": ["Python", "InsightFace", "Gemini"]},
            "fullstack": {"responsibilities": ["Lideré el backoffice"], "technologies": ["NestJS"]},
        },
    }
    model = [
        "Lideré el backoffice de operaciones en un equipo de 4 personas.",
        "Reduje en 25% los errores en los flujos de pago con validaciones, mejoras de UX y depuración en producción.",
        "Reduje de 8 s a 3 s la carga de transacciones con paginación, virtualización, índices y caché.",
    ]
    bullets = _bullets_for_job(uffpay, model, AI_VACANCY, "Desarrollador Full Stack (IA)", "es", master=master)
    assert any("InsightFace" in b for b in bullets)


def test_jobs_older_than_five_years_get_two_bullets():
    master = load_compact_profile()
    jobs = {j["company"]: j for j in master["experience"]}
    assert _is_old(jobs["Nano Degree"], master)
    assert not _is_old(jobs["Monkey Cave"], master)


def test_bare_spanish_percent_is_an_error():
    bad = "Aumenté las actividades cerradas por sprint 25% con code reviews."
    assert "bare_percent" in [i.code for i in find_issues("x", bad, "bullet", "es")]
    for ok in ("Aumenté en 25% las actividades cerradas por sprint.", "Reduje los errores en un 25%.",
               "Mejoré la cobertura hasta 80%."):
        assert "bare_percent" not in [i.code for i in find_issues("x", ok, "bullet", "es")], ok


def test_duplicate_module_is_replaced_by_another_fact_of_the_job():
    source = {
        "company": "Nano Degree", "technologies": ["Ionic"], "positions": ["Ionic Developer"],
        "responsibilities": ["Desarrollé la app móvil con Ionic en un equipo de 5 personas",
                             "Implementé gestión de inventario y lectura de códigos QR"],
        "achievements": [{"description": "Reduje el tiempo de inventario de 5 días a 1 día con la app, "
                                         "gestionando más de 1,100 productos"}],
    }
    model = ["Built the HVAC mobile app, inventory features, and barcode flows in Ionic.",
             "Reduced inventory time from 5 days to 1 day for more than 1,100 products with a mobile app for barcode inventory."]
    bullets = _bullets_for_job(source, model, "Frontend Developer\nReact", "Ionic Developer", "en", master={})
    assert bullets[0].startswith("Reduced inventory time from 5 days to 1 day")
    assert len(bullets) == 2 and "5 días a 1 día" not in bullets[1]
