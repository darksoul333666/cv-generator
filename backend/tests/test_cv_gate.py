"""Compuerta: arregla una vez la parte mala; si sigue mal, el CV no sale y dice por qué."""

from typing import Optional

from app.cv_gate import gate_problems, run_gate
from app.locale_util import localize_cv_wording
from app.models import CvDocument, ExperienceItem
from app.vacancy_pipeline import gate_blocked

MASTER = {"experience": [{"company": "UffPay"}, {"company": "Lumston"}, {"company": "Grainchain Inc"}]}


def _cv(summary: str, uffpay: list[str], lumston: Optional[list[str]] = None) -> CvDocument:
    jobs = [ExperienceItem(company="UffPay", role="Full Stack", period="2024", bullets=uffpay)]
    if lumston is not None:
        jobs.append(ExperienceItem(company="Lumston", role="Full Stack", period="2023", bullets=lumston))
    return CvDocument(id="x", name="x", email="", summary=summary, experience=jobs, locale="es")


GOOD = "Desarrollador Full Stack con más de 7 años. Construí backoffices con NestJS."


def test_clean_cv_passes():
    cv = _cv(GOOD, ["Construí el backoffice con NestJS.", "Automaticé la conciliación con SQS."])
    out, gate = run_gate(cv, MASTER)
    assert not gate.blocked and gate.problems == [] and out == cv


def test_summary_about_hidden_job_is_a_problem():
    cv = _cv("Desarrollador Full Stack. Construí dashboards en Grainchain.", ["Construí el backoffice."])
    codes = {p.code for p in gate_problems(cv, MASTER)}
    assert "hidden_company" in codes


def test_bad_summary_goes_back_to_the_editor_once():
    cv = _cv("Desarrollador Full Stack. Ha construido backoffices en Grainchain.", ["Construí el backoffice."])
    calls = []

    def fixer(texts, hints, parts, removable):
        calls.append((parts, removable))
        return ["Desarrollador Full Stack con más de 7 años. Construí backoffices."]

    out, gate = run_gate(cv, MASTER, fixer)
    assert len(calls) == 1 and calls[0][0] == ["summary"]
    assert "Grainchain Inc" in calls[0][1]  # se puede quitar: no sale en el CV
    assert not gate.blocked and out.summary.startswith("Desarrollador Full Stack con más de 7 años")


def test_still_bad_after_one_try_blocks_with_reason():
    cv = _cv("Desarrollador Full Stack. Ha construido backoffices.", ["Construí el backoffice."])
    out, gate = run_gate(cv, MASTER, lambda texts, *_: texts)
    assert gate.blocked
    assert "3.ª persona" in gate.reason()
    meta = {"verification": {"gate": gate.as_dict()}}
    assert "3.ª persona" in (gate_blocked(meta) or "")


def test_duplicate_bullet_is_dropped_without_the_model():
    cv = _cv(GOOD, [
        "Automaticé la conciliación diaria con el procesador de tarjetas usando S3 y SQS.",
        "Automaticé la conciliación diaria con el procesador de tarjetas mediante S3 y SQS en NestJS.",
        "Construí el backoffice con NestJS.",
    ])
    out, gate = run_gate(cv, MASTER)
    assert not gate.blocked
    assert len(out.experience[0].bullets) == 2
    assert any("repetida" in f["action"] for f in gate.fixed)


def test_repeated_metric_stays_only_in_the_most_recent_job():
    cv = _cv(
        GOOD,
        ["Reduje la carga de 8 s a 3 s con paginación.", "Construí el backoffice."],
        ["Reduje la carga de tablas de 8 s a 3 s con virtual scroll.", "Desarrollé Volaris Manifest."],
    )
    out, gate = run_gate(cv, MASTER, repeated_metrics=[("8 s → 3 s", ["UffPay", "Lumston"])])
    assert not gate.blocked
    assert any("8 s a 3 s" in b for b in out.experience[0].bullets)
    assert not any("8 s a 3 s" in b for b in out.experience[1].bullets)


def test_reduci_is_fixed_in_code():
    assert localize_cv_wording("Reducí el tiempo de carga y conducí la migración.", "es").startswith(
        "Reduje el tiempo de carga y conduje"
    )


def test_blocked_cv_does_not_reach_history(tmp_path, monkeypatch):
    import asyncio

    import app.cv_history as history
    import app.vacancy_pipeline as vp
    from app.models import MatchResponse

    monkeypatch.setattr(history, "_CACHE_DIR", tmp_path)
    monkeypatch.setattr(history, "_CACHE_FILE", tmp_path / "generated_cvs.json")
    blocked_meta = {"verification": {"gate": {"blocked": True, "problems": [{"message": "resumen raro"}]}}}

    class Backend:
        provider_id = model_id = "fake"

        def is_configured(self):
            return True

        async def tailor_cv_batch(self, items):
            return [(cv, 80.0, "x", [], [], [], dict(blocked_meta)) for _v, cv in items]

    cv = CvDocument(id="b", name="x", email="")

    async def match(_blob):
        return MatchResponse(cv=cv, match_score=1, match_reason="", chosen_cv_id="b")

    monkeypatch.setattr(vp, "get_cv_llm_backend", lambda: Backend())
    monkeypatch.setattr(vp, "run_match_for_blob", match)
    out = asyncio.run(vp.run_full_optimize_batch([("job1", "Vacante", None, "Acme")]))
    assert out[0][1].saved_id is None
    assert history.list_generated_summaries() == []
    assert gate_blocked(out[0][1].raw_meta) == "resumen raro"


def test_different_achievements_that_start_alike_are_not_duplicates():
    cv = _cv(
        GOOD,
        ["Reduje el tiempo de carga de vuelos de 10 s a 3 s con lazy loading y paginación."],
        ["Reduje el tiempo de carga del carrusel de usuarios de 28 s a 2 s migrando a MongoDB."],
    )
    out, gate = run_gate(cv, MASTER)
    assert not gate.fixed and len(out.experience[1].bullets) == 1


def test_scope_bullets_in_two_jobs_are_not_duplicates():
    cv = _cv(GOOD, ["Lideré el backoffice de operaciones en un equipo de 4 personas."],
             ["Lideré el frontend principal en un equipo de 4 personas."])
    assert not [p for p in gate_problems(cv, MASTER) if p.code == "duplicate_bullet"]


def test_mixed_language_with_spanish_names_does_not_block():
    cv = _cv(GOOD, ["Construí el backoffice."])
    unresolved = [{"path": "experience[0].bullets[0]", "detected": "mixed"}]
    assert not gate_problems(cv, MASTER, language_unresolved=unresolved)
    wrong = [{"path": "experience[0].bullets[0]", "detected": "en"}]
    assert [p.code for p in gate_problems(cv, MASTER, language_unresolved=wrong)] == ["language"]
