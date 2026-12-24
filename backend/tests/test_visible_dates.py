"""Fechas mostradas cuando dos empleos se traslapan: el más reciente desde que termina el anterior visible."""

from app.llm.cv_builder import _pushed_starts


def _companies() -> dict:
    return {
        "uffpay": {"company": "UffPay", "start_date": "2024-08", "end_date": None, "current": True},
        "grainchain inc": {"company": "Grainchain Inc", "start_date": "2025-06", "end_date": "2026-04"},
        "lumston": {"company": "Lumston", "start_date": "2023-05", "end_date": "2025-06"},
        "monkey cave": {"company": "Monkey Cave", "start_date": "2022-01", "end_date": "2023-05"},
        "nano degree": {"company": "Nano Degree", "start_date": "2020-09", "end_date": "2022-01"},
    }


def test_current_job_starts_when_the_previous_visible_one_ends():
    # CV sin Grainchain (carriles que no son Angular): UffPay desde que termina Lumston.
    pushed = _pushed_starts(_companies(), ["uffpay", "lumston", "monkey cave", "nano degree"])
    assert pushed == {"uffpay": "2025-06"}


def test_with_grainchain_visible_the_current_job_starts_after_it():
    # CV de Angular: Grainchain (jun 2025 – abr 2026) sale y UffPay se muestra desde abr 2026.
    pushed = _pushed_starts(_companies(), ["uffpay", "grainchain inc", "lumston", "monkey cave", "nano degree"])
    assert pushed == {"uffpay": "2026-04"}  # Grainchain empieza el mes en que Lumston termina: no se mueve


def test_jobs_that_do_not_overlap_keep_their_dates():
    companies = _companies()
    companies["uffpay"]["start_date"] = "2026-05"
    assert _pushed_starts(companies, ["uffpay", "grainchain inc", "lumston"]) == {}
