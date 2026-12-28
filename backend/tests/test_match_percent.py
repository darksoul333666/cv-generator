"""El «match» del historial sale de la cobertura en viñetas que calcula el código (2026-12-28)."""

from app.llm.result_pack import coverage_match


def test_match_is_the_experience_coverage_and_falls_back_to_ats_coverage():
    assert coverage_match({"percent": 100, "experience_percent": 58}) == 58.0
    assert coverage_match({"percent": 83, "experience_percent": None}) == 83.0
    assert coverage_match({"percent": None, "experience_percent": None}) == 0.0
    assert coverage_match({}) == 0.0
