"""Hechos bilingües: el CV en inglés usa el texto revisado del perfil en vez de traducir (2026-12-28)."""

import json
from pathlib import Path

from app.compact_master import build_compact_profile, profile_for_prompt
from app.fact_i18n import curated, curated_translator, missing_translations
from app.llm.cv_builder import _context_line
from app.llm.cv_projects import _freelance_projects
from tests.test_fact_rank import REACT_VACANCY, _master

ES = "Desarrollé en Next.js 15 y React 19 módulos del backoffice con TailwindCSS"
EN = "Developed backoffice modules in Next.js 15 and React 19 with TailwindCSS"


def _master_en() -> dict:
    master = _master()
    master["translations"] = {"en": {ES: EN, "Fintech de billetera y tarjetas.": "Wallet and card fintech."}}
    master["experience"][0]["cv_context"] = "Fintech  de billetera\ny tarjetas."
    return master


def test_curated_normalizes_whitespace_and_is_only_for_other_locales():
    master = _master_en()
    assert curated(master, "Desarrollé en Next.js 15 y React 19 módulos  del backoffice con TailwindCSS", "en") == EN
    assert curated(master, ES, "es") is None
    assert curated(master, "algo que no está", "en") is None


def test_curated_tolerates_the_bullet_period_and_the_composed_achievement():
    master = _master_en()
    master["translations"]["en"].update({"Reduje los bugs en producción": "Reduced production bugs",
                                         "Métricas DORA y SonarQube": "DORA metrics and SonarQube"})
    assert curated(master, ES + ".", "en") == EN + "."
    assert curated(master, "Reduje los bugs en producción mediante métricas DORA y SonarQube.", "en") == (
        "Reduced production bugs by DORA metrics and SonarQube."
    )
    assert curated(master, "Reduje los bugs en producción mediante algo sin traducir", "en") is None


def test_a_percent_written_with_a_space_is_not_woven_twice_into_the_achievement():
    """«Reduje 25 % los errores» + métrica 25% daba «Reduje en 25% 25 % los errores» (bug del 2026-12-28)."""
    from app.llm.cv_facts import _fact_entries

    job = {"company": "UffPay", "achievements": [{"description": "Reduje 25 % los errores de los flujos de pago",
                                                   "metric": {"value": 25, "unit": "percent"}}]}
    assert _fact_entries(job) == [("uffpay.a0", "Reduje 25 % los errores de los flujos de pago")]


def test_the_translator_answers_from_the_profile_and_asks_the_model_only_for_the_rest():
    calls: list[list[str]] = []

    def inner(texts, locale):
        calls.append(texts)
        return [f"EN:{t}" for t in texts]

    translate = curated_translator(_master_en(), inner)
    assert translate([ES, "Texto nuevo"], "en") == [EN, "EN:Texto nuevo"]
    assert calls == [["Texto nuevo"]]
    # Sin modelo: lo revisado sale traducido y lo demás queda igual (el validador lo reporta, no se pierde).
    assert curated_translator(_master_en(), None)([ES, "Texto nuevo"], "en") == [EN, "Texto nuevo"]
    assert curated_translator(_master(), inner) is inner  # sin tabla, el traductor es el del modelo


def test_the_english_prompt_sends_the_reviewed_english_fact_and_the_spanish_prompt_does_not():
    en = profile_for_prompt(_master_en(), REACT_VACANCY, "en")
    es = profile_for_prompt(_master_en(), REACT_VACANCY, "es")
    facts_en = " ".join(str(f) for job in en["experience"] for f in job["facts"])
    facts_es = " ".join(str(f) for job in es["experience"] for f in job["facts"])
    assert EN in facts_en and ES not in facts_en
    assert ES in facts_es and EN not in facts_es
    assert "[uffpay.react.r0]" in facts_en  # el id no cambia con el idioma


def test_the_context_line_and_the_project_line_come_from_the_profile_in_english():
    master = _master_en()
    assert _context_line(master["experience"][0], "en", master) == "Wallet and card fintech."
    assert _context_line(master["experience"][0], "es", master) == "Fintech de billetera y tarjetas."
    master["projects"] = [{"name": "Stebot", "engagement": "personal", "cv_line": "Asistente de IA en producción.",
                           "technologies": ["React", "Next.js", "TypeScript"], "relevant_when": []}]
    master["translations"]["en"]["Asistente de IA en producción."] = "AI assistant in production."
    assert [p.line for p in _freelance_projects(master, REACT_VACANCY, "en")] == ["AI assistant in production."]
    assert [p.line for p in _freelance_projects(master, REACT_VACANCY)] == ["Asistente de IA en producción."]


def test_every_text_a_cv_can_show_has_its_reviewed_english_version():
    """Si un hecho en español cambia, su traducción deja de encontrarse: esta prueba lo avisa."""
    # El perfil real, no el de prueba: la tabla de traducciones vive en knowledge_base/master_profile.json.
    real = Path(__file__).resolve().parents[1] / "knowledge_base" / "master_profile.json"
    compact = build_compact_profile(json.loads(real.read_text(encoding="utf-8")))
    missing = missing_translations(compact, "en")
    assert missing == [], "\n".join(missing)
